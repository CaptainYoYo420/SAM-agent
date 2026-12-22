"""
Comprehensive verification tests for Gemini 3.8 Live Mode, Wake-Up Config,
Live Search, Live Notepad Window backend + auto-save, and Editable Implementation Plans.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_live_config_key_profiles_and_failover() -> None:
    import core.gemini_live_bridge as gb

    with tempfile.TemporaryDirectory() as tmp:
        fake_home = Path(tmp)
        cfg_file = fake_home / ".sam-config.json"
        cfg_file.write_text(
            json.dumps(
                {
                    "activeKeyId": "kp_2",
                    "keyProfiles": [
                        {"id": "kp_1", "provider": "gemini", "label": "Work Key", "apiKey": "AIzaWorkKey111", "models": []},
                        {"id": "kp_2", "provider": "gemini", "label": "Personal Key", "apiKey": "AIzaPersonal222", "models": []},
                        {"id": "kp_3", "provider": "nvidia", "label": "Nvidia Key", "apiKey": "nvapi-ignored", "models": []},
                    ],
                    "geminiLiveModel": "gemini-3.8-live",
                    "geminiLiveVoice": "Kore",
                    "wakeWordEnabled": True,
                    "wakeWordPhrases": ["wake up sam", "hey sam"],
                }
            ),
            encoding="utf-8",
        )

        with patch("core.gemini_live_bridge.Path.home", return_value=fake_home), patch.dict(os.environ, {}, clear=False):
            cfg = gb.get_live_config()
            assert cfg["api_key"] == "AIzaPersonal222", f"Expected activeKeyId key first, got {cfg['api_key']}"
            assert cfg["key_label"] == "Personal Key"
            assert [k["api_key"] for k in cfg["candidate_keys"][:2]] == ["AIzaPersonal222", "AIzaWorkKey111"]
            assert cfg["model"] == "gemini-3.8-live"
            assert cfg["candidate_models"] == [
                "gemini-3.8-live",
                "gemini-4-live",
                "gemini-3.1-flash-live-preview",
                "gemini-2.5-flash-native-audio-latest",
            ]
            assert cfg["voice"] == "Kore"
            assert cfg["wake_word_enabled"] is True
            assert cfg["wake_word_phrases"] == ["wake up sam", "hey sam"]

            # Gemini 4 Live + thinking level check
            cfg_g4 = json.loads(cfg_file.read_text(encoding="utf-8"))
            cfg_g4["geminiLiveModel"] = "gemini-4-live"
            cfg_g4["geminiLiveThinkingLevel"] = "medium"
            cfg_file.write_text(json.dumps(cfg_g4), encoding="utf-8")
            g4_res = gb.get_live_config()
            assert g4_res["model"] == "gemini-4-live"
            assert g4_res["thinking_level"] == "medium"
            assert g4_res["candidate_models"][0] == "gemini-4-live"

            # Override key takes priority when explicitly set
            cfg_data = json.loads(cfg_file.read_text(encoding="utf-8"))
            cfg_data["geminiLiveApiKey"] = "AIzaExplicitOverride999"
            cfg_file.write_text(json.dumps(cfg_data), encoding="utf-8")
            cfg_override = gb.get_live_config()
            assert cfg_override["api_key"] == "AIzaExplicitOverride999"
            assert cfg_override["candidate_keys"][0]["label"] == "Gemini Live Override"


def test_dynamic_live_tool_declarations() -> None:
    import core.gemini_live_bridge as gb

    decls = gb.build_live_tool_declarations()
    assert len(decls) == 1
    names = {fd.name for fd in decls[0].function_declarations}

    required = {
        "delegate_to_main_sam",
        "live_search",
        "notepad_live",
        "save_implementation_plan",
        "update_implementation_plan",
        "navigate_tab",
        "terminal_command",
        "grab_page_media",
        "download_page_media",
        "upload_file_to_web",
        "capture_screenshot",
        "coordinate_click_type",
        "get_memories",
        "toolscript_run",
    }
    missing = required - names
    assert not missing, f"Missing live tool declarations: {missing}"
    assert "save_samscript" not in names, "save_samscript should be offloaded to @automation_builder"
    for heavy in (
        "write_code",
        "write_xlsx",
        "research_codebase",
        "create_or_update_node_addon",
        "generate_api_nodes",
        "install_node_dependency",
        "generate_cli_nodes",
        "create_subagent",
        "run_subagent",
    ):
        assert heavy not in names, f"Heavy tool {heavy} must delegate to Main SAM via delegate_to_main_sam"


def test_notepad_live_autosave_tables_graphs_and_lines() -> None:
    import core.live_notepad as ln

    with tempfile.TemporaryDirectory() as tmp:
        fake_home = Path(tmp)
        notes_dir = fake_home / "sam_workspace" / "notes"
        notes_dir.mkdir(parents=True, exist_ok=True)

        with patch("core.live_notepad.Path.home", return_value=fake_home), patch(
            "core.live_notepad.get_sam_workspace_dir",
            side_effect=lambda sub=None: (fake_home / "sam_workspace" / sub) if sub else (fake_home / "sam_workspace"),
        ):
            mgr = ln.LiveNotepadManager()
            snap = mgr.open_note(file_name="meeting_notes.md", title="Meeting Notes", listen_and_note=True)
            assert snap["listen_and_note"] is True
            assert Path(snap["active_path"]).parent == notes_dir
            assert Path(snap["active_path"]).exists()

            snap = mgr.append_text("Line 2: Initial note", file_name="meeting_notes.md")
            assert "Line 2: Initial note" in Path(snap["active_path"]).read_text(encoding="utf-8")

            snap = mgr.replace_line(3, "Line 3: Revised via voice")
            assert "Line 3: Revised via voice" in snap["lines"]
            assert 3 in snap["last_edited_lines"]

            snap = mgr.insert_table(
                headers=["Metric", "Value"],
                rows=[["Latency", "120ms"], ["Uptime", "99.9%"]],
                title="Live KPIs",
            )
            disk_text = Path(snap["active_path"]).read_text(encoding="utf-8")
            assert "| Metric | Value |" in disk_text
            assert "| Latency | 120ms |" in disk_text

            snap = mgr.insert_graph(kind="bar", title="Latency by Stage", labels=["Mic", "WS", "LLM"], values=[15, 25, 80])
            disk_text = Path(snap["active_path"]).read_text(encoding="utf-8")
            assert "```sam-chart" in disk_text
            assert '"kind": "bar"' in disk_text

            snap = mgr.insert_graph(kind="mermaid", title="Flow", mermaid_code="flowchart LR\n  A[Voice] --> B[Plan]")
            disk_text = Path(snap["active_path"]).read_text(encoding="utf-8")
            assert "```mermaid" in disk_text
            assert "A[Voice] --> B[Plan]" in disk_text


def test_editable_implementation_plan_lifecycle() -> None:
    import core.live_notepad as ln

    with tempfile.TemporaryDirectory() as tmp:
        fake_home = Path(tmp)
        with patch("core.live_notepad.Path.home", return_value=fake_home), patch(
            "core.live_notepad.get_sam_workspace_dir",
            side_effect=lambda sub=None: (fake_home / "sam_workspace" / sub) if sub else (fake_home / "sam_workspace"),
        ):
            pm = ln.ImplementationPlanManager()
            plan = pm.save_plan(
                title="Gmail Node Builder",
                steps_json=json.dumps(["Inspect Gmail Auth", "Generate API Nodes", "Test Send Node"]),
                target_files=json.dumps(["~/.sam/automations/nodes/gmail.py", "sam-os/backend/server.py"]),
            )
            pid = plan["plan_id"]
            assert plan["version"] == 1
            assert len(plan["steps"]) == 3
            assert Path(plan["markdown_path"]).exists()

            # Voice/UI edit step 2 & add step & add target
            plan = pm.update_plan(plan_id=pid, operation="edit_step", step_index=2, step_text="Generate OAuth + API Nodes")
            assert plan["version"] == 2
            assert plan["steps"][1]["title"] == "Generate OAuth + API Nodes"

            plan = pm.update_plan(plan_id=pid, operation="add_step", step_text="Verify workflow in Automations Studio")
            assert len(plan["steps"]) == 4

            plan = pm.update_plan(plan_id=pid, operation="add_target", step_text="sam-os/backend/automations/routes.py")
            assert "sam-os/backend/automations/routes.py" in plan["target_files"]

            plan = pm.update_plan(plan_id=pid, operation="remove_step", step_index=1)
            assert len(plan["steps"]) == 3
            assert [s["index"] for s in plan["steps"]] == [1, 2, 3]

            plan = pm.update_plan(plan_id=pid, operation="approve")
            assert plan["status"] == "approved"


def test_global_command_executor_and_api_routes() -> None:
    from fastapi.testclient import TestClient
    import server
    from automation.global_commands import get_global_command_executor, REMOVED_TOOLS
    import core.gemini_client as gc

    assert "capture_screenshot" not in REMOVED_TOOLS

    exec_inst = get_global_command_executor()
    res_np = exec_inst.execute_parsed_command("notepad_live", ["list_notes"])
    assert res_np["status"] == "success"

    # Mock research_with_gemini cleanly for offline test
    async def _fake_research(self, query: str):
        return {
            "status": "success",
            "engine": "mock_search",
            "content": f"Latest summary for {query}",
            "sources": [{"title": "Example Source", "url": "https://example.com"}],
            "query": query,
        }

    with patch.object(gc.GeminiClient, "research_with_gemini", _fake_research):
        res_search = exec_inst.execute_parsed_command("live_search", ["latest gemini live features", "3"])
        assert res_search["status"] == "success"
        assert "Example Source" in res_search["remarks"]

    client = TestClient(server.app)
    r_cfg = client.get("/live/config")
    assert r_cfg.status_code == 200
    assert "wake_word_enabled" in r_cfg.json()
    assert "wake_word_sensitivity" in r_cfg.json()

    r_ctx = client.post("/live/context", json={"page": "automations", "workflow_id": "wf_test"})
    assert r_ctx.status_code == 200
    assert r_ctx.json()["ui_context"]["page"] == "automations"

    r_plan = client.post(
        "/plans",
        json={
            "title": "API Test Plan",
            "steps_json": ["Step A", "Step B"],
            "target_files": ["file_a.py"],
        },
    )
    assert r_plan.status_code == 200
    pid = r_plan.json()["plan"]["plan_id"]

    r_upd = client.put(f"/plans/{pid}", json={"operation": "edit_step", "step_index": 2, "step_text": "Step B Edited"})
    assert r_upd.status_code == 200
    assert r_upd.json()["plan"]["steps"][1]["title"] == "Step B Edited"

    r_del = client.delete(f"/plans/{pid}")
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True

    # Test Live Notepad HTML design preview mode
    r_np_html = client.post(
        "/notepad/action",
        json={"action": "write_html", "note_name": "design_preview_test", "content": "<div>Hello HTML</div>"},
    )
    assert r_np_html.status_code == 200
    np_data = r_np_html.json()
    assert str(np_data.get("active_file", "")).endswith(".html")
    assert "<div>Hello HTML</div>" in str(np_data.get("content", ""))


if __name__ == "__main__":
    test_live_config_key_profiles_and_failover()
    test_dynamic_live_tool_declarations()
    test_notepad_live_autosave_tables_graphs_and_lines()
    test_editable_implementation_plan_lifecycle()
    test_global_command_executor_and_api_routes()
    print("ALL LIVE UPGRADE TESTS PASSED!")
