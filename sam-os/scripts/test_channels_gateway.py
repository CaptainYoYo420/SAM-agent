from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import sys
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from channels import store as ch_store
from channels.adapters.whatsapp_qr import WhatsAppQRAdapter
from channels.dispatcher import ChannelDispatcher
from channels.models import TriggerBinding, UnifiedInboundMessage, normalize_sender_id
import server


class _MockMainOrchestrator:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def process(self, prompt: str):
        self.calls.append(prompt)
        yield {"type": "complete", "data": f"MAIN_SAM_ACK: {prompt[:60]}", "text": f"MAIN_SAM_ACK: {prompt[:60]}"}


class _MockSubagentRuntime:
    def __init__(self) -> None:
        self.active_now = 0
        self.max_parallel_seen = 0
        self.calls: list[dict] = []

    async def run(self, handle: str, task: str, sender_key: str = "", sender_label: str = "", channel: str = "", **_kwargs):
        self.active_now += 1
        self.max_parallel_seen = max(self.max_parallel_seen, self.active_now)
        self.calls.append({"handle": handle, "task": task, "sender_key": sender_key, "channel": channel})
        await asyncio.sleep(0.15)
        self.active_now -= 1
        return {
            "status": "success",
            "handle": handle,
            "summary": f"SUBAGENT[{handle}] reply for {sender_key}: {task}",
            "output_files": [],
        }


