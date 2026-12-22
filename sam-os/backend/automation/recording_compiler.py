"""
Recording Compiler and Macro Engine for SAM-OS.
Transforms raw Chrome DevTools Recorder JSON / Puppeteer steps captured via
Start_browser_recording / Stop_browser_recording into parameterized, executable SAM toolscripts.
Persists compiled macros in ~/.sam/recorded_macros/<macro_name>.macro.json
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("recording_compiler")

MACRO_DIR = Path.home() / ".sam" / "recorded_macros"


def slugify(text: str) -> str:
    """Creates a clean parameter slug from element labels or selectors."""
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", text.strip().lower())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "field"


class RecordingCompiler:
    """Compiles browser recordings into parameterized toolscripts and manages macro execution."""

    def __init__(self, storage_dir: Optional[Path] = None):
        self.storage_dir = Path(storage_dir) if storage_dir else MACRO_DIR
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def _extract_clean_target(self, selectors: Any) -> str:
        """Extracts the cleanest visible label, aria-label, or CSS selector from recorder step selectors."""
        if not selectors:
            return "target_element"

        flat_selectors: List[str] = []
        if isinstance(selectors, list):
            for s in selectors:
                if isinstance(s, list):
                    flat_selectors.extend([str(item) for item in s if item])
                elif isinstance(s, str):
                    flat_selectors.append(s)
        elif isinstance(selectors, str):
            flat_selectors.append(selectors)

        if not flat_selectors:
            return "target_element"

        # 1. Prefer aria-label or accessible text: "aria/Search Lead" -> "Search Lead"
        for sel in flat_selectors:
            if sel.startswith("aria/"):
                return sel[5:].strip()
            if sel.startswith("text/"):
                return sel[5:].strip()

        # 2. Look for text-containing selectors: e.g. button:has-text("Submit")
        for sel in flat_selectors:
            m = re.search(r':has-text\("([^"]+)"\)', sel)
            if m:
                return m.group(1).strip()

        # 3. Look for clean IDs or readable class selectors (avoiding long xpath)
        for sel in flat_selectors:
            if sel.startswith("#") and not re.search(r"[:\s\>\[]", sel):
                return sel
            if not sel.startswith("xpath") and not sel.startswith("pierce"):
                return sel.strip()

        # Fallback to first available selector
        first = flat_selectors[0].strip()
        if first.startswith("xpath/"):
            first = first[6:].strip()
        return first

    def compile_recording(
        self,
        raw_recording: Dict[str, Any],
        macro_name: str = "recorded_workflow",
    ) -> Dict[str, Any]:
        """Translates raw recorder steps into parameterized SAM toolscript steps."""
        steps_raw = []
        if isinstance(raw_recording, dict):
            if "steps" in raw_recording and isinstance(raw_recording["steps"], list):
                steps_raw = raw_recording["steps"]
            elif "recording" in raw_recording and isinstance(raw_recording["recording"], dict):
                steps_raw = raw_recording["recording"].get("steps", [])
            elif "result" in raw_recording and isinstance(raw_recording["result"], dict):
                steps_raw = raw_recording["result"].get("steps", [])

        parameters: Dict[str, str] = {}
        steps_list: List[Dict[str, Any]] = []
        toolscript_parts: List[str] = []
        param_counter = 1

        for step in steps_raw:
            if not isinstance(step, dict):
                continue

            step_type = step.get("type", "").strip()

            if step_type == "navigate":
                url = step.get("url", "")
                if url:
                    steps_list.append({"tool": "navigate_tab", "args": [url]})
                    toolscript_parts.append(f"navigate_tab [{url}]")

            elif step_type == "click":
                target = self._extract_clean_target(step.get("selectors"))
                steps_list.append({
                    "tool": "execute_dom_action",
                    "args": [target, "click"],
                    "selectors": step.get("selectors") or [],
                })
                # Escape target in toolscript if needed
                target_str = f'"{target}"' if any(c in target for c in " [],/") else target
                toolscript_parts.append(f"execute_dom_action [{target_str}, click]")

            elif step_type in ("change", "input"):
                target = self._extract_clean_target(step.get("selectors"))
                recorded_value = str(step.get("value", ""))
                slug = slugify(target)
                param_name = f"param_{slug}"
                if param_name in parameters and parameters[param_name] != recorded_value:
                    param_name = f"param_{slug}_{param_counter}"
                    param_counter += 1

                parameters[param_name] = recorded_value
                param_placeholder = f"{{{{{param_name}}}}}"

                steps_list.append({
                    "tool": "execute_dom_action",
                    "args": [target, "type", param_placeholder],
                    "selectors": step.get("selectors") or [],
                })
                target_str = f'"{target}"' if any(c in target for c in " [],/") else target
                toolscript_parts.append(f'execute_dom_action [{target_str}, type, "{param_placeholder}"]')

            elif step_type == "keyDown":
                key = step.get("key", "")
                if key:
                    steps_list.append({"tool": "simulate_key", "args": [key]})
                    toolscript_parts.append(f"simulate_key [{key}]")

            elif step_type == "scroll":
                amount = step.get("y", 500)
                amount_int = int(amount) if str(amount).lstrip("-").isdigit() else 500
                direction = "down" if amount_int >= 0 else "up"
                steps_list.append({"tool": "scroll_page", "args": [direction, abs(amount_int)]})
                toolscript_parts.append(f"scroll_page [{direction}, {abs(amount_int)}]")

        toolscript_template = "/".join(toolscript_parts)

        field_specs = [
            {
                "key": k,
                "label": k.replace("param_", "").replace("_", " ").title(),
                "type": "string",
                "default": str(v),
                "supports_vars": True,
                "supports_mode": True,
                "placeholder": f"Value or [column] (default: {str(v)[:30]})",
            }
            for k, v in parameters.items()
        ]

        compiled_artifact = {
            "name": macro_name,
            "created_at": datetime.now().isoformat(),
            "parameters": parameters,
            "field_specs": field_specs,
            "toolscript_template": toolscript_template,
            "steps_list": steps_list,
            "raw_recording": raw_recording,
        }
        return compiled_artifact

    def generate_macro_node_addon(
        self,
        macro_name: str,
        compiled_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Generate a variable-driven Automation Node (`macro_<slug>`) runnable via run_node_tool or Auto-Samscripts."""
        macro_slug = slugify(macro_name) or "recorded_workflow"
        node_kind = f"macro_{macro_slug}"
        parameters: Dict[str, Any] = dict(compiled_data.get("parameters") or {})
        steps_count = len(compiled_data.get("steps_list") or [])

        fields = [
            {
                "key": k,
                "label": k.replace("param_", "").replace("_", " ").title() or k,
                "type": "string",
                "default": str(v),
                "supports_vars": True,
                "supports_mode": True,
                "placeholder": f"Value or [excel_column] (default: {str(v)[:28]})",
            }
            for k, v in parameters.items()
        ]
        fields.extend([
            {
                "key": "tab_id",
                "label": "Target Tab ID (Optional)",
                "type": "string",
                "default": "",
                "supports_vars": True,
                "supports_mode": True,
                "placeholder": "[urltabID] or numeric tab ID",
            },
            {
                "key": "save_result_var",
                "label": "Save Output Variable",
                "type": "var_output",
                "default": "",
                "placeholder": "[macro_result]",
            },
        ])

        manifest = {
            "kind": node_kind,
            "title": f"Macro: {macro_slug.replace('_', ' ').title()}",
            "category": "Browser Macros",
            "group": "Browser Macros",
            "color": "#06b6d4",
            "icon": "Play",
            "description": (
                f"Runs recorded browser macro '{macro_slug}' ({steps_count} step(s)) with variable overrides "
                f"and Auto-Samscript Excel row binding."
            ),
            "script_types": ["manual", "auto"],
            "ports": {
                "inputs": [{"id": "in", "label": "In"}],
                "outputs": [{"id": "out", "label": "Next"}],
            },
            "fields": fields,
        }

        param_keys_literal = json.dumps(list(parameters.keys()), ensure_ascii=False)
        defaults_literal = json.dumps(
            {str(k): str(v) for k, v in parameters.items()}, ensure_ascii=False
        )
        code = (
            "import asyncio\n"
            "import json\n\n"
            f"NODE_MANIFEST = {repr(manifest)}\n\n"
            f"_MACRO_NAME = {repr(macro_slug)}\n"
            f"_PARAM_KEYS = {param_keys_literal}\n"
            f"_PARAM_DEFAULTS = {defaults_literal}\n\n"
            "async def execute(ctx):\n"
            "    params = {}\n"
            "    for p_key in _PARAM_KEYS:\n"
            "        params[p_key] = str(ctx.get(p_key, _PARAM_DEFAULTS.get(p_key, '')))\n"
            "    tab_id = str(ctx.get('tab_id', '')).strip()\n"
            "    out_var = str(ctx.get_raw('save_result_var', '')).strip()\n"
            "    cmd_args = [_MACRO_NAME, json.dumps(params, ensure_ascii=False)]\n"
            "    if tab_id:\n"
            "        cmd_args.append(tab_id)\n"
            "    res = await asyncio.to_thread(ctx.commands.handle_run_recorded_macro, cmd_args)\n"
            "    if res.get('status') != 'success':\n"
            "        return {\n"
            "            'status': 'failed',\n"
            "            'error': res.get('remarks', f'Recorded macro {_MACRO_NAME} failed.'),\n"
            "        }\n"
            "    outputs = {}\n"
            "    if out_var:\n"
            "        written = ctx.set_var(out_var, res.get('remarks', 'ok'))\n"
            "        if written:\n"
            "            outputs[written] = res.get('remarks', 'ok')\n"
            "    return {\n"
            "        'status': 'success',\n"
            "        'next_handle': 'out',\n"
            "        'remarks': res.get('remarks', f'Macro {_MACRO_NAME} completed.'),\n"
            "        'outputs': outputs,\n"
            "    }\n"
        )

        from automations.addon_registry import get_addon_registry
        from automations.automation_index import rebuild_automation_index

        reg = get_addon_registry()
        save_res = reg.save_node_source(node_kind, code)
        rebuild_automation_index()
        saved_manifest = save_res.get("manifest") or manifest
        resolved_path = (
            saved_manifest.get("file_path")
            or save_res.get("file_path")
            or str(Path.home() / ".sam" / "automations" / "nodes" / f"{node_kind}.py")
        )
        return {
            "kind": node_kind,
            "manifest": saved_manifest,
            "file_path": str(resolved_path),
        }

    def compile_and_save(
        self,
        raw_recording: Dict[str, Any],
        macro_name: str = "recorded_workflow",
    ) -> Dict[str, Any]:
        """Compiles raw recording, persists to ~/.sam/recorded_macros/, and auto-registers script tool."""
        macro_slug = slugify(macro_name) or "recorded_workflow"
        compiled = self.compile_recording(raw_recording, macro_name=macro_slug)

        file_path = self.storage_dir / f"{macro_slug}.macro.json"
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(compiled, f, indent=2, ensure_ascii=False)

        # Auto-register in SAM script tools library so it can be viewed and run
        try:
            from automation.global_commands import get_global_command_executor
            exec_inst = get_global_command_executor()
            params_list = [{"name": k, "default": v} for k, v in compiled["parameters"].items()]
            exec_inst.save_script_tool(
                name=macro_slug,
                script=compiled["toolscript_template"],
                description=f"Auto-compiled browser macro '{macro_slug}' with {len(compiled['steps_list'])} steps.",
                parameters=params_list,
            )
        except Exception as e:
            logger.warning(f"Could not auto-register script tool for {macro_slug}: {e}")

        compiled["file_path"] = str(file_path)
        return compiled

    def load_macro(self, macro_name: str) -> Optional[Dict[str, Any]]:
        """Loads a compiled macro from storage by name or slug."""
        slug = slugify(macro_name)
        target = self.storage_dir / f"{slug}.macro.json"
        if not target.exists():
            # Try exact match in dir
            for f in self.storage_dir.glob("*.macro.json"):
                if f.stem.replace(".macro", "") == macro_name:
                    target = f
                    break
        if not target.exists():
            return None

        try:
            with open(target, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error loading macro '{macro_name}': {e}")
            return None

    def list_macros(self) -> List[Dict[str, Any]]:
        """Lists all compiled macros stored on disk."""
        macros = []
        for p in self.storage_dir.glob("*.macro.json"):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    macros.append({
                        "name": data.get("name", p.stem),
                        "created_at": data.get("created_at"),
                        "parameters": data.get("parameters", {}),
                        "steps_count": len(data.get("steps_list", [])),
                        "file_path": str(p),
                    })
            except Exception:
                pass
        return macros

    def substitute_params(
        self,
        macro_data: Dict[str, Any],
        user_params: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """
        Substitutes user-supplied parameters into the macro's toolscript_template and steps_list,
        falling back to recorded defaults.
        """
        defaults = dict(macro_data.get("parameters", {}))
        if user_params:
            for k, v in user_params.items():
                clean_k = k if k.startswith("param_") else f"param_{slugify(k)}"
                defaults[clean_k] = str(v)
                defaults[k] = str(v)

        template = macro_data.get("toolscript_template", "")
        for k, v in defaults.items():
            template = template.replace(f"{{{{{k}}}}}", str(v))

            # Also substitute into steps_list
        resolved_steps: List[Dict[str, Any]] = []
        for step in macro_data.get("steps_list", []):
            tool = step.get("tool", "")
            args = []
            for arg in step.get("args", []):
                arg_str = str(arg)
                for k, v in defaults.items():
                    arg_str = arg_str.replace(f"{{{{{k}}}}}", str(v))
                args.append(arg_str)
            resolved_steps.append({
                "tool": tool,
                "args": args,
                "selectors": step.get("selectors") or [],
            })

        return template, resolved_steps


_compiler_inst = None


def get_recording_compiler() -> RecordingCompiler:
    global _compiler_inst
    if _compiler_inst is None:
        _compiler_inst = RecordingCompiler()
    return _compiler_inst
