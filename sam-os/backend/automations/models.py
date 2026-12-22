from __future__ import annotations

import re
import time
import uuid
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


VAR_BRACKET_RE = re.compile(r"\[([A-Za-z0-9_.\-\s]+?)\]")


def normalize_var_name(name: str) -> str:
    """Strip optional surrounding brackets like '[urltabID]' -> 'urltabID'."""
    clean = str(name or "").strip()
    if clean.startswith("[") and clean.endswith("]") and len(clean) >= 2:
        clean = clean[1:-1].strip()
    return clean


def interpolate_vars(
    value: Any,
    variables: Dict[str, str],
    field_mode: Optional[str] = None,
    locked_vars: Optional[set[str]] = None,
) -> Any:
    """
    Replace every '[var_name]' token inside strings/dicts/lists using current runtime variables.
    If field_mode == 'static', only locked/declared constant variables are expanded (or left literal).
    """
    if isinstance(value, str):
        if "[" not in value or "]" not in value:
            return value

        def _repl(match: re.Match[str]) -> str:
            raw_key = match.group(1).strip()
            # In explicit static field mode, keep literal unless referencing an explicit locked constant
            if field_mode == "static" and locked_vars is not None and raw_key not in locked_vars:
                return match.group(0)
            if raw_key in variables:
                return str(variables[raw_key])
            # Case-insensitive fallback if spacing/case slightly differs
            low = raw_key.lower()
            for k, v in variables.items():
                if k.lower() == low:
                    return str(v)
            return match.group(0)

        return VAR_BRACKET_RE.sub(_repl, value)

    if isinstance(value, list):
        return [interpolate_vars(item, variables, field_mode=field_mode, locked_vars=locked_vars) for item in value]

    if isinstance(value, dict):
        return {
            k: interpolate_vars(v, variables, field_mode=field_mode, locked_vars=locked_vars)
            for k, v in value.items()
        }

    return value


class WorkflowVariable(BaseModel):
    name: str
    defaultValue: str = ""
    description: str = ""
    varType: Literal["text", "file"] = "text"

    @property
    def is_locked(self) -> bool:
        """Declared non-empty variables are immutable constants across runs and CSV rows."""
        return str(self.defaultValue or "").strip() != ""


class WorkflowNode(BaseModel):
    id: str
    kind: str
    label: str = ""
    position: Dict[str, float] = Field(default_factory=lambda: {"x": 120.0, "y": 120.0})
    config: Dict[str, Any] = Field(default_factory=dict)
    inputModes: Dict[str, Literal["dynamic", "static"]] = Field(default_factory=dict)


class WorkflowEdge(BaseModel):
    id: str
    source: str
    sourceHandle: str = "out"
    target: str
    targetHandle: str = "in"


class SamscriptWorkflow(BaseModel):
    id: str = Field(default_factory=lambda: f"wf_{uuid.uuid4().hex[:10]}")
    type: Literal["manual", "auto"] = "manual"
    name: str = "Untitled Samscript"
    description: str = ""
    variables: List[WorkflowVariable] = Field(default_factory=list)
    nodes: List[WorkflowNode] = Field(default_factory=list)
    edges: List[WorkflowEdge] = Field(default_factory=list)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class NodeResult(BaseModel):
    status: Literal["success", "failed"] = "success"
    next_handle: str = "out"
    remarks: str = ""
    outputs: Dict[str, str] = Field(default_factory=dict)
    data: Any = None
    error: Optional[str] = None
