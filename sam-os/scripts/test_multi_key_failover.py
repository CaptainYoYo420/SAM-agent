"""Verification suite for multi-key profiles, multi-model failover sequence, SSE model_switch status sync, and retryable errors."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_multi_key_and_multi_model_profiles() -> None:
    from core.gemini_client import GeminiClient

    with tempfile.TemporaryDirectory() as tmp_home:
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = tmp_home
        try:
            client = GeminiClient()
            profiles = [
                {
                    "id": "key_gem_flash",
                    "provider": "gemini",
                    "label": "Gemini Flash Key",
                    "apiKey": "AIzaFakeFlashKey_111",
                    "models": ["gemini-3.1-flash-lite", "gemini-3.5-flash", "hydrogen"],
                },
                {
                    "id": "key_gem_high",
                    "provider": "gemini",
                    "label": "Gemini High Key",
                    "apiKey": "AIzaFakeHighKey_222",
                    "models": ["neon", "carbon", "gemini-3.8-flash"],
                },
                {
                    "id": "key_nv_1",
                    "provider": "nvidia",
                    "label": "NVIDIA Key #1",
                    "apiKey": "nvapi-fake-333",
                    "baseUrl": "https://integrate.api.nvidia.com/v1",
                    "models": ["meta/llama-3.3-70b-instruct", "deepseek-ai/deepseek-r1"],
                },
            ]
            client.set_key_profiles(profiles)
            client.set_active_key_id("key_gem_flash")
            client.set_model("hydrogen", provider="gemini")
            assert client.provider == "gemini", f"Expected gemini provider for hydrogen, got {client.provider}"
            assert client.model == "hydrogen"

            client.set_failover_sequence([
                {"id": "s1", "keyId": "key_gem_high", "provider": "gemini", "model": "neon", "enabled": True},
                {"id": "s2", "keyId": "key_gem_high", "provider": "gemini", "model": "gemini-3.8-flash", "enabled": True},
                {"id": "s3", "keyId": "key_nv_1", "provider": "nvidia", "model": "meta/llama-3.3-70b-instruct", "enabled": True},
            ])

            cands = client._build_execution_candidates()
            assert len(cands) == 4, f"Expected 4 execution candidates, got {len(cands)}: {cands}"
            assert (cands[0]["provider"], cands[0]["api_key"], cands[0]["model"]) == ("gemini", "AIzaFakeFlashKey_111", "hydrogen")
            assert (cands[1]["provider"], cands[1]["api_key"], cands[1]["model"]) == ("gemini", "AIzaFakeHighKey_222", "neon")
            assert (cands[2]["provider"], cands[2]["api_key"], cands[2]["model"]) == ("gemini", "AIzaFakeHighKey_222", "gemini-3.8-flash")
            assert (cands[3]["provider"], cands[3]["api_key"], cands[3]["model"]) == ("nvidia", "nvapi-fake-333", "meta/llama-3.3-70b-instruct")
        finally:
            if old_home is not None:
                os.environ["HOME"] = old_home


async def _run_failover_success_and_exhaustion() -> None:
    from fastapi.testclient import TestClient
    import server
    from core.gemini_client import GeminiClient

    with tempfile.TemporaryDirectory() as tmp_home:
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = tmp_home
        try:
            g = server.gemini
            g.set_key_profiles([
                {
                    "id": "k_gem_1",
                    "provider": "gemini",
                    "label": "Flash Key",
                    "apiKey": "AIzaFake_1",
                    "models": ["gemini-3.5-flash", "hydrogen"],
                },
                {
                    "id": "k_gem_2",
                    "provider": "gemini",
                    "label": "High Key",
                    "apiKey": "AIzaFake_2",
                    "models": ["neon", "gemini-3.8-flash"],
                },
                {
                    "id": "k_nv_1",
                    "provider": "nvidia",
                    "label": "NVIDIA Key",
                    "apiKey": "nvapi-Fake-3",
                    "models": ["meta/llama-3.3-70b-instruct"],
                },
            ])
            g.set_active_key_id("k_gem_1")
            g.set_model("gemini-3.5-flash", provider="gemini")
            g.set_failover_sequence([
                {"id": "seq_1", "keyId": "k_gem_2", "provider": "gemini", "model": "neon", "enabled": True},
                {"id": "seq_2", "keyId": "k_nv_1", "provider": "nvidia", "model": "meta/llama-3.3-70b-instruct", "enabled": True},
            ])

            orig_gem = g._generate_turn_gemini
            orig_oai = g._generate_turn_openai_compat

            called: list[tuple[str, str, str]] = []

            async def fake_gem(messages, system_instruction="", tool_schemas=None, thinking_budget=None, temperature=0.5, model=None, api_key=None):
                called.append(("gemini", str(api_key), str(model)))
                return {"text": "", "tool_calls": [], "raw_content": None, "provider": "gemini", "model": model, "error": f"⚠️ 429 quota exceeded on {model}"}

            async def fake_oai(provider, messages, system_instruction="", tool_schemas=None, temperature=0.5, model=None, api_key=None, base_url=None):
                called.append((provider, str(api_key), str(model)))
                return {"text": "Recovered cleanly on NVIDIA!", "tool_calls": [], "raw_content": None, "provider": provider, "model": model, "error": None}

            async def fake_oai_fail(provider, messages, system_instruction="", tool_schemas=None, temperature=0.5, model=None, api_key=None, base_url=None):
                return {"text": "", "tool_calls": [], "raw_content": None, "provider": provider, "model": model, "error": f"⚠️ 500 error on {model}"}

            g._generate_turn_gemini = fake_gem
            g._generate_turn_openai_compat = fake_oai
            try:
                switch_events: list[dict] = []
                t0 = time.monotonic()
                res = await g.generate_turn(
                    [{"role": "user", "text": "hello"}],
                    on_model_switch=lambda info: switch_events.append(info),
                )
                elapsed = time.monotonic() - t0
                assert res.get("error") is None, f"Expected failover success, got {res}"
                assert res["provider"] == "nvidia"
                assert res["model"] == "meta/llama-3.3-70b-instruct"
                assert res["switched"] is True
                assert len(switch_events) == 2
                assert switch_events[0]["model"] == "neon" and switch_events[0]["key_label"] == "High Key"
                assert switch_events[1]["provider"] == "nvidia"
                assert elapsed < 0.4, f"Failover should switch instantly without sleep backoff, took {elapsed:.3f}s"
                assert g.provider == "nvidia" and g.model == "meta/llama-3.3-70b-instruct"
            finally:
                g._generate_turn_gemini = orig_gem
                g._generate_turn_openai_compat = orig_oai
        finally:
            if old_home is not None:
                os.environ["HOME"] = old_home


def test_sse_and_config_roundtrip() -> None:
    from fastapi.testclient import TestClient
    import server
    from core.gemini_client import GeminiClient

    with tempfile.TemporaryDirectory() as tmp_home:
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = tmp_home
        try:
            g = server.gemini
            g.set_key_profiles([
                {
                    "id": "k_gem_1",
                    "provider": "gemini",
                    "label": "Flash Key",
                    "apiKey": "AIzaFake_1",
                    "models": ["gemini-3.5-flash", "hydrogen"],
                },
                {
                    "id": "k_gem_2",
                    "provider": "gemini",
                    "label": "High Key",
                    "apiKey": "AIzaFake_2",
                    "models": ["neon", "gemini-3.8-flash"],
                },
                {
                    "id": "k_nv_1",
                    "provider": "nvidia",
                    "label": "NVIDIA Key",
                    "apiKey": "nvapi-Fake-3",
                    "models": ["meta/llama-3.3-70b-instruct"],
                },
            ])
            g.set_failover_sequence([
                {"id": "seq_1", "keyId": "k_gem_2", "provider": "gemini", "model": "neon", "enabled": True},
                {"id": "seq_2", "keyId": "k_nv_1", "provider": "nvidia", "model": "meta/llama-3.3-70b-instruct", "enabled": True},
            ])

            orig_gem = g._generate_turn_gemini
            orig_oai = g._generate_turn_openai_compat

            async def fake_gem(messages, system_instruction="", tool_schemas=None, thinking_budget=None, temperature=0.5, model=None, api_key=None):
                return {"text": "", "tool_calls": [], "raw_content": None, "provider": "gemini", "model": model, "error": f"⚠️ 429 quota exceeded on {model}"}

            async def fake_oai(provider, messages, system_instruction="", tool_schemas=None, temperature=0.5, model=None, api_key=None, base_url=None):
                return {"text": "Recovered cleanly on NVIDIA!", "tool_calls": [], "raw_content": None, "provider": provider, "model": model, "error": None}

            async def fake_oai_fail(provider, messages, system_instruction="", tool_schemas=None, temperature=0.5, model=None, api_key=None, base_url=None):
                return {"text": "", "tool_calls": [], "raw_content": None, "provider": provider, "model": model, "error": f"⚠️ 500 error on {model}"}

            try:
                from sse_starlette.sse import AppStatus
                AppStatus.should_exit_event = None
            except Exception:
                pass

            with TestClient(server.app) as tc:
                # 1. Failover SSE stream + status sync + GET /config update
                g.set_active_key_id("k_gem_1")
                g.set_model("gemini-3.5-flash", provider="gemini")
                g._generate_turn_gemini = fake_gem
                g._generate_turn_openai_compat = fake_oai
                try:
                    resp = tc.post("/chat", json={"text": "say hi"})
                    assert resp.status_code == 200
                    body = resp.text
                    assert "model_switch" in body, f"Expected model_switch SSE event in stream:\n{body}"
                    assert "meta/llama-3.3-70b-instruct" in body
                    cfg_resp = tc.get("/config").json()
                    assert cfg_resp["provider"] == "nvidia"
                    assert cfg_resp["model"] == "meta/llama-3.3-70b-instruct"
                finally:
                    g._generate_turn_gemini = orig_gem
                    g._generate_turn_openai_compat = orig_oai

                # 2. Complete exhaustion -> retryable error + original active restored
                g.set_active_key_id("k_gem_1")
                g.set_model("gemini-3.5-flash", provider="gemini")
                g._generate_turn_gemini = fake_gem
                g._generate_turn_openai_compat = fake_oai_fail
                try:
                    resp = tc.post("/chat", json={"text": "retry me please"})
                    assert resp.status_code == 200
                    lines = [ln for ln in resp.text.splitlines() if ln.startswith("data: ")]
                    parsed = [json.loads(ln[6:]) for ln in lines]
                    err_events = [e for e in parsed if e.get("type") == "error"]
                    assert len(err_events) == 1, f"Expected terminal error event, got: {parsed}"
                    err = err_events[0]
                    assert err.get("retryable") is True
                    assert err.get("done") is True
                    assert len(err.get("attempts") or []) == 3
                    assert g.provider == "gemini" and g.model == "gemini-3.5-flash"
                finally:
                    g._generate_turn_gemini = orig_gem
                    g._generate_turn_openai_compat = orig_oai

                # 3. /config persistence round-trip
                post_res = tc.post("/config", json={
                    "provider": "gemini",
                    "model": "gemini-3.8-flash",
                    "activeKeyId": "k_gem_2",
                    "keyProfiles": g._key_profiles,
                    "modelFailoverSequence": g._failover_sequence,
                })
                assert post_res.status_code == 200
                fresh = GeminiClient()
                assert fresh._active_key_id == "k_gem_2"
                assert len(fresh._key_profiles) == 3
                assert len(fresh._failover_sequence) == 2
        finally:
            if old_home is not None:
                os.environ["HOME"] = old_home


async def _run_timeout_and_retry_guard_tests() -> None:
    from types import SimpleNamespace
    import core.gemini_client as gc_mod
    from core.gemini_client import GeminiClient, _is_gemini_thinking_config_error

    assert _is_gemini_thinking_config_error(RuntimeError("504 DEADLINE_EXCEEDED")) is False
    assert _is_gemini_thinking_config_error(RuntimeError("503 UNAVAILABLE")) is False
    assert _is_gemini_thinking_config_error(RuntimeError("429 RESOURCE_EXHAUSTED")) is False
    assert _is_gemini_thinking_config_error(RuntimeError("400 INVALID_ARGUMENT: thinking_budget is not supported")) is True

    with tempfile.TemporaryDirectory() as tmp_home:
        old_home = os.environ.get("HOME")
        old_cand_to = gc_mod._CANDIDATE_FAILOVER_TIMEOUT_SECONDS
        os.environ["HOME"] = tmp_home
        try:
            g = GeminiClient()
            g.set_key_profiles([
                {
                    "id": "k_gem_1",
                    "provider": "gemini",
                    "label": "Flash Key",
                    "apiKey": "AIzaFake_1",
                    "models": ["gemini-3.5-flash"],
                },
                {
                    "id": "k_nv_1",
                    "provider": "nvidia",
                    "label": "NVIDIA Key",
                    "apiKey": "nvapi-Fake-3",
                    "models": ["nvidia/nemotron-3-ultra-550b-a55b"],
                },
            ])
            g.set_active_key_id("k_gem_1")
            g.set_model("gemini-3.5-flash", provider="gemini")
            g.set_failover_sequence([
                {"id": "seq_nv", "keyId": "k_nv_1", "provider": "nvidia", "model": "nvidia/nemotron-3-ultra-550b-a55b", "enabled": True},
            ])

            # Verify bounded timeouts & single-attempt SDK retry on instantiated clients
            gem_sdk = g._get_or_create_client_for("gemini", "AIzaFake_1")
            assert gem_sdk is not None
            nv_sdk = g._get_or_create_client_for("nvidia", "nvapi-Fake-3")
            assert nv_sdk is not None and nv_sdk.max_retries == 0

            # 1. Hung candidate in generate_turn() must time out cleanly & fail over mid-task
            gc_mod._CANDIDATE_FAILOVER_TIMEOUT_SECONDS = 0.15
            orig_gem = g._generate_turn_gemini
            orig_oai = g._generate_turn_openai_compat

            async def hanging_gem(*args, **kwargs):
                await asyncio.sleep(2.0)
                return {"text": "late", "tool_calls": [], "raw_content": None, "provider": "gemini", "model": "gemini-3.5-flash", "error": None}

            async def fast_oai(provider, messages, system_instruction="", tool_schemas=None, temperature=0.5, model=None, api_key=None, base_url=None):
                return {"text": "Continued mid-task cleanly after timeout!", "tool_calls": [], "raw_content": None, "provider": provider, "model": model, "error": None}

            mid_task_msgs = [
                {"role": "user", "text": "Inspect files"},
                {"role": "model", "text": "", "tool_calls": [{"id": "c1", "name": "run_terminal_command", "args": {"command": "ls"}}], "raw_content": None},
                {"role": "tool", "responses": [{"id": "c1", "name": "run_terminal_command", "result": "a.txt"}]},
            ]
            switches: list[dict] = []
            g._generate_turn_gemini = hanging_gem
            g._generate_turn_openai_compat = fast_oai
            try:
                t0 = time.monotonic()
                res = await g.generate_turn(
                    mid_task_msgs,
                    thinking_budget=512,
                    on_model_switch=lambda info: switches.append(info),
                )
                elapsed = time.monotonic() - t0
                assert res.get("error") is None, f"Expected timeout failover recovery, got {res}"
                assert res["provider"] == "nvidia"
                assert res["switched"] is True
                assert len(switches) == 1
                assert elapsed < 1.0, f"Expected fast timeout failover (<1.0s), took {elapsed:.2f}s"
            finally:
                g._generate_turn_gemini = orig_gem
                g._generate_turn_openai_compat = orig_oai

            # 2. _generate_turn_gemini must NOT double-wait without thinking_config on 504 errors
            gem_calls = 0

            async def failing_504(**kwargs):
                nonlocal gem_calls
                gem_calls += 1
                raise RuntimeError("504 DEADLINE_EXCEEDED")

            fake_sdk = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=failing_504)))
            g._client = fake_sdk
            res_504 = await g._generate_turn_gemini(
                mid_task_msgs,
                thinking_budget=512,
                model="gemini-3.5-flash",
                api_key=g._gemini_api_key,
            )
            assert gem_calls == 1, f"504 error should fail once without second non-thinking retry, got {gem_calls} calls"
            assert "504" in (res_504.get("error") or "")

            # 3. _generate_turn_openai_compat must surface explicit error on empty choices/content
            async def empty_oai_create(**kwargs):
                return SimpleNamespace(choices=[], usage=None)

            g._nvidia_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=empty_oai_create)))
            res_empty = await g._generate_turn_openai_compat(
                "nvidia",
                mid_task_msgs,
                model="nvidia/nemotron-3-ultra-550b-a55b",
                api_key=g._nvidia_api_key,
            )
            assert res_empty.get("error"), f"Expected error for empty OAI choices, got {res_empty}"
        finally:
            gc_mod._CANDIDATE_FAILOVER_TIMEOUT_SECONDS = old_cand_to
            if old_home is not None:
                os.environ["HOME"] = old_home


if __name__ == "__main__":
    test_multi_key_and_multi_model_profiles()
    asyncio.run(_run_failover_success_and_exhaustion())
    asyncio.run(_run_timeout_and_retry_guard_tests())
    test_sse_and_config_roundtrip()
    print("ALL MULTI-KEY & FAILOVER TESTS PASSED")
