from __future__ import annotations

import asyncio
import html
import json
import logging
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from automations.memorybase import MemorybaseStore
from automations.models import normalize_var_name
from automations.store import get_automations_dir

logger = logging.getLogger("automations.ai_nodes")

_SYSTEM_ID_META_KEYS = (
    "id",
    "requester_id",
    "responder_id",
    "company_id",
    "group_id",
    "email_config_id",
    "product_id",
    "sla_policy_id",
    "association_type",
)


def _html_to_plain_text(raw_html: str) -> str:
    desc = re.sub(
        r"<(script|style)[^>]*>[\s\S]*?</\1>",
        " ",
        str(raw_html or ""),
        flags=re.IGNORECASE,
    )
    desc = re.sub(r"<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", desc, flags=re.IGNORECASE)
    desc = re.sub(r"<[^>]+>", " ", desc)
    return re.sub(r"[ \t]+", " ", html.unescape(desc)).strip()


def normalize_helpdesk_ticket_input(raw_text: str, explicit_query: str = "") -> str:
    """
    Clean raw helpdesk/email ticket JSON (e.g. Freshdesk GET ticket) down to actual
    human email fields (subject, sender, requester, plain body) so internal numeric
    API IDs (`id`, `requester_id`, `company_id`, `group_id`) and HTML markup do not
    trick Decision or AI_Scrap nodes into inventing phone numbers or Lead IDs.
    """
    s = str(raw_text or "").strip()
    if not (s.startswith("{") and s.endswith("}")):
        return raw_text

    try:
        obj = json.loads(s)
    except Exception:
        return raw_text

    if not isinstance(obj, dict):
        return raw_text

    has_email_body = any(k in obj for k in ("description_text", "description", "body_text"))
    has_ticket_meta = any(
        k in obj
        for k in ("requester_id", "responder_id", "email_config_id", "group_id", "fr_escalated", "ticket_type")
    )
    if not (has_email_body and (has_ticket_meta or "subject" in obj)):
        return raw_text

    query_low = str(explicit_query or "").lower()
    parts: List[str] = []

    for meta_key in _SYSTEM_ID_META_KEYS:
        if meta_key not in obj or obj[meta_key] is None:
            continue
        if meta_key == "id":
            if re.search(r"\b(?:ticket[_\s]?id|freshdesk[_\s]?id|record[_\s]?id)\b", query_low):
                parts.append(f"ticket_id: {obj[meta_key]}")
        else:
            key_pattern = r"[_\s]?".join(re.escape(seg) for seg in meta_key.split("_"))
            if re.search(rf"\b{key_pattern}\b", query_low):
                parts.append(f"{meta_key}: {obj[meta_key]}")

    cf = obj.get("custom_fields")
    if isinstance(cf, dict):
        non_empty_cf = {k: v for k, v in cf.items() if v not in (None, "", [])}
        if non_empty_cf:
            parts.append(f"Custom Fields: {json.dumps(non_empty_cf, ensure_ascii=False)}")

    if obj.get("subject"):
        parts.append(f"Subject: {obj['subject']}")
    if obj.get("from_email"):
        parts.append(f"From Email: {obj['from_email']}")
    if obj.get("to_emails"):
        parts.append(f"To Emails: {obj['to_emails']}")
    if obj.get("cc_emails"):
        parts.append(f"CC Emails: {obj['cc_emails']}")

    req = obj.get("requester")
    if isinstance(req, dict):
        if req.get("name"):
            parts.append(f"Requester Name: {req['name']}")
        if req.get("email"):
            parts.append(f"Requester Email: {req['email']}")
        if req.get("mobile") or req.get("phone"):
            parts.append(f"Requester Phone: {req.get('mobile') or req.get('phone')}")

    for txt_key in ("requester_name", "name", "email"):
        if obj.get(txt_key) and isinstance(obj.get(txt_key), str):
            parts.append(f"{txt_key}: {obj[txt_key]}")

    body = str(obj.get("description_text") or obj.get("body_text") or "").strip()
    if not body and obj.get("description"):
        body = _html_to_plain_text(str(obj["description"]))

    parts.append(f"Email Body:\n{body or '(empty)'}")

    convs = obj.get("conversations")
    if isinstance(convs, list) and convs:
        reply_blocks: List[str] = []
        for idx, conv in enumerate(convs, 1):
            if not isinstance(conv, dict):
                continue
            c_body = str(conv.get("body_text") or "").strip()
            if not c_body and conv.get("body"):
                c_body = _html_to_plain_text(str(conv["body"]))
            if not c_body:
                continue
            direction = "Customer Reply" if conv.get("incoming") else ("Private Note" if conv.get("private") else "Agent Reply")
            meta_pieces = [f"Reply #{idx} ({direction})"]
            if conv.get("from_email"):
                meta_pieces.append(f"From: {conv['from_email']}")
            if conv.get("created_at"):
                meta_pieces.append(f"At: {conv['created_at']}")
            reply_blocks.append(f"[{' | '.join(meta_pieces)}]\n{c_body}")
        if reply_blocks:
            parts.append("Conversation Replies:\n" + "\n\n".join(reply_blocks))

    return "\n".join(parts)


