from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from automation.media_inspector import (
    analyze_media_native,
    build_viewed_collapse_stub,
    prepare_direct_media_result,
    supports_native_modality,
)
from automations.addon_registry import AddonRegistry
from automations.models import SamscriptWorkflow, WorkflowNode
from automations.executor import NodeExecutionContext
from core.context_window_system import (
    ContextWindowManager,
    collapse_hot_media_messages,
)
from core.gemini_client import GeminiClient
from subagents.models import SubagentTemplate
from subagents.registry import get_subagent_registry
from subagents.runtime import get_subagent_runtime


async def run_all_tests() -> None:
    # 1. Strict native modality matrix
    assert supports_native_modality("gemini", "gemini-2.5-flash", "video") is True
    assert supports_native_modality("gemini", "gemini-2.5-flash", "audio") is True
    assert supports_native_modality("gemini", "gemini-2.5-flash", "image") is True
    assert supports_native_modality("nvidia", "meta/llama-3.3-70b-instruct", "video") is False
    assert supports_native_modality("nvidia", "meta/llama-3.3-70b-instruct", "audio") is False
    assert supports_native_modality("nvidia", "meta/llama-3.3-70b-instruct", "image") is False
    assert supports_native_modality("openrouter", "anthropic/claude-3.5-sonnet", "video") is False
    assert supports_native_modality("openrouter", "anthropic/claude-3.5-sonnet", "image") is True
    assert supports_native_modality("agentrouter", "gpt-6.1-sol", "video") is False
    assert supports_native_modality("local_gguf", "qwen2.5", "image") is False

    orig_home = os.environ.get("HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["HOME"] = tmp
        try:
            media_dir = Path(tmp) / "media"
            media_dir.mkdir(parents=True, exist_ok=True)
            vid_file = media_dir / "clip1.mp4"
            vid_file.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 512)
            img_file = media_dir / "screen.png"
            img_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 128)
            aud_file = media_dir / "voice.mp3"
            aud_file.write_bytes(b"ID3" + b"0" * 128)

            # 2. Direct attachment works without mandatory query & fails on non-video model
            res_bad = prepare_direct_media_result(
                str(vid_file), "", "video", "nvidia", "meta/llama-3.3-70b-instruct"
            )
            assert res_bad["status"] == "failed"
            assert "does not support native video input" in res_bad["remarks"]

            res_ok = prepare_direct_media_result(
                str(vid_file), "", "video", "gemini", "gemini-2.5-flash"
            )
            assert res_ok["status"] == "success"
            assert res_ok["_media_attachment"]["file_name"] == "clip1.mp4"
            assert "query" not in res_ok["result"]  # model decides itself when query omitted

            # 3. 1-Turn hot window + immediate [viewed: ...] collapse
            session_messages = [
                {"role": "user", "text": "Inspect clip1.mp4"},
                {"role": "model", "text": "", "tool_calls": [{"id": "c1", "name": "view_video", "args": {"path": str(vid_file)}}]},
                {
                    "role": "tool",
                    "responses": [{"id": "c1", "name": "view_video", "result": json.dumps(res_ok["result"])}],
                    "media_attachments": [res_ok["_media_attachment"]],
                },
            ]
            # While tool message is at the tail (waiting for Turn T+1), it MUST remain hot!
            assert collapse_hot_media_messages(session_messages) is False
            assert "media_attachments" in session_messages[-1]

            # After Turn T+1 model response arrives, Turn T collapses immediately
            session_messages.append({"role": "model", "text": "Observed spoken intro at 0:02-0:10."})
            assert collapse_hot_media_messages(session_messages) is True
            assert "media_attachments" not in session_messages[2]
            collapsed_text = session_messages[2]["responses"][0]["result"]
            assert collapsed_text.startswith("[viewed: clip1.mp4 (")

            # ContextWindowManager Aging & record_native_tool_step also preserve [viewed: ...] stub
            mgr = ContextWindowManager(base_dir=str(Path(tmp) / "ctx_test"))
            mgr.handle_user_chat("Check clip1.mp4")
            mgr.record_native_tool_step("view_video", f"view_video [{str(vid_file)}]", res_ok)
            mgr.record_native_tool_step("notepad", "notepad [write]", {"status": "success", "remarks": "saved"})
            data_raw = mgr.active_file.read_text(encoding="utf-8")
            assert "[viewed: clip1.mp4" in data_raw

            # 4. GeminiClient.generate_turn rejects media attachments when active model lacks native modality
            client_bad = GeminiClient()
            client_bad.set_key_profiles([
                {
                    "id": "k_nv",
                    "provider": "nvidia",
                    "label": "NV",
                    "apiKey": "nvapi-test",
                    "models": ["meta/llama-3.3-70b-instruct"],
                }
            ])
            client_bad.set_active_key_id("k_nv")
            client_bad.set_provider("nvidia")
            client_bad.set_model("meta/llama-3.3-70b-instruct", provider="nvidia")
            turn_err = await client_bad.generate_turn(
                messages=[
                    {"role": "user", "text": "Inspect"},
                    {
                        "role": "tool",
                        "responses": [{"id": "c1", "name": "view_video", "result": "attached"}],
                        "media_attachments": [res_ok["_media_attachment"]],
                    },
                ]
            )
            assert "does not support native video input" in str(turn_err.get("error") or "")

            # 5. Builtin Media Nodes seeded + strict native modality + keyProfiles failover
            AddonRegistry._instance = None
            reg = AddonRegistry.get_instance()
            for kind in ("view_image", "view_video", "listen_file"):
                assert reg.get_node(kind) is not None, f"Missing builtin node {kind}"

            # Explicit failure on non-video model in standalone node
            node_bad = WorkflowNode(
                id="n1",
                type="view_video",
                kind="view_video",
                config={"path": str(vid_file), "output_var": "[out]"},
            )
            wf = SamscriptWorkflow(id="wf_media", title="Media Test", nodes=[node_bad], edges=[])
            ctx_bad = NodeExecutionContext(wf, node_bad, {}, set(), "run_1")
            ctx_bad.config["ai_model"] = "k_nv:::nvidia:::meta/llama-3.3-70b-instruct"
            ctx_bad.gemini = client_bad
            # Force node to use ctx_bad.gemini
            out_bad = await analyze_media_native(str(vid_file), "", "video", gemini_client=client_bad)
            assert out_bad["status"] == "failed"
            assert "does not support native video input" in out_bad["remarks"]

            # KeyProfiles failover in analyze_media_native (key1 fails, key2 Gemini succeeds)
            client_gem = GeminiClient()
            client_gem.set_key_profiles([
                {"id": "g1", "provider": "gemini", "label": "G1", "apiKey": "AIza-key1", "models": ["gemini-2.5-flash"]},
                {"id": "g2", "provider": "gemini", "label": "G2", "apiKey": "AIza-key2", "models": ["gemini-2.5-flash"]},
            ])
            client_gem.set_failover_sequence([
                {"id": "s1", "keyId": "g1", "provider": "gemini", "model": "gemini-2.5-flash", "enabled": True},
                {"id": "s2", "keyId": "g2", "provider": "gemini", "model": "gemini-2.5-flash", "enabled": True},
            ])
            client_gem.set_active_key_id("g1")
            client_gem.set_provider("gemini")
            client_gem.set_model("gemini-2.5-flash", provider="gemini")

            seen_keys: list[str] = []

            async def fake_gemini_inspect(meta, prompt, model, api_key, cancel_check=None):
                seen_keys.append(api_key)
                if api_key == "AIza-key1":
                    raise RuntimeError("429 quota exceeded")
                return "0:00-0:05 Intro shot."

            with patch("automation.media_inspector._inspect_via_gemini_candidate", side_effect=fake_gemini_inspect):
                ctx_ok = NodeExecutionContext(wf, node_bad, {}, set(), "run_2")
                ctx_ok.config["ai_model"] = "g1:::gemini:::gemini-2.5-flash"
                ctx_ok.gemini = client_gem
                exec_fn = reg.get_node("view_video")["execute"]
                res_node = await exec_fn(ctx_ok)
                assert res_node["status"] == "success"
                assert res_node["outputs"]["out"] == "0:00-0:05 Intro shot."
                assert seen_keys == ["AIza-key1", "AIza-key2"]

            # 6. Scoped subagent download_page_media defaults to scratch_dir without Chrome lock on direct URLs
            sreg = get_subagent_registry()
            sreg.save_subagent(
                SubagentTemplate(
                    handle="video_editor_test",
                    name="Video Editor Test",
                    role="Edits clips",
                    status="active",
                    allowed_tools=["view_video", "download_page_media"],
                )
            )
            rt = get_subagent_runtime()
            tpl = sreg.get_subagent("video_editor_test")
            _, bmap, nmap = rt._compile_toolset(tpl)
            scratch = Path(tmp) / "scratch"
            scratch.mkdir(parents=True, exist_ok=True)
            shared = Path(tmp) / "shared"
            shared.mkdir(parents=True, exist_ok=True)
            captured_dl_kwargs: dict = {}

            def fake_download_page_media(**kwargs):
                captured_dl_kwargs.update(kwargs)
                return {"status": "success", "file_path": str(scratch / "clip.mp4"), "size_bytes": 123, "media_type": "video"}

            with patch("automation.media_downloader.download_page_media", side_effect=fake_download_page_media):
                dl_res = await rt._execute_tool(
                    tool_name="download_page_media",
                    args_dict={"url": "https://example.com/clip.mp4"},
                    tpl=tpl,
                    builtin_map=bmap,
                    node_map=nmap,
                    dirs={"scratch_dir": scratch, "shared_dir": shared, "shared_root": shared},
                    notepad_path=scratch / "notepad.json",
                    read_roots=[scratch, shared],
                    write_roots=[scratch, shared],
                    episodic=None,
                    skills=None,
                    project_id=None,
                    chat_id="test_chat",
                    published_artifacts=[],
                    learnings_added=[],
                    active_client=client_gem,
                )
            assert dl_res["status"] == "success"
            assert captured_dl_kwargs.get("output_dir") == str(scratch)

            # Audio stub sanity check
            stub = build_viewed_collapse_stub({"file_name": "voice.mp3", "media_type": "audio", "duration_sec": 12.5, "path": str(aud_file)})
            assert "[viewed: voice.mp3 (audio, 12.5s" in stub
        finally:
            AddonRegistry._instance = None
            if orig_home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = orig_home


if __name__ == "__main__":
    asyncio.run(run_all_tests())
    print("ALL MEDIA UPGRADE TESTS PASSED")
