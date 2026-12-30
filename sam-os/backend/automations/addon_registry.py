from __future__ import annotations

import ast
import asyncio
import builtins
import importlib.util
import inspect
import logging
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from automations.store import get_automations_dir

logger = logging.getLogger("automations.addons")

def _resolve_builtin_seed_dir(subpath: str) -> Path:
    candidates = [
        Path(__file__).resolve().parent / subpath,
    ]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "automations" / subpath)
    exe_dir = Path(sys.executable).resolve().parent
    candidates.extend([
        exe_dir / "automations" / subpath,
        exe_dir / "_internal" / "automations" / subpath,
        exe_dir.parent / "automations" / subpath,
    ])
    for cand in candidates:
        if cand.is_dir() and any(cand.glob("*.py")):
            return cand
    return candidates[0]


BUILTIN_NODES_SRC_DIR = _resolve_builtin_seed_dir("builtin_nodes")
BUILTIN_TOOLS_SRC_DIR = _resolve_builtin_seed_dir("builtin_tools")

_NO_SUBCOMMAND_BINARIES = {
    "ffmpeg",
    "ffprobe",
    "magick",
    "convert",
    "sox",
    "yt-dlp",
    "curl",
    "wget",
    "tesseract",
    "pandoc",
    "pdftoppm",
    "gs",
    "jq",
}


