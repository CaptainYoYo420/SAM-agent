"""
Toolcall Hippograph Memory for SAM-OS.
Stores exclusively one-by-one tool invocations associated with user tasks/intents.
Does NOT store conversational chat history.
Enables SAM to recall prior working selectors, step sequences, and previously faced errors
for similar tasks without guessing.

Note:
If SAM used `toolscript_run`, that execution is NOT stored in this memory.
Only one-by-one tool workflows are indexed.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import networkx as nx
except ImportError:
    nx = None

logger = logging.getLogger("ToolcallMemory")

STOP_WORDS = {
    "a", "an", "the", "and", "or", "in", "on", "at", "to", "for", "with",
    "by", "of", "from", "up", "about", "into", "over", "after", "is", "am",
    "are", "was", "were", "be", "been", "being", "have", "has", "had", "do",
    "does", "did", "can", "could", "should", "would", "will", "shall", "me",
    "you", "he", "she", "it", "we", "they", "i", "my", "your", "his", "her",
    "our", "their", "this", "that", "these", "those", "please", "sam", "hey"
}


def tokenize_intent(text: str) -> List[str]:
    """Extracts informative keywords from user instructions for intent matching."""
    cleaned = re.sub(r"[^a-zA-Z0-9_\-\.]", " ", text.lower())
    tokens = [t for t in cleaned.split() if len(t) >= 2 and t not in STOP_WORDS]
    return tokens


class ToolcallMemory:
    """Hippograph memory dedicated strictly to task-oriented tool calls."""

    def __init__(self, db_dir: Optional[str] = None) -> None:
        self._dir = Path(db_dir) if db_dir else Path.home() / ".sam"
        self._dir.mkdir(parents=True, exist_ok=True)
        self._db_path = self._dir / "toolcall_memory.db"

        self._graph = nx.DiGraph() if nx is not None else None
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._create_tables()
        if self._graph is not None:
            self._load_from_db()

    def _create_tables(self) -> None:
        cur = self._conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS task_episodes (
                id              TEXT PRIMARY KEY,
                timestamp       REAL NOT NULL,
                user_message    TEXT NOT NULL,
                toolcalls_json  TEXT NOT NULL,
                keywords_json   TEXT NOT NULL,
                tool_count      INTEGER NOT NULL,
                success_count   INTEGER NOT NULL,
                failure_count   INTEGER NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS graph_edges (
                source_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                relation  TEXT NOT NULL,
                weight    REAL NOT NULL DEFAULT 1.0,
                PRIMARY KEY (source_id, target_id, relation)
            )
            """
        )
        self._conn.commit()

    def _load_from_db(self) -> None:
        """Hydrates the in-memory NetworkX DiGraph from SQLite."""
        self._graph.clear()
        cur = self._conn.cursor()

        # 1. Load task nodes
        cur.execute("SELECT id, user_message, timestamp, keywords_json FROM task_episodes")
        for row in cur.fetchall():
            self._graph.add_node(
                row["id"],
                kind="task",
                user_message=row["user_message"],
                timestamp=row["timestamp"],
            )
            try:
                kw_list = json.loads(row["keywords_json"])
                for kw in kw_list:
                    kw_id = f"kw:{kw}"
                    if kw_id not in self._graph:
                        self._graph.add_node(kw_id, kind="keyword", label=kw)
                    self._graph.add_edge(kw_id, row["id"], relation="matches", weight=1.0)
            except Exception:
                pass

        # 2. Load edges
        cur.execute("SELECT source_id, target_id, relation, weight FROM graph_edges")
        for row in cur.fetchall():
            self._graph.add_edge(
                row["source_id"],
                row["target_id"],
                relation=row["relation"],
                weight=row["weight"],
            )

    def should_store_task(self, toolcalls: List[Dict[str, Any]]) -> bool:
        """
        Validates whether this execution qualifies to be stored in Toolcall Memory:
        1. Must contain at least one tool call.
        2. Must NOT contain `toolscript_run` (only one-by-one tool calls are stored).
        """
        if not toolcalls:
            return False

        for tc in toolcalls:
            tool_name = str(tc.get("tool", "")).lower().strip().replace(" ", "_")
            cmd = str(tc.get("command", "")).lower().strip()
            if tool_name in ("toolscript_run", "script_run") or cmd.startswith("toolscript_run"):
                logger.info("Skipping toolcall memory save: task executed via toolscript_run.")
                return False

        return True

    def record_task_toolcalls(
        self, user_message: str, toolcalls: List[Dict[str, Any]]
    ) -> Optional[str]:
        """
        Stores user task message and its sequence of one-by-one toolcalls into SQLite & Graph.
        """
        clean_msg = user_message.strip()
        if not clean_msg:
            return None

        if not self.should_store_task(toolcalls):
            return None

        episode_id = str(uuid.uuid4())
        now = time.time()
        keywords = list(dict.fromkeys(tokenize_intent(clean_msg)))

        # Clean toolcall records to store key information
        sanitized_calls = []
        successes = 0
        failures = 0

        for idx, tc in enumerate(toolcalls, start=1):
            status = str(tc.get("status", "success")).lower()
            if status == "success":
                successes += 1
            else:
                failures += 1

            output_snippet = str(tc.get("output", tc.get("remarks", "")))
            if len(output_snippet) > 800:
                output_snippet = output_snippet[:800] + "... [truncated]"

            sanitized_calls.append({
                "step": idx,
                "tool": tc.get("tool", "unknown"),
                "command": tc.get("command", ""),
                "status": status,
                "remarks": tc.get("remarks", ""),
                "output": output_snippet,
                "duration_sec": tc.get("duration_sec", 0),
                "timestamp": tc.get("timestamp", ""),
            })

        toolcalls_json = json.dumps(sanitized_calls, ensure_ascii=False)
        keywords_json = json.dumps(keywords, ensure_ascii=False)

        cur = self._conn.cursor()
        cur.execute(
            """
            INSERT INTO task_episodes
            (id, timestamp, user_message, toolcalls_json, keywords_json, tool_count, success_count, failure_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                episode_id,
                now,
                clean_msg,
                toolcalls_json,
                keywords_json,
                len(sanitized_calls),
                successes,
                failures,
            ),
        )

        # Update in-memory graph
        if self._graph is not None:
            self._graph.add_node(
                episode_id,
                kind="task",
                user_message=clean_msg,
                timestamp=now,
            )

            for kw in keywords:
                kw_id = f"kw:{kw}"
                if kw_id not in self._graph:
                    self._graph.add_node(kw_id, kind="keyword", label=kw)
                self._graph.add_edge(kw_id, episode_id, relation="matches", weight=1.0)
                cur.execute(
                    """
                    INSERT OR REPLACE INTO graph_edges (source_id, target_id, relation, weight)
                    VALUES (?, ?, 'matches', 1.0)
                    """,
                    (kw_id, episode_id),
                )

        self._conn.commit()
        logger.info(
            f"Stored {len(sanitized_calls)} toolcalls for task '{clean_msg[:40]}' in toolcall memory ({episode_id})."
        )
        return episode_id

    def find_matching_task(
        self, query: str, min_score: float = 0.25
    ) -> Optional[Dict[str, Any]]:
        """
        Finds the highest-matching previous task in toolcall memory for the given query.
        Returns the task episode with full toolcalls, or None if no match meets min_score.
        """
        clean_q = query.strip()
        if not clean_q:
            return None

        q_tokens = set(tokenize_intent(clean_q))
        if not q_tokens:
            return None

        cur = self._conn.cursor()
        cur.execute(
            """
            SELECT id, timestamp, user_message, toolcalls_json, keywords_json,
                   tool_count, success_count, failure_count
            FROM task_episodes
            ORDER BY timestamp DESC
            """
        )
        rows = cur.fetchall()
        if not rows:
            return None

        best_score = 0.0
        best_row = None

        for row in rows:
            task_msg = row["user_message"].lower()
            try:
                task_kws = set(json.loads(row["keywords_json"]))
            except Exception:
                task_kws = set(tokenize_intent(task_msg))

            # 1. Jaccard similarity of keywords
            intersection = q_tokens.intersection(task_kws)
            union = q_tokens.union(task_kws)
            jaccard = len(intersection) / len(union) if union else 0.0

            # 2. Overlap coefficient (handles queries of differing lengths)
            min_len = min(len(q_tokens), len(task_kws)) if q_tokens and task_kws else 1
            overlap = len(intersection) / min_len

            # 3. Substring match bonus
            sub_bonus = 0.3 if clean_q.lower() in task_msg or task_msg in clean_q.lower() else 0.0

            total_score = (0.5 * jaccard) + (0.5 * overlap) + sub_bonus

            # PageRank spreading activation if graph is populated
            if self._graph is not None and any(f"kw:{k}" in self._graph for k in q_tokens) and row["id"] in self._graph:
                total_score += 0.15

            if total_score > best_score:
                best_score = total_score
                best_row = row

        if best_row and best_score >= min_score:
            try:
                toolcalls = json.loads(best_row["toolcalls_json"])
            except Exception:
                toolcalls = []

            return {
                "id": best_row["id"],
                "matched_task": best_row["user_message"],
                "timestamp": best_row["timestamp"],
                "score": round(best_score, 3),
                "tool_count": best_row["tool_count"],
                "success_count": best_row["success_count"],
                "failure_count": best_row["failure_count"],
                "toolcalls": toolcalls,
            }

        return None

    def format_matched_toolcalls_for_context(self, matched_task: Optional[Dict[str, Any]]) -> str:
        """
        Formats the retrieved task toolcalls for injection into `context.md` under:
        '## privious toolcalls for the same task'
        """
        if not matched_task or not matched_task.get("toolcalls"):
            return "(No prior one-by-one toolcalls found for this specific task)"

        lines = [
            f"Matched Previous Task: \"{matched_task['matched_task']}\" (Match Confidence: {matched_task.get('score', 0):.2f})",
            f"Total Prior Invocations: {matched_task.get('tool_count', 0)} ({matched_task.get('success_count', 0)} succeeded, {matched_task.get('failure_count', 0)} failed)",
            "Review the exact selectors, verified parameters, and past errors below to build an accurate script without guessing:\n",
        ]

        for tc in matched_task.get("toolcalls", []):
            step_num = tc.get("step", 1)
            status_tag = f"[{str(tc.get('status', 'SUCCESS')).upper()}]"
            tool_name = tc.get("tool", "")
            cmd = tc.get("command", "")
            remarks = tc.get("remarks", "")
            out = tc.get("output", "")

            detail = remarks or out
            if detail:
                first_line = detail.split("\n")[0].strip()
                if len(first_line) > 120:
                    first_line = first_line[:120] + "..."
                lines.append(f"{step_num}. {status_tag} {cmd}")
                lines.append(f"   ↳ {first_line}")
            else:
                lines.append(f"{step_num}. {status_tag} {cmd}")

        return "\n".join(lines)


# Singleton accessor
_toolcall_memory_instance: Optional[ToolcallMemory] = None


def get_toolcall_memory() -> ToolcallMemory:
    global _toolcall_memory_instance
    if _toolcall_memory_instance is None:
        _toolcall_memory_instance = ToolcallMemory()
    return _toolcall_memory_instance