def _strip_thinking_blocks(raw: str) -> str:
    """Remove <think>...</think> or <thought>...</thought> reasoning preambles before parsing JSON."""
    text = str(raw or "").strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<thought>.*?</thought>", "", text, flags=re.DOTALL | re.IGNORECASE)
    # Strip trailing unclosed thinking block if model hit token limit mid-thought
    text = re.sub(r"<(?:think|thought)>.*$", "", text, flags=re.DOTALL | re.IGNORECASE)
    return text.strip()


def _extract_json_object(
    raw: str, expected_keys: Optional[List[str]] = None
) -> Optional[Dict[str, Any]]:
    cleaned = _strip_thinking_blocks(raw)
    if not cleaned:
        cleaned = str(raw or "").strip()

    # Prefer content inside markdown JSON code fences when present
    fenced_blocks = re.findall(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
    search_pool = [*reversed(fenced_blocks), cleaned]

    decoder = json.JSONDecoder()
    candidates: List[Dict[str, Any]] = []
    for chunk in search_pool:
        idx = 0
        n = len(chunk)
        while idx < n:
            brace = chunk.find("{", idx)
            if brace < 0:
                break
            try:
                obj, end_idx = decoder.raw_decode(chunk, brace)
                if isinstance(obj, dict):
                    candidates.append(obj)
                idx = max(brace + 1, end_idx)
            except Exception:
                idx = brace + 1

    if not candidates:
        return None

    if expected_keys:
        exp_norm = {normalize_var_name(k).lower() for k in expected_keys if k}
        for obj in reversed(candidates):
            obj_keys = {normalize_var_name(str(k)).lower() for k in obj.keys()}
            if obj_keys & exp_norm:
                return obj
            nested = obj.get("outputs")
            if isinstance(nested, dict):
                nest_keys = {normalize_var_name(str(k)).lower() for k in nested.keys()}
                if nest_keys & exp_norm:
                    return nested

    return candidates[-1]


async def run_ai_scrap_node(
    instructions: str,
    input_data: str,
    extractions: List[Dict[str, str]],
    gemini_client: Any = None,
) -> Dict[str, Any]:
    """
    Structured extraction node (`AI_Scrap`): extracts multiple named variables
    from raw variable text/API payloads in a single JSON LLM call.
    """
    if gemini_client is None:
        from core.gemini_client import GeminiClient
        gemini_client = GeminiClient()

    cleaned_targets: List[Dict[str, str]] = []
    for item in extractions or []:
        if not isinstance(item, dict):
            continue
        vname = normalize_var_name(str(item.get("variable_name") or item.get("name") or ""))
        rule = str(item.get("where_to_get") or item.get("instruction") or "").strip()
        if vname:
            cleaned_targets.append({"variable_name": vname, "where_to_get": rule or f"Extract {vname}"})

    if not cleaned_targets:
        return {"outputs": {}, "remarks": "No extraction variables configured on AI_Scrap node."}

    query_hint = f"{instructions}\n" + "\n".join(f"{t['variable_name']} {t['where_to_get']}" for t in cleaned_targets)
    clean_input_data = normalize_helpdesk_ticket_input(input_data, explicit_query=query_hint)

    if getattr(gemini_client, "provider", "") == "local_gliner":
        from core.local_gguf_engine import get_local_gguf_engine

        return await get_local_gguf_engine().extract_entities_gliner(
            instructions=instructions,
            input_data=clean_input_data,
            extractions=cleaned_targets,
            model_id=getattr(gemini_client, "_local_model", ""),
        )

    fields_spec = "\n".join(
        f'- "{t["variable_name"]}": {t["where_to_get"]}' for t in cleaned_targets
    )
    json_skeleton = json.dumps({t["variable_name"]: "" for t in cleaned_targets}, indent=2)

    prompt = (
        f"You are SAM AI_Scrap, a precision structured data extraction engine.\n\n"
        f"EXTRACTION INSTRUCTIONS:\n{instructions.strip() or 'Extract accurate values strictly from the raw data.'}\n\n"
        f"FIELDS TO EXTRACT:\n{fields_spec}\n\n"
        f"RAW INPUT DATA:\n{clean_input_data.strip() or '(empty)'}\n\n"
        f"RULES:\n"
        f"- Output ONLY valid JSON matching these exact keys:\n{json_skeleton}\n"
        f"- All values must be strings (if missing/not found in the content, return empty string \"\").\n"
        f"- Do NOT guess, do NOT copy internal platform record IDs/timestamps or placeholder numbers from examples, and NEVER fabricate values not genuinely present in the input."
    )

    raw_resp = await gemini_client.generate(
        prompt,
        system_instruction="Return strictly a single JSON object with all requested variable keys as strings.",
        thinking_budget=256,
    )
    if str(raw_resp).startswith("⚠️"):
        return {"outputs": {}, "error": str(raw_resp), "remarks": str(raw_resp)}

    target_keys = [t["variable_name"] for t in cleaned_targets]
    parsed = _extract_json_object(raw_resp, expected_keys=target_keys)
    outputs: Dict[str, str] = {}
    if parsed is not None:
        norm_parsed: Dict[str, Any] = {}
        for pk, pv in parsed.items():
            nk = normalize_var_name(str(pk)).lower()
            if nk and nk not in norm_parsed:
                norm_parsed[nk] = pv
        for t in cleaned_targets:
            vn = t["variable_name"]
            val = parsed.get(vn)
            if val is None:
                val = norm_parsed.get(vn.lower())
            if val is None:
                outputs[vn] = ""
            elif isinstance(val, (dict, list)):
                outputs[vn] = json.dumps(val, ensure_ascii=False)
            else:
                outputs[vn] = str(val)
    else:
        stripped = _strip_thinking_blocks(raw_resp)
        if not stripped:
            return {
                "outputs": {},
                "error": "Model ended inside thinking block before outputting extracted JSON.",
                "remarks": "Extraction model produced only thinking tokens with no JSON output.",
            }
        # Fallback regex extraction for single-key or key: value plain text responses
        for t in cleaned_targets:
            vn = t["variable_name"]
            m_kv = re.search(
                rf'["\']?\[?{re.escape(vn)}\]?["\']?\s*[:=]\s*(?:"([^"\n]*)"|\'([^\'\n]*)\'|([^\n,}}]+))',
                stripped,
                re.IGNORECASE,
            )
            if m_kv:
                outputs[vn] = str(m_kv.group(1) or m_kv.group(2) or m_kv.group(3) or "").strip()
        if not outputs and len(cleaned_targets) == 1:
            outputs[cleaned_targets[0]["variable_name"]] = stripped

    return {
        "outputs": outputs,
        "remarks": f"Extracted {len(outputs)} field(s): " + ", ".join(f"{k}={v[:60]}" for k, v in outputs.items()),
    }


async def run_ai_node(
    instruction: str,
    gemini_client: Any = None,
) -> Dict[str, Any]:
    """
    Single-instruction prompt execution node (`ai_node`): evaluates one instruction
    (with or without substituted variables) and returns clean text output.
    """
    if gemini_client is None:
        from core.gemini_client import GeminiClient
        gemini_client = GeminiClient()

    clean_instruction = str(instruction or "").strip()
    if not clean_instruction:
        return {"output": "", "error": "AI Node requires an Instruction."}

    raw_resp = await gemini_client.generate(
        clean_instruction,
        system_instruction="Follow the user instruction accurately and return the final result cleanly without unnecessary preamble.",
        thinking_budget=256,
    )
    resp_text = str(raw_resp or "").strip()
    if resp_text.startswith("⚠️"):
        return {"output": "", "error": resp_text}
    return {"output": resp_text}


def _build_memory_search_query(task_input: str, data_input: str) -> str:
    """Create a concise, high-signal structured search prompt from task goal + raw data."""
    combined = f"{task_input.strip()}\n{data_input.strip()}".strip()
    if len(combined) <= 500:
        return combined
    # Preserve key structured headers, numbers, IDs, and first lines for fast vector retrieval
    lines = [ln.strip() for ln in combined.splitlines() if ln.strip()]
    head = " ".join(lines[:6])[:380]
    tail = " ".join(lines[-2:])[:160] if len(lines) > 6 else ""
    return f"{head} {tail}".strip()


async def run_ai_mind_node(
    node_id: str,
    run_id: str,
    task_input: str,
    data_input: str = "",
    selected_tools: Optional[List[str]] = None,
    memorybase_id: str = "",
    inline_rules_text: str = "",
    variable_inits: Optional[List[Dict[str, str]]] = None,
    gemini_client: Any = None,
    addon_registry: Any = None,
    global_executor: Any = None,
    max_turns: int = 8,
    on_log: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """
    Autonomous Agent Node (`AI_Mind`):
    - Isolated `ContextWindowManager` (`context.md`) scoped to node+run
    - Persistent Memorybase (200K+ token ChromaDB vector index) retrieving Top-3 rules from data
    - Scoped SAM + Addon tools registered dynamically into tool schemas
    - Multi-variable structured outputs stored back into workflow variables
    """
    from core.context_window_system import ContextWindowManager
    from core.tool_registry import TOOL_DEFINITIONS, native_call_to_args_and_display

    if gemini_client is None:
        from core.gemini_client import GeminiClient
        gemini_client = GeminiClient()

    if global_executor is None:
        from automation.global_commands import get_global_command_executor
        global_executor = get_global_command_executor()

    # 1. Isolated context.md directory for this AI_Mind execution
    ctx_dir = get_automations_dir() / "runs" / run_id / f"ai_mind_{node_id}"
    ctx_mgr = ContextWindowManager(base_dir=str(ctx_dir))
    ctx_mgr.reset_context()
    ctx_mgr.handle_user_chat(f"Task: {task_input}\n\nData:\n{data_input[:2000]}")

    # 2. Memorybase Top-3 Rule Retrieval
    retrieved_rules: List[Dict[str, Any]] = []
    if memorybase_id.strip():
        mb = MemorybaseStore(memorybase_id.strip())
        if inline_rules_text.strip() and mb.get_meta().get("chunk_count", 0) == 0:
            mb.ingest_rules(inline_rules_text, name=memorybase_id.strip())
        q_prompt = _build_memory_search_query(task_input, data_input)
        retrieved_rules = mb.query_rules(q_prompt, top_k=3)
    elif inline_rules_text.strip():
        mb = MemorybaseStore(f"inline_{node_id}")
        mb.ingest_rules(inline_rules_text, name=f"Inline Rules ({node_id})")
        q_prompt = _build_memory_search_query(task_input, data_input)
        retrieved_rules = mb.query_rules(q_prompt, top_k=3)

    if on_log and retrieved_rules:
        on_log(f"AI_Mind retrieved Top {len(retrieved_rules)} Memorybase rules.")

    rules_block = ""
    if retrieved_rules:
        formatted = "\n\n".join(
            f"[Rule Match #{i} | score={r['score']}]\n{r['text']}"
            for i, r in enumerate(retrieved_rules, 1)
        )
        rules_block = f"\n# RETRIEVED MEMORYBASE RULES (TOP {len(retrieved_rules)})\n{formatted}\n"
        artifacts = ctx_mgr.load_working_artifacts()
        notes = artifacts.setdefault("notes", {})
        if isinstance(notes, dict):
            notes[f"memorybase_rules_{node_id}"] = formatted[:1500]
        ctx_mgr.save_working_artifacts(artifacts)

    # 3. Assemble ONLY user-selected SAM Tools + Custom Tool Addons (or universal automation meta-tools when enabled)
    allowed_set = {str(t).strip() for t in (selected_tools or []) if str(t).strip()}
    include_meta_automations = len(allowed_set) == 0 or "__automations__" in allowed_set
    tool_schemas: List[Dict[str, Any]] = []
    builtin_names: set[str] = set()
    for td in TOOL_DEFINITIONS:
        if td["name"] in allowed_set or (
            include_meta_automations and td["name"] in ("search_automations", "run_node_tool", "run_samscript_tool")
        ):
            builtin_names.add(td["name"])
            tool_schemas.append({
                "name": td["name"],
                "description": td["description"],
                "parameters": td["parameters"],
            })

    addon_tools_map: Dict[str, Any] = {}
    if addon_registry is not None:
        for addon in addon_registry.list_tools():
            tname = addon["manifest"]["name"]
            if tname in allowed_set and tname not in builtin_names:
                addon_tools_map[tname] = addon["manifest"]
                tool_schemas.append({
                    "name": tname,
                    "description": addon["manifest"].get("description", ""),
                    "parameters": addon["manifest"].get("parameters", {"type": "object", "properties": {}}),
                })

    # 4. Run bounded KV-cache-friendly ReAct agent loop
    ctx_snapshot = ctx_mgr.build_prompt_components(task_input, active_toolsets={"core"}, native_tools=True)
    system_instruction = (
        f"You are SAM AI_Mind — a goal-driven autonomous workflow agent node.\n"
        f"Isolated context path: {ctx_mgr.active_file}\n"
        f"{rules_block}\n"
        f"Execute ONLY what the Task requires using the provided tools (if any) and retrieved rules.\n"
        f"Be concise, factual, and base final outputs strictly on tool observations and input data.\n\n"
        f"{ctx_snapshot.get('system_instruction', '')[:3000]}"
    )

    user_payload = (
        f"# TASK\n{task_input.strip()}\n\n"
        f"# INPUT DATA\n{data_input.strip() or '(none)'}"
    )
    messages: List[Dict[str, Any]] = [{"role": "user", "text": user_payload}]

    agent_steps: List[Dict[str, Any]] = []
    final_agent_text = ""

    for turn in range(1, max_turns + 1):
        turn_res = await gemini_client.generate_turn(
            messages=messages,
            system_instruction=system_instruction,
            tool_schemas=tool_schemas if tool_schemas else None,
            thinking_budget=512 if turn == 1 else 256,
        )
        if turn_res.get("error") and not turn_res.get("text") and not turn_res.get("tool_calls"):
            return {
                "outputs": {},
                "error": str(turn_res["error"]),
                "remarks": str(turn_res["error"]),
                "retrieved_rules": retrieved_rules,
                "steps": agent_steps,
                "context_file": str(ctx_mgr.active_file),
            }

        ai_txt = turn_res.get("text") or ""
        t_calls = turn_res.get("tool_calls") or []
        if not t_calls:
            final_agent_text = ai_txt
            ctx_mgr.save_final_response(final_agent_text)
            break

        messages.append({
            "role": "model",
            "text": ai_txt,
            "tool_calls": t_calls,
            "raw_content": turn_res.get("raw_content"),
        })

        async def _exec_one_tool(tc: Dict[str, Any]) -> Dict[str, Any]:
            tname = tc["name"]
            targs = tc.get("args") or {}
            if tname in addon_tools_map and addon_registry is not None:
                res = await addon_registry.execute_tool(tname, targs, {"run_id": run_id, "node_id": node_id})
                out_str = res.get("remarks") or json.dumps(res, ensure_ascii=False, default=str)
                return {
                    "id": tc["id"],
                    "name": tname,
                    "result": out_str[:4000],
                    "status": res.get("status", "success"),
                    "raw_res": res,
                }

            args_list, disp = native_call_to_args_and_display(tname, targs)
            res = await asyncio.to_thread(global_executor.execute_parsed_command, tname, args_list, disp)
            out_str = res.get("remarks") or str(res.get("result") or "")
            return {
                "id": tc["id"],
                "name": tname,
                "result": out_str[:4000],
                "status": res.get("status", "success"),
                "raw_res": res,
            }

        tool_results = await asyncio.gather(*[_exec_one_tool(tc) for tc in t_calls])
        for tc, tr in zip(t_calls, tool_results):
            step_rec = {
                "turn": turn,
                "tool": tc["name"],
                "args": tc.get("args", {}),
                "status": tr["status"],
                "result": tr["result"],
            }
            agent_steps.append(step_rec)
            ctx_mgr.record_native_tool_step(
                tc["name"], f"{tc['name']} {tc.get('args', {})}", tr.get("raw_res") or {"status": tr["status"], "remarks": tr["result"]}
            )
            if on_log:
                on_log(f"AI_Mind tool {tc['name']} -> {tr['status']}")

        messages.append({
            "role": "tool",
            "responses": [{"id": tr["id"], "name": tr["name"], "result": tr["result"]} for tr in tool_results],
        })
    else:
        final_agent_text = final_agent_text or (
            agent_steps[-1]["result"] if agent_steps else "AI_Mind reached max turns."
        )

    # 5. Variable Initialization Outputs
    outputs: Dict[str, str] = {}
    cleaned_inits: List[Dict[str, str]] = []
    for vi in variable_inits or []:
        if not isinstance(vi, dict):
            continue
        vname = normalize_var_name(str(vi.get("variable_name") or vi.get("name") or ""))
        inst = str(vi.get("where_to_get") or vi.get("instruction") or "").strip()
        if vname:
            cleaned_inits.append({"variable_name": vname, "where_to_get": inst or f"Value for {vname}"})

    if cleaned_inits:
        if len(cleaned_inits) == 1 and "summary" in cleaned_inits[0]["where_to_get"].lower() and not agent_steps:
            outputs[cleaned_inits[0]["variable_name"]] = final_agent_text.strip()
        else:
            steps_digest = "\n".join(
                f"- {s['tool']} ({s['status']}): {str(s['result'])[:800]}" for s in agent_steps
            )
            extract_res = await run_ai_scrap_node(
                instructions="Populate each declared workflow variable accurately based on the AI_Mind agent output and execution observations.",
                input_data=f"FINAL AGENT OUTPUT:\n{final_agent_text}\n\nTOOL OBSERVATIONS:\n{steps_digest}",
                extractions=cleaned_inits,
                gemini_client=gemini_client,
            )
            outputs = extract_res.get("outputs") or {}

    return {
        "outputs": outputs,
        "final_text": final_agent_text,
        "retrieved_rules": retrieved_rules,
        "steps": agent_steps,
        "context_file": str(ctx_mgr.active_file),
        "remarks": final_agent_text[:300] or f"AI_Mind completed ({len(agent_steps)} tool steps).",
    }
