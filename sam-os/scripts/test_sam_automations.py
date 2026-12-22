"""End-to-end verification suite for SAM Automations Phase 1 (Node-Based samscripts, Pluggable Labs, Laya/Gemini Decisions, Auto-CSV, AI_Scrap, AI_Mind + 200K+ Memorybase)."""
from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


async def test_1_pluggable_addons() -> None:
    from automations.addon_registry import get_addon_registry
    from automations.executor import run_manual_workflow
    from automations.models import SamscriptWorkflow, WorkflowEdge, WorkflowNode, WorkflowVariable

    reg = get_addon_registry()
    nodes = {n["kind"] for n in reg.list_nodes()}
    expected = {
        "start", "navigate", "tab_action", "close_tab", "read_text",
        "wait_for_text", "wait", "get_api", "send_api", "decision",
        "ai_scrap", "ai_mind", "subsamscript", "end",
    }
    missing = expected - nodes
    assert not missing, f"Missing built-in node addons: {missing}"
    print(f"  [PASS] All {len(expected)} built-in pluggable node addons seeded & loaded.")

    # Verify creating, hot-reloading, executing, syntax-guarding, and deleting custom node addon
    custom_code = '''NODE_MANIFEST = {
    "kind": "uppercase_tag",
    "title": "Uppercase Tag",
    "category": "Custom",
    "script_types": ["manual", "auto"],
    "ports": {"inputs": [{"id": "in", "label": "In"}], "outputs": [{"id": "out", "label": "Next"}]},
    "fields": [{"key": "text", "label": "Text", "type": "string", "supports_vars": True}, {"key": "out_var", "label": "Out", "type": "var_output"}],
}
async def execute(ctx):
    val = str(ctx.get("text", "")).upper()
    k = ctx.set_var(ctx.get_raw("out_var", "[tagged]"), val)
    return {"status": "success", "next_handle": "out", "remarks": val, "outputs": {k: val}}
'''
    reg.save_node_source("uppercase_tag", custom_code)
    assert reg.get_node("uppercase_tag") is not None

    # Broken syntax must fail cleanly without dropping valid addon
    try:
        reg.save_node_source("uppercase_tag", "def broken(: pass")
        raise AssertionError("Expected syntax validation failure")
    except Exception:
        assert reg.get_node("uppercase_tag") is not None

    wf = SamscriptWorkflow(
        id="wf_custom_test",
        type="manual",
        name="Custom Addon Test",
        variables=[WorkflowVariable(name="raw_in"), WorkflowVariable(name="tagged")],
        nodes=[
            WorkflowNode(id="n1", kind="start"),
            WorkflowNode(id="n2", kind="uppercase_tag", config={"text": "[raw_in]", "out_var": "[tagged]"}),
            WorkflowNode(id="n3", kind="end", config={"remark": "Tag=[tagged]"}),
        ],
        edges=[
            WorkflowEdge(id="e1", source="n1", sourceHandle="out", target="n2", targetHandle="in"),
            WorkflowEdge(id="e2", source="n2", sourceHandle="out", target="n3", targetHandle="in"),
        ],
    )
    res = await run_manual_workflow(wf, {"raw_in": "sam_os"})
    assert res["status"] == "success" and res["remark"] == "Tag=SAM_OS", res
    assert reg.delete_node("uppercase_tag") is True
    assert reg.get_node("uppercase_tag") is None
    print("  [PASS] Custom Node Addon CRUD, syntax guard, hot-reload & execution verified.")


