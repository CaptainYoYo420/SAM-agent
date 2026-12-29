from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any, AsyncGenerator, Callable, Dict, List, Optional

from automations.addon_registry import get_addon_registry
from automations.models import (
    SamscriptWorkflow,
    WorkflowEdge,
    WorkflowNode,
    interpolate_vars,
    normalize_var_name,
)
from automations.store import get_automations_dir, get_workflow

logger = logging.getLogger("automations.executor")


def _build_scoped_gemini_client(node_kind: str, node_config: Optional[Dict[str, Any]] = None) -> Any:
    """
    Create a per-node GeminiClient configured from ~/.sam-config.json (`aiNodesKeyId`,
    `aiScrapModel`, `aiMindModel`) plus any per-node `ai_model` override (`keyId:::provider:::model`).
    """
    from core.gemini_client import GeminiClient
    from automations.store import get_sam_config_path

    client = GeminiClient()
    cfg: Dict[str, Any] = {}
    cfg_path = get_sam_config_path()
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}

    cfg_nodes_key_id = str(cfg.get("aiNodesKeyId") or cfg.get("ai_nodes_key_id") or "").strip()
    if cfg_nodes_key_id:
        client.set_active_key_id(cfg_nodes_key_id)

    node_spec = str((node_config or {}).get("ai_model") or "").strip()
    if not node_spec:
        if node_kind == "ai_scrap":
            node_spec = str(cfg.get("aiScrapModel") or cfg.get("ai_scrap_model") or "").strip()
        elif node_kind == "ai_mind":
            node_spec = str(cfg.get("aiMindModel") or cfg.get("ai_mind_model") or "").strip()

    if node_spec:
        if ":::" in node_spec:
            parts = node_spec.split(":::", 2)
            sel_key_id = parts[0].strip() if len(parts) > 0 else ""
            sel_prov = parts[1].strip() if len(parts) > 1 else ""
            sel_model = parts[2].strip() if len(parts) > 2 else ""
            if sel_key_id:
                client.set_active_key_id(sel_key_id)
            if sel_model:
                client.set_model(sel_model, provider=sel_prov or None)
        else:
            client.set_model(node_spec)

    return client


