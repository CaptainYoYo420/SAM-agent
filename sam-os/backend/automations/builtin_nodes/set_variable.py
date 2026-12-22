from __future__ import annotations

from typing import Any, Dict, List, Tuple

from automations.models import interpolate_vars, normalize_var_name

NODE_MANIFEST = {
    "kind": "set_variable",
    "title": "Set / Init Variable",
    "category": "Data",
    "color": "#84cc16",
    "icon": "Variable",
    "description": (
        "Initialize or update workflow variables. Supports embedding other variables inside text, "
        "e.g. [final_summary ] = the lead has been closed with remark [lead_remark ]."
    ),
    "script_types": ["manual", "auto"],
    "order": 25,
    "ports": {
        "inputs": [{"id": "in", "label": "In"}],
        "outputs": [{"id": "out", "label": "Next"}],
    },
    "fields": [
        {
            "key": "target_var",
            "label": "Target Variable",
            "type": "var_output",
            "supports_vars": False,
            "placeholder": "[final_summary]",
            "help": "Variable to initialize/set (optional if entering [var] = value lines below).",
        },
        {
            "key": "value_template",
            "label": "Value / Template",
            "type": "textarea",
            "default": "",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "the lead has been closed with remark [lead_remark ].",
            "help": "Supports [other_var] placeholders; live values are substituted automatically.",
        },
        {
            "key": "write_mode",
            "label": "Assignment Behavior",
            "type": "select",
            "default": "always",
            "options": [
                {"value": "always", "label": "Always set / overwrite variable"},
                {"value": "if_empty", "label": "Initialize only if currently empty"},
                {"value": "append", "label": "Append onto existing variable value"},
            ],
        },
        {
            "key": "extra_assignments",
            "label": "Additional / Inline Assignments (Optional, one per line)",
            "type": "textarea",
            "default": "",
            "supports_vars": True,
            "supports_mode": True,
            "placeholder": "[final_summary ] = the lead has been closed with remark [lead_remark ].\n[status] = closed",
            "help": "Optional multi-line format: [target_var] = template with [other_var]. Executed top-to-bottom.",
        },
    ],
}


def _parse_assignment_lines(text: str, field_mode: str) -> List[Tuple[str, str, str]]:
    """Parse '[var] = template' lines into (target_raw, value_template, field_mode) tuples."""
    parsed: List[Tuple[str, str, str]] = []
    for raw_line in str(text or "").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        lhs, rhs = stripped.split("=", 1)
        lhs_clean = lhs.strip()
        # Strip one optional space after '=' while keeping intentional internal text intact
        rhs_clean = rhs[1:] if rhs.startswith(" ") else rhs.lstrip()
        if lhs_clean:
            parsed.append((lhs_clean, rhs_clean, field_mode))
    return parsed


async def execute(ctx):
    raw_target = str(ctx.get_raw("target_var", "") or "").strip()
    raw_value_tpl = ctx.get_raw("value_template", "")
    raw_value_str = "" if raw_value_tpl is None else str(raw_value_tpl)
    write_mode = str(ctx.get_raw("write_mode", "always") or "always").strip().lower()
    if write_mode not in ("always", "if_empty", "append"):
        write_mode = "always"

    val_mode = ctx.input_modes.get("value_template", "dynamic")
    extra_mode = ctx.input_modes.get("extra_assignments", "dynamic")
    raw_extra = str(ctx.get_raw("extra_assignments", "") or "")

    operations: List[Tuple[str, Any, str]] = []

    if raw_target:
        if "=" in raw_target and not raw_value_str.strip():
            lhs, rhs = raw_target.split("=", 1)
            operations.append((lhs.strip(), rhs[1:] if rhs.startswith(" ") else rhs.lstrip(), val_mode))
        else:
            operations.append((raw_target, raw_value_tpl, val_mode))
    elif "=" in raw_value_str:
        operations.extend(_parse_assignment_lines(raw_value_str, val_mode))

    if raw_extra.strip():
        operations.extend(_parse_assignment_lines(raw_extra, extra_mode))

    if not operations:
        return {
            "status": "failed",
            "error": "Provide a Target Variable (e.g. [final_summary]) or an assignment like '[final_summary] = value [lead_remark]'.",
        }

    outputs: Dict[str, Any] = {}
    skipped_locked: List[str] = []
    skipped_existing: List[str] = []

    for lhs_raw, rhs_tpl, fmode in operations:
        vname = normalize_var_name(lhs_raw)
        if not vname:
            continue

        if vname in ctx.locked_vars:
            skipped_locked.append(vname)
            ctx.log(f"Preserved locked constant variable '[{vname}]' (non-empty Default Value in Variables bar).")
            continue

        existing_val = str(ctx.variables.get(vname, ""))
        if write_mode == "if_empty" and existing_val.strip() != "":
            skipped_existing.append(vname)
            outputs[vname] = existing_val
            ctx.log(f"Skipped '[{vname}]' (already non-empty in if_empty mode).")
            continue

        resolved = interpolate_vars(
            "" if rhs_tpl is None else rhs_tpl,
            ctx.variables,
            field_mode=fmode,
            locked_vars=ctx.locked_vars,
        )
        resolved_str = str("" if resolved is None else resolved)
        if write_mode == "append" and existing_val:
            resolved_str = existing_val + resolved_str

        written = ctx.set_var(vname, resolved_str)
        if written:
            outputs[written] = ctx.variables.get(written, resolved_str)

    if not outputs and not skipped_locked and not skipped_existing:
        return {
            "status": "failed",
            "error": "No valid variable name found in assignment target.",
        }

    remark_parts: List[str] = []
    written_keys = [k for k in outputs.keys() if k not in skipped_existing]
    if written_keys:
        preview_items = [
            f"[{k}] = {repr(str(outputs[k])[:60])}"
            for k in written_keys
        ]
        remark_parts.append("Initialized " + ", ".join(preview_items))
    if skipped_existing:
        remark_parts.append(
            "Kept existing non-empty: " + ", ".join(f"[{k}]" for k in skipped_existing)
        )
    if skipped_locked:
        remark_parts.append(
            "Preserved locked constants: " + ", ".join(f"[{k}]" for k in skipped_locked)
        )

    return {
        "status": "success",
        "next_handle": "out",
        "remarks": "; ".join(remark_parts) + ".",
        "outputs": outputs,
    }
