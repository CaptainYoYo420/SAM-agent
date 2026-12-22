from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from core.orchestrator import Orchestrator
from subagents.models import SubagentTemplate
from subagents.registry import get_subagent_registry


def test_orchestrator_subagent_mention_resolution() -> None:
    orig_home = os.environ.get("HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["HOME"] = tmp
        try:
            reg = get_subagent_registry()
            reg.ensure_seeded()
            reg.save_subagent(
                SubagentTemplate(
                    handle="video_editor",
                    name="Video Editor",
                    role="Edits video clips with ffmpeg.",
                    status="active",
                    allowed_nodes=["video_trim"],
                    allowed_tools=["read_file", "notepad"],
                )
            )

            toolsets: set[str] = {"core", "automations"}
            hint_browser = Orchestrator._resolve_subagent_mentions(
                "@api_devtools inspect open tab and email dev@gmail.com about @sam",
                toolsets,
            )
            assert "@api_devtools" in hint_browser
            assert "SUBAGENT MENTION RESOLVED" in hint_browser
            assert "browser" in toolsets
            assert "gmail" not in hint_browser
            assert "@sam" not in hint_browser

            toolsets2: set[str] = {"core", "automations"}
            hint_video = Orchestrator._resolve_subagent_mentions(
                "ask @video_editor to process /tmp/clip1.mp4 and ignore @unknown_thing",
                toolsets2,
            )
            assert "@video_editor" in hint_video
            assert "video_trim" in hint_video
            assert "unknown_thing" not in hint_video
            assert "browser" not in toolsets2

            assert Orchestrator._resolve_subagent_mentions("plain message without mentions", set()) == ""
            assert Orchestrator._resolve_subagent_mentions("contact user@example.com", set()) == ""
        finally:
            if orig_home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = orig_home


if __name__ == "__main__":
    test_orchestrator_subagent_mention_resolution()
    print("PASS: test_orchestrator_subagent_mention_resolution")