async def run_async_tests() -> None:
    # 1. Sender normalization consistency across WhatsApp Cloud / QR / Human formats
    assert normalize_sender_id("whatsapp_qr", "+91 98765-43210") == "919876543210"
    assert normalize_sender_id("whatsapp_qr", "919876543210:12@s.whatsapp.net") == "919876543210"
    assert normalize_sender_id("whatsapp_cloud", "919876543210") == "919876543210"
    assert normalize_sender_id("telegram", "@DevUser") == "devuser"

    # 2. Governance Pydantic Validation Rules
    try:
        TriggerBinding(id="bad1", name="Bad Main", channel="whatsapp_cloud", routing_mode="main_sam_owner_only", owner_sender_id="")
        raise AssertionError("Expected error when main_sam_owner_only has no owner_sender_id")
    except Exception:
        pass

    try:
        TriggerBinding(
            id="bad2",
            name="Bad Multi Owner",
            channel="whatsapp_cloud",
            routing_mode="main_sam_owner_only",
            owner_sender_id="+911111, +912222",
        )
        raise AssertionError("Expected error when multiple owners passed for Main SAM")
    except Exception:
        pass

    try:
        TriggerBinding(id="bad3", name="Bad Support", channel="whatsapp_cloud", routing_mode="subagent_multiuser", subagent_handle="")
        raise AssertionError("Expected error when multi-user bot has no subagent_handle")
    except Exception:
        pass

    # 3. Verify WhatsApp QR Baileys bridge dependencies are installed on disk
    dummy_qr = WhatsAppQRAdapter(
        TriggerBinding(id="qr_chk", name="QR", channel="whatsapp_qr", routing_mode="subagent_multiuser", subagent_handle="api_devtools"),
        {},
        lambda _m: asyncio.sleep(0),
    )
    assert dummy_qr.is_bridge_installed(), "Expected wa_bridge @whiskeysockets/baileys to be installed"

    # 4. Dispatcher Single-Owner Gate + Hybrid Split + Concurrent Multi-User Subagent Isolation
    orig_tdir = ch_store._triggers_dir
    orig_sdir = ch_store._secrets_dir
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp) / "triggers"
        sdir = Path(tmp) / "secrets"
        tdir.mkdir(parents=True, exist_ok=True)
        sdir.mkdir(parents=True, exist_ok=True)
        ch_store._triggers_dir = lambda: tdir
        ch_store._secrets_dir = lambda: sdir

        try:
            disp = ChannelDispatcher()
            mock_orch = _MockMainOrchestrator()
            disp.register_main_sam_orchestrator(mock_orch)

            import subagents.runtime as sub_rt
            orig_get_rt = sub_rt.get_subagent_runtime
            mock_rt = _MockSubagentRuntime()
            sub_rt.get_subagent_runtime = lambda: mock_rt

            try:
                # 4A. Single-Owner Main SAM with Ignore vs Fixed Notice
                ch_store.get_trigger_store().save_binding({
                    "id": "owner_wa",
                    "name": "Owner Personal Control",
                    "channel": "whatsapp_qr",
                    "routing_mode": "main_sam_owner_only",
                    "owner_sender_id": "+91 98765-43210",
                    "unauthorized_policy": "ignore",
                    "debounce_ms": 0,
                })
                res_stranger_ign = await disp.process_immediate(UnifiedInboundMessage(
                    trigger_id="owner_wa",
                    channel="whatsapp_qr",
                    message_id="m1",
                    sender_id="910000000001@s.whatsapp.net",
                    text="delete all my files",
                ))
                assert res_stranger_ign["status"] == "ignored"
                assert len(mock_orch.calls) == 0

                ch_store.get_trigger_store().save_binding({
                    "id": "owner_wa_reply",
                    "name": "Owner Fixed Reject",
                    "channel": "whatsapp_qr",
                    "routing_mode": "main_sam_owner_only",
                    "owner_sender_id": "919876543210",
                    "unauthorized_policy": "fixed_reply",
                    "unauthorized_reply_text": "Private owner line only.",
                    "debounce_ms": 0,
                })
                res_stranger_rep = await disp.process_immediate(UnifiedInboundMessage(
                    trigger_id="owner_wa_reply",
                    channel="whatsapp_qr",
                    message_id="m2",
                    sender_id="910000000002",
                    text="hi",
                ))
                assert res_stranger_rep["status"] == "rejected"
                assert res_stranger_rep["reply"] == "Private owner line only."
                assert len(mock_orch.calls) == 0

                res_owner = await disp.process_immediate(UnifiedInboundMessage(
                    trigger_id="owner_wa_reply",
                    channel="whatsapp_qr",
                    message_id="m3",
                    sender_id="919876543210@s.whatsapp.net",
                    text="Check server health",
                ))
                assert res_owner["status"] == "ok" and res_owner["target"] == "run_main_sam"
                assert len(mock_orch.calls) == 1

                # 4B. Hybrid Same-Number Split: Owner -> Main SAM, Multiple Customers -> Parallel Subagent
                ch_store.get_trigger_store().save_binding({
                    "id": "hybrid_wa",
                    "name": "Same Number Personal + Support",
                    "channel": "whatsapp_qr",
                    "routing_mode": "hybrid_owner_and_subagent",
                    "owner_sender_id": "+919876543210",
                    "subagent_handle": "support_bot",
                    "max_concurrent_users": 6,
                    "debounce_ms": 0,
                })

                r_own, r_c1, r_c2, r_c3 = await asyncio.gather(
                    disp.process_immediate(UnifiedInboundMessage(
                        trigger_id="hybrid_wa", channel="whatsapp_qr", message_id="h_own",
                        sender_id="919876543210@s.whatsapp.net", text="Run backup",
                    )),
                    disp.process_immediate(UnifiedInboundMessage(
                        trigger_id="hybrid_wa", channel="whatsapp_qr", message_id="h_c1",
                        sender_id="911111@s.whatsapp.net", text="Cust 1 question",
                    )),
                    disp.process_immediate(UnifiedInboundMessage(
                        trigger_id="hybrid_wa", channel="whatsapp_qr", message_id="h_c2",
                        sender_id="912222@s.whatsapp.net", text="Cust 2 question",
                    )),
                    disp.process_immediate(UnifiedInboundMessage(
                        trigger_id="hybrid_wa", channel="whatsapp_qr", message_id="h_c3",
                        sender_id="913333@s.whatsapp.net", text="Cust 3 question",
                    )),
                )
                assert r_own["target"] == "run_main_sam"
                assert all(r["target"] == "run_subagent" for r in (r_c1, r_c2, r_c3))
                assert mock_rt.max_parallel_seen >= 2, f"Expected parallel subagent runs, max={mock_rt.max_parallel_seen}"
                keys_seen = {c["sender_key"] for c in mock_rt.calls}
                assert keys_seen == {
                    "hybrid_wa:whatsapp_qr:911111",
                    "hybrid_wa:whatsapp_qr:912222",
                    "hybrid_wa:whatsapp_qr:913333",
                }

                # 4C. Strict WhatsApp Number Allowlist Mode
                # Case 1: allowed_senders provided without allowlist_only -> auto-enables strict allowlist
                b_allow = ch_store.get_trigger_store().save_binding({
                    "id": "wa_allow_test",
                    "name": "VIP Only WhatsApp",
                    "channel": "whatsapp_qr",
                    "routing_mode": "subagent_multiuser",
                    "subagent_handle": "support_bot",
                    "allowed_senders": ["+91 99999-88888", "917777766666"],
                    "debounce_ms": 0,
                })
                assert b_allow.allowlist_only is True

                r_ok1 = await disp.process_immediate(UnifiedInboundMessage(
                    trigger_id="wa_allow_test", channel="whatsapp_qr", message_id="al1",
                    sender_id="919999988888@s.whatsapp.net", text="VIP question 1",
                ))
                r_ok2 = await disp.process_immediate(UnifiedInboundMessage(
                    trigger_id="wa_allow_test", channel="whatsapp_qr", message_id="al2",
                    sender_id="+917777766666", text="VIP question 2",
                ))
                r_skip = await disp.process_immediate(UnifiedInboundMessage(
                    trigger_id="wa_allow_test", channel="whatsapp_qr", message_id="al3",
                    sender_id="915555544444@s.whatsapp.net", text="Random stranger",
                ))
                assert r_ok1["status"] == "ok" and r_ok2["status"] == "ok"
                assert r_skip["status"] == "ignored" and r_skip["reason"] == "sender_not_in_allowed_list"

                # Case 2: fail-closed allowlist_only=True even before numbers are added
                ch_store.get_trigger_store().save_binding({
                    "id": "wa_allow_empty",
                    "name": "Fail-closed Allowlist",
                    "channel": "whatsapp_qr",
                    "routing_mode": "subagent_multiuser",
                    "subagent_handle": "support_bot",
                    "allowlist_only": True,
                    "allowed_senders": [],
                    "debounce_ms": 0,
                })
                r_empty_skip = await disp.process_immediate(UnifiedInboundMessage(
                    trigger_id="wa_allow_empty", channel="whatsapp_qr", message_id="al4",
                    sender_id="919999988888@s.whatsapp.net", text="Anyone?",
                ))
                assert r_empty_skip["status"] == "ignored"

                # Case 3: explicit allowlist_only=False pauses allowlist without erasing saved numbers
                b_paused = ch_store.get_trigger_store().save_binding({
                    "id": "wa_allow_paused",
                    "name": "Allowlist Paused",
                    "channel": "whatsapp_qr",
                    "routing_mode": "subagent_multiuser",
                    "subagent_handle": "support_bot",
                    "allowlist_only": False,
                    "allowed_senders": ["+919999988888"],
                    "debounce_ms": 0,
                })
                assert b_paused.allowlist_only is False and len(b_paused.allowed_senders) == 1
                r_open = await disp.process_immediate(UnifiedInboundMessage(
                    trigger_id="wa_allow_paused", channel="whatsapp_qr", message_id="al5",
                    sender_id="915555544444@s.whatsapp.net", text="Now open",
                ))
                assert r_open["status"] == "ok"
            finally:
                sub_rt.get_subagent_runtime = orig_get_rt
        finally:
            ch_store._triggers_dir = orig_tdir
            ch_store._secrets_dir = orig_sdir