class _ExecuteScopeVisitor(ast.NodeVisitor):
    """Collect locally bound and referenced identifiers inside execute(ctx) to detect NameErrors."""

    def __init__(self, initial_bound: set[str]) -> None:
        self.scope_stack: List[set[str]] = [set(initial_bound)]
        self.unbound: List[tuple[int, str]] = []

    def _is_bound(self, name: str) -> bool:
        return any(name in s for s in reversed(self.scope_stack))

    def _bind_target(self, target: ast.AST) -> None:
        if isinstance(target, ast.Name):
            self.scope_stack[-1].add(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._bind_target(elt)
        elif isinstance(target, ast.Starred):
            self._bind_target(target.value)

    def _bind_args(self, args: ast.arguments) -> None:
        for a in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
            self.scope_stack[-1].add(a.arg)
        if args.vararg:
            self.scope_stack[-1].add(args.vararg.arg)
        if args.kwarg:
            self.scope_stack[-1].add(args.kwarg.arg)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            if not self._is_bound(node.id):
                self.unbound.append((node.lineno, node.id))
        elif isinstance(node.ctx, (ast.Store, ast.Del)):
            self.scope_stack[-1].add(node.id)

    def visit_Assign(self, node: ast.Assign) -> None:
        self.visit(node.value)
        for t in node.targets:
            self._bind_target(t)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value:
            self.visit(node.value)
        self._bind_target(node.target)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self.visit(node.value)
        if isinstance(node.target, ast.Name) and not self._is_bound(node.target.id):
            self.unbound.append((node.lineno, node.target.id))

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.visit(node.value)
        self._bind_target(node.target)

    def visit_For(self, node: ast.For) -> None:
        self.visit(node.iter)
        self._bind_target(node.target)
        for stmt in node.body:
            self.visit(stmt)
        for stmt in node.orelse:
            self.visit(stmt)

    visit_AsyncFor = visit_For

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            self.visit(item.context_expr)
            if item.optional_vars:
                self._bind_target(item.optional_vars)
        for stmt in node.body:
            self.visit(stmt)

    visit_AsyncWith = visit_With

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type:
            self.visit(node.type)
        if node.name:
            self.scope_stack[-1].add(node.name)
        for stmt in node.body:
            self.visit(stmt)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.scope_stack[-1].add(alias.asname or alias.name.split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name != "*":
                self.scope_stack[-1].add(alias.asname or alias.name)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.scope_stack[-1].add(node.name)
        for dec in node.decorator_list:
            self.visit(dec)
        self.scope_stack.append(set())
        self._bind_args(node.args)
        for stmt in node.body:
            self.visit(stmt)
        self.scope_stack.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope_stack[-1].add(node.name)
        for b in node.bases:
            self.visit(b)
        self.scope_stack.append(set())
        for stmt in node.body:
            self.visit(stmt)
        self.scope_stack.pop()

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self.scope_stack.append(set())
        self._bind_args(node.args)
        self.visit(node.body)
        self.scope_stack.pop()

    def _visit_comp(self, generators: List[ast.comprehension], elts: List[ast.AST]) -> None:
        self.scope_stack.append(set())
        for gen in generators:
            self.visit(gen.iter)
            self._bind_target(gen.target)
            for cond in gen.ifs:
                self.visit(cond)
        for e in elts:
            self.visit(e)
        self.scope_stack.pop()

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self._visit_comp(node.generators, [node.elt])

    def visit_SetComp(self, node: ast.SetComp) -> None:
        self._visit_comp(node.generators, [node.elt])

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> None:
        self._visit_comp(node.generators, [node.elt])

    def visit_DictComp(self, node: ast.DictComp) -> None:
        self._visit_comp(node.generators, [node.key, node.value])


def audit_node_source_contract(kind: str, code: str) -> Dict[str, Any]:
    """
    Validate a node module's static runtime contract without executing side effects:
    - Valid Python syntax
    - NODE_MANIFEST dict with matching 'kind'
    - Top-level execute(ctx) taking 1 context parameter
    - Zero unbound variables inside execute(ctx) (catches classic `config.get(...)` NameErrors)
    - Valid CLI binary/subcommand pairing (catches `ffmpeg trim` etc.)
    """
    errors: List[str] = []
    warnings: List[str] = []
    try:
        tree = ast.parse(code, filename=f"{kind}.py")
    except SyntaxError as exc:
        return {"valid": False, "errors": [f"SyntaxError at line {exc.lineno}: {exc.msg}"], "warnings": []}

    module_bound: set[str] = set(dir(builtins)) | {
        "__name__",
        "__file__",
        "__doc__",
        "__package__",
        "__spec__",
    }
    execute_fn: Optional[ast.FunctionDef | ast.AsyncFunctionDef] = None
    cli_bin_val = ""
    cli_subcmd_val = ""
    has_manifest = False

    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                module_bound.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(stmt, ast.ImportFrom):
            for alias in stmt.names:
                if alias.name != "*":
                    module_bound.add(alias.asname or alias.name)
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            module_bound.add(stmt.name)
            if stmt.name == "execute":
                execute_fn = stmt
        elif isinstance(stmt, ast.ClassDef):
            module_bound.add(stmt.name)
        elif isinstance(stmt, ast.Assign):
            for t in stmt.targets:
                if isinstance(t, ast.Name):
                    module_bound.add(t.id)
                    if t.id == "NODE_MANIFEST":
                        has_manifest = True
                    elif t.id == "_BINARY" and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                        cli_bin_val = stmt.value.value.strip()
                    elif t.id == "_SUBCOMMAND" and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                        cli_subcmd_val = stmt.value.value.strip()
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            module_bound.add(stmt.target.id)
            if stmt.target.id == "NODE_MANIFEST":
                has_manifest = True

    if not has_manifest:
        errors.append("Missing top-level NODE_MANIFEST dict.")
    if execute_fn is None:
        errors.append("Missing required `async def execute(ctx):` function.")
    else:
        pos_args = execute_fn.args.posonlyargs + execute_fn.args.args
        if len(pos_args) < 1:
            errors.append("`execute(ctx)` must accept the NodeExecutionContext parameter `ctx`.")
        visitor = _ExecuteScopeVisitor(module_bound)
        visitor._bind_args(execute_fn.args)
        for body_stmt in execute_fn.body:
            visitor.visit(body_stmt)

        seen_unbound: set[str] = set()
        ctx_arg_name = pos_args[0].arg if pos_args else "ctx"
        for lineno, sym in visitor.unbound:
            if sym in seen_unbound:
                continue
            seen_unbound.add(sym)
            if sym == "config":
                errors.append(
                    f"Line {lineno}: Undefined name `config` inside `execute({ctx_arg_name})`. "
                    f"Use `{ctx_arg_name}.get('field')` (or `{ctx_arg_name}.config.get('field')`) instead."
                )
            elif sym in ("variables", "workspace_dir", "env_dir", "commands", "samtools"):
                errors.append(
                    f"Line {lineno}: Undefined name `{sym}` inside `execute({ctx_arg_name})`. "
                    f"Use `{ctx_arg_name}.{sym}` instead."
                )
            else:
                errors.append(f"Line {lineno}: Undefined variable/symbol `{sym}` inside `execute({ctx_arg_name})`.")

    if cli_bin_val and cli_subcmd_val:
        bin_stem = Path(cli_bin_val).stem.lower()
        if bin_stem in _NO_SUBCOMMAND_BINARIES:
            errors.append(
                f"Invalid CLI wrapper `_SUBCOMMAND = '{cli_subcmd_val}'` on `{cli_bin_val}`: "
                f"`{cli_bin_val}` takes flags directly (e.g. `-y`, `-i`, `-ss`, `-to`), not a positional subcommand `{cli_subcmd_val}`."
            )

    return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings}


class AddonRegistry:
    """
    Dynamic Pluggable Addon Registry for SAM Automations ("Automation Labs").

    Every Node (`~/.sam/automations/nodes/<kind>.py`) and Custom Tool
    (`~/.sam/automations/tools/<name>.py`) lives as an editable Python file loaded cleanly
    at runtime, allowing both users and SAM (Phase 2) to create, inspect, edit, test,
    and delete nodes and tools dynamically.
    """

    _instance: Optional["AddonRegistry"] = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self._nodes: Dict[str, Dict[str, Any]] = {}
        self._tools: Dict[str, Dict[str, Any]] = {}
        self._errors: Dict[str, str] = {}
        self._seeded_home: Optional[str] = None
        self.reload_all()

    @classmethod
    def get_instance(cls) -> "AddonRegistry":
        with cls._lock:
            curr_dir = str(get_automations_dir())
            if cls._instance is None or cls._instance._seeded_home != curr_dir:
                cls._instance = cls()
            return cls._instance

    def ensure_seeded(self) -> None:
        root = get_automations_dir()
        nodes_dir = root / "nodes"
        tools_dir = root / "tools"

        if BUILTIN_NODES_SRC_DIR.is_dir():
            for src in BUILTIN_NODES_SRC_DIR.glob("*.py"):
                dst = nodes_dir / src.name
                if not dst.exists() or src.stat().st_mtime > dst.stat().st_mtime + 0.5:
                    shutil.copy2(src, dst)

        if BUILTIN_TOOLS_SRC_DIR.is_dir():
            for src in BUILTIN_TOOLS_SRC_DIR.glob("*.py"):
                dst = tools_dir / src.name
                if not dst.exists():
                    shutil.copyfile(src, dst)

        self._seeded_home = str(root)

    @staticmethod
    def _load_module_from_file(file_path: Path, prefix: str) -> Any:
        code = file_path.read_text(encoding="utf-8")
        # Validate syntax before importing
        ast.parse(code, filename=str(file_path))
        mod_name = f"sam_addon_{prefix}_{file_path.stem}_{int(time.time() * 1000)}"
        spec = importlib.util.spec_from_file_location(mod_name, str(file_path))
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Could not create module spec for {file_path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def reload_all(self) -> None:
        self.ensure_seeded()
        root = get_automations_dir()
        nodes_dir = root / "nodes"
        tools_dir = root / "tools"

        new_nodes: Dict[str, Dict[str, Any]] = {}
        new_tools: Dict[str, Dict[str, Any]] = {}
        new_errors: Dict[str, str] = {}

        for py_file in sorted(nodes_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            try:
                mod = self._load_module_from_file(py_file, "node")
                manifest = getattr(mod, "NODE_MANIFEST", None)
                execute_fn = getattr(mod, "execute", None)
                if not isinstance(manifest, dict) or not manifest.get("kind"):
                    raise ValueError("Missing valid NODE_MANIFEST dict with 'kind'.")
                if not callable(execute_fn):
                    raise ValueError("Missing callable 'execute(ctx)' function.")
                kind = str(manifest["kind"]).strip()
                has_builtin = (BUILTIN_NODES_SRC_DIR / py_file.name).exists()
                title = str(manifest.get("title") or kind).strip()
                category = str(manifest.get("category") or "Custom").strip()
                group = str(manifest.get("group") or category or "Custom").strip()
                description = str(manifest.get("description") or "").strip()
                enriched_manifest = {
                    **manifest,
                    "kind": kind,
                    "title": title,
                    "category": category,
                    "group": group,
                    "description": description,
                    "file_name": py_file.name,
                    "file_path": str(py_file),
                    "has_builtin_default": has_builtin,
                }
                new_nodes[kind] = {
                    "kind": kind,
                    "manifest": enriched_manifest,
                    "execute": execute_fn,
                    "file_path": py_file,
                }
            except Exception as e:
                new_errors[f"node:{py_file.name}"] = str(e)
                logger.warning(f"Failed loading node addon {py_file.name}: {e}")

        for py_file in sorted(tools_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            try:
                mod = self._load_module_from_file(py_file, "tool")
                manifest = getattr(mod, "TOOL_MANIFEST", None)
                run_fn = getattr(mod, "run", None)
                if not isinstance(manifest, dict) or not manifest.get("name"):
                    raise ValueError("Missing valid TOOL_MANIFEST dict with 'name'.")
                if not callable(run_fn):
                    raise ValueError("Missing callable 'run(args, ctx)' function.")
                name = str(manifest["name"]).strip()
                has_builtin = (BUILTIN_TOOLS_SRC_DIR / py_file.name).exists()
                title = str(manifest.get("title") or name).strip()
                group = str(manifest.get("group") or "addon").strip()
                description = str(manifest.get("description") or "").strip()
                enriched_manifest = {
                    **manifest,
                    "name": name,
                    "title": title,
                    "group": group,
                    "description": description,
                    "file_name": py_file.name,
                    "file_path": str(py_file),
                    "has_builtin_default": has_builtin,
                }
                new_tools[name] = {
                    "name": name,
                    "manifest": enriched_manifest,
                    "run": run_fn,
                    "file_path": py_file,
                }
            except Exception as e:
                new_errors[f"tool:{py_file.name}"] = str(e)
                logger.warning(f"Failed loading tool addon {py_file.name}: {e}")

        self._nodes = new_nodes
        self._tools = new_tools
        self._errors = new_errors
        self._file_mtimes = self._snapshot_addon_mtimes()

    def _snapshot_addon_mtimes(self) -> Dict[str, int]:
        mtimes: Dict[str, int] = {}
        base = get_automations_dir()
        for sub in ("nodes", "tools"):
            folder = base / sub
            if not folder.exists():
                continue
            for py_file in folder.glob("*.py"):
                if py_file.name.startswith("_"):
                    continue
                try:
                    mtimes[str(py_file)] = py_file.stat().st_mtime_ns
                except OSError:
                    pass
        return mtimes

    def _reload_if_stale(self) -> None:
        if self._seeded_home != str(get_automations_dir()):
            self.reload_all()
            return
        prev = getattr(self, "_file_mtimes", None)
        if prev != self._snapshot_addon_mtimes():
            self.reload_all()

    def list_nodes(self) -> List[Dict[str, Any]]:
        self._reload_if_stale()
        items = list(self._nodes.values())
        items.sort(key=lambda n: (int(n["manifest"].get("order", 50)), str(n["manifest"].get("title") or n["kind"])))
        return items

    def get_node(self, kind: str) -> Optional[Dict[str, Any]]:
        self._reload_if_stale()
        return self._nodes.get(kind)

    def get_node_source(self, kind: str) -> Optional[Dict[str, Any]]:
        item = self.get_node(kind)
        if not item:
            # Check error fallback filename
            p = get_automations_dir() / "nodes" / f"{kind}.py"
            if p.exists():
                return {"kind": kind, "code": p.read_text(encoding="utf-8"), "file_path": str(p)}
            return None
        return {
            "kind": kind,
            "manifest": item["manifest"],
            "code": Path(item["file_path"]).read_text(encoding="utf-8"),
            "file_path": str(item["file_path"]),
        }

    def audit_node(self, kind: str) -> Dict[str, Any]:
        """Run static contract audit on an existing node addon file on disk."""
        src_info = self.get_node_source(kind)
        if not src_info:
            return {"valid": False, "kind": kind, "errors": [f"Node '{kind}' not found."], "warnings": []}
        res = audit_node_source_contract(kind, src_info.get("code") or "")
        return {"kind": kind, "file_path": src_info.get("file_path", ""), **res}

    def save_node_source(self, kind: str, code: str) -> Dict[str, Any]:
        safe_kind = "".join(c for c in kind if c.isalnum() or c == "_").strip("_")
        if not safe_kind:
            raise ValueError("Invalid node kind identifier (use lowercase alphanumeric + underscore).")
        audit = audit_node_source_contract(safe_kind, code)
        if not audit["valid"]:
            raise ValueError(" | ".join(audit["errors"]))
        dst = get_automations_dir() / "nodes" / f"{safe_kind}.py"
        prev = dst.read_text(encoding="utf-8") if dst.exists() else None
        dst.write_text(code, encoding="utf-8")
        try:
            self.reload_all()
            if safe_kind not in self._nodes:
                err = self._errors.get(f"node:{dst.name}") or "Module did not export valid NODE_MANIFEST['kind'] matching filename & execute()."
                raise ValueError(err)
            return {"status": "ok", "manifest": self._nodes[safe_kind]["manifest"]}
        except Exception:
            if prev is not None:
                dst.write_text(prev, encoding="utf-8")
            elif dst.exists():
                dst.unlink()
            self.reload_all()
            raise

    def delete_node(self, kind: str) -> bool:
        safe_kind = "".join(c for c in kind if c.isalnum() or c == "_").strip("_")
        dst = get_automations_dir() / "nodes" / f"{safe_kind}.py"
        if dst.exists():
            dst.unlink()
            self.reload_all()
            return True
        return False

    def reset_builtin_node(self, kind: str) -> Dict[str, Any]:
        src = BUILTIN_NODES_SRC_DIR / f"{kind}.py"
        if not src.exists():
            raise FileNotFoundError(f"No built-in default found for node '{kind}'.")
        dst = get_automations_dir() / "nodes" / f"{kind}.py"
        shutil.copyfile(src, dst)
        self.reload_all()
        return self._nodes[kind]["manifest"]

    # --- Tool Addons ---
    def list_tools(self) -> List[Dict[str, Any]]:
        self._reload_if_stale()
        return list(self._tools.values())

    def get_tool_source(self, name: str) -> Optional[Dict[str, Any]]:
        item = self._tools.get(name)
        if not item:
            p = get_automations_dir() / "tools" / f"{name}.py"
            if p.exists():
                return {"name": name, "code": p.read_text(encoding="utf-8"), "file_path": str(p)}
            return None
        return {
            "name": name,
            "manifest": item["manifest"],
            "code": Path(item["file_path"]).read_text(encoding="utf-8"),
            "file_path": str(item["file_path"]),
        }

    def save_tool_source(self, name: str, code: str) -> Dict[str, Any]:
        safe_name = "".join(c for c in name if c.isalnum() or c == "_").strip("_")
        if not safe_name:
            raise ValueError("Invalid tool identifier.")
        ast.parse(code, filename=f"{safe_name}.py")
        dst = get_automations_dir() / "tools" / f"{safe_name}.py"
        prev = dst.read_text(encoding="utf-8") if dst.exists() else None
        dst.write_text(code, encoding="utf-8")
        try:
            self.reload_all()
            if safe_name not in self._tools:
                err = self._errors.get(f"tool:{dst.name}") or "Module did not export valid TOOL_MANIFEST & run(args, ctx)."
                raise ValueError(err)
            return {"status": "ok", "manifest": self._tools[safe_name]["manifest"]}
        except Exception:
            if prev is not None:
                dst.write_text(prev, encoding="utf-8")
            elif dst.exists():
                dst.unlink()
            self.reload_all()
            raise

    def delete_tool(self, name: str) -> bool:
        safe_name = "".join(c for c in name if c.isalnum() or c == "_").strip("_")
        dst = get_automations_dir() / "tools" / f"{safe_name}.py"
        if dst.exists():
            dst.unlink()
            self.reload_all()
            return True
        return False

    async def execute_tool(self, name: str, args: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        self._reload_if_stale()
        tool = self._tools.get(name)
        if not tool:
            return {"status": "failed", "remarks": f"Tool addon '{name}' not found."}
        fn = tool["run"]
        if inspect.iscoroutinefunction(fn):
            res = await fn(args, ctx)
        else:
            res = await asyncio.to_thread(fn, args, ctx)
        return res if isinstance(res, dict) else {"status": "success", "remarks": str(res)}


def compile_node_to_tool_schema(manifest: Dict[str, Any]) -> Dict[str, Any]:
    """
    Compile any Node Addon NODE_MANIFEST into a native LLM function-calling schema
    so subagents and Main SAM can invoke nodes with typed arguments directly.
    """
    kind = str(manifest.get("kind") or "").strip()
    title = str(manifest.get("title") or kind).strip()
    group = str(manifest.get("group") or manifest.get("category") or "Custom").strip()
    desc = str(manifest.get("description") or f"Execute node '{kind}'.").strip()

    props: Dict[str, Dict[str, Any]] = {}
    required: List[str] = []
    for f in manifest.get("fields") or []:
        if not isinstance(f, dict):
            continue
        key = str(f.get("key") or "").strip()
        if not key or f.get("type") == "var_output":
            continue
        f_type = str(f.get("type") or "string").strip().lower()
        json_type = "string"
        if f_type in ("number", "integer", "int"):
            json_type = "integer" if f_type in ("integer", "int") else "number"
        elif f_type in ("boolean", "bool"):
            json_type = "boolean"
        prop_def: Dict[str, Any] = {
            "type": json_type,
            "description": str(f.get("description") or f.get("label") or f.get("placeholder") or key).strip(),
        }
        opts = f.get("options")
        if isinstance(opts, list) and opts:
            prop_def["enum"] = [str(o.get("value") if isinstance(o, dict) else o) for o in opts]
        props[key] = prop_def
        if f.get("required"):
            required.append(key)

    schema: Dict[str, Any] = {
        "name": kind,
        "description": f"[Node · {group}] {title}: {desc}".strip(),
        "parameters": {
            "type": "object",
            "properties": props,
        },
        "source_node_kind": kind,
        "group": group,
    }
    if required:
        schema["parameters"]["required"] = required
    return schema


def get_addon_registry() -> AddonRegistry:
    return AddonRegistry.get_instance()
