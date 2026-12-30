from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, AsyncGenerator, Optional

logger = logging.getLogger("orchestrator")

from core.gemini_client import GeminiClient
from memory.episodic_graph import EpisodicMemory
from memory.procedural_store import ProceduralStore
from memory.temp_memory import temp_memory
from automation.terminal_runner import TerminalRunner


def is_transitional_or_incomplete_response(text: str, has_steps: bool) -> bool:
    """
    Checks if a candidate text from SAM is merely an in-progress step description,
    transitional status, or generic completion stub rather than a true final answer.
    """
    if not has_steps:
        # If no tools were run, a short conversational reply is valid.
        return False

    cleaned = text.strip()
    if not cleaned:
        return True

    # 1. Very short responses after multi-step tool executions (< 200 chars) are almost always stubs or single lines
    if len(cleaned) < 200:
        return True

    # 2. Ends with an ellipsis ("..." or "…") - typical for ongoing/in-progress thoughts
    if cleaned.endswith("...") or cleaned.endswith("…"):
        return True

    # 3. Known completion stubs
    lower = cleaned.lower()
    stubs = {
        "done", "done.", "task complete", "all done", "finished",
        "all steps completed", "all steps completed successfully!",
        "completed", "success", "here is the result", "ready", "ready."
    }
    if lower in stubs:
        return True

    # 4. In-progress / transitional verbs at the beginning
    transitional_pattern = (
        r'^(analyzing|conducting|investigating|checking|executing|preparing|gathering|searching|'
        r'looking into|reviewing|processing|working on|running|formulating|generating|synthesizing|'
        r'compiling|crafting|exploring|inspecting|fetching|reading|writing|creating|i am currently|'
        r'currently|step \d|in progress)\b'
    )
    if re.match(transitional_pattern, cleaned, re.IGNORECASE):
        # If it starts with transitional verb and lacks rich structure
        if len(cleaned) < 400 or not any(marker in cleaned for marker in ("\n", "#", "*", "-", ":")):
            return True

    return False


def check_premature_action_completion(user_text: str, candidate_text: str, steps: list[dict[str, Any]]) -> tuple[bool, str]:
    """
    Checks if the model is prematurely concluding an action-oriented workflow
    (such as composing/sending an email or message) without executing critical steps.
    Returns (is_premature, guidance_prompt).
    """
    user_lower = user_text.lower()
    cand_lower = candidate_text.lower()

    # 1. Email / Message Sending Workflow
    is_send_email_goal = any(k in user_lower for k in ("send it", "send mail", "send email", "send the email", "send this email", "send to", "mail to"))
    claims_sent = any(k in cand_lower for k in ("sent it", "status: sent", "successfully sent", "sent the email", "sent to her", "sent to him", "email sent", "delivered to her", "delivered to him"))

    if is_send_email_goal and claims_sent:
        send_clicked = False
        body_typed = False
        for s in steps:
            action_str = str(s.get("action", "")).lower()
            cmd_str = str(s.get("command", "")).lower()
            code_str = str(s.get("code", "")).lower()
            combined = f"{action_str} {cmd_str} {code_str}"

            if "click" in combined and "send" in combined:
                send_clicked = True
            if "type" in combined and any(b in combined for b in ("body", "message body", "content", "hi anuradha", "hello", "dear")):
                body_typed = True

        missing = []
        if not body_typed:
            missing.append("1. Enter the message body with: execute_dom_action [\"Message Body\", type, \"<full proposal/email body from conversation history>\"]")
        if not send_clicked:
            missing.append(f"{len(missing) + 1}. Click the Send button with: execute_dom_action [Send, click]")

        if missing:
            guidance = (
                "[SYSTEM ACTION VERIFICATION WARNING]: You reported that the email was sent, but the email draft is still unsubmitted in the browser! "
                + "The following required action(s) were never executed:\n"
                + "\n".join(missing)
                + "\nExecute the next action immediately."
            )
            return True, guidance

    # 2. Node / Samscript Creation & Update Verification
    create_tool_prefixes = (
        "create_or_update_node_addon",
        "generate_api_nodes",
        "register_mcp_server_nodes",
        "save_samscript",
    )
    creation_succeeded = any(
        bool(s.get("success"))
        and any(
            str(s.get("action", "")).lower().startswith(p)
            or str(s.get("command", "")).lower().startswith(p)
            for p in create_tool_prefixes
        )
        for s in steps
    )

    if not creation_succeeded:
        claims_created_node = any(
            k in cand_lower
            for k in (
                "created a new node",
                "created node",
                "node created",
                "created the node",
                "created the new",
                "created `",
                "created ~/.sam/automations",
                "saved ~/.sam/automations",
                "cat > ~/.sam/automations",
                "cat <<",
                "now visible in labs",
                "visible in automation labs",
                "re-created",
                "recreated the node",
            )
        )
        asks_to_create_node = any(
            k in user_lower
            for k in (
                "create a node",
                "create node",
                "make a node",
                "build a node",
                "add a node",
                "generate api node",
                "generate a node",
                "update the node",
                "update node",
                "create it again",
                "create a samscript",
                "save samscript",
            )
        )
        asking_user_question = (
            "?" in candidate_text[-260:]
            and any(
                q in cand_lower
                for q in ("could you share", "please provide", "which endpoint", "need from you", "do you want me to")
            )
        )
        if claims_created_node or (asks_to_create_node and not asking_user_question):
            guidance = (
                "[SYSTEM ACTION VERIFICATION WARNING]: No node or samscript creation tool "
                "(`create_or_update_node_addon`, `generate_api_nodes`, `register_mcp_server_nodes`, or `save_samscript`) "
                "has succeeded yet in this run! Do NOT claim a node/file was created and do NOT output `cat >` manual "
                "heredocs as a substitute. Execute `create_or_update_node_addon` or `generate_api_nodes` (or `save_samscript`) "
                "right now using clean structured arguments, and verify it with `test_node_addon` or `list_node_addons`."
            )
            return True, guidance

    return False, ""


