from __future__ import annotations

import pprint
import re
from typing import Any, Dict, List, Optional

from automations.cli_provisioner import clean_env_group, inspect_cli_help, resolve_tool_env_dir


_CLI_NODE_BODY = '''
async def execute(ctx):
    argv = [str(_BINARY)]
    if _SUBCOMMAND:
        argv.extend(str(_SUBCOMMAND).split())
    for p_arg in (_PRESET_ARGS or []):
        s_arg = str(p_arg or "").strip()
        if s_arg:
            argv.append(s_arg)

    for spec in _ARG_SPECS:
        key = str(spec.get("key") or "").strip()
        if not key:
            continue
        raw_val = ctx.get(key, "")
        val = "" if raw_val is None else str(raw_val).strip()
        is_req = bool(spec.get("required", False))
        if not val:
            if is_req:
                return {"status": "failed", "error": f"Missing required input: {key}"}
            continue
        flag = str(spec.get("flag") or "").strip()
        arg_type = str(spec.get("type") or "string").strip().lower()
        if arg_type == "boolean":
            if val.lower() in ("true", "1", "yes", "on") and flag:
                argv.append(flag)
            continue
        if flag:
            if spec.get("join_equals"):
                argv.append(f"{flag}={val}")
            else:
                argv.extend([flag, val])
        else:
            argv.append(val)

    extra_raw = str(ctx.get("extra_args", "")).strip()
    if extra_raw:
        import shlex
        argv.extend(shlex.split(extra_raw))

    res = await ctx.run_cli(
        argv,
        cwd=str(ctx.get("working_dir", "") or "").strip() or None,
        timeout=int(ctx.get("timeout_sec") or _DEFAULT_TIMEOUT),
        env_dir=_ENV_DIR or None,
    )
    ok = bool(res.get("success"))
    output_text = str(res.get("output") or "").strip()
    out_var = str(ctx.get_raw("output_var", "")).strip()
    outputs = {}
    if out_var:
        k = ctx.set_var(out_var, output_text)
        if k:
            outputs[k] = ctx.variables.get(k, "")

    output_file = str(ctx.get("output_file", "") or ctx.get("output_path", "") or "").strip()
    out_files = []
    if ok and output_file:
        from pathlib import Path
        p = Path(output_file).expanduser()
        if p.exists():
            out_files.append(str(p.resolve()))

    if not ok:
        return {
            "status": "failed",
            "error": res.get("remarks") or output_text or f"CLI command failed: {_BINARY}",
            "outputs": outputs,
        }
    return {
        "status": "success",
        "next_handle": "out",
        "remarks": output_text[:2500] or res.get("remarks") or f"{_BINARY} completed.",
        "outputs": outputs,
        "output_files": out_files,
    }
'''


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


def _normalize_kind(group: str, raw_kind: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_]", "_", str(raw_kind or "").strip().lower()).strip("_")
    grp = re.sub(r"[^a-zA-Z0-9_]", "_", clean_env_group(group)).strip("_")
    if clean and not clean.startswith(f"{grp}_"):
        return f"{grp}_{clean}"
    return clean or f"{grp}_cli_cmd"