class NodeExecutionContext:
    """Runtime execution context passed to every pluggable node addon's execute(ctx)."""

    def __init__(
        self,
        workflow: SamscriptWorkflow,
        node: WorkflowNode,
        variables: Dict[str, str],
        locked_vars: set[str],
        run_id: str,
        row_index: Optional[int] = None,
        cancel_event: Optional[asyncio.Event] = None,
        depth: int = 0,
        visited_workflows: Optional[set[str]] = None,
        log_cb: Optional[Callable[[str], None]] = None,
        initial_inputs: Optional[Dict[str, str]] = None,
        locked_values: Optional[Dict[str, str]] = None,
        workspace_dir: str = "",
        env_dir: str = "",
        channel_context: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.workflow = workflow
        self.node = node
        self.config = node.config or {}
        self.input_modes = node.inputModes or {}
        self.variables = variables
        self.locked_vars = locked_vars
        self._initial_inputs: Dict[str, str] = dict(initial_inputs or {})
        self._locked_values: Dict[str, str] = dict(locked_values or {})
        self.run_id = run_id
        self.row_index = row_index
        self.cancel_event = cancel_event or asyncio.Event()
        self.depth = depth
        self.visited_workflows = visited_workflows or {workflow.id}
        self._log_cb = log_cb
        self._registry = get_addon_registry()
        self.workspace_dir = str(workspace_dir or "").strip()
        self.env_dir = str(env_dir or "").strip()
        self.channel_context: Dict[str, Any] = channel_context if channel_context is not None else {}

        from automation.global_commands import get_global_command_executor
        from automation.samtools_bridge import get_samtools_bridge

        self.commands = get_global_command_executor()
        self.samtools = get_samtools_bridge()
        self.gemini = _build_scoped_gemini_client(node.kind, self.config)
        self.addon_registry = self._registry

    def get_raw(self, key: str, default: Any = "") -> Any:
        val = self.config.get(key, default)
        return default if val is None else val

    def get(self, key: str, default: Any = "") -> Any:
        raw = self.get_raw(key, default)
        mode = self.input_modes.get(key, "dynamic")
        return interpolate_vars(raw, self.variables, field_mode=mode, locked_vars=self.locked_vars)

    def set_var(self, var_name_or_bracket: str, value: Any) -> str:
        """
        Store a runtime string into a workflow variable.
        Declared initialized variables (locked_vars) are immutable and never overwritten.
        """
        vname = normalize_var_name(str(var_name_or_bracket or ""))
        if not vname:
            return ""
        if vname in self.locked_vars:
            self.log(f"Preserved immutable declared variable '[{vname}]' (ignored overwrite).")
            return vname
        str_val = (
            json.dumps(value, ensure_ascii=False)
            if isinstance(value, (dict, list))
            else str("" if value is None else value)
        )
        self.variables[vname] = str_val
        return vname

    def reset_variables_for_start(self) -> Dict[str, Any]:
        """
        Clear every non-initialized runtime variable when Start executes,
        preserve locked script-initialized constants, and apply fresh entry inputs.
        """
        cleared_keys: List[str] = [
            k for k in self.variables.keys() if k not in self.locked_vars
        ]
        self.variables.clear()

        for var in self.workflow.variables:
            vname = normalize_var_name(var.name)
            if not vname:
                continue
            if var.is_locked or vname in self.locked_vars:
                val = self._locked_values.get(vname, str(var.defaultValue))
                self.variables[vname] = str(val)
            else:
                self.variables[vname] = ""

        # Ensure locked constants not explicitly in wf.variables (if any) stay intact
        for lk, lv in self._locked_values.items():
            if lk:
                self.variables[lk] = str(lv)

        applied_fresh: List[str] = []
        for k, v in self._initial_inputs.items():
            clean_k = normalize_var_name(k)
            if not clean_k or clean_k in self.locked_vars:
                continue
            str_v = str("" if v is None else v)
            self.variables[clean_k] = str_v
            if str_v != "":
                applied_fresh.append(clean_k)

        return {
            "cleared_count": len(cleared_keys),
            "preserved_locked": sorted(self.locked_vars),
            "applied_fresh": applied_fresh,
        }

    def log(self, message: str) -> None:
        if self._log_cb:
            self._log_cb(message)

    def resolve_auth(
        self,
        profile_id: str,
        force_browser_check: bool = False,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        """Resolve valid auth headers/token from Auth Vault (or active Chrome session via SamTools)."""
        from automations.auth_vault import resolve_auth_token

        return resolve_auth_token(profile_id, force_browser_check=bool(force_browser_check or force_refresh))

    async def call_mcp_tool(
        self,
        server_id: str,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Invoke a registered MCP server tool cleanly from any node."""
        from automations.mcp_bridge import call_mcp_tool

        return await call_mcp_tool(server_id, tool_name, arguments=arguments)

    def get_python_executable(self, env_dir: Optional[str] = None) -> str:
        from automations.cli_provisioner import get_python_for_env

        return get_python_for_env(env_dir=env_dir or self.env_dir)

    async def run_cli(
        self,
        argv: List[str],
        cwd: Optional[str] = None,
        timeout: int = 180,
        env_dir: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute a local CLI command safely with shell=False, isolated PATH (~/.sam/bin + tool_env), and spill protection."""
        from automations.cli_provisioner import build_isolated_env, resolve_binary_in_env
        from automation.extended_tools import cap_and_spill_output
        from core.workspace import get_sam_workspace_dir

        if not argv or not str(argv[0] or "").strip():
            return {"success": False, "exit_code": -1, "output": "", "remarks": "Missing executable in argv."}

        eff_env_dir = str(env_dir or self.env_dir or "").strip()
        bin_name = str(argv[0]).strip()
        resolved_bin = resolve_binary_in_env(bin_name, env_dir=eff_env_dir) or bin_name
        eff_argv = [resolved_bin, *[str(a) for a in argv[1:]]]
        eff_cwd = str(cwd or self.workspace_dir or get_sam_workspace_dir()).strip()
        Path(eff_cwd).mkdir(parents=True, exist_ok=True)
        eff_timeout = max(10, min(600, int(timeout or 180)))

        try:
            proc = await asyncio.create_subprocess_exec(
                *eff_argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=eff_cwd,
                env=build_isolated_env(env_dir=eff_env_dir),
            )
            try:
                stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=eff_timeout)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                return {
                    "success": False,
                    "exit_code": -1,
                    "output": "",
                    "remarks": f"CLI command timed out after {eff_timeout}s: {bin_name}",
                }

            out = stdout_b.decode("utf-8", errors="replace").strip()
            err = stderr_b.decode("utf-8", errors="replace").strip()
            combined = f"{out}\n\n[STDERR]:\n{err}".strip() if (out and err) else (out or err)
            bounded, spill_path = cap_and_spill_output("cli_node", combined, head_chars=3500, tail_chars=1500, threshold_chars=5500)
            ok = proc.returncode == 0
            remarks = f"{bin_name} exited with code {proc.returncode}."
            if spill_path:
                remarks += f" Full output spilled to '{spill_path}'."
            return {
                "success": ok,
                "exit_code": proc.returncode,
                "output": bounded,
                "spill_path": spill_path,
                "remarks": remarks if ok else (bounded[:1200] or remarks),
            }
        except FileNotFoundError:
            return {
                "success": False,
                "exit_code": -1,
                "output": "",
                "remarks": f"Executable '{bin_name}' not found. Run install_node_dependency first.",
            }
        except Exception as e:
            return {"success": False, "exit_code": -1, "output": "", "remarks": f"CLI error ({bin_name}): {e}"}

    async def run_subworkflow(self, script_id: str, input_overrides: Dict[str, str]) -> Dict[str, Any]:
        """Execute a saved M-samscript child workflow cleanly with recursion guard."""
        if self.depth >= 4:
            return {"status": "failed", "error": "Max Subsamscript recursion depth (4) reached."}
        if script_id in self.visited_workflows:
            return {"status": "failed", "error": f"Cyclic Subsamscript reference detected for '{script_id}'."}
        child_wf = get_workflow(script_id)
        if not child_wf:
            return {"status": "failed", "error": f"Selected M-samscript '{script_id}' not found."}

        return await run_manual_workflow(
            child_wf,
            input_values=input_overrides,
            run_id=f"{self.run_id}_sub_{uuid.uuid4().hex[:6]}",
            cancel_event=self.cancel_event,
            depth=self.depth + 1,
            visited_workflows=self.visited_workflows | {script_id},
            channel_context=self.channel_context,
        )


def _find_start_node(wf: SamscriptWorkflow, start_node_id: Optional[str] = None) -> Optional[WorkflowNode]:
    if start_node_id:
        for n in wf.nodes:
            if n.id == start_node_id:
                return n
    for n in wf.nodes:
        if n.kind == "start" or n.kind.startswith("trigger_"):
            return n
    # Fallback: root node with no incoming edges
    targets = {e.target for e in wf.edges}
    for n in wf.nodes:
        if n.id not in targets:
            return n
    return wf.nodes[0] if wf.nodes else None


def _next_target_node(wf: SamscriptWorkflow, source_id: str, source_handle: str = "out") -> Optional[WorkflowNode]:
    node_map = {n.id: n for n in wf.nodes}
    # 1. Exact sourceHandle match
    for edge in wf.edges:
        if edge.source == source_id and (edge.sourceHandle or "out") == source_handle:
            return node_map.get(edge.target)
    # 2. If looking for 'out' and single edge exists
    outgoing = [e for e in wf.edges if e.source == source_id]
    if source_handle == "out" and len(outgoing) == 1:
        return node_map.get(outgoing[0].target)
    # 3. Fallback handle match
    for edge in outgoing:
        if edge.sourceHandle in ("fallback", "default", "out"):
            return node_map.get(edge.target)
    return None


async def _execute_single_pass(
    wf: SamscriptWorkflow,
    variables: Dict[str, str],
    locked_vars: set[str],
    run_id: str,
    row_index: Optional[int] = None,
    cancel_event: Optional[asyncio.Event] = None,
    depth: int = 0,
    visited_workflows: Optional[set[str]] = None,
    event_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    initial_inputs: Optional[Dict[str, str]] = None,
    locked_values: Optional[Dict[str, str]] = None,
    start_node_id: Optional[str] = None,
    channel_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    registry = get_addon_registry()
    cancel = cancel_event or asyncio.Event()
    trace: List[Dict[str, Any]] = []
    start_node = _find_start_node(wf, start_node_id=start_node_id)
    if not start_node:
        return {
            "status": "failed",
            "remark": "Workflow contains no nodes.",
            "error": "Workflow contains no nodes.",
            "variables": dict(variables),
            "trace": [],
        }

    curr: Optional[WorkflowNode] = start_node
    hops = 0
    max_hops = 120
    final_remark = ""
    final_status = "success"
    final_error = ""
    end_outputs: Dict[str, str] = {}

    while curr is not None and hops < max_hops:
        if cancel.is_set():
            final_status = "failed"
            final_error = "Execution stopped by user."
            final_remark = final_error
            break

        hops += 1
        t0 = time.time()
        if event_cb:
            event_cb({
                "type": "node_started",
                "run_id": run_id,
                "row_index": row_index,
                "node_id": curr.id,
                "kind": curr.kind,
                "label": curr.label or curr.kind,
            })

        addon = registry.get_node(curr.kind)
        if not addon:
            err = f"Node addon '{curr.kind}' is not installed in Automation Labs."
            trace.append({
                "node_id": curr.id,
                "kind": curr.kind,
                "status": "failed",
                "error": err,
                "duration_sec": 0.0,
            })
            final_status = "failed"
            final_error = err
            final_remark = err
            if event_cb:
                event_cb({
                    "type": "node_failed",
                    "run_id": run_id,
                    "row_index": row_index,
                    "node_id": curr.id,
                    "error": err,
                })
            break

        ctx = NodeExecutionContext(
            workflow=wf,
            node=curr,
            variables=variables,
            locked_vars=locked_vars,
            run_id=run_id,
            row_index=row_index,
            cancel_event=cancel,
            depth=depth,
            visited_workflows=visited_workflows,
            log_cb=(lambda m, nid=curr.id: event_cb({
                "type": "node_log",
                "run_id": run_id,
                "row_index": row_index,
                "node_id": nid,
                "message": m,
            })) if event_cb else None,
            initial_inputs=initial_inputs,
            locked_values=locked_values,
            channel_context=channel_context,
        )

        try:
            fn = addon["execute"]
            res = await fn(ctx) if asyncio.iscoroutinefunction(fn) else await asyncio.to_thread(fn, ctx)
            if not isinstance(res, dict):
                res = {"status": "success", "remarks": str(res or ""), "next_handle": "out"}
        except Exception as exc:
            res = {"status": "failed", "error": f"{curr.kind} crashed: {exc}", "remarks": str(exc)}

        dur = round(time.time() - t0, 3)
        n_status = res.get("status", "success")
        n_error = res.get("error") or ""
        n_remarks = str(res.get("remarks") or "")
        next_handle = str(res.get("next_handle") or "out")

        # Update non-locked system helpers
        if "last_remarks" not in locked_vars:
            variables["last_remarks"] = n_remarks

        trace.append({
            "node_id": curr.id,
            "kind": curr.kind,
            "label": curr.label or curr.kind,
            "status": n_status,
            "remarks": n_remarks,
            "error": n_error,
            "next_handle": next_handle,
            "outputs": res.get("outputs") or {},
            "duration_sec": dur,
        })

        if n_status == "failed":
            err_detail = n_error or n_remarks or f"Node '{curr.label or curr.kind}' failed."
            if "last_error" not in locked_vars:
                variables["last_error"] = err_detail
            final_status = "failed"
            final_error = err_detail
            final_remark = f"FAILED at {curr.label or curr.kind}: {err_detail}"
            if event_cb:
                event_cb({
                    "type": "node_failed",
                    "run_id": run_id,
                    "row_index": row_index,
                    "node_id": curr.id,
                    "kind": curr.kind,
                    "error": err_detail,
                    "variables": dict(variables),
                })
            # In Auto-samscript (or on failure), jump directly to End node finalization if an End node exists
            end_nodes = [n for n in wf.nodes if n.kind == "end"]
            if end_nodes:
                end_ctx = NodeExecutionContext(
                    workflow=wf,
                    node=end_nodes[0],
                    variables=variables,
                    locked_vars=locked_vars,
                    run_id=run_id,
                    row_index=row_index,
                    cancel_event=cancel,
                    depth=depth,
                    visited_workflows=visited_workflows,
                )
                end_remark_tpl = str(end_ctx.get("remark", "")).strip()
                if end_remark_tpl:
                    final_remark = f"{end_remark_tpl} | {final_remark}"
            break

        if event_cb:
            event_cb({
                "type": "node_completed",
                "run_id": run_id,
                "row_index": row_index,
                "node_id": curr.id,
                "kind": curr.kind,
                "remarks": n_remarks,
                "next_handle": next_handle,
                "outputs": res.get("outputs") or {},
                "variables": dict(variables),
                "duration_sec": dur,
            })

        if curr.kind == "end" or res.get("is_terminal"):
            final_remark = n_remarks or "Completed successfully."
            end_outputs = dict(res.get("outputs") or {})
            break

        curr = _next_target_node(wf, curr.id, next_handle)

    if hops >= max_hops:
        final_status = "failed"
        final_error = f"Workflow stopped: exceeded maximum {max_hops} node steps."
        final_remark = final_error

    if not final_remark and final_status == "success":
        final_remark = trace[-1]["remarks"] if trace else "Completed."

    return {
        "status": final_status,
        "remark": final_remark,
        "error": final_error or None,
        "variables": dict(variables),
        "outputs": end_outputs or dict(variables),
        "trace": trace,
    }


async def run_manual_workflow(
    wf: SamscriptWorkflow,
    input_values: Optional[Dict[str, str]] = None,
    run_id: Optional[str] = None,
    cancel_event: Optional[asyncio.Event] = None,
    depth: int = 0,
    visited_workflows: Optional[set[str]] = None,
    event_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    start_node_id: Optional[str] = None,
    channel_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Execute an M-samscript once with user-supplied inputs for empty variables."""
    rid = run_id or f"run_{uuid.uuid4().hex[:10]}"
    variables: Dict[str, str] = {}
    locked_vars: set[str] = set()
    locked_values: Dict[str, str] = {}

    for var in wf.variables:
        if var.is_locked:
            locked_vars.add(var.name)
            locked_values[var.name] = str(var.defaultValue)
            variables[var.name] = str(var.defaultValue)
        else:
            variables[var.name] = ""

    # Apply manual input overrides ONLY for non-locked variables
    fresh_inputs: Dict[str, str] = {}
    for k, v in (input_values or {}).items():
        clean_k = normalize_var_name(k)
        if clean_k and clean_k not in locked_vars:
            str_v = str("" if v is None else v)
            variables[clean_k] = str_v
            fresh_inputs[clean_k] = str_v

    return await _execute_single_pass(
        wf=wf,
        variables=variables,
        locked_vars=locked_vars,
        run_id=rid,
        cancel_event=cancel_event,
        depth=depth,
        visited_workflows=visited_workflows,
        event_cb=event_cb,
        initial_inputs=fresh_inputs,
        locked_values=locked_values,
        start_node_id=start_node_id,
        channel_context=channel_context,
    )


async def execute_samscript_stream(
    wf: SamscriptWorkflow,
    initial_inputs: Optional[Dict[str, str]] = None,
    run_id: Optional[str] = None,
    cancel_event: Optional[asyncio.Event] = None,
    start_node_id: Optional[str] = None,
    channel_context: Optional[Dict[str, Any]] = None,
) -> AsyncGenerator[Dict[str, Any], None]:
    """Stream events for a trigger/manual Samscript invocation."""
    rid = run_id or f"trigrun_{uuid.uuid4().hex[:10]}"
    q: asyncio.Queue[Dict[str, Any]] = asyncio.Queue()

    async def _runner() -> None:
        q.put_nowait({"type": "run_started", "run_id": rid, "workflow_id": wf.id})
        try:
            res = await run_manual_workflow(
                wf,
                input_values=initial_inputs,
                run_id=rid,
                cancel_event=cancel_event,
                event_cb=lambda e: q.put_nowait(e),
                start_node_id=start_node_id,
                channel_context=channel_context,
            )
            q.put_nowait({"type": "run_completed", "run_id": rid, **res})
        except Exception as exc:
            q.put_nowait({"type": "run_completed", "run_id": rid, "status": "failed", "error": str(exc), "remark": str(exc)})
        finally:
            q.put_nowait({"type": "__eof__"})

    task = asyncio.create_task(_runner())
    try:
        while True:
            item = await q.get()
            if item.get("type") == "__eof__":
                break
            yield item
        await task
    finally:
        if not task.done():
            task.cancel()


async def stream_auto_workflow_csv(
    wf: SamscriptWorkflow,
    csv_text: str,
    run_id: Optional[str] = None,
    cancel_event: Optional[asyncio.Event] = None,
) -> AsyncGenerator[Dict[str, Any], None]:
    """
    Execute an Auto-samscript row-by-row over an input CSV file.

    Rules strictly enforced:
    1. Initialized declared variables (defaultValue != '') are immutable constants:
       - Input CSV columns with matching names never overwrite them.
       - Their values are never cleared or modified between rows.
    2. Non-initialized variables are seeded from each CSV row, updated by nodes during the row,
       written into output.csv, and reset to '' before starting the next row.
    3. On any node failure during a row, capture error at End, flush row into output.csv with
       error remark, and proceed immediately to the next row.
    """
    rid = run_id or f"autorun_{uuid.uuid4().hex[:10]}"
    run_dir = get_automations_dir() / "runs" / rid
    run_dir.mkdir(parents=True, exist_ok=True)
    input_csv_path = run_dir / "input.csv"
    output_csv_path = run_dir / "output.csv"
    input_csv_path.write_text(csv_text, encoding="utf-8")

    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    rows = [r for r in reader if any(str(v or "").strip() for v in r.values())]
    declared_cols = [v.name for v in wf.variables]
    locked_vars: set[str] = {v.name for v in wf.variables if v.is_locked}
    locked_values: Dict[str, str] = {v.name: str(v.defaultValue) for v in wf.variables if v.is_locked}

    # Include any extra columns from input CSV at end after declared variables
    extra_input_cols = [c for c in (reader.fieldnames or []) if c and c not in declared_cols]
    out_headers = declared_cols + extra_input_cols + ["sam_row_index", "sam_status", "sam_remark"]

    with output_csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=out_headers)
        writer.writeheader()

    yield {
        "type": "run_started",
        "run_id": rid,
        "workflow_id": wf.id,
        "total_rows": len(rows),
        "output_csv_path": str(output_csv_path),
    }

    cancel = cancel_event or asyncio.Event()
    succeeded_rows = 0
    failed_rows = 0

    for idx, csv_row in enumerate(rows, 1):
        if cancel.is_set():
            yield {"type": "run_stopped", "run_id": rid, "processed_rows": idx - 1, "total_rows": len(rows)}
            break

        # 1. Reset ALL non-locked variables; keep initialized declared variables untouched
        row_vars: Dict[str, str] = {}
        for var in wf.variables:
            if var.name in locked_vars:
                row_vars[var.name] = locked_values[var.name]
            else:
                row_vars[var.name] = ""

        # 2. Populate ONLY non-locked variables from input CSV row
        for col, cell_val in (csv_row or {}).items():
            if not col:
                continue
            clean_col = normalize_var_name(col)
            if clean_col in locked_vars:
                # Declared constant is immutable: CSV cannot rewrite it
                continue
            row_vars[clean_col] = str("" if cell_val is None else cell_val)

        row_vars["row_index"] = str(idx)

        yield {
            "type": "row_started",
            "run_id": rid,
            "row_index": idx,
            "total_rows": len(rows),
            "variables": dict(row_vars),
        }

        emitted_events: List[Dict[str, Any]] = []
        fresh_row_inputs = {
            k: v for k, v in row_vars.items() if k not in locked_vars and v != ""
        }
        row_res = await _execute_single_pass(
            wf=wf,
            variables=row_vars,
            locked_vars=locked_vars,
            run_id=rid,
            row_index=idx,
            cancel_event=cancel,
            event_cb=lambda ev: emitted_events.append(ev),
            initial_inputs=fresh_row_inputs,
            locked_values=locked_values,
        )

        for ev in emitted_events:
            yield ev

        row_status = row_res["status"]
        row_remark = row_res["remark"]
        final_vars = row_res["variables"]

        # Guarantee locked variables stay exact declared constants in output
        for lv, lval in locked_values.items():
            final_vars[lv] = lval

        if row_status == "success":
            succeeded_rows += 1
        else:
            failed_rows += 1

        out_row = {col: final_vars.get(col, "") for col in (declared_cols + extra_input_cols)}
        out_row["sam_row_index"] = str(idx)
        out_row["sam_status"] = row_status
        out_row["sam_remark"] = row_remark

        with output_csv_path.open("a", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=out_headers)
            writer.writerow(out_row)

        yield {
            "type": "row_completed",
            "run_id": rid,
            "row_index": idx,
            "total_rows": len(rows),
            "status": row_status,
            "remark": row_remark,
            "row_data": out_row,
            "output_csv_path": str(output_csv_path),
        }

    yield {
        "type": "run_completed",
        "run_id": rid,
        "total_rows": len(rows),
        "succeeded_rows": succeeded_rows,
        "failed_rows": failed_rows,
        "output_csv_path": str(output_csv_path),
    }


def _compile_ephemeral_addon(code: str, label: str) -> Any:
    """Parse and execute addon source in an isolated module without touching disk files."""
    import ast
    import traceback as _tb  # noqa: F401
    import types

    ast.parse(code, filename=f"{label}.py")
    mod = types.ModuleType(f"sam_live_test_{label}_{uuid.uuid4().hex[:8]}")
    mod.__file__ = f"<live_test:{label}>"
    exec(compile(code, f"<live_test:{label}>", "exec"), mod.__dict__)
    return mod


async def test_live_node_addon(
    kind: str,
    config: Optional[Dict[str, Any]] = None,
    variables: Optional[Dict[str, Any]] = None,
    input_modes: Optional[Dict[str, str]] = None,
    code: Optional[str] = None,
    locked_vars: Optional[List[str]] = None,
    workspace_dir: str = "",
    env_dir: str = "",
) -> Dict[str, Any]:
    """Execute a single pluggable node addon once with custom inputs and optional unsaved code."""
    import traceback

    registry = get_addon_registry()
    str_vars: Dict[str, str] = {
        normalize_var_name(str(k)): str("" if v is None else v)
        for k, v in (variables or {}).items()
        if normalize_var_name(str(k))
    }
    locked_set = {normalize_var_name(str(v)) for v in (locked_vars or []) if normalize_var_name(str(v))}
    logs: List[str] = []
    manifest_snapshot: Optional[Dict[str, Any]] = None

    try:
        if code is not None and code.strip():
            mod = _compile_ephemeral_addon(code, kind)
            manifest = getattr(mod, "NODE_MANIFEST", None)
            execute_fn = getattr(mod, "execute", None)
            if not isinstance(manifest, dict) or not manifest.get("kind"):
                raise ValueError("Missing valid NODE_MANIFEST dict with 'kind'.")
            if not callable(execute_fn):
                raise ValueError("Missing callable 'execute(ctx)' function.")
            manifest_snapshot = manifest
        else:
            addon = registry.get_node(kind)
            if not addon:
                raise ValueError(f"Node addon '{kind}' is not registered.")
            execute_fn = addon["execute"]
            manifest_snapshot = addon.get("manifest")

        node_obj = WorkflowNode(
            id="live_test_node",
            kind=str((manifest_snapshot or {}).get("kind") or kind),
            label=str((manifest_snapshot or {}).get("title") or kind),
            config=dict(config or {}),
            inputModes={str(k): ("static" if v == "static" else "dynamic") for k, v in (input_modes or {}).items()},
        )
        wf_obj = SamscriptWorkflow(
            id="live_test_wf",
            type="manual",
            name="Live Node Test",
            variables=[],
            nodes=[node_obj],
            edges=[],
        )
        ctx = NodeExecutionContext(
            workflow=wf_obj,
            node=node_obj,
            variables=str_vars,
            locked_vars=locked_set,
            run_id=f"test_node_{uuid.uuid4().hex[:8]}",
            log_cb=lambda msg: logs.append(str(msg)),
            workspace_dir=workspace_dir,
            env_dir=env_dir,
        )

        t0 = time.time()
        res = await execute_fn(ctx) if asyncio.iscoroutinefunction(execute_fn) else await asyncio.to_thread(execute_fn, ctx)
        dur = round(time.time() - t0, 3)
        if not isinstance(res, dict):
            res = {"status": "success", "remarks": str(res or ""), "next_handle": "out"}

        explicit_status = str(res.get("status") or "").strip().lower()
        explicit_failed = (res.get("success") is False) or (res.get("ok") is False)
        if explicit_status:
            norm_status = explicit_status
        elif explicit_failed:
            norm_status = "failed"
        else:
            norm_status = "success"

        err_txt = str(res.get("error") or "")
        if norm_status == "failed" and not err_txt:
            err_txt = str(res.get("message") or res.get("remarks") or "Node returned success=false")

        remarks_txt = str(res.get("remarks") or "")
        if not remarks_txt:
            if norm_status == "failed":
                remarks_txt = err_txt
            else:
                # Synthesize a concise preview from raw custom node fields when remarks is omitted
                preview_dict = {
                    k: v
                    for k, v in res.items()
                    if k not in ("status", "next_handle", "output_files", "logs")
                }
                if preview_dict:
                    try:
                        remarks_txt = json.dumps(preview_dict, ensure_ascii=False, default=str)
                    except Exception:
                        remarks_txt = str(preview_dict)
                    if len(remarks_txt) > 800:
                        remarks_txt = remarks_txt[:800] + "... (truncated)"

        return {
            "status": norm_status,
            "kind": node_obj.kind,
            "duration_sec": dur,
            "next_handle": str(res.get("next_handle") or "out"),
            "remarks": remarks_txt,
            "error": err_txt,
            "outputs": res.get("outputs") or {},
            "output_files": res.get("output_files") or [],
            "variables": dict(str_vars),
            "logs": logs,
            "manifest": manifest_snapshot,
            "raw_result": res,
        }
    except Exception as exc:
        return {
            "status": "failed",
            "kind": kind,
            "duration_sec": 0.0,
            "next_handle": "",
            "remarks": f"{type(exc).__name__}: {exc}",
            "error": f"{exc}\n{traceback.format_exc(limit=4)}",
            "outputs": {},
            "variables": dict(str_vars),
            "logs": logs,
            "manifest": manifest_snapshot,
            "raw_result": None,
        }


async def test_live_tool_addon(
    name: str,
    args: Optional[Dict[str, Any]] = None,
    variables: Optional[Dict[str, Any]] = None,
    code: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute a pluggable tool addon once with supplied JSON arguments and optional unsaved code."""
    import traceback

    registry = get_addon_registry()
    str_vars: Dict[str, str] = {
        normalize_var_name(str(k)): str("" if v is None else v)
        for k, v in (variables or {}).items()
        if normalize_var_name(str(k))
    }
    logs: List[str] = []
    manifest_snapshot: Optional[Dict[str, Any]] = None

    try:
        if code is not None and code.strip():
            mod = _compile_ephemeral_addon(code, name)
            manifest = getattr(mod, "TOOL_MANIFEST", None)
            run_fn = getattr(mod, "run", None)
            if not isinstance(manifest, dict) or not manifest.get("name"):
                raise ValueError("Missing valid TOOL_MANIFEST dict with 'name'.")
            if not callable(run_fn):
                raise ValueError("Missing callable 'run(args, ctx)' function.")
            manifest_snapshot = manifest
        else:
            tool_item = next((t for t in registry.list_tools() if t.get("name") == name), None)
            if not tool_item:
                raise ValueError(f"Tool addon '{name}' is not registered.")
            run_fn = tool_item["run"]
            manifest_snapshot = tool_item.get("manifest")

        dummy_node = WorkflowNode(id="live_test_tool", kind="tool_test", label=name)
        wf_obj = SamscriptWorkflow(
            id="live_test_wf",
            type="manual",
            name="Live Tool Test",
            variables=[],
            nodes=[dummy_node],
            edges=[],
        )
        ctx = NodeExecutionContext(
            workflow=wf_obj,
            node=dummy_node,
            variables=str_vars,
            locked_vars=set(),
            run_id=f"test_tool_{uuid.uuid4().hex[:8]}",
            log_cb=lambda msg: logs.append(str(msg)),
        )

        t0 = time.time()
        res = (
            await run_fn(dict(args or {}), ctx)
            if asyncio.iscoroutinefunction(run_fn)
            else await asyncio.to_thread(run_fn, dict(args or {}), ctx)
        )
        dur = round(time.time() - t0, 3)
        res_dict = res if isinstance(res, dict) else {"status": "success", "remarks": str(res or "")}

        return {
            "status": str(res_dict.get("status") or "success"),
            "name": str((manifest_snapshot or {}).get("name") or name),
            "duration_sec": dur,
            "remarks": str(res_dict.get("remarks") or ""),
            "error": str(res_dict.get("error") or ""),
            "variables": dict(str_vars),
            "logs": logs,
            "manifest": manifest_snapshot,
            "raw_result": res_dict,
        }
    except Exception as exc:
        return {
            "status": "failed",
            "name": name,
            "duration_sec": 0.0,
            "remarks": f"{type(exc).__name__}: {exc}",
            "error": f"{exc}\n{traceback.format_exc(limit=4)}",
            "variables": dict(str_vars),
            "logs": logs,
            "manifest": manifest_snapshot,
            "raw_result": None,
        }
