from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from core import chat_sessions
from core.context_window_system import get_context_window_manager


def test_new_chat_session_isolation_and_dedupe() -> None:
    orig_home = os.environ.get("HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["HOME"] = tmp
        try:
            first = chat_sessions.create_chat_session("First Thread")
            cid1 = first["active_chat_id"]
            assert first["messages"] == []

            chat_sessions.save_chat_ui_messages(
                cid1,
                [
                    {"id": "greeting-1", "role": "sam", "text": "Hello!", "timestamp": 1000},
                    {"id": "user-1", "role": "user", "text": "fix node", "timestamp": 2000},
                    {
                        "id": "stopped-999",
                        "role": "sam",
                        "text": "■ Execution stopped by Dev. (21 step(s) recorded prior to stop)",
                        "steps": [{"step_num": 1, "action": "read_file", "result": "ok", "success": True}],
                        "timestamp": 3000,
                    },
                    {
                        "id": "stopped-999",
                        "role": "sam",
                        "text": "■ Execution stopped by Dev. (21 step(s) recorded prior to stop)",
                        "steps": [{"step_num": 1, "action": "read_file", "result": "ok", "success": True}],
                        "timestamp": 3000,
                    },
                    {
                        "id": "stopped-999",
                        "role": "sam",
                        "text": "■ Execution stopped by Dev. (0 step(s) recorded prior to stop)",
                        "steps": [],
                        "timestamp": 4000,
                    },
                ],
                sync_recent_chats=True,
            )

            second = chat_sessions.create_chat_session("New Chat")
            cid2 = second["active_chat_id"]
            assert cid2 != cid1
            assert second["messages"] == []

            mgr = get_context_window_manager()
            assert str(mgr.base_dir).endswith(cid2)
            assert mgr.get_recent_chats() == []

            reloaded_second = chat_sessions.activate_chat_session(cid2)
            assert reloaded_second["messages"] == []

            reloaded_first = chat_sessions.activate_chat_session(cid1)
            msgs1 = reloaded_first["messages"]
            # greeting-1 excluded and consecutive identical stopped-999 collapsed,
            # while distinct stopped-999 gets a disambiguated unique id
            assert len(msgs1) == 3
            ids = [m["id"] for m in msgs1]
            assert len(ids) == len(set(ids)), f"Duplicate IDs survived: {ids}"
            assert ids[0] == "user-1"
            assert ids[1] == "stopped-999"
            assert ids[2] == "stopped-999-dup-4"
        finally:
            if orig_home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = orig_home


if __name__ == "__main__":
    test_new_chat_session_isolation_and_dedupe()
    print("PASS: test_new_chat_session_isolation_and_dedupe")
