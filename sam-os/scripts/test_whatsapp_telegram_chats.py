from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


async def run_tests() -> None:
    from channels import store as ch_store
    from channels.chat_history import get_channel_chat_store, make_thread_id
    from channels.dispatcher import ChannelDispatcher
    from channels.models import TriggerBinding, UnifiedInboundMessage, sender_ids_match
    from core.context_window_system import get_context_window_manager
    from automation.global_commands import get_global_command_executor
    import server

    # 1. Country-code & format matching for WhatsApp numbers
    assert sender_ids_match("whatsapp_qr", "+91 70787-78561", "7078778561") is True
    assert sender_ids_match("whatsapp_qr", "917078778561@s.whatsapp.net", "7078778561") is True
    assert sender_ids_match("whatsapp_qr", "917078778562", "7078778561") is False
    print("  [PASS] WhatsApp 10-digit / country-code / JID matching verified.")

    # 2. Hybrid binding allows omitting subagent_handle (uses safe built-in Chatbot)
    hyb = TriggerBinding(
        id="hyb_bot",
        name="Hybrid Owner + Chatbot",
        channel="whatsapp_qr",
        routing_mode="hybrid_owner_and_subagent",
        owner_sender_id="7078778561",
    )
    assert hyb.subagent_handle == ""

    with tempfile.TemporaryDirectory() as tmp:
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = tmp
        orig_tdir = ch_store._triggers_dir
        orig_sdir = ch_store._secrets_dir
        tdir = Path(tmp) / "triggers"
        sdir = Path(tmp) / "secrets"
        tdir.mkdir(parents=True, exist_ok=True)
        sdir.mkdir(parents=True, exist_ok=True)
        ch_store._triggers_dir = lambda: tdir
        ch_store._secrets_dir = lambda: sdir

        try:
            desktop_ctx_dir = str(get_context_window_manager().base_dir)
            seen_owner_prompts: list[str] = []
            seen_owner_ctx_dirs: list[str] = []

            class _ScopedCheckOrch:
                async def process(self, prompt: str):
                    seen_owner_prompts.append(prompt)
                    seen_owner_ctx_dirs.append(str(get_context_window_manager().base_dir))
                    yield {
                        "type": "step",
                        "step": {
                            "step_num": 1,
                            "action": "get system logs",
                            "result": "ok",
                            "success": True,
                            "duration": 0.1,
                        },
                    }
                    yield {
                        "type": "complete",
                        "text": f"Owner ACK #{len(seen_owner_prompts)}",
                        "provider": "gemini",
                        "model": "gemini-2.5-flash",
                    }

            class _FakeGeminiClient:
                provider = "gemini"
                model = "gemini-2.5-flash"

                def __init__(self, *_a, **_kw):
                    self.calls = []

                async def generate_turn(self, messages, **_kw):
                    self.calls.append(messages[0]["text"])
                    return {"text": f"Chatbot reply #{len(self.calls)}", "provider": "gemini", "model": "gemini-2.5-flash"}

            disp = ChannelDispatcher()
            disp.register_main_sam_orchestrator(_ScopedCheckOrch())

            # Configure WhatsApp binding matching user's real @lid + 10-digit owner + hybrid Chatbot setup
            ch_store.get_trigger_store().save_binding({
                "id": "wa_real",
                "name": "WhatsApp Personal",
                "channel": "whatsapp_qr",
                "routing_mode": "hybrid_owner_and_subagent",
                "owner_sender_id": "7078778561",
                "allow_self_chat": True,
                "allowlist_only": False,
                "debounce_ms": 0,
            })

            # Owner message arriving via resolved PN + Baileys @lid metadata
            r1 = await disp.process_immediate(UnifiedInboundMessage(
                trigger_id="wa_real",
                channel="whatsapp_qr",
                message_id="m_own_1",
                sender_id="917078778561",
                sender_name="Dev",
                chat_id="236854729269432@lid",
                reply_to_id="236854729269432@lid",
                text="First owner task",
                raw_payload={"lid_id": "236854729269432", "resolved_phone": "917078778561"},
            ))
            assert r1["status"] == "ok" and r1["is_owner"] is True and r1["target"] == "run_main_sam"
            assert seen_owner_ctx_dirs[0] != desktop_ctx_dir
            assert "sam_context" in seen_owner_ctx_dirs[0]
            assert str(get_context_window_manager().base_dir) == desktop_ctx_dir

            # Second message from owner should include First owner task as previous context
            r2 = await disp.process_immediate(UnifiedInboundMessage(
                trigger_id="wa_real",
                channel="whatsapp_qr",
                message_id="m_own_2",
                sender_id="236854729269432",
                sender_name="Dev",
                chat_id="236854729269432@lid",
                reply_to_id="236854729269432@lid",
                text="Follow up question",
                raw_payload={"lid_id": "236854729269432", "resolved_phone": "917078778561"},
            ))
            assert r2["status"] == "ok" and r2["is_owner"] is True
            assert "First owner task" in seen_owner_prompts[1]
            print("  [PASS] Owner WhatsApp runs full Main SAM in isolated context with prior history.")

            # Non-owner Telegram + WhatsApp callers run safe built-in Chatbot & know previous messages
            ch_store.get_trigger_store().save_binding({
                "id": "tg_real",
                "name": "Telegram Support",
                "channel": "telegram",
                "routing_mode": "hybrid_owner_and_subagent",
                "owner_sender_id": "999000111",
                "debounce_ms": 0,
            })

            fake_bot = _FakeGeminiClient()
            with patch("core.gemini_client.GeminiClient", return_value=fake_bot):
                c1 = await disp.process_immediate(UnifiedInboundMessage(
                    trigger_id="wa_real",
                    channel="whatsapp_qr",
                    message_id="m_cust_1",
                    sender_id="918888877777@s.whatsapp.net",
                    sender_name="Customer Ravi",
                    text="Hello, what is pricing?",
                ))
                assert c1["status"] == "ok" and c1["target"] == "run_chatbot" and c1["is_owner"] is False

                c2 = await disp.process_immediate(UnifiedInboundMessage(
                    trigger_id="wa_real",
                    channel="whatsapp_qr",
                    message_id="m_cust_2",
                    sender_id="918888877777@s.whatsapp.net",
                    sender_name="Customer Ravi",
                    text="And delivery time?",
                ))
                assert c2["status"] == "ok" and "Hello, what is pricing?" in fake_bot.calls[1]

                t1 = await disp.process_immediate(UnifiedInboundMessage(
                    trigger_id="tg_real",
                    channel="telegram",
                    message_id="tg_u1",
                    sender_id="12345678",
                    sender_name="Telegram User",
                    text="Hi from Telegram!",
                ))
                assert t1["status"] == "ok" and t1["target"] == "run_chatbot"
            print("  [PASS] Non-owner callers route to Chatbot and preserve caller history.")

            # Verify ChannelChatStore + REST APIs + get_channel_chats SAM tool
            client = TestClient(server.app)
            wa_res = client.get("/api/channel-chats?channel=whatsapp").json()
            tg_res = client.get("/api/channel-chats?channel=telegram").json()
            assert wa_res["counts"]["whatsapp"] >= 2
            assert tg_res["counts"]["telegram"] >= 1

            own_tid = make_thread_id("wa_real", "whatsapp_qr", "917078778561")
            detail = client.get(f"/api/channel-chats/{own_tid}").json()["thread"]
            assert detail["is_owner"] is True
            assert len(detail["messages"]) >= 4

            tool_res = get_global_command_executor().handle_get_channel_chats(["whatsapp", own_tid, "", "10"])
            assert tool_res["status"] == "success"
            assert "First owner task" in tool_res["remarks"]

            assert client.post(f"/api/channel-chats/{own_tid}/clear").status_code == 200
            cleared = client.get(f"/api/channel-chats/{own_tid}").json()["thread"]
            assert cleared["message_count"] == 0
            assert client.delete(f"/api/channel-chats/{own_tid}").status_code == 200
            assert client.get(f"/api/channel-chats/{own_tid}").status_code == 404
            print("  [PASS] Channel Chats APIs and get_channel_chats tool verified.")

            # 5. Subagent HippoGraph Memory Lock / Unlock (Read-Only Support Mode)
            from subagents.registry import get_subagent_registry
            from subagents.runtime import get_subagent_runtime
            from subagents.sam_tools import exec_create_subagent, exec_ingest_subagent_dataset
            from memory.episodic_graph import EpisodicMemory

            sub_res = exec_create_subagent([
                json.dumps({
                    "handle": "locked_support",
                    "name": "Locked Support Bot",
                    "role": "Support specialist",
                    "system_prompt": "Answer customer questions strictly from support knowledge & chat context.",
                    "confirm_preview": False,
                    "memory_profile": {"hippograph_enabled": True, "per_sender_isolation": True},
                })
            ])
            assert sub_res["status"] == "success"

            ing_ok = exec_ingest_subagent_dataset([
                "locked_support",
                "Refund policy: 14 days full refund with receipt.",
                "Refund Policy",
            ])
            assert ing_ok["status"] == "success"

            # Lock memory via API
            lock_resp = client.post("/api/subagents/locked_support/memory/lock", json={"locked": True})
            assert lock_resp.status_code == 200 and lock_resp.json()["memory_locked"] is True

            # Mutations must be blocked while locked
            assert client.post(
                "/api/subagents/locked_support/memory/ingest-text",
                json={"raw_text": "unauthorized update", "dataset_name": "X"},
            ).status_code == 423
            assert client.delete("/api/subagents/locked_support/memory/scope?scope=knowledge").status_code == 423
            assert exec_ingest_subagent_dataset(["locked_support", "more text", "Extra"])["status"] == "failed"

            # Runtime run: reads existing knowledge, blocks save_memory, does NOT write chat_messages to HippoGraph
            captured_prompts: list[str] = []

            class _FakeSubClient:
                provider = "gemini"
                model = "gemini-2.5-flash"

                def __init__(self):
                    self.turn = 0

                async def generate_turn(self, messages, **_kw):
                    self.turn += 1
                    captured_prompts.append(messages[0]["text"])
                    if self.turn == 1:
                        return {
                            "text": "",
                            "tool_calls": [{"id": "m1", "name": "save_memory", "args": {"text": "User Alice lives in Delhi"}}],
                        }
                    return {"text": "Our refund policy is 14 days with receipt.", "tool_calls": []}

            with patch("subagents.runtime.build_subagent_gemini_client", return_value=_FakeSubClient()):
                rt_res = await get_subagent_runtime().run(
                    handle="locked_support",
                    task="What is your refund policy?",
                    sender_key="wa:919999900001",
                    sender_label="Alice",
                    channel="whatsapp_qr",
                )
            assert rt_res["status"] == "success"
            assert "14 days full refund" in captured_prompts[0]
            assert "LOCKED" in rt_res["steps"][0]["result"]

            ep_locked = EpisodicMemory(db_dir=str(get_subagent_registry().memory_dir_for("locked_support")))
            assert ep_locked.get_recent_chat_history(limit=10, scope="sender:wa:919999900001") == []

            # Unlock restores mutability
            unlock_resp = client.post("/api/subagents/locked_support/memory/lock", json={"locked": False})
            assert unlock_resp.status_code == 200 and unlock_resp.json()["memory_locked"] is False
            print("  [PASS] HippoGraph memory lock/unlock verified (read-only knowledge + chat history, zero caller writes).")
        finally:
            ch_store._triggers_dir = orig_tdir
            ch_store._secrets_dir = orig_sdir
            if old_home is not None:
                os.environ["HOME"] = old_home
            else:
                os.environ.pop("HOME", None)


if __name__ == "__main__":
    asyncio.run(run_tests())
    print("ALL WHATSAPP, TELEGRAM, OWNER ISOLATION & CHANNEL CHATS TESTS PASSED!")