def run_fastapi_webhook_tests() -> None:
    orig_tdir = ch_store._triggers_dir
    orig_sdir = ch_store._secrets_dir
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp) / "triggers"
        sdir = Path(tmp) / "secrets"
        tdir.mkdir(parents=True, exist_ok=True)
        sdir.mkdir(parents=True, exist_ok=True)
        ch_store._triggers_dir = lambda: tdir
        ch_store._secrets_dir = lambda: sdir
        try:
            ch_store.get_trigger_store().save_binding(
                {
                    "id": "wa_meta_test",
                    "name": "Meta Cloud Test",
                    "channel": "whatsapp_cloud",
                    "routing_mode": "subagent_multiuser",
                    "subagent_handle": "api_devtools",
                    "whatsapp_phone_number_id": "1234567890",
                    "debounce_ms": 5000,
                },
                secrets={"verify_token": "sam_verify_99", "app_secret": "meta_secret_xyz", "access_token": "tok_dummy"},
            )
            client = TestClient(server.app)

            # Meta GET hub.challenge handshake
            r_ok = client.get("/webhooks/whatsapp_cloud/wa_meta_test?hub.mode=subscribe&hub.verify_token=sam_verify_99&hub.challenge=987654")
            assert r_ok.status_code == 200 and r_ok.text == "987654", (r_ok.status_code, r_ok.text)

            r_bad_tok = client.get("/webhooks/whatsapp_cloud/wa_meta_test?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=987654")
            assert r_bad_tok.status_code == 403

            # Signed POST webhook
            body = json.dumps({"entry": []}).encode("utf-8")
            bad_sig = client.post("/webhooks/whatsapp_cloud/wa_meta_test", content=body, headers={"X-Hub-Signature-256": "sha256=deadbeef"})
            assert bad_sig.status_code == 401

            good_sig = "sha256=" + hmac.new(b"meta_secret_xyz", body, hashlib.sha256).hexdigest()
            ok_post = client.post("/webhooks/whatsapp_cloud/wa_meta_test", content=body, headers={"X-Hub-Signature-256": good_sig})
            assert ok_post.status_code == 200 and ok_post.json()["ok"] is True

            # Verify management & subagent memory routes exist
            assert client.get("/api/triggers").status_code == 200
            assert client.get("/api/subagents/api_devtools/memory").status_code == 200

            # Verify allowlist round-trip over POST /api/triggers
            up_res = client.post("/api/triggers", json={
                "id": "wa_api_allow",
                "name": "API Allowlist Test",
                "channel": "whatsapp_qr",
                "enabled": False,
                "routing_mode": "subagent_multiuser",
                "subagent_handle": "api_devtools",
                "allowlist_only": True,
                "allowed_senders": ["+919876543210"],
            })
            assert up_res.status_code == 200, up_res.text
            trig_json = up_res.json()["trigger"]
            assert trig_json["allowlist_only"] is True
            assert trig_json["allowed_senders"] == ["+919876543210"]
        finally:
            ch_store._triggers_dir = orig_tdir
            ch_store._secrets_dir = orig_sdir


if __name__ == "__main__":
    asyncio.run(run_async_tests())
    run_fastapi_webhook_tests()
    print("ALL CHANNELS, SINGLE-OWNER, HYBRID, CONCURRENCY & WEBHOOK TESTS PASSED")
