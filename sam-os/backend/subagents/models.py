from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


def normalize_handle(raw: str) -> str:
    """Normalize a subagent or project handle into safe lowercase snake_case."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", str(raw or "").strip().lower().lstrip("@"))
    cleaned = re.sub(r"_+", "_", cleaned).strip("_-")
    return cleaned or "subagent"


class SubagentTerminalConfig(BaseModel):
    """Scoped shell execution configuration attached to a specialist subagent."""

    enabled: bool = True
    cwd: str = ""
    mode: Literal["none", "scoped", "full"] = "scoped"
    allowed_commands: List[str] = Field(default_factory=lambda: ["python3"])
    cli_notes: str = ""


class SubagentModelProfile(BaseModel):
    """Optional model override that falls back cleanly to Main SAM's failover sequence."""

    key_id: str = ""
    provider: str = ""
    model: str = ""
    fallback_to_global_sequence: bool = True


class SubagentExecutionPolicy(BaseModel):
    """Runtime execution guardrails and coordination policy."""

    uses_chrome: bool = False
    uses_desktop: bool = False
    max_steps: int = 24
    allow_self_learning: bool = True
    can_mention_agents: List[str] = Field(default_factory=lambda: ["*"])
    require_tool_first_check: bool = True


class SubagentMemoryProfile(BaseModel):
    """2-Scope HippoGraph configuration (shared large dataset knowledge + isolated per-sender chat memory)."""

    hippograph_enabled: bool = True
    memory_locked: bool = False
    per_sender_isolation: bool = True
    short_term_window: int = 12
    consolidation_threshold: int = 10
    knowledge_top_k: int = 6
    conversation_top_k: int = 4
    linked_memorybase_ids: List[str] = Field(default_factory=list)


class SubagentTemplate(BaseModel):
    """Unified declarative subagent definition authored by Main SAM or Subagent Studio UI."""

    handle: str
    name: str
    role: str = ""
    status: Literal["draft", "validated", "paused", "active"] = "draft"
    version: int = 1
    is_builtin: bool = False
    system_prompt: str = ""
    playbook_md: str = ""
    playbook_file: str = "subagent.md"
    workspace_dir: str = ""
    env_dir: str = ""
    terminal: SubagentTerminalConfig = Field(default_factory=SubagentTerminalConfig)
    allowed_tools: List[str] = Field(default_factory=list)
    allowed_nodes: List[str] = Field(default_factory=list)
    allowed_mcp: Dict[str, List[str]] = Field(default_factory=dict)
    allowed_auth_profiles: List[str] = Field(default_factory=list)
    model_profile: SubagentModelProfile = Field(default_factory=SubagentModelProfile)
    execution_policy: SubagentExecutionPolicy = Field(default_factory=SubagentExecutionPolicy)
    memory_profile: SubagentMemoryProfile = Field(default_factory=SubagentMemoryProfile)
    missing_dependencies: List[str] = Field(default_factory=list)
    last_validation: Dict[str, Any] = Field(default_factory=dict)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class ArtifactRecord(BaseModel):
    """Typed deliverable published to shared project/session storage for handoffs."""

    artifact_id: str
    kind: Literal["video", "image", "audio", "document", "data", "text"] = "text"
    path: str
    filename: str = ""
    mime: str = "application/octet-stream"
    size_bytes: int = 0
    meta: Dict[str, Any] = Field(default_factory=dict)
    producer: str = ""
    summary: str = ""
    project_id: str = ""
    created_at: float = Field(default_factory=time.time)


class TeamMessage(BaseModel):
    """Single message posted inside a Multi-Project Team Room board."""

    id: str
    sender: str
    sender_name: str
    role: Literal["user", "coordinator", "subagent", "system"] = "subagent"
    content: str = ""
    mentions: List[str] = Field(default_factory=list)
    artifacts: List[ArtifactRecord] = Field(default_factory=list)
    thoughts: List[str] = Field(default_factory=list)
    internal_steps: List[Dict[str, Any]] = Field(default_factory=list)
    status_logs: List[str] = Field(default_factory=list)
    provider: str = ""
    model: str = ""
    duration_sec: Optional[float] = None
    run_id: str = ""
    status: str = "completed"
    timestamp: float = Field(default_factory=time.time)


class ProjectSession(BaseModel):
    """Persistent multi-agent collaboration room + workspace metadata."""

    project_id: str
    title: str
    description: str = ""
    members: List[str] = Field(default_factory=list)
    max_handoffs: int = 10
    coordination_mode: Literal["coordinator_sam", "direct_peer"] = "coordinator_sam"
    status: str = "idle"
    workspace_dir: str = ""
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
