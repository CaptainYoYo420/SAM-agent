from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

from automations.ai_nodes import normalize_helpdesk_ticket_input

logger = logging.getLogger("automations.decision")


class LayaLocalEngine:
    """
    In-process System 1 Non-Autoregressive Decision Engine using `convaiinnovations/laya`
    (~421M ModernBERT-large single checkpoint, running directly inside sam-os with zero Ollama).
    Falls back cleanly to sub-millisecond semantic/keyword option scoring when offline or skipped.
    """

    _instance: Optional["LayaLocalEngine"] = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self._agent = None
        self._vega_agent = None
        self._init_lock = threading.Lock()
        self._load_error: Optional[str] = None
        self._reasoning_load_error: Optional[str] = None
        self._mode = "uninitialized"

    @classmethod
    def get_instance(cls) -> "LayaLocalEngine":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def ensure_loaded(self, preload_weights: bool = True, reasoning: bool = False) -> str:
        if reasoning:
            if self._vega_agent is not None:
                return "laya_reasoning"
            if not preload_weights or os.environ.get("SAM_LAYA_SKIP_DOWNLOAD") == "1":
                return self.ensure_loaded(preload_weights=False, reasoning=False)
            with self._init_lock:
                if self._vega_agent is not None:
                    return "laya_reasoning"
                try:
                    try:
                        import torch
                        torch.set_grad_enabled(False)
                    except Exception:
                        pass

                    from laya import Agent
                    # Laya Reasoning Mode uses VegaAgent (Qwen3.5-0.8B reader + conformal set + route verification, 73k ctx)
                    self._vega_agent = Agent(vegaml=True)
                    self._reasoning_load_error = None
                    logger.info("In-process Laya Vega Reasoning Model (vegaml=True) loaded successfully.")
                    return "laya_reasoning"
                except Exception as e:
                    self._reasoning_load_error = str(e)
                    logger.warning(f"Laya Vega Reasoning unavailable ({e}); falling back to standard Laya.")
                    # Fall through to standard Laya 421M checkpoint

        if self._agent is not None:
            return "laya_native"
        if not preload_weights or os.environ.get("SAM_LAYA_SKIP_DOWNLOAD") == "1":
            self._mode = "laya_fast_semantic"
            return "laya_fast_semantic"

        with self._init_lock:
            if self._agent is not None:
                return "laya_native"
            try:
                try:
                    import torch
                    torch.set_grad_enabled(False)
                except Exception:
                    pass

                from laya import Agent
                # Load ONLY the single ~421M English ModernBERT-large Laya checkpoint (without Vega reasoning)
                self._agent = Agent("convaiinnovations/laya", vegaml=False)
                self._mode = "laya_native"
                self._load_error = None
                logger.info("In-process Laya ~421M Decision Model (fast, without reasoning) loaded successfully.")
            except Exception as e:
                self._load_error = str(e)
                self._mode = "laya_fast_semantic"
                logger.warning(f"Laya neural weights unavailable ({e}); using fast semantic classifier.")
        return self._mode

    def status(self) -> Dict[str, Any]:
        return {
            "loaded": self._agent is not None,
            "reasoning_loaded": self._vega_agent is not None,
            "mode": self._mode,
            "model_id": "convaiinnovations/laya (421M)" + (" + Vega Reasoning (0.8B)" if self._vega_agent else ""),
            "error": self._load_error,
            "reasoning_error": self._reasoning_load_error,
        }

    def choose_option(
        self,
        question: str,
        data_text: str,
        options: List[Dict[str, Any]],
        use_neural: bool = True,
        reasoning: bool = False,
        reference_context: str = "",
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        if not options:
            return {
                "selected_id": "out",
                "selected_label": "Default",
                "confidence": 1.0,
                "engine": "laya_fast_semantic",
                "reasoning": "No branches defined.",
                "duration_ms": 0.0,
            }

        criteria: Dict[str, str] = {}
        opt_by_id: Dict[str, Dict[str, Any]] = {}
        for idx, opt in enumerate(options):
            oid = str(opt.get("id") or f"opt_{idx}").strip()
            label = str(opt.get("label") or oid).strip()
            desc = str(opt.get("description") or "").strip()
            opt_by_id[oid] = {"id": oid, "label": label, "description": desc}
            if desc and desc.lower() != label.lower():
                criteria[oid] = f"{label}: {desc}"
            else:
                criteria[oid] = label

        engine_used = self.ensure_loaded(preload_weights=use_neural, reasoning=bool(reasoning))
        base_state = normalize_helpdesk_ticket_input((data_text or "").strip(), explicit_query=question).strip() or "(Empty input)"
        if reference_context and reference_context.strip():
            state_str = f"REFERENCE CONTEXT:\n{reference_context.strip()}\n\nINPUT DATA:\n{base_state}"
        else:
            state_str = base_state

        # 0. Laya Vega Reasoning Mode (0.8B universal reader + conformal set + route verification, 73k ctx)
        if engine_used == "laya_reasoning" and self._vega_agent is not None:
            try:
                questions_spec = {
                    "route": {
                        "type": "choice",
                        "instructions": question or "Select the best matching option for this data.",
                        "criteria": criteria,
                    }
                }
                res = self._vega_agent.predict(state_str, questions_spec)
                ans = (res.get("answers") or {}).get("route") or {}
                chosen_id = str(ans.get("choice") or next(iter(opt_by_id)))
                if chosen_id not in opt_by_id:
                    for oid, meta in opt_by_id.items():
                        if meta["label"].lower() == chosen_id.lower():
                            chosen_id = oid
                            break
                    else:
                        chosen_id = next(iter(opt_by_id))

                conf = float(ans.get("answer_confidence") or ans.get("confidence") or 0.90)
                route_flag = str(ans.get("route") or "auto")
                pset = ans.get("prediction_set")
                set_note = f", set={pset}" if pset else ""
                return {
                    "selected_id": chosen_id,
                    "selected_label": opt_by_id[chosen_id]["label"],
                    "confidence": round(conf, 4),
                    "engine": "laya_reasoning",
                    "reasoning": (
                        f"Laya Reasoning (Vega 0.8B) selected '{opt_by_id[chosen_id]['label']}' "
                        f"(confidence={round(conf, 3)}, route={route_flag}{set_note})."
                    ),
                    "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                }
            except Exception as e:
                logger.warning(f"Laya Vega Reasoning predict failed ({e}); falling back to standard Laya.")
                if self._agent is not None:
                    engine_used = "laya_native"

        # 1. True Laya ~421M ModernBERT-Large forward pass (~33-150ms)
        if engine_used == "laya_native" and self._agent is not None:
            try:
                questions_spec = {
                    "route": {
                        "type": "choice",
                        "instructions": question or "Select the best matching option for this data.",
                        "criteria": criteria,
                    }
                }
                res = self._agent.predict(state_str, questions_spec)
                ans = (res.get("answers") or {}).get("route") or {}
                chosen_id = str(ans.get("choice") or next(iter(opt_by_id)))
                if chosen_id not in opt_by_id:
                    # Match by label if model returned label text
                    for oid, meta in opt_by_id.items():
                        if meta["label"].lower() == chosen_id.lower():
                            chosen_id = oid
                            break
                    else:
                        chosen_id = next(iter(opt_by_id))

                conf = float(ans.get("confidence", 0.90))
                return {
                    "selected_id": chosen_id,
                    "selected_label": opt_by_id[chosen_id]["label"],
                    "confidence": round(conf, 4),
                    "engine": "laya_native",
                    "reasoning": f"Laya (421M) selected '{opt_by_id[chosen_id]['label']}' (confidence={round(conf, 3)}).",
                    "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                }
            except Exception as e:
                logger.warning(f"Laya native predict failed ({e}); falling back to semantic scorer.")

        # 2. Ultra-fast deterministic semantic token overlap fallback (< 1ms)
        state_low = state_str.lower()
        q_low = (question or "").lower()
        best_id = next(iter(opt_by_id))
        best_score = -1.0

        for oid, meta in opt_by_id.items():
            label_low = meta["label"].lower()
            desc_low = meta["description"].lower()
            tokens = {
                w for w in re.findall(r"[a-z0-9_]+", f"{label_low} {desc_low}") if len(w) >= 2
            }
            score = 0.0
            if label_low and label_low in state_low:
                score += 40.0
            for tok in tokens:
                if tok in state_low:
                    score += 10.0
                if tok in q_low:
                    score += 2.0
            if score > best_score:
                best_score = score
                best_id = oid

        conf = min(0.95, 0.55 + (best_score * 0.01)) if best_score > 0 else 0.50
        return {
            "selected_id": best_id,
            "selected_label": opt_by_id[best_id]["label"],
            "confidence": round(conf, 3),
            "engine": "laya_fast_semantic",
            "reasoning": f"Selected '{opt_by_id[best_id]['label']}' via Laya fast classifier.",
            "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }


async def run_decision_node(
    model_choice: str,
    question: str,
    data_input: str,
    options: List[Dict[str, Any]],
    reference_context: str = "",
    gemini_client: Any = None,
    use_neural_laya: bool = True,
    local_decision_model: str = "",
    laya_reasoning: bool = False,
) -> Dict[str, Any]:
    """
    Evaluate a Decision Node across multiple dynamic output branches using:
    - 'laya': In-process Laya ~421M System 1 Decision Model (or Laya Vega Reasoning when laya_reasoning=True)
    - 'local_gguf_decision': Embedded llama.cpp GGUF Decision Model from Hugging Face
    - 'gemini_decision_1': Cloud LLM decision pass with Reference Context Memory
    """
    if not options:
        return {
            "selected_id": "out",
            "selected_label": "Next",
            "confidence": 1.0,
            "engine": model_choice,
            "reasoning": "No branch options defined.",
        }

    clean_data_input = normalize_helpdesk_ticket_input(data_input, explicit_query=question)

    choice = (model_choice or "laya").lower().strip()
    if choice in ("local_gguf_decision", "local_gguf", "local_decision"):
        from core.local_gguf_engine import get_local_gguf_engine

        engine = get_local_gguf_engine()
        return await engine.choose_decision_option(
            question=question,
            data_text=clean_data_input,
            options=options,
            reference_context=reference_context,
            model_id=local_decision_model,
        )

    if choice == "laya":
        engine = LayaLocalEngine.get_instance()
        return engine.choose_option(
            question=question,
            data_text=clean_data_input,
            options=options,
            use_neural=use_neural_laya,
            reasoning=bool(laya_reasoning),
            reference_context=reference_context,
        )

    # Heavy Gemini Decision 1 model (supports extra reference_context memory field)
    if gemini_client is None:
        from core.gemini_client import GeminiClient
        gemini_client = GeminiClient()

    opt_lines = []
    opt_map: Dict[str, Dict[str, Any]] = {}
    for idx, opt in enumerate(options):
        oid = str(opt.get("id") or f"opt_{idx}").strip()
        label = str(opt.get("label") or oid).strip()
        desc = str(opt.get("description") or "").strip()
        opt_map[oid] = {"id": oid, "label": label, "description": desc}
        opt_lines.append(f'- option_id="{oid}" | label="{label}"' + (f' | criteria="{desc}"' if desc else ""))

    ctx_block = f"\nREFERENCE CONTEXT MEMORY:\n{reference_context.strip()}\n" if reference_context.strip() else ""
    prompt = (
        f"You are Gemini Decision 1 — a precise workflow routing decision engine.\n"
        f"{ctx_block}\n"
        f"QUESTION TO DECIDE:\n{question.strip()}\n\n"
        f"INPUT DATA TO EVALUATE:\n{clean_data_input.strip() or '(empty)'}\n\n"
        f"AVAILABLE OUTPUT BRANCHES:\n" + "\n".join(opt_lines) + "\n\n"
        "Respond with ONLY valid JSON matching:\n"
        '{"selected_option_id": "<exact option_id from list>", "confidence": 0.95, "reasoning": "brief justification"}'
    )

    raw = await gemini_client.generate(
        prompt,
        system_instruction="Return strictly a single JSON object selecting exactly one option_id.",
        thinking_budget=512,
    )

    chosen_id = next(iter(opt_map))
    reasoning = ""
    confidence = 0.85

    try:
        cleaned = str(raw or "").strip()
        if "```json" in cleaned:
            cleaned = cleaned.split("```json")[1].split("```")[0].strip()
        elif "```" in cleaned:
            cleaned = cleaned.split("```")[1].split("```")[0].strip()
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        parsed = json.loads(m.group(0) if m else cleaned)
        cand_id = str(parsed.get("selected_option_id") or "").strip()
        if cand_id in opt_map:
            chosen_id = cand_id
        else:
            for oid, meta in opt_map.items():
                if meta["label"].lower() == cand_id.lower():
                    chosen_id = oid
                    break
        confidence = float(parsed.get("confidence", 0.9))
        reasoning = str(parsed.get("reasoning") or "").strip()
    except Exception:
        # Fallback match in plain text output
        low_raw = str(raw or "").lower()
        for oid, meta in opt_map.items():
            if oid.lower() in low_raw or meta["label"].lower() in low_raw:
                chosen_id = oid
                break
        reasoning = str(raw or "")[:240]

    return {
        "selected_id": chosen_id,
        "selected_label": opt_map[chosen_id]["label"],
        "confidence": round(confidence, 4),
        "engine": "gemini_decision_1",
        "reasoning": reasoning or f"Selected '{opt_map[chosen_id]['label']}'.",
    }
