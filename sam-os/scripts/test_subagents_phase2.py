"""Comprehensive verification suite for SAM Automations Phase 2 (Subagents, Unified Node-Tools, CLI Provisioning, Shared Artifacts, Team Rooms & Routes)."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_isolated_skill_memory_and_seeded_specialists() -> None:
    from memory.skill_graph import SkillMemory
    from subagents.registry import get_subagent_registry

    with tempfile.TemporaryDirectory() as tmp:
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = tmp
        try:
            SkillMemory._instance = None
            global_sk = SkillMemory()
            a_sk = SkillMemory(db_dir=os.path.join(tmp, ".sam", "subagents", "alpha", "memory"))
            b_sk = SkillMemory(db_dir=os.path.join(tmp, ".sam", "subagents", "beta", "memory"))

            global_sk.store("Main SAM prefers headless curl.")
            a_sk.store("Alpha ffmpeg normalize uses 48kHz stereo.")
            b_sk.store("Beta openpyxl wraps headers in bold navy.")

            assert len(global_sk.get_history()) == 1 and "headless curl" in global_sk.get_history()[0]["content"]
            assert len(a_sk.get_history()) == 1 and "ffmpeg" in a_sk.get_history()[0]["content"]
            assert len(b_sk.get_history()) == 1 and "openpyxl" in b_sk.get_history()[0]["content"]

            reg = get_subagent_registry()
            reg._seeded_home = ""
            subs = {s.handle: s for s in reg.list_subagents()}
            assert "api_devtools" in subs and "automation_builder" in subs
            ab = subs["automation_builder"]
            assert "save_samscript" in ab.allowed_tools and "validate_samscript" in ab.allowed_tools
            assert "create_or_update_node_addon" not in ab.allowed_tools
            assert "install_node_dependency" not in ab.allowed_tools

            roster = reg.build_roster_directory()
            assert "@sam" in roster and "@api_devtools" in roster and "@automation_builder" in roster
        finally:
            SkillMemory._instance = None
            if old_home is not None:
                os.environ["HOME"] = old_home


def test_cli_generation_scaffold_node_and_tool_first_preview() -> None:
    from automations.addon_registry import compile_node_to_tool_schema, get_addon_registry
    from automations.sam_chat_tools import (
        exec_create_or_update_node_addon,
        exec_generate_cli_nodes,
        exec_install_node_dependency,
        exec_run_node_tool,
        exec_validate_samscript,
    )
    from core.tool_registry import get_tool_schemas
    from subagents.registry import get_subagent_registry
    from subagents.sam_tools import exec_create_subagent, exec_update_subagent
    from subagents.validator import validate_subagent

    def run_async(coro):
        return asyncio.run(coro)

    with tempfile.TemporaryDirectory() as tmp:
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = tmp
        try:
            # 1. Verify Main SAM owns node authoring, subagent creation, and DevTools tools directly,
            # while builder tools remain offloaded to subagent_builder
            main_names = {t["name"] for t in get_tool_schemas({"core", "automations"})}
            for expected in (
                "create_or_update_node_addon",
                "install_node_dependency",
                "generate_cli_nodes",
                "create_subagent",
                "run_subagent",
                "get_api_requests",
                "get_api_request_details",
                "send_api_request",
                "get_system_logs",
            ):
                assert expected in main_names, f"Missing {expected} from Main SAM tools"
            assert "save_samscript" not in main_names, "save_samscript should be offloaded to subagent_builder"

            # 2. Check python3 dependency safely via CLI provisioner
            chk = exec_install_node_dependency(["python3", "check", "excel_data"])
            assert chk["status"] == "success"

            # 3. Generate a grouped CLI node using python3 -c (works without network) & test spaced input safety
            cli_res = exec_generate_cli_nodes([
                json.dumps({
                    "group": "excel_data",
                    "binary": sys.executable,
                    "commands": [
                        {
                            "kind": "echo_sheet",
                            "title": "Echo Sheet Summary",
                            "subcommand": "-c",
                            "args_schema": [
                                {"key": "py_expr", "flag": "", "type": "string", "required": True},
                            ],
                        }
                    ],
                })
            ])
            assert cli_res["status"] == "success", cli_res
            node_kind = cli_res["result"]["nodes"][0]["kind"]
            assert node_kind == "excel_data_echo_sheet"

            run_res = exec_run_node_tool(
                [node_kind, json.dumps({"py_expr": "print('sheet rows: 42')"})],
                run_async,
            )
            assert run_res["status"] == "success", run_res
            assert "sheet rows: 42" in run_res["remarks"]

            # 4. Create a scaffolded custom node addon with mandatory group
            scaf_res = exec_create_or_update_node_addon([
                "excel_summary",
                "",
                "excel_data",
                "Excel Summary",
                "Summarize workbook into output artifact",
                json.dumps([{"key": "sheet_name", "label": "Sheet", "type": "string", "required": True}]),
                'val = str(ctx.get("sheet_name", ""))\nreturn {"status": "success", "next_handle": "out", "remarks": f"Processed {val}"}',
            ])
            assert scaf_res["status"] == "success", scaf_res
            addon = get_addon_registry().get_node("excel_summary")
            assert addon and addon["manifest"]["group"] == "excel_data"
            schema = compile_node_to_tool_schema(addon["manifest"])
            assert "sheet_name" in schema["parameters"]["properties"]

            # 5. Tool-First Guard: requesting a subagent with missing node fails with TOOL-FIRST prompt
            blocked = exec_create_subagent([
                json.dumps({
                    "handle": "excel_data",
                    "name": "Excel & Data Specialist",
                    "allowed_nodes": ["missing_pivot_node"],
                })
            ])
            assert blocked["status"] == "failed"
            assert "TOOL-FIRST RULE" in blocked["remarks"]

            # 6. Once built, stage Preview Card -> Edit & Approve -> Validate cleanly
            reg = get_subagent_registry()
            reg._seeded_home = ""
            preview = exec_create_subagent([
                json.dumps({
                    "handle": "excel_data",
                    "name": "Excel & Data Specialist",
                    "role": "Analyzes workbooks and queries CSV/XLSX tables cleanly.",
                    "system_prompt": "Always summarize row counts and column types.",
                    "playbook_md": "# Excel Data Playbook\nUse excel_summary first.",
                    "allowed_nodes": ["excel_summary", node_kind],
                    "allowed_commands": ["python3"],
                    "confirm_preview": True,
                })
            ])
            assert preview["status"] == "success"
            draft_id = preview["result"]["preview_draft"]["draft_id"]

            approved = exec_update_subagent([
                "excel_data",
                json.dumps({"approve_draft_id": draft_id, "terminal_mode": "scoped"}),
            ])
            assert approved["status"] == "success", approved
            assert approved["result"]["validation"]["valid"] is True

            val_again = validate_subagent("excel_data")
            assert node_kind in val_again["compiled_node_tools"]

            # 7. Validate Samscript edge/port & node contract checker
            bad_wf = {
                "id": "wf_test_bad",
                "type": "manual",
                "name": "Bad WF",
                "variables": [],
                "nodes": [
                    {"id": "n1", "kind": "start", "label": "Start", "position": {"x": 0, "y": 0}, "config": {}},
                    {"id": "n2", "kind": "nonexistent_kind", "label": "Missing", "position": {"x": 0, "y": 100}, "config": {}},
                ],
                "edges": [],
            }
            bad_res = exec_validate_samscript([json.dumps(bad_wf)])
            assert bad_res["status"] == "failed" and bad_res["result"]["valid"] is False
        finally:
            if old_home is not None:
                os.environ["HOME"] = old_home


async def _run_runtime_artifact_handoff_and_team_room() -> None:
    from fastapi.testclient import TestClient
    import server
    from subagents.models import SubagentTemplate
    from subagents.projects import get_project_manager
    from subagents.registry import get_subagent_registry
    from subagents.room_coordinator import get_team_room_coordinator
    from subagents.runtime import (
        SubagentRuntime,
        _validate_scoped_command,
        build_subagent_gemini_client,
    )
    from subagents.artifacts import resolve_allowed_roots

    # Check scoped terminal guardrail
    ok_cmd, _ = _validate_scoped_command("ffmpeg -i 'clip 1.mp4' out.mp4", ["ffmpeg", "ffprobe"], [], [])
    assert ok_cmd is True
    bad_cmd, _ = _validate_scoped_command("rm -rf /etc/passwd", ["ffmpeg"], [], [])
    assert bad_cmd is False

    with tempfile.TemporaryDirectory() as tmp:
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = tmp
        try:
            reg = get_subagent_registry()
            reg._seeded_home = ""
            reg.ensure_seeded()

            # Register video_editor & social_media_manager templates
            reg.save_subagent(
                SubagentTemplate(
                    handle="video_editor",
                    name="Video Editor Specialist",
                    role="Transcribes timelines, cuts clips, and publishes final MP4 deliverables.",
                    status="active",
                    system_prompt="Log timelines in notepad and publish_artifact on final clip.",
                    playbook_md="# Video Editor Manual\n1. Use notepad.\n2. Publish final clip via publish_artifact.",
                    allowed_tools=["read_file", "notepad", "save_skill"],
                    terminal={"enabled": True, "cwd": "", "mode": "scoped", "allowed_commands": ["ffmpeg", "ffprobe", "python3"]},
                )
            )
            reg.save_subagent(
                SubagentTemplate(
                    handle="social_media_manager",
                    name="Social Media Manager",
                    role="Receives published video artifacts and schedules social uploads.",
                    status="active",
                    system_prompt="Verify shared video artifacts and report back to @sam.",
                    playbook_md="# Social Media Manual\nCheck [PROJECT ARTIFACTS] paths before posting.",
                    allowed_tools=["read_file", "notepad"],
                )
            )

            # Verify scoped GeminiClient inheritance never mutates another instance
            c_a = build_subagent_gemini_client(reg.get_subagent("video_editor"))  # type: ignore[arg-type]
            c_b = build_subagent_gemini_client(reg.get_subagent("social_media_manager"))  # type: ignore[arg-type]
            c_a.set_model("custom-model-a", provider="openrouter")
            assert c_b.model != "custom-model-a"

            # Create fake video asset inside video_editor scratch and test Team Room handoff -> social_media_manager -> @sam
            pm = get_project_manager()
            proj = pm.create_or_update_project(
                title="Launch Reel Campaign",
                members=["video_editor", "social_media_manager"],
                project_id="proj_reel_test",
                coordination_mode="direct_peer",
            )
            roots = resolve_allowed_roots("video_editor", project_id=proj.project_id)
            scratch_clip = roots["write"][1] / "reel_final.mp4"
            scratch_clip.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")

            call_seq = {"step": 0}
            seen_social_prompt: list[str] = []

            async def fake_generate_turn(self_gc, messages, system_instruction="", tool_schemas=None, **kwargs):
                call_seq["step"] += 1
                first_line = system_instruction.splitlines()[0] if system_instruction else ""
                is_video = "@video_editor" in first_line
                is_social = "@social_media_manager" in first_line

                if is_video and not any(m.get("role") == "tool" for m in messages):
                    # First turn: save timeline in scoped notepad AND publish video artifact
                    return {
                        "text": "",
                        "tool_calls": [
                            {
                                "id": "call_np",
                                "name": "notepad",
                                "args": {"action": "write", "section": "edit_plan_edl", "content": "00:00-00:12 Hook Clip 1"},
                            },
                            {
                                "id": "call_art",
                                "name": "publish_artifact",
                                "args": {"file_path": str(scratch_clip), "summary": "Edited vertical launch reel"},
                            },
                        ],
                        "raw_content": None,
                        "provider": "gemini",
                        "model": "mock",
                        "error": None,
                    }
                if is_video:
                    # Assert @sam and @social_media_manager are both in Team Roster
                    assert "@sam" in system_instruction and "@social_media_manager" in system_instruction
                    return {
                        "text": "Finished reel_final.mp4 and published it to shared/. Passing to @social_media_manager to schedule!",
                        "tool_calls": [],
                        "raw_content": None,
                        "provider": "gemini",
                        "model": "mock",
                        "error": None,
                    }
                if is_social:
                    seen_social_prompt.append(messages[0]["text"])
                    return {
                        "text": "Verified shared MP4 artifact and prepared upload caption. Over to @sam for final approval.",
                        "tool_calls": [],
                        "raw_content": None,
                        "provider": "gemini",
                        "model": "mock",
                        "error": None,
                    }
                return {"text": "Done.", "tool_calls": [], "raw_content": None, "provider": "gemini", "model": "mock", "error": None}

            from core.gemini_client import GeminiClient
            orig_gt = GeminiClient.generate_turn
            GeminiClient.generate_turn = fake_generate_turn  # type: ignore[method-assign]
            try:
                coord = get_team_room_coordinator()
                res = await coord.handle_user_message(
                    project_id=proj.project_id,
                    content="@video_editor trim reel clip and publish final deliverable.",
                    wait_for_completion=True,
                )
                assert res["status"] == "completed"
                assert seen_social_prompt, "Expected @social_media_manager to be woken by @video_editor mention!"
                assert "reel_final.mp4" in seen_social_prompt[0], f"Expected shared video artifact path in social prompt:\n{seen_social_prompt[0]}"
                shared_path = Path(proj.workspace_dir) / "shared" / "video_editor" / "reel_final.mp4"
                assert shared_path.exists(), f"Expected shared video file at {shared_path}"

                # Verify Main SAM notepad was untouched while video_editor wrote its own project notepad
                agent_np = pm.get_agent_state_dir("video_editor", project_id=proj.project_id) / "notepad.json"
                assert agent_np.exists() and "Hook Clip 1" in agent_np.read_text(encoding="utf-8")

                # Verify direct run_subagent outside Team Room uses per-chat shared session workspace
                rt = SubagentRuntime()
                direct = await rt.run(handle="video_editor", task="Check clip", chat_id="chat_unit_99")
                assert "sessions/chat_unit_99/shared/video_editor" in direct["workspace_dir"]

                # Check FastAPI routes cleanly
                with TestClient(server.app) as tc:
                    r_list = tc.get("/api/subagents")
                    assert r_list.status_code == 200
                    r_media = tc.get("/api/subagents/media", params={"path": str(shared_path)})
                    assert r_media.status_code == 200
                    r_tools = tc.get("/lab/automations/addons/tools")
                    assert r_tools.status_code == 200 and len(r_tools.json().get("builtin_tools", [])) > 15
            finally:
                GeminiClient.generate_turn = orig_gt  # type: ignore[method-assign]
        finally:
            if old_home is not None:
                os.environ["HOME"] = old_home


if __name__ == "__main__":
    test_isolated_skill_memory_and_seeded_specialists()
    test_cli_generation_scaffold_node_and_tool_first_preview()
    asyncio.run(_run_runtime_artifact_handoff_and_team_room())
    print("ALL PHASE 2 SUBAGENT TESTS PASSED")