class Orchestrator:
    """SAM OS 8.2 Master Operator (Antigravity & Claude Code Main-Agent Architecture).

    Major Upgrades in v8.2:
    1. 15-Chat Batch Memory Consolidation + Hippograph Distiller + 3 Persistent User Instructions.
    2. Hard Stop Execution Protocol (immediate kill_active_process, stop_requested checks).
    3. Self-Prompting Continuation Engine (last_prompt) + Temporary Task Memory (temp_memory)
       with dynamic turn limits up to 50 for multi-item batch workflows.
    """

    def __init__(
        self,
        episodic: EpisodicMemory,
        procedural: ProceduralStore,
        gemini: GeminiClient,
        terminal: Optional[TerminalRunner] = None,
    ) -> None:
        self._episodic = episodic
        self._procedural = procedural
        self._gemini = gemini
        self._terminal = terminal or TerminalRunner()

        # Session trackers & state flags
        self._message_count: int = 0
        self.conversation_history: list[dict[str, str]] = []
        self.stop_requested: bool = False

        # Persistent user instruction slots (1 to 3)
        self.user_instructions: list[str] = ["", "", ""]
        self._load_user_instructions_from_config()

    def _load_user_instructions_from_config(self) -> None:
        try:
            from core.platform_utils import get_sam_config_path
            cfg_file = get_sam_config_path()
        except Exception:
            cfg_file = Path.home() / ".sam-config.json"
        if cfg_file.exists():
            try:
                data = json.loads(cfg_file.read_text(encoding="utf-8"))
                inst = data.get("userInstructions") or data.get("customInstructions") or []
                if isinstance(inst, list):
                    self.set_user_instructions(inst)
            except Exception:
                pass

    def set_user_instructions(self, instructions: list[str]) -> None:
        """Store up to 3 persistent user instructions."""
        self.user_instructions = [str(i).strip() for i in instructions[:3]]
        while len(self.user_instructions) < 3:
            self.user_instructions.append("")

    def request_stop(self) -> None:
        """Immediate hard stop execution trigger: sets flag and kills child process."""
        self.stop_requested = True
        try:
            from core.ask_user_manager import get_ask_user_manager
            get_ask_user_manager().cancel_scope(scope="main_chat")
        except Exception:
            pass
        try:
            from core.live_notepad import get_implementation_plan_manager
            get_implementation_plan_manager().cancel_active_approvals()
        except Exception:
            pass
        try:
            if hasattr(self._terminal, "kill_active_process"):
                self._terminal.kill_active_process()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Public entry point - KV-Cache Multi-Turn & Native Parallel Tool Engine
    # ------------------------------------------------------------------
    @staticmethod
    def _build_session_messages(comp: dict[str, Any], user_text: str) -> list[dict[str, Any]]:
        """Builds an append-only message sequence with a byte-stable prefix for KV-caching."""
        prefix_block = comp.get("stable_prefix") or ""
        prior_invs = comp.get("prior_tool_invocations") or []
        prior_notes = []
        for inv in prior_invs[-4:]:
            if isinstance(inv, dict) and inv.get("command"):
                st = str(inv.get("status") or "done").upper()
                snippet = str(inv.get("summary_digest") or inv.get("output") or "")[:900]
                prior_notes.append(f"- [{st}] `{inv.get('command')}` -> {snippet}")
        prior_block = ("\n# RECENT PRIOR TURN STEPS\n" + "\n".join(prior_notes)) if prior_notes else ""
        tail_obs = comp.get("tail_observation") or ""
        initial_text = (
            f"{prefix_block}{prior_block}\n\n"
            f"# ACTIVE USER REQUEST\n{user_text}\n\n"
            f"{tail_obs}"
        ).strip()
        return [{"role": "user", "text": initial_text}]

    @staticmethod
    def _is_parallel_safe_tool(tool_name: str) -> bool:
        """Read-only / lookup tools that can safely execute concurrently via asyncio.gather."""
        return tool_name in {
            "read_file", "grap_text", "explore_folder", "find_file",
            "get_memories", "research", "research_codebase",
            "get_tab_info", "get_api_requests", "get_api_request_details",
            "get_console_logs", "get_open_windows", "get_installed_app_name",
            "view_image", "view_video", "listen_file",
        }

    async def _background_consolidate_memory(self, mgr: Any) -> None:
        """Runs HippoGraph chat-to-memory distillation asynchronously after response delivery."""
        try:
            await mgr.check_and_memorize_chats_if_needed(self._gemini, self._episodic)
        except Exception as mem_err:
            logger.warning(f"[Orchestrator] Background memory consolidation error: {mem_err}")

    async def process(self, user_message: str) -> AsyncGenerator[dict, None]:
        """Runs the KV-cache-friendly continuous Context + Native Parallel Tool ReAct loop."""
        from core.live_notepad import set_plan_wait_context, reset_plan_wait_context
        try:
            from core.chat_sessions import get_active_chat_id
            active_cid = str(get_active_chat_id() or "").strip()
        except Exception:
            active_cid = ""

        plan_wait_tok = set_plan_wait_context(
            wait_for_approval=True,
            cancel_checker=lambda: bool(self.stop_requested),
            chat_id=active_cid,
        )
        try:
            async for ev in self._process_loop(user_message):
                yield ev
        finally:
            reset_plan_wait_context(plan_wait_tok)

    async def _process_loop(self, user_message: str) -> AsyncGenerator[dict, None]:
        """Inner ReAct orchestration loop wrapped by process() context lifecycle."""
        self.stop_requested = False
        self._message_count += 1
        user_text = user_message.strip()

        from core.context_window_system import (
            get_context_window_manager,
            parse_ai_dual_response,
            clean_user_message_syntax,
            collapse_hot_media_messages,
        )
        from core.tool_registry import (
            detect_initial_toolsets,
            get_tool_schemas,
            native_call_to_args_and_display,
        )
        from automation.global_commands import get_global_command_executor

        mgr = get_context_window_manager()
        executor = get_global_command_executor()

        current_status_text = "SAM is on it..."
        yield {
            "type": "status",
            "data": current_status_text,
            "message": current_status_text,
            "provider": self._gemini.provider,
            "model": self._gemini.model,
            "key_id": getattr(self._gemini, "_active_key_id", ""),
            "key_label": getattr(self._gemini, "_active_key_label", ""),
        }

        mgr.handle_user_chat(user_text)

        active_toolsets = detect_initial_toolsets(user_text)
        use_native_tools = self._gemini.provider in ("gemini", "openrouter", "nvidia", "local_gguf")

        prompt_user_text = user_text
        if "/" in user_text:
            try:
                from automations.automation_index import search_automations

                raw_slash_tokens = re.findall(r"(?:^|\s)/([^\s,;!?\"')]+)", user_text)
                slash_tokens = [t.strip(".,:;!?") for t in raw_slash_tokens if t.strip(".,:;!?")]
                if slash_tokens:
                    active_toolsets.add("automations")
                    hints = []
                    for tok in slash_tokens[:2]:
                        hits = search_automations(query=tok, kind="all", top_k=5).get("results") or []
                        for h in hits:
                            hints.append(
                                f"- /{tok} -> [{h['item_type']}] id={h['id']} (title={h['title']}, inputs={h['inputs']})"
                            )
                    if hints:
                        prompt_user_text = (
                            f"{prompt_user_text}\n\n[SLASH COMMAND RESOLVED — execute via run_samscript_tool or run_node_tool]:\n"
                            + "\n".join(hints)
                        )
            except Exception:
                pass

        mention_hints = self._resolve_subagent_mentions(user_text, active_toolsets)
        if mention_hints:
            prompt_user_text = f"{prompt_user_text}\n\n{mention_hints}"

        group_hints = self._resolve_tool_group_mentions(user_text, active_toolsets)
        if group_hints:
            prompt_user_text = f"{prompt_user_text}\n\n{group_hints}"

        comp = mgr.build_prompt_components(
            prompt_user_text, active_toolsets=active_toolsets, native_tools=use_native_tools
        )
        session_messages = self._build_session_messages(comp, prompt_user_text)

        turn_count = 0
        empty_turn_retries = 0
        last_prompt_tokens = 0
        final_answer = ""
        accumulated_steps: list[dict[str, Any]] = []
        failed_fingerprints: dict[str, int] = {}

        while not self.stop_requested:
            turn_count += 1

            if not mgr.active_file.exists():
                mgr._init_files_if_needed()

            # Stage 1: Zero-LLM deterministic batch aging of `session_messages` when raw payload grows (>~17k tokens)
            if turn_count > 1 and hasattr(mgr, "prune_session_messages_batch"):
                try:
                    if mgr.estimate_session_chars(session_messages) > 68000:
                        session_messages, did_prune = mgr.prune_session_messages_batch(session_messages, hot_keep_turns=3)
                        if did_prune:
                            last_prompt_tokens = 0
                except Exception as prune_err:
                    logger.warning(f"[Orchestrator] Batch session prune warning: {prune_err}")

            # Stage 2: Honor configured contextWindowLimit (20K-100K) using real API token counts + fallback estimate
            if hasattr(mgr, "should_auto_ai_compact") and mgr.should_auto_ai_compact(
                session_messages=session_messages, last_prompt_tokens=last_prompt_tokens
            ):
                cfg_limit = mgr.get_context_window_limit() if hasattr(mgr, "get_context_window_limit") else 24000
                est_tokens = last_prompt_tokens if last_prompt_tokens > 0 else (mgr.estimate_session_chars(session_messages) // 4 + 4500)
                yield {
                    "type": "status",
                    "data": f"Context at ~{est_tokens:,} / {cfg_limit:,} tokens. Compacting older steps while preserving progress...",
                    "turn": turn_count,
                }
                try:
                    did_compact = await mgr.auto_ai_compact(self._gemini, preserve_count=4)
                    if did_compact:
                        comp = mgr.build_prompt_components(
                            prompt_user_text, active_toolsets=active_toolsets, native_tools=use_native_tools
                        )
                        session_messages = self._build_session_messages(comp, prompt_user_text)
                        last_prompt_tokens = 0
                except Exception as comp_err:
                    logger.warning(f"[Orchestrator] Auto AI compact error: {comp_err}")

            if turn_count == 1:
                yield {
                    "type": "status",
                    "data": current_status_text,
                    "turn": turn_count,
                    "provider": self._gemini.provider,
                    "model": self._gemini.model,
                    "key_id": getattr(self._gemini, "_active_key_id", ""),
                    "key_label": getattr(self._gemini, "_active_key_label", ""),
                }

            # Tune Gemini Flash thinking budget: deeper on turn 1, fast on mechanical follow-up turns
            thinking_budget = 1024 if turn_count == 1 else (512 if turn_count <= 6 else 256)
            use_native_tools = self._gemini.provider in ("gemini", "openrouter", "nvidia", "local_gguf")
            tool_schemas = get_tool_schemas(active_toolsets) if use_native_tools else None

            start_ai_t = time.time()
            switch_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

            def _handle_model_switch(info: dict[str, Any]) -> None:
                try:
                    switch_queue.put_nowait(info)
                except Exception:
                    pass

            turn_kwargs: dict[str, Any] = {
                "messages": session_messages,
                "system_instruction": comp["system_instruction"],
                "tool_schemas": tool_schemas,
                "thinking_budget": thinking_budget,
            }
            try:
                sig_params = inspect.signature(self._gemini.generate_turn).parameters
                if "on_model_switch" in sig_params or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig_params.values()
                ):
                    turn_kwargs["on_model_switch"] = _handle_model_switch
            except Exception:
                pass

            turn_task = asyncio.create_task(self._gemini.generate_turn(**turn_kwargs))

            try:
                while not turn_task.done() or not switch_queue.empty():
                    if self.stop_requested and not turn_task.done():
                        turn_task.cancel()
                        try:
                            await turn_task
                        except (asyncio.CancelledError, Exception):
                            pass
                        yield {
                            "type": "stopped",
                            "data": f"Execution stopped by Dev after {len(accumulated_steps)} step(s).",
                            "steps": accumulated_steps,
                            "done": True,
                        }
                        return
                    if not switch_queue.empty():
                        sw = switch_queue.get_nowait()
                        sw_prov = sw.get("provider", self._gemini.provider)
                        sw_model = sw.get("model", self._gemini.model)
                        sw_key_id = sw.get("key_id", "")
                        sw_key_label = sw.get("key_label", "")
                        sw_msg = (
                            f"Model error — switched to {sw_prov} / {sw_model}"
                            + (f" ({sw_key_label})" if sw_key_label else "")
                        )
                        current_status_text = sw_msg
                        yield {
                            "type": "model_switch",
                            "data": sw_msg,
                            "message": sw_msg,
                            "provider": sw_prov,
                            "model": sw_model,
                            "key_id": sw_key_id,
                            "key_label": sw_key_label,
                            "from_provider": sw.get("from_provider", ""),
                            "from_model": sw.get("from_model", ""),
                            "switched": True,
                            "turn": turn_count,
                        }
                        yield {
                            "type": "status",
                            "data": sw_msg,
                            "message": sw_msg,
                            "provider": sw_prov,
                            "model": sw_model,
                            "key_id": sw_key_id,
                            "key_label": sw_key_label,
                            "turn": turn_count,
                        }
                    else:
                        await asyncio.sleep(0.02)

                turn_res = await turn_task
            except Exception as e:
                if not turn_task.done():
                    turn_task.cancel()
                err_msg = f"AI Generation error: {str(e)}"
                try:
                    from core.system_logs import record_system_log
                    record_system_log(
                        category="chat",
                        source="main_sam",
                        title=f"Chat error: {user_text[:100]}",
                        level="error",
                        status="error",
                        details={"prompt": user_text[:600], "error": err_msg, "model": self._gemini.model, "steps": len(accumulated_steps)},
                    )
                except Exception:
                    pass
                yield {
                    "type": "error",
                    "data": err_msg,
                    "text": err_msg,
                    "content": err_msg,
                    "error": err_msg,
                    "steps": accumulated_steps,
                    "provider": self._gemini.provider,
                    "model": self._gemini.model,
                    "key_id": getattr(self._gemini, "_active_key_id", ""),
                    "key_label": getattr(self._gemini, "_active_key_label", ""),
                    "retryable": True,
                    "can_retry": True,
                    "done": True,
                }
                return

            if turn_res.get("error") and not turn_res.get("text") and not turn_res.get("tool_calls"):
                err_msg = str(turn_res["error"])
                try:
                    from core.system_logs import record_system_log
                    record_system_log(
                        category="chat",
                        source="main_sam",
                        title=f"Chat failed: {user_text[:100]}",
                        level="error",
                        status="failed",
                        details={
                            "prompt": user_text[:600],
                            "error": err_msg,
                            "provider": turn_res.get("provider", self._gemini.provider),
                            "model": turn_res.get("model", self._gemini.model),
                            "steps": len(accumulated_steps),
                        },
                    )
                except Exception:
                    pass
                yield {
                    "type": "error",
                    "data": err_msg,
                    "text": err_msg,
                    "content": err_msg,
                    "error": err_msg,
                    "steps": accumulated_steps,
                    "provider": turn_res.get("provider", self._gemini.provider),
                    "model": turn_res.get("model", self._gemini.model),
                    "key_id": turn_res.get("key_id", getattr(self._gemini, "_active_key_id", "")),
                    "key_label": turn_res.get("key_label", getattr(self._gemini, "_active_key_label", "")),
                    "attempts": turn_res.get("attempts", []),
                    "retryable": True,
                    "can_retry": True,
                    "done": True,
                }
                return

            if int(turn_res.get("prompt_tokens") or 0) > 0:
                last_prompt_tokens = int(turn_res["prompt_tokens"])

            native_thoughts = str(turn_res.get("thoughts") or "").strip()
            if native_thoughts:
                yield {
                    "type": "status",
                    "stage": "thought",
                    "data": native_thoughts,
                    "message": native_thoughts,
                    "thought": native_thoughts,
                    "turn": turn_count,
                }

            ai_raw = turn_res.get("text") or ""
            native_calls = turn_res.get("tool_calls") or []

            if self.stop_requested:
                yield {
                    "type": "stopped",
                    "data": f"Execution stopped by Dev after {len(accumulated_steps)} step(s).",
                    "steps": accumulated_steps,
                    "done": True,
                }
                return

            # ------------------------------------------------------
            # Case A1: Native Parallel / Single Tool Calls
            # ------------------------------------------------------
            if native_calls:
                empty_turn_retries = 0
                thought_preview = clean_user_message_syntax(ai_raw) if ai_raw else ""
                first_call = native_calls[0]
                live_status = thought_preview or (
                    f"Executing {len(native_calls)} tools in parallel..."
                    if len(native_calls) > 1
                    else f"Executing {first_call['name']}..."
                )
                current_status_text = live_status
                yield {
                    "type": "status",
                    "data": live_status,
                    "stage": "running_command",
                    "command": first_call["name"],
                }

                # Append model turn once (preserves raw_content / thought_signature for KV cache)
                session_messages.append({
                    "role": "model",
                    "text": ai_raw,
                    "tool_calls": native_calls,
                    "raw_content": turn_res.get("raw_content"),
                })
                collapse_hot_media_messages(session_messages)

                def _run_tool_sync(t_n: str, a_l: list[str], d_c: str) -> dict[str, Any]:
                    if t_n == "view_image":
                        from automation.media_inspector import prepare_direct_media_result, resolve_media_args
                        fpath, mq = resolve_media_args(a_l)
                        return prepare_direct_media_result(
                            path=fpath,
                            query=mq,
                            media_type="image",
                            active_provider=self._gemini.provider,
                            active_model=self._gemini.model,
                        )
                    if t_n in ("view_video", "listen_file"):
                        # Route heavy video/audio through isolated FFmpeg-proxy inspector returning permanent notes
                        # so raw 20-30MB blobs never bloat the tool loop or vanish after 1 turn!
                        from automation.media_inspector import analyze_media_native, resolve_media_args, run_sync_media_coro
                        mtype = "video" if t_n == "view_video" else "audio"
                        fpath, mq = resolve_media_args(a_l)
                        return run_sync_media_coro(
                            analyze_media_native(
                                path=fpath,
                                query=mq,
                                media_type=mtype,
                                cancel_check=lambda: bool(self.stop_requested),
                            )
                        )
                    if t_n == "ask_user":
                        from core.ask_user_manager import reset_ask_user_context, set_ask_user_context
                        tok = set_ask_user_context(scope="main_chat", project_id="", agent_handle="", agent_name="SAM")
                        try:
                            res = executor.handle_ask_user(a_l, cancel_checker=lambda: bool(self.stop_requested))
                            res.setdefault("command", d_c)
                            res.setdefault("tool", t_n)
                            return res
                        finally:
                            reset_ask_user_context(tok)
                    if t_n == "save_implementation_plan":
                        res = executor.handle_save_implementation_plan(
                            a_l,
                            wait_for_approval=True,
                            cancel_checker=lambda: bool(self.stop_requested),
                        )
                        res.setdefault("command", d_c)
                        res.setdefault("tool", t_n)
                        return res
                    return executor.execute_parsed_command(t_n, a_l, d_c)

                # Prepare execution tasks
                prepared = []
                for tc in native_calls:
                    t_name = tc["name"]
                    args_list, disp_cmd = native_call_to_args_and_display(t_name, tc.get("args"))
                    prepared.append((tc, t_name, args_list, disp_cmd))

                can_parallel = len(prepared) > 1 and all(
                    self._is_parallel_safe_tool(item[1]) for item in prepared
                )

                exec_results: list[tuple[dict, str, str, dict, float]] = []
                if can_parallel:
                    async def _run_one(item):
                        tc_i, t_n, a_l, d_c = item
                        t0 = time.time()
                        r = await asyncio.to_thread(_run_tool_sync, t_n, a_l, d_c)
                        return tc_i, t_n, d_c, r, round(time.time() - t0, 3)

                    exec_results = list(await asyncio.gather(*(_run_one(it) for it in prepared)))
                else:
                    for item in prepared:
                        if self.stop_requested:
                            break
                        tc_i, t_n, a_l, d_c = item
                        t0 = time.time()
                        if t_n in ("run_subagent", "post_team_message"):
                            sub_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

                            def _push_sub_ev(st: dict[str, Any]) -> None:
                                try:
                                    sub_q.put_nowait(dict(st))
                                except Exception:
                                    pass

                            async def _run_async_delegation() -> dict[str, Any]:
                                if t_n == "run_subagent":
                                    from subagents.sam_tools import exec_run_subagent_async
                                    return await exec_run_subagent_async(a_l, status_cb=_push_sub_ev)
                                from subagents.sam_tools import exec_post_team_message_async
                                return await exec_post_team_message_async(a_l, status_cb=_push_sub_ev)

                            sub_task = asyncio.create_task(_run_async_delegation())
                            try:
                                while not sub_task.done() or not sub_q.empty():
                                    if self.stop_requested and not sub_task.done():
                                        sub_task.cancel()
                                        break
                                    try:
                                        st = await asyncio.wait_for(sub_q.get(), timeout=0.1)
                                    except asyncio.TimeoutError:
                                        continue
                                    sh = str(st.get("handle") or (a_l[0] if a_l else "subagent"))
                                    sname = str(st.get("name") or sh)
                                    sstage = str(st.get("stage") or "thinking")
                                    smsg = str(st.get("message") or "").strip()
                                    sthought = str(st.get("thought") or "").strip()
                                    yield {
                                        "type": "status",
                                        "stage": f"subagent_{sstage}",
                                        "data": f"@{sh}: {smsg}" if smsg else f"@{sh} working...",
                                        "message": f"@{sh}: {smsg}" if smsg else f"@{sh} working...",
                                        "thought": sthought,
                                        "subagent_handle": sh,
                                        "subagent_name": sname,
                                        "subagent_model": str(st.get("model") or ""),
                                        "subagent_provider": str(st.get("provider") or ""),
                                        "subagent_turn": int(st.get("turn") or 0),
                                        "subagent_stage": sstage,
                                        "subagent_thought": sthought,
                                        "subagent_thoughts": list(st.get("thoughts") or []),
                                        "subagent_step": st.get("active_step"),
                                        "subagent_steps": list(st.get("steps") or []),
                                        "subagent_elapsed": st.get("elapsed_sec"),
                                    }
                                r = await sub_task
                            except asyncio.CancelledError:
                                r = {"status": "failed", "remarks": "Subagent stopped by Dev.", "result": {}}
                            except Exception as sub_exc:
                                r = {"status": "failed", "remarks": f"Subagent execution error: {sub_exc}", "result": {"error": str(sub_exc)}}
                        else:
                            r = await asyncio.to_thread(_run_tool_sync, t_n, a_l, d_c)
                        exec_results.append((tc_i, t_n, d_c, r, round(time.time() - t0, 3)))

                tool_responses_for_msg: list[dict[str, Any]] = []
                media_attachments_for_msg: list[dict[str, Any]] = []
                for tc_i, t_n, d_c, res, dur in exec_results:
                    if t_n == "activate_toolset":
                        grp = (tc_i.get("args") or {}).get("group", "all")
                        active_toolsets.add(str(grp).strip().lower())
                        mgr._active_toolsets.add(str(grp).strip().lower())

                    is_success = res.get("status") == "success"
                    remarks = res.get("remarks") or ""
                    if is_success and isinstance(res.get("_media_attachment"), dict):
                        media_attachments_for_msg.append(res["_media_attachment"])

                    formatted_out = mgr.record_native_tool_step(
                        tool_name=t_n,
                        tool_cmd=d_c,
                        res=res,
                        user_thought=thought_preview,
                        duration=dur,
                    )

                    # Track repeated failure fingerprints to steer Flash away from loops
                    fp_key = f"{t_n}:{d_c[:120]}"
                    if not is_success:
                        failed_fingerprints[fp_key] = failed_fingerprints.get(fp_key, 0) + 1
                        if failed_fingerprints[fp_key] >= 2:
                            formatted_out += (
                                "\n[SYSTEM GUARD]: This exact command failed twice. Do NOT guess unfamiliar APIs, headers, "
                                "SDK methods, selectors, or error messages — run web `research` for official docs or switch strategy."
                            )

                    tool_responses_for_msg.append({
                        "id": tc_i["id"],
                        "name": t_n,
                        "result": formatted_out,
                    })

                    step_obj: dict[str, Any] = {
                        "step_num": len(accumulated_steps) + 1,
                        "action": f"{t_n}: {thought_preview or d_c[:80]}",
                        "result": remarks if remarks else formatted_out[:300],
                        "timestamp": time.time(),
                        "code": d_c,
                        "command": d_c,
                        "success": is_success,
                        "duration": dur,
                        "stages": [
                            {"stage": "running_command", "label": f"Tool: {t_n}", "timestamp": time.time(), "command": d_c},
                            {"stage": "command_completed", "label": f"Result ({'Success' if is_success else 'Failed'})", "timestamp": time.time(), "stdout": remarks},
                        ],
                    }
                    if t_n in ("run_subagent", "post_team_message") and isinstance(res.get("result"), dict):
                        sub_r = res["result"]
                        step_obj["subagent_trace"] = {
                            "handle": sub_r.get("handle") or "",
                            "name": sub_r.get("name") or sub_r.get("handle") or "Subagent",
                            "model": sub_r.get("model") or "",
                            "provider": sub_r.get("provider") or "",
                            "thoughts": list(sub_r.get("thoughts") or []),
                            "steps": list(sub_r.get("steps") or []),
                            "output_files": list(sub_r.get("output_files") or []),
                        }
                    accumulated_steps.append(step_obj)
                    step_evt: dict[str, Any] = {
                        "type": "step",
                        "step": step_obj,
                        "steps": accumulated_steps,
                        "data": remarks or f"Step {len(accumulated_steps)} finished.",
                    }
                    if isinstance(res.get("timer"), dict):
                        step_evt["timer"] = res["timer"]
                    if isinstance(res.get("alarm"), dict):
                        step_evt["alarm"] = res["alarm"]
                    yield step_evt

                tool_msg: dict[str, Any] = {"role": "tool", "responses": tool_responses_for_msg}
                if media_attachments_for_msg:
                    tool_msg["media_attachments"] = media_attachments_for_msg
                session_messages.append(tool_msg)
                await asyncio.sleep(0.05)
                continue

            # ------------------------------------------------------
            # Case A2: Text-Protocol Fallback Tool Call
            # ------------------------------------------------------
            user_msg, tool_name, tool_cmd = parse_ai_dual_response(ai_raw)
            if user_msg:
                current_status_text = user_msg

            if tool_cmd:
                empty_turn_retries = 0
                live_status = user_msg or f"Executing {tool_name}..."
                yield {
                    "type": "status",
                    "data": live_status,
                    "stage": "running_command",
                    "command": tool_cmd,
                }

                exec_start = time.time()
                exec_res = await asyncio.to_thread(mgr.handle_ai_response, ai_raw, False)
                exec_duration = round(time.time() - exec_start, 3)

                is_success = exec_res.get("status") == "success"
                remarks = exec_res.get("remarks") or ""
                result_val = exec_res.get("result")

                session_messages.append({"role": "model", "text": ai_raw})
                collapse_hot_media_messages(session_messages)
                out_preview = mgr._format_tool_result_text(tool_name or "", exec_res)
                if not is_success:
                    out_preview = f"ERROR: {remarks}\n{out_preview}".strip()
                session_messages.append({
                    "role": "user",
                    "text": f"[Tool Output `{tool_name}` ({'SUCCESS' if is_success else 'FAILED'})]:\n{out_preview}",
                })

                step_obj = {
                    "step_num": len(accumulated_steps) + 1,
                    "action": f"{tool_name}: {user_msg}",
                    "result": remarks if remarks else (str(result_val)[:300] if result_val else "Executed successfully"),
                    "timestamp": time.time(),
                    "code": tool_cmd,
                    "command": tool_cmd,
                    "success": is_success,
                    "duration": exec_duration,
                    "stages": [
                        {"stage": "running_command", "label": f"Tool: {tool_name}", "timestamp": time.time(), "command": tool_cmd},
                        {"stage": "command_completed", "label": f"Result ({'Success' if is_success else 'Failed'})", "timestamp": time.time(), "stdout": remarks},
                    ],
                }
                accumulated_steps.append(step_obj)
                step_evt_txt: dict[str, Any] = {
                    "type": "step",
                    "step": step_obj,
                    "steps": accumulated_steps,
                    "data": remarks or f"Step {len(accumulated_steps)} finished.",
                }
                if isinstance(exec_res.get("timer"), dict):
                    step_evt_txt["timer"] = exec_res["timer"]
                if isinstance(exec_res.get("alarm"), dict):
                    step_evt_txt["alarm"] = exec_res["alarm"]
                yield step_evt_txt
                await asyncio.sleep(0.05)
                continue

            # ------------------------------------------------------
            # Case A3: Empty / Malformed Model Turn Guard
            # ------------------------------------------------------
            if not ai_raw.strip():
                finish_reason = str(turn_res.get("finish_reason") or "").upper()
                if empty_turn_retries < 2 and turn_count < 25:
                    empty_turn_retries += 1
                    yield {
                        "type": "status",
                        "data": f"Model returned empty output ({finish_reason or 'EMPTY'}) — retrying step...",
                        "turn": turn_count,
                    }
                    session_messages.append({
                        "role": "user",
                        "text": (
                            f"[SYSTEM RECOVERY]: Your previous model turn returned an empty response "
                            f"(finish_reason={finish_reason or 'EMPTY'}). Continue the task directly: either invoke the next "
                            f"required tool with clean structured parameters (e.g. `create_or_update_node_addon` or `generate_api_nodes`) "
                            f"or write an honest, explicit final answer stating only what was actually executed and verified."
                        ),
                    })
                    await asyncio.sleep(0.1)
                    continue
                ai_raw = (
                    f"Model returned empty output after retries (finish_reason={finish_reason or 'EMPTY'}). "
                    f"Completed {len(accumulated_steps)} prior step(s), and no final step was executed."
                )

            # ------------------------------------------------------
            # Case B: Final Response (NO Tool Call)
            # ------------------------------------------------------
            collapse_hot_media_messages(session_messages, force_all=True)
            final_res = mgr.handle_ai_response(ai_raw, is_manual=False)
            candidate_text = final_res.get("user_message") or user_msg or ai_raw
            final_answer = candidate_text

            if len(accumulated_steps) > 0:
                is_premature, guidance = check_premature_action_completion(
                    user_text=user_text,
                    candidate_text=candidate_text,
                    steps=accumulated_steps,
                )
                if is_premature and turn_count < 15:
                    yield {
                        "type": "status",
                        "data": "Action verification: completing remaining required steps...",
                        "turn": turn_count,
                    }
                    session_messages.append({"role": "model", "text": ai_raw})
                    collapse_hot_media_messages(session_messages)
                    session_messages.append({"role": "user", "text": guidance})
                    await asyncio.sleep(0.1)
                    continue

            if len(accumulated_steps) == 0:
                final_answer = clean_user_message_syntax(candidate_text)
                mgr.save_final_response(final_answer)
            else:
                cleaned_candidate = clean_user_message_syntax(candidate_text)
                needs_synthesis = is_transitional_or_incomplete_response(
                    cleaned_candidate, has_steps=len(accumulated_steps) > 0
                )
                if needs_synthesis and hasattr(mgr, "generate_final_response"):
                    yield {
                        "type": "status",
                        "data": "Synthesizing comprehensive final answer from context...",
                        "turn": turn_count,
                    }
                    try:
                        synth_answer = await asyncio.wait_for(
                            mgr.generate_final_response(self._gemini), timeout=40.0
                        )
                        if synth_answer and len(synth_answer.strip()) > 30 and "didn't include a specific request" not in synth_answer:
                            final_answer = synth_answer.strip()
                        else:
                            final_answer = cleaned_candidate
                    except Exception as synth_err:
                        logger.warning(f"[Orchestrator] Final synthesis error: {synth_err}")
                        final_answer = cleaned_candidate
                else:
                    final_answer = cleaned_candidate

                mgr.save_final_response(final_answer)

            final_answer = clean_user_message_syntax(final_answer)
            if not (final_answer or "").strip() and accumulated_steps:
                step_lines = [
                    f"- {s.get('action', 'Step')} ({'ok' if s.get('success', True) else 'failed'}): {str(s.get('result') or '')[:220]}"
                    for s in accumulated_steps[-6:]
                ]
                final_answer = "Completed execution:\n\n" + "\n".join(step_lines)
            mgr.compact_active_context_now()

            try:
                from core.system_logs import record_system_log
                record_system_log(
                    category="chat",
                    source="main_sam",
                    title=f"Chat: {user_text[:110]}",
                    level="success",
                    status="completed",
                    details={
                        "prompt": user_text[:800],
                        "response_preview": (final_answer or "")[:1200],
                        "provider": self._gemini.provider,
                        "model": self._gemini.model,
                        "turns": turn_count,
                        "steps_count": len(accumulated_steps),
                        "tools": [str(s.get("command") or s.get("action") or "")[:80] for s in accumulated_steps[:15]],
                    },
                )
            except Exception:
                pass

            # HippoGraph memorization is deferred until the user leaves this chat thread

            yield {
                "type": "chunk",
                "data": final_answer,
                "text": final_answer,
                "content": final_answer,
                "provider": self._gemini.provider,
                "model": self._gemini.model,
                "key_id": getattr(self._gemini, "_active_key_id", ""),
                "key_label": getattr(self._gemini, "_active_key_label", ""),
            }
            yield {
                "type": "complete",
                "data": final_answer,
                "text": final_answer,
                "content": final_answer,
                "steps": accumulated_steps,
                "provider": self._gemini.provider,
                "model": self._gemini.model,
                "key_id": getattr(self._gemini, "_active_key_id", ""),
                "key_label": getattr(self._gemini, "_active_key_label", ""),
                "done": True,
            }
            return

        # Loop ended via stop_requested
        mgr.compact_active_context_now()

        if not final_answer:
            if len(accumulated_steps) > 0 and hasattr(mgr, "generate_final_response"):
                yield {
                    "type": "status",
                    "data": "Synthesizing final progress report from context...",
                    "turn": turn_count,
                }
                try:
                    synth_answer = await asyncio.wait_for(
                        mgr.generate_final_response(self._gemini), timeout=40.0
                    )
                    if synth_answer and len(synth_answer.strip()) > 30 and "didn't include a specific request" not in synth_answer:
                        final_answer = synth_answer.strip()
                        mgr.save_final_response(final_answer)
                except Exception as synth_err:
                    logger.warning(f"[Orchestrator] Final synthesis error: {synth_err}")

            if not final_answer:
                final_answer = (
                    f"Task execution ended after {turn_count} step(s).\n\n"
                    f"Completed {len(accumulated_steps)} action(s). Please inspect the execution log above."
                )

            final_answer = clean_user_message_syntax(final_answer)
            yield {"type": "chunk", "data": final_answer, "text": final_answer, "content": final_answer}
            yield {
                "type": "complete",
                "data": final_answer,
                "text": final_answer,
                "content": final_answer,
                "steps": accumulated_steps,
                "done": True,
            }
    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------
    def _clean_code_block(self, text: str) -> str:
        """Extract code from markdown fences and strip any accidentally included prompt directives."""
        code = ""
        if "```python" in text:
            code = text.split("```python")[1].split("```")[0].strip()
        elif "```" in text:
            code = text.split("```")[1].split("```")[0].strip()
        if not code:
            return ""
        # Strip ===AGENT_BRAIN=== or ===NEXT_PROMPT=== if accidentally included inside code block
        if "===AGENT_BRAIN===" in code:
            code = code.split("===AGENT_BRAIN===")[0].strip()
        if "===NEXT_PROMPT===" in code:
            code = code.split("===NEXT_PROMPT===")[0].strip()
        return code

    def _extract_next_prompt(self, text: str) -> str:
        """Extract ===NEXT_PROMPT=== ... ===END_NEXT_PROMPT=== block."""
        match = re.search(r"===NEXT_PROMPT===\s*(.*?)\s*===END_NEXT_PROMPT===", text, re.DOTALL)
        if match:
            return match.group(1).strip()
        # Fallback if closing tag was omitted
        match_open = re.search(r"===NEXT_PROMPT===\s*(.*)", text, re.DOTALL)
        if match_open:
            return match_open.group(1).strip()
        return ""

    async def _query_episodic(self, message: str) -> list[dict]:
        return self._episodic.recall(message, top_k=4)

    async def _query_procedural(self, message: str) -> list[dict]:
        return self._procedural.query(message, top_k=5)

    @staticmethod
    def _resolve_subagent_mentions(user_text: str, active_toolsets: set[str]) -> str:
        """Resolve tagged @subagent handles into structured run_subagent delegation hints."""
        if not user_text or "@" not in user_text:
            return ""
        try:
            from subagents.models import normalize_handle
            from subagents.registry import get_subagent_registry

            raw_tokens = re.findall(r"(?:^|[\s(\[\"',])@([a-zA-Z0-9_-]{2,40})", user_text)
            if not raw_tokens:
                return ""
            reg = get_subagent_registry()
            seen: set[str] = set()
            lines: list[str] = []
            for raw_tok in raw_tokens:
                norm = normalize_handle(raw_tok)
                if not norm or norm == "sam" or norm in seen:
                    continue
                sub = reg.get_subagent(norm)
                if not sub:
                    continue
                seen.add(norm)
                if getattr(sub.execution_policy, "uses_chrome", False):
                    active_toolsets.add("browser")
                nodes_str = ", ".join(sub.allowed_nodes[:8]) if sub.allowed_nodes else "none"
                tools_str = ", ".join(sub.allowed_tools[:8]) if sub.allowed_tools else "built-in"
                lines.append(
                    f"- @{sub.handle} -> name={sub.name} | status={sub.status} | "
                    f"role={sub.role or 'Specialist subagent'} | nodes=[{nodes_str}] | tools=[{tools_str}]"
                )
            if not lines:
                return ""
            return (
                "[SUBAGENT MENTION RESOLVED — delegate directly via run_subagent "
                "(pass any referenced file paths in input_files_json)]:\n"
                + "\n".join(lines)
            )
        except Exception:
            return ""

    @staticmethod
    def _resolve_tool_group_mentions(user_text: str, active_toolsets: set[str]) -> str:
        """Resolve tagged @tool_group / @node_group mentions to import all tools/nodes in that group at once."""
        if not user_text or "@" not in user_text:
            return ""
        try:
            from core.tool_registry import TOOL_DEFINITIONS

            raw_tokens = re.findall(r"(?:^|[\s(\[\"',])@([a-zA-Z0-9_-]{2,64})", user_text)
            if not raw_tokens:
                return ""

            def _slug(s: str) -> str:
                return re.sub(r"[^a-z0-9_-]", "", re.sub(r"\s+", "_", str(s or "").strip().lower()))

            builtin_by_slug: dict[str, tuple[str, list[str]]] = {}
            for td in TOOL_DEFINITIONS:
                grp = str(td.get("group") or "core").strip()
                nm = str(td.get("name") or "").strip()
                if grp and nm:
                    sk = _slug(grp)
                    if sk not in builtin_by_slug:
                        builtin_by_slug[sk] = (grp, [])
                    builtin_by_slug[sk][1].append(nm)

            nodes_by_slug: dict[str, tuple[str, list[dict]]] = {}
            try:
                from automations.addon_registry import get_addon_registry
                for n in get_addon_registry().list_nodes():
                    m = n.get("manifest") or {}
                    grp = str(m.get("category") or m.get("group") or "custom").strip()
                    if grp:
                        sk = _slug(grp)
                        if sk not in nodes_by_slug:
                            nodes_by_slug[sk] = (grp, [])
                        nodes_by_slug[sk][1].append(n)
            except Exception:
                pass

            seen_slugs: set[str] = set()
            sections: list[str] = []

            for raw_tok in raw_tokens:
                sk = _slug(raw_tok)
                if not sk or sk == "sam" or sk in seen_slugs:
                    continue
                matched_any = False

                if sk in builtin_by_slug:
                    grp_name, tool_names = builtin_by_slug[sk]
                    active_toolsets.add(grp_name)
                    sections.append(
                        f"[TOOL GROUP IMPORTED: @{raw_tok} ({grp_name} — {len(tool_names)} built-in tools enabled natively)]: "
                        + ", ".join(tool_names)
                    )
                    matched_any = True

                if sk in nodes_by_slug:
                    grp_name, node_entries = nodes_by_slug[sk]
                    active_toolsets.add("automations")
                    node_lines: list[str] = []
                    for n in node_entries:
                        m = n.get("manifest") or {}
                        nkind = str(n.get("kind") or m.get("kind") or "").strip()
                        desc = str(m.get("description") or "")[:120].replace("\n", " ").strip()
                        fields = m.get("fields") or []
                        field_names: list[str] = []
                        for f in fields[:10]:
                            if isinstance(f, dict) and f.get("name"):
                                req_mark = "*" if f.get("required") else ""
                                field_names.append(f"{f['name']}{req_mark}")
                        inputs_txt = ", ".join(field_names) if field_names else "none"
                        node_lines.append(f"- {nkind} | inputs=({inputs_txt}) | {desc}")
                    sections.append(
                        f"[NODE GROUP IMPORTED: @{raw_tok} ({grp_name} — {len(node_entries)} nodes, call via run_node_tool [kind, json_config])]:\n"
                        + "\n".join(node_lines)
                    )
                    matched_any = True

                if matched_any:
                    seen_slugs.add(sk)

            return "\n\n".join(sections)
        except Exception:
            return ""

    @staticmethod
    def _format_procedural(results: list[dict]) -> str:
        if not results:
            return "(No known procedures)"
        lines = [
            f"- App={r.get('target_app', '?')} | Control={r.get('accessibility_name', '?')} ({r.get('control_type', '?')}) | Successes={r.get('success_count', 0)}"
            for r in results
        ]
        return "• Procedural Recalls:\n" + "\n".join(lines)