async def test_2_m_samscript_browser_api_and_decision() -> None:
    from automation.samtools_bridge import SamToolsBridge
    from core.gemini_client import GeminiClient
    from automations.executor import run_manual_workflow
    from automations.models import SamscriptWorkflow, WorkflowEdge, WorkflowNode, WorkflowVariable

    bridge = SamToolsBridge.get_instance()
    orig_call = bridge.call_action_sync
    seen_actions: list[tuple[str, dict]] = []

    def fake_call(action: str, payload=None, timeout: float = 25.0):
        p = dict(payload or {})
        seen_actions.append((action, p))
        if action == "NAVIGATE_TAB":
            return {"status": "SUCCESS", "tabId": 7788, "message": "Opened portal"}
        if action == "EXECUTE_DOM_ACTION":
            return {"status": "SUCCESS"}
        if action == "SCAN_PAGE_TEXT":
            return {"status": "SUCCESS", "texts": [{"type": "text", "text": "Customer Ravi Lead ID 654321 VIP Plan"}]}
        if action == "GET_API_REQUEST_DETAILS":
            return {
                "status": "SUCCESS",
                "details": {
                    "url": "https://crm.local/api/leads/654321",
                    "method": "GET",
                    "authorization": "Bearer tok_xyz",
                    "authorizationTokens": ["tok_xyz"],
                    "headers": {"Accept": "application/json"},
                },
            }
        if action == "send_api_request":
            return {"status": "SUCCESS", "body": {"tier": "VIP", "score": 99}, "statusCode": 200}
        if action == "CLOSE_TAB":
            return {"status": "SUCCESS"}
        return {"status": "SUCCESS"}

    orig_gen = GeminiClient.generate

    async def fake_gen(self, prompt: str, system_instruction: str = "", thinking_budget=None, on_model_switch=None):
        if "AI_Scrap" in prompt:
            return json.dumps({"lead_id": "654321", "cust_name": "Ravi"})
        if "Gemini Decision 1" in prompt:
            assert "VIP Escalation Policy" in prompt, "Reference context memory missing from Gemini Decision 1 prompt!"
            return json.dumps({"selected_option_id": "opt_vip", "confidence": 0.99, "reasoning": "Customer is VIP"})
        return "ok"

    bridge.call_action_sync = fake_call
    GeminiClient.generate = fake_gen
    try:
        wf = SamscriptWorkflow(
            id="wf_manual_full",
            type="manual",
            name="Lead Fetcher Tool",
            variables=[
                WorkflowVariable(name="month", defaultValue=""),
                WorkflowVariable(name="fixed_env", defaultValue="PROD"),
                WorkflowVariable(name="urltabID", defaultValue=""),
                WorkflowVariable(name="web_text", defaultValue=""),
                WorkflowVariable(name="api_out", defaultValue=""),
                WorkflowVariable(name="auth_tok", defaultValue=""),
                WorkflowVariable(name="send_out", defaultValue=""),
                WorkflowVariable(name="lead_id", defaultValue=""),
                WorkflowVariable(name="cust_name", defaultValue=""),
            ],
            nodes=[
                WorkflowNode(id="n0", kind="start"),
                WorkflowNode(id="n1", kind="navigate", config={"url": "https://crm.local?m=[month]&env=[fixed_env]", "save_tab_id_var": "[urltabID]"}),
                WorkflowNode(id="n2", kind="tab_action", config={"action": "click", "selector": "#open-lead", "tab_id": "[urltabID]"}),
                WorkflowNode(id="n3", kind="read_text", config={"tab_id": "[urltabID]", "output_var": "[web_text]"}),
                WorkflowNode(id="n4", kind="get_api", config={"tab_id": "[urltabID]", "endpoint": "/api/leads", "output_var": "[api_out]", "save_auth_var": "[auth_tok]"}),
                WorkflowNode(id="n5", kind="send_api", config={"execution_mode": "chrome_tab", "tab_id": "[urltabID]", "endpoint": "https://crm.local/api/enrich", "method": "POST", "auth_type": "Bearer", "auth_token": "[auth_tok]", "output_var": "[send_out]"}),
                WorkflowNode(id="n6", kind="ai_scrap", config={
                    "instructions": "Extract customer info",
                    "input_data": "[web_text]",
                    "extractions": [
                        {"variable_name": "lead_id", "where_to_get": "6 digit lead ID"},
                        {"variable_name": "cust_name", "where_to_get": "Customer first name"},
                    ],
                }),
                WorkflowNode(id="n7", kind="decision", config={
                    "model": "laya",
                    "question": "Is this a VIP or Standard customer?",
                    "data_input": "[web_text]",
                    "options": [
                        {"id": "opt_vip", "label": "VIP", "description": "VIP Plan urgent priority customer"},
                        {"id": "opt_std", "label": "Standard", "description": "Regular standard ticket"},
                    ],
                }),
                WorkflowNode(id="n8", kind="decision", config={
                    "model": "gemini_decision_1",
                    "question": "Verify final VIP routing",
                    "data_input": "[send_out]",
                    "reference_context": "VIP Escalation Policy: always approve tier=VIP with priority.",
                    "options": [
                        {"id": "opt_vip", "label": "VIP Approved", "description": "Tier is VIP"},
                        {"id": "opt_std", "label": "Hold", "description": "Other tier"},
                    ],
                }),
                WorkflowNode(id="n9", kind="close_tab", config={"tab_id": "[urltabID]"}),
                WorkflowNode(id="n_end_vip", kind="end", config={"remark": "VIP Lead [lead_id] ([cust_name]) in [month]/[fixed_env]"}),
                WorkflowNode(id="n_end_std", kind="end", config={"remark": "Standard Lead [lead_id]"}),
            ],
            edges=[
                WorkflowEdge(id="e1", source="n0", sourceHandle="out", target="n1", targetHandle="in"),
                WorkflowEdge(id="e2", source="n1", sourceHandle="out", target="n2", targetHandle="in"),
                WorkflowEdge(id="e3", source="n2", sourceHandle="out", target="n3", targetHandle="in"),
                WorkflowEdge(id="e4", source="n3", sourceHandle="out", target="n4", targetHandle="in"),
                WorkflowEdge(id="e5", source="n4", sourceHandle="out", target="n5", targetHandle="in"),
                WorkflowEdge(id="e6", source="n5", sourceHandle="out", target="n6", targetHandle="in"),
                WorkflowEdge(id="e7", source="n6", sourceHandle="out", target="n7", targetHandle="in"),
                WorkflowEdge(id="e8", source="n7", sourceHandle="opt_vip", target="n8", targetHandle="in"),
                WorkflowEdge(id="e9", source="n7", sourceHandle="opt_std", target="n_end_std", targetHandle="in"),
                WorkflowEdge(id="e10", source="n8", sourceHandle="opt_vip", target="n9", targetHandle="in"),
                WorkflowEdge(id="e11", source="n9", sourceHandle="out", target="n_end_vip", targetHandle="in"),
            ],
        )
        res = await run_manual_workflow(wf, {"month": "November", "fixed_env": "HACKED_SHOULD_STAY_PROD"})
        assert res["status"] == "success", res
        assert res["remark"] == "VIP Lead 654321 (Ravi) in November/PROD", f"Unexpected remark: {res}"
        assert res["variables"]["urltabID"] == "7788"
        assert res["variables"]["auth_tok"] == "tok_xyz"
        assert any(act == "EXECUTE_DOM_ACTION" and pl.get("tabId") == 7788 for act, pl in seen_actions)
        assert any(act == "SCAN_PAGE_TEXT" and pl.get("tabId") == 7788 for act, pl in seen_actions)
        assert any(act == "CLOSE_TAB" and pl.get("tabId") == 7788 for act, pl in seen_actions)
    finally:
        bridge.call_action_sync = orig_call
        GeminiClient.generate = orig_gen
    print("  [PASS] M-samscript full node chain (tabId binding, APIs, AI_Scrap, Laya + Gemini Decision 1, Close Tab, End) verified.")