def build_cli_node_source(
    group: str,
    binary: str,
    cmd_spec: Dict[str, Any],
    env_dir: str = "",
    timeout_sec: int = 180,
) -> tuple[str, str]:
    """Generate clean grouped Python module source wrapping a local CLI command safely with shell=False."""
    from pathlib import Path

    grp = clean_env_group(group)
    bin_stem = Path(str(binary or "").strip()).stem.lower()
    raw_subcmd = str(cmd_spec.get("subcommand") or "").strip()
    # Binaries like ffmpeg/ffprobe take flags directly, never positional subcommands such as 'trim'.
    if bin_stem in _NO_SUBCOMMAND_BINARIES and not bool(cmd_spec.get("allow_subcommand")):
        subcmd = ""
    else:
        subcmd = raw_subcmd

    raw_preset = cmd_spec.get("preset_args")
    if isinstance(raw_preset, list):
        preset_args = [str(x).strip() for x in raw_preset if str(x).strip()]
    elif isinstance(raw_preset, str) and raw_preset.strip():
        preset_args = raw_preset.strip().split()
    elif bin_stem == "ffmpeg" and "-y" not in str(raw_preset or ""):
        preset_args = ["-y"]
    else:
        preset_args = []

    raw_name = str(cmd_spec.get("kind") or cmd_spec.get("name") or raw_subcmd or binary)
    kind = _normalize_kind(grp, raw_name)
    title = str(cmd_spec.get("title") or f"{grp}: {binary} {raw_subcmd}".strip()).strip()
    desc = str(cmd_spec.get("description") or f"CLI wrapper node for `{binary} {raw_subcmd}`.".strip()).strip()
    raw_args = cmd_spec.get("args_schema") or cmd_spec.get("fields") or []

    arg_specs: List[Dict[str, Any]] = []
    fields: List[Dict[str, Any]] = []
    seen_keys: set[str] = set()
    for idx, item in enumerate(raw_args):
        if not isinstance(item, dict):
            continue
        key = re.sub(r"[^a-zA-Z0-9_]", "_", str(item.get("key") or item.get("name") or f"arg_{idx + 1}").strip().lower()).strip("_")
        if not key or key in seen_keys:
            continue
        seen_keys.add(key)
        f_type = str(item.get("type") or "string").strip()
        field_obj: Dict[str, Any] = {
            "key": key,
            "label": str(item.get("label") or key.replace("_", " ").title()),
            "type": f_type,
            "required": bool(item.get("required", False)),
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": str(item.get("placeholder") or item.get("description") or f"[{key}]"),
            "description": str(item.get("description") or ""),
        }
        if item.get("options"):
            field_obj["options"] = item["options"]
        fields.append(field_obj)
        arg_specs.append({
            "key": key,
            "flag": str(item.get("flag") or "").strip(),
            "type": f_type,
            "required": bool(item.get("required", False)),
            "join_equals": bool(item.get("join_equals", False)),
        })

    fields.append({
        "key": "extra_args",
        "label": "Extra CLI Flags (Optional)",
        "type": "string",
        "supports_vars": True,
        "supports_mode": True,
        "placeholder": "--flag value",
    })
    fields.append({
        "key": "working_dir",
        "label": "Working Directory (Optional)",
        "type": "string",
        "supports_vars": True,
        "supports_mode": True,
        "placeholder": "Leave empty for agent workspace",
    })
    fields.append({
        "key": "output_var",
        "label": "Save Output Variable",
        "type": "var_output",
        "placeholder": f"[{kind}_output]",
    })

    manifest = {
        "kind": kind,
        "title": title,
        "category": f"CLI · {grp}",
        "group": f"CLI · {grp}",
        "color": "#0ea5e9",
        "icon": "Terminal",
        "description": desc,
        "script_types": ["manual", "auto"],
        "order": 75,
        "ports": {
            "inputs": [{"id": "in", "label": "In"}],
            "outputs": [{"id": "out", "label": "Next"}],
        },
        "fields": fields,
    }

    eff_env_dir = str(env_dir or resolve_tool_env_dir(group=grp))
    eff_timeout = max(30, min(600, int(cmd_spec.get("timeout_sec") or timeout_sec or 180)))
    header = (
        "import json\n\n"
        f"NODE_MANIFEST = {pprint.pformat(manifest, indent=4, width=100)}\n\n"
        f"_BINARY = {repr(str(binary).strip())}\n"
        f"_SUBCOMMAND = {repr(subcmd)}\n"
        f"_PRESET_ARGS = {pprint.pformat(preset_args, indent=4, width=100)}\n"
        f"_ARG_SPECS = {pprint.pformat(arg_specs, indent=4, width=100)}\n"
        f"_ENV_DIR = {repr(eff_env_dir)}\n"
        f"_DEFAULT_TIMEOUT = {eff_timeout}\n"
    )
    return kind, header + _CLI_NODE_BODY


def generate_cli_nodes_from_spec(
    group: str,
    binary: str,
    commands: List[Dict[str, Any]],
    env_dir: str = "",
    timeout_sec: int = 180,
) -> Dict[str, Any]:
    """Generate and register grouped CLI node addons in AddonRegistry."""
    from automations.addon_registry import get_addon_registry
    from automations.automation_index import rebuild_automation_index

    grp = clean_env_group(group)
    clean_bin = str(binary or "").strip()
    if not clean_bin:
        raise ValueError("Missing 'binary' executable name.")
    if not isinstance(commands, list) or not commands:
        raise ValueError("Provide a non-empty 'commands' list describing subcommands/arguments to wrap.")

    eff_env_dir = str(env_dir or resolve_tool_env_dir(group=grp))
    probe = inspect_cli_help(clean_bin, env_dir=eff_env_dir, group=grp)
    reg = get_addon_registry()
    created: List[Dict[str, Any]] = []

    for cmd_spec in commands:
        if not isinstance(cmd_spec, dict):
            continue
        kind, src = build_cli_node_source(
            group=grp,
            binary=clean_bin,
            cmd_spec=cmd_spec,
            env_dir=eff_env_dir,
            timeout_sec=timeout_sec,
        )
        res = reg.save_node_source(kind, src)
        created.append({
            "kind": kind,
            "manifest": res.get("manifest"),
        })

    rebuild_automation_index()
    return {
        "status": "success",
        "group": f"CLI · {grp}",
        "binary": clean_bin,
        "binary_found": bool(probe.get("found")),
        "binary_path": probe.get("resolved_path", ""),
        "env_dir": eff_env_dir,
        "created_count": len(created),
        "nodes": created,
    }