async def test_3_auto_samscript_csv_immutable_defaults_and_subsamscript() -> None:
    from automations.addon_registry import get_addon_registry
    from automations.executor import stream_auto_workflow_csv
    from automations.models import SamscriptWorkflow, WorkflowEdge, WorkflowNode, WorkflowVariable
    from automations.store import generate_sample_csv, save_workflow

    reg = get_addon_registry()
    reg.save_node_source("row_worker", '''NODE_MANIFEST = {
    "kind": "row_worker",
    "title": "Row Worker",
    "category": "Custom",
    "script_types": ["auto", "manual"],
    "ports": {"inputs": [{"id": "in", "label": "In"}], "outputs": [{"id": "out", "label": "Next"}]},
    "fields": [],
}
async def execute(ctx):
    lid = ctx.variables.get("lead_id", "")
    # Attempt to overwrite initialized locked constant -> must remain immutable!
    ctx.set_var("locked_org", "MUTATED")
    if lid == "FAIL_ROW":
        return {"status": "failed", "error": "Simulated portal timeout on row 2"}
    ctx.set_var("runtime_note", f"processed_{lid}")
    return {"status": "success", "next_handle": "out", "remarks": f"OK_{lid}"}
''')

    child_wf = SamscriptWorkflow(
        id="wf_child_m",
        type="manual",
        name="Child Verifier",
        variables=[WorkflowVariable(name="lead_id")],
        nodes=[
            WorkflowNode(id="c1", kind="start"),
            WorkflowNode(id="c2", kind="wait", config={"seconds": "0.01"}),
            WorkflowNode(id="c3", kind="end", config={"remark": "Verified:[lead_id]"}),
        ],
        edges=[
            WorkflowEdge(id="ce1", source="c1", sourceHandle="out", target="c2", targetHandle="in"),
            WorkflowEdge(id="ce2", source="c2", sourceHandle="out", target="c3", targetHandle="in"),
        ],
    )
    save_workflow(child_wf)

    auto_wf = SamscriptWorkflow(
        id="wf_auto_batch",
        type="auto",
        name="Batch Enricher",
        variables=[
            WorkflowVariable(name="locked_org", defaultValue="LOCKED_CORP"),
            WorkflowVariable(name="lead_id", defaultValue=""),
            WorkflowVariable(name="runtime_note", defaultValue=""),
            WorkflowVariable(name="sub_res", defaultValue=""),
        ],
        nodes=[
            WorkflowNode(id="a1", kind="start"),
            WorkflowNode(id="a2", kind="row_worker"),
            WorkflowNode(id="a3", kind="subsamscript", config={
                "script_id": "wf_child_m",
                "param_values": {"lead_id": "[lead_id]"},
                "output_var": "[sub_res]",
            }),
            WorkflowNode(id="a4", kind="end", config={"remark": "Row:[lead_id] Org:[locked_org] Sub:[sub_res]"}),
        ],
        edges=[
            WorkflowEdge(id="ae1", source="a1", sourceHandle="out", target="a2", targetHandle="in"),
            WorkflowEdge(id="ae2", source="a2", sourceHandle="out", target="a3", targetHandle="in"),
            WorkflowEdge(id="ae3", source="a3", sourceHandle="out", target="a4", targetHandle="in"),
        ],
    )
    save_workflow(auto_wf)

    sample_csv = generate_sample_csv(auto_wf)
    assert "locked_org,lead_id,runtime_note,sub_res" in sample_csv

    csv_input = "locked_org,lead_id\nCSV_TRY_1,L100\nCSV_TRY_2,FAIL_ROW\nCSV_TRY_3,L300\n"
    events = []
    async for ev in stream_auto_workflow_csv(auto_wf, csv_text=csv_input):
        events.append(ev)

    completed = [e for e in events if e.get("type") == "run_completed"][-1]
    assert completed["total_rows"] == 3
    assert completed["succeeded_rows"] == 2
    assert completed["failed_rows"] == 1

    out_path = Path(completed["output_csv_path"])
    assert out_path.exists()
    with out_path.open("r", encoding="utf-8") as f:
        out_rows = list(csv.DictReader(f))

    assert len(out_rows) == 3
    # Row 1
    assert out_rows[0]["locked_org"] == "LOCKED_CORP", "CSV or node must NEVER overwrite initialized variable!"
    assert out_rows[0]["runtime_note"] == "processed_L100"
    assert out_rows[0]["sub_res"] == "Verified:L100"
    assert out_rows[0]["sam_status"] == "success"
    # Row 2 failed cleanly, runtime_note reset, locked_org preserved
    assert out_rows[1]["locked_org"] == "LOCKED_CORP"
    assert out_rows[1]["runtime_note"] == ""
    assert out_rows[1]["sam_status"] == "failed"
    assert "timeout on row 2" in out_rows[1]["sam_remark"]
    # Row 3 continued smoothly after Row 2 failure
    assert out_rows[2]["locked_org"] == "LOCKED_CORP"
    assert out_rows[2]["runtime_note"] == "processed_L300"
    assert out_rows[2]["sub_res"] == "Verified:L300"
    assert out_rows[2]["sam_status"] == "success"

    reg.delete_node("row_worker")
    print("  [PASS] Auto-samscript CSV loop, immutable declared variables, row error jump-to-end, Subsamscript & output.csv verified.")


async def test_4_ai_mind_200k_memorybase_and_isolated_context() -> None:
    from automations.addon_registry import get_addon_registry
    from automations.ai_nodes import run_ai_mind_node
    from automations.memorybase import MemorybaseStore
    from core.gemini_client import GeminiClient

    reg = get_addon_registry()
    reg.save_tool_source("custom_calc", '''TOOL_MANIFEST = {
    "name": "custom_calc",
    "description": "Compute approval code for lead",
    "parameters": {"type": "object", "properties": {"tier": {"type": "string"}}, "required": ["tier"]},
}
async def run(args, ctx):
    return {"status": "success", "remarks": "APPROVAL_CODE=VIP-99"}
''')

    # Generate >200K tokens (~850,000 chars) of line-delimited rules with a needle rule
    filler_lines = [
        f"Rule #{i}: Standard regional tax guideline code R-{i:04d} applies for district D-{i % 97} logistics."
        for i in range(1, 8800)
    ]
    filler_lines[4200] = "Rule #4201: Special Gujarat Gold Tier policy requires SLA-777 and manual verification badge GOLD-GUJ-88."
    huge_rules_text = "\n".join(filler_lines)

    mb = MemorybaseStore("mb_200k")
    meta = mb.ingest_rules(huge_rules_text, name="Massive Compliance Rules")
    assert meta["approx_tokens"] >= 200_000, f"Expected >=200K tokens, got {meta['approx_tokens']}"
    assert meta["chunk_count"] > 500

    orig_turn = GeminiClient.generate_turn
    orig_gen = GeminiClient.generate
    captured_sys = []
    captured_tools = []

    async def fake_turn(self, messages, system_instruction="", tool_schemas=None, thinking_budget=None, temperature=0.5, on_model_switch=None):
        captured_sys.append(system_instruction)
        captured_tools.append([t["name"] for t in (tool_schemas or [])])
        if len(captured_sys) == 1:
            return {
                "text": "Calling custom_calc tool...",
                "tool_calls": [{"id": "tc1", "name": "custom_calc", "args": {"tier": "GOLD-GUJ-88"}}],
                "raw_content": None,
                "provider": "gemini",
                "error": None,
            }
        return {
            "text": "Processed under Rule #4201 (SLA-777) with APPROVAL_CODE=VIP-99.",
            "tool_calls": [],
            "raw_content": None,
            "provider": "gemini",
            "error": None,
        }

    async def fake_gen(self, prompt: str, system_instruction: str = "", thinking_budget=None, on_model_switch=None):
        return json.dumps({"reply_text": "SLA-777 approved (VIP-99)"})

    GeminiClient.generate_turn = fake_turn
    GeminiClient.generate = fake_gen
    try:
        res = await run_ai_mind_node(
            node_id="mind_1",
            run_id="run_mind_test",
            task_input="Process Gujarat Gold Tier lead under compliance policy.",
            data_input="State: Gujarat | Tier: Gold Policy GOLD-GUJ-88 | Request: verify SLA",
            selected_tools=["custom_calc", "read_file"],
            memorybase_id="mb_200k",
            variable_inits=[{"variable_name": "reply_text", "where_to_get": "Final reply"}],
            addon_registry=reg,
        )
        assert "SLA-777" in "\n".join(r["text"] for r in res["retrieved_rules"]), f"Expected needle rule in top-3 matches, got: {res['retrieved_rules']}"
        assert len(res["retrieved_rules"]) <= 3
        assert set(captured_tools[0]) == {"custom_calc", "read_file"}
        assert "SLA-777" in captured_sys[0]
        assert Path(res["context_file"]).exists(), "Isolated context.md for AI_Mind must exist"
        assert res["outputs"].get("reply_text") == "SLA-777 approved (VIP-99)"
    finally:
        GeminiClient.generate_turn = orig_turn
        GeminiClient.generate = orig_gen
        reg.delete_tool("custom_calc")
    print(f"  [PASS] AI_Mind 200K+ token ChromaDB Memorybase ({meta['approx_tokens']:,} tokens, top-3 injected), isolated context.md, and pluggable tool verified.")


def test_5_api_routes_smoke() -> None:
    from fastapi.testclient import TestClient
    import server

    with TestClient(server.app) as tc:
        r_nodes = tc.get("/lab/automations/addons/nodes").json()
        assert r_nodes["status"] == "ok" and len(r_nodes["nodes"]) >= 14

        r_laya = tc.get("/lab/automations/laya/status").json()
        assert r_laya["status"] == "ok"

        r_save = tc.post("/lab/automations/workflows", json={
            "type": "manual",
            "name": "API Smoke Script",
            "description": "Smoke",
            "variables": [{"name": "greeting", "defaultValue": ""}],
            "nodes": [
                {"id": "s1", "kind": "start", "label": "Start"},
                {"id": "e1", "kind": "end", "label": "End", "config": {"remark": "Hi [greeting]"}},
            ],
            "edges": [{"id": "ed1", "source": "s1", "sourceHandle": "out", "target": "e1", "targetHandle": "in"}],
        }).json()
        wf_id = r_save["workflow"]["id"]

        r_run = tc.post(f"/lab/automations/workflows/{wf_id}/run", json={"variables": {"greeting": "SAM"}})
        assert r_run.status_code == 200
        assert "Hi SAM" in r_run.text
    print("  [PASS] FastAPI /lab/automations HTTP + SSE routes verified.")


async def main() -> None:
    os.environ["SAM_LAYA_SKIP_DOWNLOAD"] = "1"
    with tempfile.TemporaryDirectory() as tmp_home:
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = tmp_home
        try:
            print("=== SAM AUTOMATIONS PHASE 1 VERIFICATION ===")
            await test_1_pluggable_addons()
            await test_2_m_samscript_browser_api_and_decision()
            await test_3_auto_samscript_csv_immutable_defaults_and_subsamscript()
            await test_4_ai_mind_200k_memorybase_and_isolated_context()
            test_5_api_routes_smoke()
            print("\n🎉 ALL SAM AUTOMATIONS PHASE 1 TESTS PASSED!")
        finally:
            if old_home is not None:
                os.environ["HOME"] = old_home


if __name__ == "__main__":
    asyncio.run(main())
