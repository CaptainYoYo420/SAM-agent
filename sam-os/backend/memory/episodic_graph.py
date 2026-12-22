from __future__ import annotations

import array
import hashlib
import json
import math
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

import networkx as nx


_ENTITY_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "have", "will", "your",
    "you", "are", "was", "were", "can", "could", "would", "should", "what",
    "when", "where", "how", "why", "who", "into", "onto", "about", "user",
    "assistant", "sam", "please", "thanks", "hello", "hi", "hey",
}


def _hash_embed_bytes(text: str, dims: int = 384) -> bytes:
    """Deterministic compact 384-d unit float32 vector encoded as raw bytes (1.5 KB/episode)."""
    vec = [0.0] * dims
    clean = re.sub(r"\s+", " ", (text or "").lower()).strip()
    if not clean:
        vec[0] = 1.0
        return array.array("f", vec).tobytes()

    words = re.findall(r"[a-z0-9_]+", clean)
    features: list[tuple[str, float]] = []
    for w in words:
        features.append((f"w:{w}", 2.0))
        if len(w) >= 3:
            for i in range(len(w) - 2):
                features.append((f"g3:{w[i:i+3]}", 1.0))
    for i in range(len(words) - 1):
        features.append((f"bg:{words[i]}_{words[i+1]}", 1.8))

    if not features:
        features.append((clean, 1.0))

    for feat, weight in features:
        h = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dims
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    normed = [v / norm for v in vec]
    return array.array("f", normed).tobytes()


def _dot_bytes(a_bytes: bytes, b_vec: array.array) -> float:
    """Fast dot product between serialized float32 vector bytes and query float32 array."""
    if not a_bytes:
        return 0.0
    a_arr = array.array("f")
    a_arr.frombytes(a_bytes)
    n = min(len(a_arr), len(b_vec))
    return float(sum(a_arr[i] * b_vec[i] for i in range(n)))


def extract_auto_entities(text: str, max_entities: int = 6) -> list[str]:
    """Deterministic fallback entity extractor when caller omits explicit entities."""
    entities: list[str] = []
    seen: set[str] = set()
    # Extract capitalized tokens / codes / phone-like IDs / SKUs first
    for pat in (
        r"\b[A-Z]{2,}[_-]?[A-Z0-9-]{2,}\b",  # SKU / Order IDs e.g. ORD-1042
        r"\b[A-Z][a-zA-Z0-9_-]{2,}\b",       # Proper nouns / products
        r"#[a-zA-Z0-9_]{2,}|@[a-zA-Z0-9_]{2,}",
    ):
        for m in re.findall(pat, text or ""):
            low = m.lower().strip("#@")
            if low in _ENTITY_STOPWORDS or low in seen:
                continue
            seen.add(low)
            entities.append(m.strip("#@"))
            if len(entities) >= max_entities:
                return entities

    # Fill with meaningful longer words if needed
    for w in re.findall(r"[A-Za-z0-9_]{4,}", text or ""):
        low = w.lower()
        if low in _ENTITY_STOPWORDS or low in seen:
            continue
        seen.add(low)
        entities.append(w)
        if len(entities) >= max_entities:
            break
    return entities or ["memory"]


class EpisodicMemory:
    """Hippograph-inspired episodic memory using NetworkX DiGraph + SQLite (with FTS5 & scopes).

    Upgraded for multi-user subagents & large datasets:
    - Thread-safe per-directory instance cache + SQLite WAL + RLock.
    - Scoped partitions (`scope='global' | 'knowledge' | 'sender:{channel}:{sender_id}'`).
    - Strictly isolated 2-stage recall (FTS5 + dense hash-vector prefilter -> Local Ego-Subgraph
      Personalized PageRank) so large datasets stay fast (<20ms) and external users never leak
      conversation context to each other.
    - Permanent (`immortal=True`) dataset episodes bypass temporal forgetting decay.
    - Transactional `store_many()` for ingesting thousands of knowledge records rapidly.
    """

    _DECAY_LAMBDA: float = 0.01  # exponential decay rate per hour for chat episodes
    _instance: EpisodicMemory | None = None
    _instances_by_dir: dict[str, EpisodicMemory] = {}
    _lock = threading.Lock()

    def __new__(cls, db_dir: str | None = None) -> EpisodicMemory:
        target_dir = Path(db_dir).expanduser().resolve() if db_dir else (Path.home() / ".sam").resolve()
        key = str(target_dir)
        with cls._lock:
            existing = cls._instances_by_dir.get(key)
            if existing is not None:
                # Re-initialize if underlying DB file was removed/recreated on disk
                if existing._db_path.exists():
                    return existing
            instance = super().__new__(cls)
            instance._initialized = False
            cls._instances_by_dir[key] = instance
            if db_dir is None:
                cls._instance = instance
            return instance

    def __init__(self, db_dir: str | None = None) -> None:
        if getattr(self, "_initialized", False):
            return

        self._io_lock = threading.RLock()
        self._dir = Path(db_dir).expanduser().resolve() if db_dir else (Path.home() / ".sam").resolve()
        self._dir.mkdir(parents=True, exist_ok=True)
        self._db_path = self._dir / "episodic.db"
        self._alt_db_path = self._dir / "episodes.db"
        self._has_fts5 = False

        # Maintain symlink/alias so both episodic.db and episodes.db resolve identically
        try:
            if not self._alt_db_path.exists() and self._db_path.exists():
                os.symlink(self._db_path.name, self._alt_db_path)
        except Exception:
            pass

        self._graph = nx.DiGraph()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        with self._io_lock:
            try:
                self._conn.execute("PRAGMA journal_mode=WAL")
                self._conn.execute("PRAGMA synchronous=NORMAL")
                self._conn.execute("PRAGMA temp_store=MEMORY")
            except Exception:
                pass
            self._create_tables()
            self._load_from_db()
        self._initialized = True

    def _ensure_fresh_graph(self) -> None:
        """Ensure in-memory NetworkX graph is in sync with SQLite tables."""
        with self._io_lock:
            try:
                cur = self._conn.cursor()
                row = cur.execute("SELECT COUNT(*) FROM episodes").fetchone()
                db_count = row[0] if row else 0
                mem_count = sum(1 for _, d in self._graph.nodes(data=True) if d.get("kind") == "episode")
                if db_count != mem_count or (db_count > 0 and self._graph.number_of_nodes() == 0):
                    self._graph.clear()
                    self._load_from_db()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Schema & Migrations
    # ------------------------------------------------------------------
    def _create_tables(self) -> None:
        cur = self._conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS episodes (
                id             TEXT PRIMARY KEY,
                timestamp      REAL NOT NULL,
                content        TEXT NOT NULL,
                embedding_hash TEXT,
                decay_weight   REAL NOT NULL DEFAULT 1.0,
                metadata_json  TEXT,
                scope          TEXT NOT NULL DEFAULT 'global',
                immortal       INTEGER NOT NULL DEFAULT 0,
                embedding_vec  BLOB
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS edges (
                source_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                relation  TEXT NOT NULL,
                weight    REAL NOT NULL DEFAULT 1.0,
                scope     TEXT NOT NULL DEFAULT 'global',
                PRIMARY KEY (source_id, target_id, relation, scope)
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_messages (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                role      TEXT NOT NULL,
                content   TEXT NOT NULL,
                timestamp REAL NOT NULL,
                is_read   INTEGER DEFAULT 0,
                scope     TEXT NOT NULL DEFAULT 'global'
            )
            """
        )

        # Safe idempotent migrations for existing pre-upgrade DBs
        ep_cols = {r[1] for r in cur.execute("PRAGMA table_info(episodes)").fetchall()}
        if "scope" not in ep_cols:
            cur.execute("ALTER TABLE episodes ADD COLUMN scope TEXT NOT NULL DEFAULT 'global'")
        if "immortal" not in ep_cols:
            cur.execute("ALTER TABLE episodes ADD COLUMN immortal INTEGER NOT NULL DEFAULT 0")
        if "embedding_vec" not in ep_cols:
            cur.execute("ALTER TABLE episodes ADD COLUMN embedding_vec BLOB")

        cm_cols = {r[1] for r in cur.execute("PRAGMA table_info(chat_messages)").fetchall()}
        if "scope" not in cm_cols:
            cur.execute("ALTER TABLE chat_messages ADD COLUMN scope TEXT NOT NULL DEFAULT 'global'")

        edge_cols = {r[1] for r in cur.execute("PRAGMA table_info(edges)").fetchall()}
        if "scope" not in edge_cols:
            # Recreate edges table preserving legacy rows with scope column in PK
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS edges_v2 (
                    source_id TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    relation  TEXT NOT NULL,
                    weight    REAL NOT NULL DEFAULT 1.0,
                    scope     TEXT NOT NULL DEFAULT 'global',
                    PRIMARY KEY (source_id, target_id, relation, scope)
                )
                """
            )
            cur.execute(
                "INSERT OR IGNORE INTO edges_v2 (source_id, target_id, relation, weight, scope) "
                "SELECT source_id, target_id, relation, weight, 'global' FROM edges"
            )
            cur.execute("DROP TABLE edges")
            cur.execute("ALTER TABLE edges_v2 RENAME TO edges")

        cur.execute("CREATE INDEX IF NOT EXISTS idx_episodes_scope ON episodes(scope)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_episodes_hash_scope ON episodes(embedding_hash, scope)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_chat_scope_read ON chat_messages(scope, is_read, id)")

        # Probe & build optional FTS5 table for 10K-100K+ rapid prefiltering
        try:
            cur.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS episodes_fts "
                "USING fts5(episode_id UNINDEXED, scope UNINDEXED, content)"
            )
            self._has_fts5 = True
            ep_count = cur.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
            fts_count = cur.execute("SELECT COUNT(*) FROM episodes_fts").fetchone()[0]
            if ep_count > 0 and fts_count < ep_count:
                cur.execute("DELETE FROM episodes_fts")
                cur.execute("INSERT INTO episodes_fts (episode_id, scope, content) SELECT id, scope, content FROM episodes")
        except Exception:
            self._has_fts5 = False

        self._conn.commit()

    # ------------------------------------------------------------------
    # Unread Chat Buffer (Scoped per global or sender_key)
    # ------------------------------------------------------------------
    def add_chat_message(
        self,
        role: str,
        content: str,
        timestamp: float | None = None,
        scope: str = "global",
    ) -> int:
        """Insert a conversation message with is_read = 0 into the specified scope."""
        ts = timestamp if timestamp is not None else time.time()
        clean_scope = str(scope or "global").strip() or "global"
        with self._io_lock:
            cur = self._conn.cursor()
            cur.execute(
                "INSERT INTO chat_messages (role, content, timestamp, is_read, scope) VALUES (?, ?, ?, 0, ?)",
                (role, content, ts, clean_scope),
            )
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def get_unread_chat_history(
        self,
        limit: int = 15,
        scope: str = "global",
        speaker_user: str = "Dev",
        speaker_assistant: str = "SAM",
    ) -> tuple[list[dict], int]:
        """Retrieve unread messages labelled [Unread #1] .. [Unread #N] (up to limit) and total unread count."""
        clean_scope = str(scope or "global").strip() or "global"
        with self._io_lock:
            cur = self._conn.cursor()
            row = cur.execute(
                "SELECT COUNT(*) AS count FROM chat_messages WHERE is_read = 0 AND scope = ?",
                (clean_scope,),
            ).fetchone()
            total_unread = row["count"] if row else 0

            rows = cur.execute(
                "SELECT id, role, content, timestamp FROM chat_messages "
                "WHERE is_read = 0 AND scope = ? ORDER BY id ASC LIMIT ?",
                (clean_scope, limit),
            ).fetchall()
        messages: list[dict] = []
        for idx, r in enumerate(rows, start=1):
            speaker = speaker_user if r["role"] == "user" else speaker_assistant
            messages.append({
                "id": r["id"],
                "label": f"[Unread #{idx}]",
                "role": r["role"],
                "speaker": speaker,
                "content": r["content"],
                "timestamp": r["timestamp"],
                "scope": clean_scope,
            })
        return messages, total_unread

    def format_unread_chat_history(
        self,
        limit: int = 15,
        scope: str = "global",
        speaker_user: str = "Dev",
        speaker_assistant: str = "SAM",
    ) -> str:
        """Format unread chat history for direct prompt injection."""
        messages, _count = self.get_unread_chat_history(
            limit=limit,
            scope=scope,
            speaker_user=speaker_user,
            speaker_assistant=speaker_assistant,
        )
        if not messages:
            return "(No unread conversation messages)"
        lines = [f"• {m['label']} {m['speaker']}: {m['content']}" for m in messages]
        return "\n".join(lines)

    def get_recent_chat_history(
        self,
        limit: int = 15,
        scope: str = "global",
        speaker_user: str = "Dev",
        speaker_assistant: str = "SAM",
    ) -> list[dict]:
        """Retrieve the most recent conversation messages up to limit in chronological order."""
        clean_scope = str(scope or "global").strip() or "global"
        with self._io_lock:
            cur = self._conn.cursor()
            rows = cur.execute(
                "SELECT id, role, content, timestamp FROM chat_messages "
                "WHERE scope = ? ORDER BY id DESC LIMIT ?",
                (clean_scope, limit),
            ).fetchall()
        messages: list[dict] = []
        for r in reversed(rows):
            speaker = speaker_user if r["role"] == "user" else speaker_assistant
            messages.append({
                "id": r["id"],
                "role": r["role"],
                "speaker": speaker,
                "content": r["content"],
                "timestamp": r["timestamp"],
                "scope": clean_scope,
            })
        return messages

    def format_recent_chat_history(
        self,
        limit: int = 15,
        scope: str = "global",
        speaker_user: str = "Dev",
        speaker_assistant: str = "SAM",
    ) -> str:
        """Format the last N messages in scope as a clean chronological dialogue transcript."""
        messages = self.get_recent_chat_history(
            limit=limit,
            scope=scope,
            speaker_user=speaker_user,
            speaker_assistant=speaker_assistant,
        )
        if not messages:
            return "(No recent conversation history)"
        lines = []
        for m in messages:
            content = m["content"].strip()
            if len(content) > 350:
                content = content[:350] + "... (truncated)"
            lines.append(f"• {m['speaker']}: {content}")
        return "\n".join(lines)

    async def consolidate_unread_chats_if_needed(
        self,
        llm_client: Any,
        scope: str = "global",
        threshold: int = 15,
        speaker_user: str = "Dev",
        speaker_assistant: str = "SAM",
    ) -> list[dict]:
        """Trigger Hippograph consolidation whenever unread_count >= threshold within a scope.

        1. Fetches top `threshold` unread messages for `scope`.
        2. Distills durable facts, user preferences, contact details, order/issue context, task outcomes.
        3. Inserts clean atomic nodes + entity links into Hippograph SQLite & NetworkX under `scope`.
        4. Marks processed messages as read (is_read = 1).
        """
        clean_scope = str(scope or "global").strip() or "global"
        batch_n = max(2, int(threshold or 15))
        messages, count = self.get_unread_chat_history(
            limit=batch_n,
            scope=clean_scope,
            speaker_user=speaker_user,
            speaker_assistant=speaker_assistant,
        )
        if count < batch_n or len(messages) < batch_n:
            return []

        target_messages = messages[:batch_n]
        msg_ids = [m["id"] for m in target_messages]
        chat_transcript = "\n".join([f"{m['speaker']}: {m['content']}" for m in target_messages])

        prompt = (
            f"Analyze these {len(target_messages)} conversation messages between {speaker_user} and {speaker_assistant}.\n"
            "Distill ONLY durable, high-value facts, user preferences, contact/order details, project/issue contexts, and key outcomes. "
            "Ignore routine greetings or transient chatter.\n"
            "Return strict JSON:\n"
            "{\n"
            '  "memory_nodes": [\n'
            "    {\n"
            '      "summary": "Concise 1-2 sentence atomic fact or episode summary",\n'
            '      "category": "preference | contact | order_issue | project | workflow_rule | task_outcome",\n'
            '      "entities": ["Entity1", "Entity2"],\n'
            '      "relations": [["Entity1", "RELATION_TYPE", "Entity2"]]\n'
            "    }\n"
            "  ]\n"
            "}\n\n"
            f"MESSAGES TO DISTILL:\n{chat_transcript}\n"
        )

        nodes: list[dict] = []
        try:
            raw_res = await llm_client.generate(
                prompt,
                "You are a Hippograph Knowledge Distiller. Return ONLY valid JSON matching the requested schema.",
            )
            clean_json = raw_res.strip()
            if "```json" in clean_json:
                clean_json = clean_json.split("```json")[1].split("```")[0].strip()
            elif "```" in clean_json:
                clean_json = clean_json.split("```")[1].split("```")[0].strip()

            parsed = json.loads(clean_json)
            if isinstance(parsed, dict) and "memory_nodes" in parsed:
                nodes = parsed["memory_nodes"]
            elif isinstance(parsed, list):
                nodes = parsed
        except Exception:
            first_user = next((m["content"] for m in target_messages if m["role"] == "user"), "General conversation")
            nodes = [{
                "summary": f"{speaker_user} discussion topic: {first_user[:140]}",
                "category": "task_outcome",
                "entities": extract_auto_entities(first_user, max_entities=4),
                "relations": [],
            }]

        now = time.time()
        with self._io_lock:
            for node in nodes:
                summary = str(node.get("summary") or "").strip()
                if not summary:
                    continue
                category = str(node.get("category") or "distilled")
                entities = node.get("entities") or extract_auto_entities(summary, max_entities=4)
                relations = node.get("relations") or []

                ep_id = str(uuid.uuid4())
                emb_hash = hashlib.sha256(summary.lower().encode("utf-8")).hexdigest()[:16]
                vec_bytes = _hash_embed_bytes(summary)
                meta = {
                    "category": category,
                    "distilled": True,
                    "entities": entities,
                    "relations": relations,
                    "batch_timestamp": now,
                    "scope": clean_scope,
                }

                self._conn.execute(
                    "INSERT INTO episodes (id, timestamp, content, embedding_hash, decay_weight, metadata_json, scope, immortal, embedding_vec) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)",
                    (ep_id, now, summary, emb_hash, 1.0, json.dumps(meta), clean_scope, vec_bytes),
                )
                if self._has_fts5:
                    self._conn.execute(
                        "INSERT INTO episodes_fts (episode_id, scope, content) VALUES (?, ?, ?)",
                        (ep_id, clean_scope, summary),
                    )

                self._graph.add_node(
                    ep_id,
                    kind="episode",
                    content=summary,
                    timestamp=now,
                    decay_weight=1.0,
                    metadata=meta,
                    scope=clean_scope,
                    immortal=False,
                    vec_bytes=vec_bytes,
                )

                ent_ids: list[str] = []
                for ent in entities:
                    ent_name = str(ent).strip()
                    if not ent_name:
                        continue
                    ent_id = f"entity:{ent_name.lower()}"
                    ent_ids.append(ent_id)
                    if not self._graph.has_node(ent_id):
                        self._graph.add_node(ent_id, kind="entity", label=ent_name)

                    self._add_edge_locked(ep_id, ent_id, "mentions", 1.0, clean_scope)
                    self._add_edge_locked(ent_id, ep_id, "mentioned_in", 1.0, clean_scope)

                for i in range(len(ent_ids)):
                    for j in range(i + 1, len(ent_ids)):
                        e1, e2 = ent_ids[i], ent_ids[j]
                        self._add_edge_locked(e1, e2, "co_occurs", 0.8, clean_scope)
                        self._add_edge_locked(e2, e1, "co_occurs", 0.8, clean_scope)

                for rel in relations:
                    if isinstance(rel, (list, tuple)) and len(rel) >= 3:
                        s_name, r_type, t_name = str(rel[0]), str(rel[1]), str(rel[2])
                        s_id = f"entity:{s_name.lower()}"
                        t_id = f"entity:{t_name.lower()}"
                        for nid, nlbl in ((s_id, s_name), (t_id, t_name)):
                            if not self._graph.has_node(nid):
                                self._graph.add_node(nid, kind="entity", label=nlbl)
                        self._add_edge_locked(s_id, t_id, r_type, 1.0, clean_scope)

            placeholders = ",".join("?" for _ in msg_ids)
            self._conn.execute(
                f"UPDATE chat_messages SET is_read = 1 WHERE id IN ({placeholders})",
                msg_ids,
            )
            self._conn.commit()

        return nodes

    def _add_edge_locked(self, src: str, tgt: str, relation: str, weight: float, scope: str) -> None:
        if self._graph.has_edge(src, tgt):
            existing = self._graph[src][tgt]
            scopes_set = set(existing.get("scopes") or ())
            if existing.get("scope"):
                scopes_set.add(existing["scope"])
            scopes_set.add(scope)
            existing["weight"] = max(float(existing.get("weight", 0.0)), float(weight))
            existing["scopes"] = scopes_set
        else:
            self._graph.add_edge(src, tgt, relation=relation, weight=weight, scope=scope, scopes={scope})
        self._conn.execute(
            "INSERT OR REPLACE INTO edges (source_id, target_id, relation, weight, scope) VALUES (?, ?, ?, ?, ?)",
            (src, tgt, relation, weight, scope),
        )

    # ------------------------------------------------------------------
    # Public Hippograph API
    # ------------------------------------------------------------------
    def store(
        self,
        content: str,
        entities: list[str] | None = None,
        metadata: dict | None = None,
        decay_weight: float = 1.0,
        scope: str = "global",
        immortal: bool = False,
    ) -> str:
        """Add an episode node (or refresh if duplicate in same scope) and connect entity nodes."""
        clean_content = (content or "").strip()
        if not clean_content:
            return ""
        clean_scope = str(scope or "global").strip() or "global"
        resolved_entities = entities if entities is not None else extract_auto_entities(clean_content)
        items = [{
            "content": clean_content,
            "entities": resolved_entities,
            "metadata": metadata or {},
            "decay_weight": decay_weight,
            "scope": clean_scope,
            "immortal": immortal,
        }]
        ids = self.store_many(items, scope=clean_scope, immortal=immortal)
        return ids[0] if ids else ""

    def store_many(
        self,
        items: Iterable[dict[str, Any]],
        scope: str = "knowledge",
        immortal: bool = True,
    ) -> list[str]:
        """Batch-insert episodes, entities, FTS5 entries, and vectors inside one SQLite transaction."""
        self._ensure_fresh_graph()
        now = time.time()
        default_scope = str(scope or "global").strip() or "global"
        saved_ids: list[str] = []

        with self._io_lock:
            cur = self._conn.cursor()
            with self._conn:
                for idx, item in enumerate(items):
                    clean_content = str(item.get("content") or "").strip()
                    if not clean_content:
                        continue
                    item_scope = str(item.get("scope") or default_scope).strip() or default_scope
                    item_immortal = 1 if bool(item.get("immortal", immortal)) else 0
                    safe_weight = max(0.05, min(float(item.get("decay_weight", 1.0)), 1.0))
                    emb_hash = hashlib.sha256(clean_content.lower().encode("utf-8")).hexdigest()[:16]

                    existing = cur.execute(
                        "SELECT id, decay_weight FROM episodes WHERE embedding_hash = ? AND scope = ? LIMIT 1",
                        (emb_hash, item_scope),
                    ).fetchone()
                    if existing:
                        ep_id = existing["id"]
                        best_weight = max(float(existing["decay_weight"] or safe_weight), safe_weight)
                        self._conn.execute(
                            "UPDATE episodes SET timestamp = ?, decay_weight = ?, immortal = ? WHERE id = ?",
                            (now, best_weight, item_immortal, ep_id),
                        )
                        if self._graph.has_node(ep_id):
                            self._graph.nodes[ep_id]["timestamp"] = now
                            self._graph.nodes[ep_id]["decay_weight"] = best_weight
                            self._graph.nodes[ep_id]["immortal"] = bool(item_immortal)
                        saved_ids.append(ep_id)
                        continue

                    episode_id = str(item.get("id") or uuid.uuid4())
                    raw_meta = dict(item.get("metadata") or {})
                    raw_meta.setdefault("scope", item_scope)
                    meta_json = json.dumps(raw_meta, ensure_ascii=False)
                    vec_bytes = _hash_embed_bytes(clean_content)

                    self._conn.execute(
                        "INSERT INTO episodes (id, timestamp, content, embedding_hash, decay_weight, metadata_json, scope, immortal, embedding_vec) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            episode_id,
                            now + (idx * 1e-6),
                            clean_content,
                            emb_hash,
                            safe_weight,
                            meta_json,
                            item_scope,
                            item_immortal,
                            vec_bytes,
                        ),
                    )
                    if self._has_fts5:
                        self._conn.execute(
                            "INSERT INTO episodes_fts (episode_id, scope, content) VALUES (?, ?, ?)",
                            (episode_id, item_scope, clean_content),
                        )

                    self._graph.add_node(
                        episode_id,
                        kind="episode",
                        content=clean_content,
                        timestamp=now + (idx * 1e-6),
                        decay_weight=safe_weight,
                        metadata=raw_meta,
                        scope=item_scope,
                        immortal=bool(item_immortal),
                        vec_bytes=vec_bytes,
                    )

                    raw_ents = item.get("entities")
                    clean_entities = [
                        str(e).strip()
                        for e in (raw_ents if raw_ents is not None else extract_auto_entities(clean_content))
                        if str(e).strip()
                    ][:12]
                    ent_ids: list[str] = []
                    for entity in clean_entities:
                        ent_id = f"entity:{entity.lower()}"
                        ent_ids.append(ent_id)
                        if not self._graph.has_node(ent_id):
                            self._graph.add_node(ent_id, kind="entity", label=entity)
                        self._add_edge_locked(episode_id, ent_id, "mentions", 1.0, item_scope)
                        self._add_edge_locked(ent_id, episode_id, "mentioned_in", 1.0, item_scope)

                    # Cap pairwise co-occurs edges per chunk to keep sparse graph fast at scale
                    capped_ents = ent_ids[:6]
                    for i in range(len(capped_ents)):
                        for j in range(i + 1, len(capped_ents)):
                            e1, e2 = capped_ents[i], capped_ents[j]
                            self._add_edge_locked(e1, e2, "co_occurs", 0.8, item_scope)
                            self._add_edge_locked(e2, e1, "co_occurs", 0.8, item_scope)

                    saved_ids.append(episode_id)

        return saved_ids

    def recall(
        self,
        query: str,
        top_k: int = 4,
        scopes: Optional[list[str]] = None,
    ) -> list[dict]:
        """Strictly scope-isolated 2-stage Hippograph recall:

        1. Prefilter candidates using FTS5 + hash-vector similarity + entity label matching
           restricted to `scopes` (if given).
        2. Run Personalized PageRank strictly over the allowed 1-2 hop local ego-subgraph
           (never traversing foreign private scopes), combining graph + semantic + decay scores.
        """
        self._ensure_fresh_graph()
        clean_query = (query or "").strip()
        allowed_scopes = {str(s).strip() for s in scopes if str(s).strip()} if scopes else None

        with self._io_lock:
            if self._graph.number_of_nodes() == 0:
                return []

            # Gather allowed episode IDs cleanly
            candidate_scores: dict[str, float] = {}
            q_vec_bytes = _hash_embed_bytes(clean_query) if clean_query else b""
            q_vec = array.array("f")
            if q_vec_bytes:
                q_vec.frombytes(q_vec_bytes)

            q_tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9_]+", clean_query) if len(t) > 1]
            q_token_set = set(q_tokens)

            # Stage 1A: Fast FTS5 lexical match within allowed scopes
            if self._has_fts5 and q_tokens:
                fts_expr = " OR ".join(f'"{t}"' for t in q_tokens[:10])
                try:
                    if allowed_scopes:
                        placeholders = ",".join("?" for _ in allowed_scopes)
                        sql = (
                            f"SELECT episode_id, bm25(episodes_fts) AS rank "
                            f"FROM episodes_fts WHERE episodes_fts MATCH ? AND scope IN ({placeholders}) "
                            f"ORDER BY rank LIMIT 80"
                        )
                        rows = self._conn.execute(sql, (fts_expr, *sorted(allowed_scopes))).fetchall()
                    else:
                        rows = self._conn.execute(
                            "SELECT episode_id, bm25(episodes_fts) AS rank "
                            "FROM episodes_fts WHERE episodes_fts MATCH ? ORDER BY rank LIMIT 80",
                            (fts_expr,),
                        ).fetchall()
                    for idx, r in enumerate(rows):
                        eid = r["episode_id"]
                        # Normalize rank into positive seed affinity
                        candidate_scores[eid] = max(candidate_scores.get(eid, 0.0), 1.0 / (1.0 + idx * 0.12))
                except Exception:
                    pass

            # Stage 1B: Entity-node matches linking into allowed episodes
            matched_entities: set[str] = set()
            if q_token_set:
                for node_id, attrs in self._graph.nodes(data=True):
                    if attrs.get("kind") != "entity":
                        continue
                    lbl = str(attrs.get("label") or "").lower()
                    if not lbl:
                        continue
                    if lbl in q_token_set or any(len(tok) > 2 and tok in lbl for tok in q_token_set):
                        matched_entities.add(node_id)
                        for _, ep_nid, edata in self._graph.out_edges(node_id, data=True):
                            ep_attrs = self._graph.nodes.get(ep_nid, {})
                            if ep_attrs.get("kind") != "episode":
                                continue
                            if allowed_scopes and ep_attrs.get("scope", "global") not in allowed_scopes:
                                continue
                            candidate_scores[ep_nid] = max(candidate_scores.get(ep_nid, 0.0), 0.95)

            # Stage 1C: Dense hash-vector similarity prefilter if sparse seeds (< 15) or small graph
            all_allowed_eps = [
                (nid, d)
                for nid, d in self._graph.nodes(data=True)
                if d.get("kind") == "episode" and (not allowed_scopes or d.get("scope", "global") in allowed_scopes)
            ]
            if not all_allowed_eps:
                return []

            vec_scores: dict[str, float] = {}
            if len(candidate_scores) < 15 or len(all_allowed_eps) <= 600:
                for nid, attrs in all_allowed_eps:
                    vb = attrs.get("vec_bytes")
                    sim = _dot_bytes(vb, q_vec) if (vb and q_vec) else 0.0
                    if sim > 0.12:
                        vec_scores[nid] = sim
                        candidate_scores[nid] = max(candidate_scores.get(nid, 0.0), sim)
            else:
                for nid in list(candidate_scores.keys()):
                    vb = self._graph.nodes.get(nid, {}).get("vec_bytes")
                    if vb and q_vec:
                        vec_scores[nid] = _dot_bytes(vb, q_vec)

            # Sort top Stage-1 seed episodes (cap at 55 seeds so Stage 2 PPR stays crisp)
            if candidate_scores:
                top_seeds = [
                    nid for nid, _ in sorted(candidate_scores.items(), key=lambda x: x[1], reverse=True)[:55]
                ]
            else:
                # Fallback to most recent allowed episodes
                all_allowed_eps.sort(key=lambda x: float(x[1].get("timestamp", 0.0)), reverse=True)
                top_seeds = [nid for nid, _ in all_allowed_eps[:30]]

            # Stage 2: Build strict isolated local ego-subgraph around top_seeds + matched_entities
            allowed_subgraph_nodes: set[str] = set(top_seeds) | matched_entities
            frontier_entities: set[str] = set(matched_entities)
            for ep_id in top_seeds:
                for _, tgt in self._graph.out_edges(ep_id):
                    if tgt.startswith("entity:"):
                        allowed_subgraph_nodes.add(tgt)
                        frontier_entities.add(tgt)

            # Expand 1 hop through allowed entities -> co-occurring entities -> sibling allowed episodes
            for ent_id in frontier_entities:
                for _, nbr, edata in self._graph.out_edges(ent_id, data=True):
                    edge_scopes = edata.get("scopes") or ({edata["scope"]} if edata.get("scope") else {"global"})
                    if allowed_scopes and not (allowed_scopes & edge_scopes):
                        continue
                    nbr_attrs = self._graph.nodes.get(nbr, {})
                    if nbr_attrs.get("kind") == "episode":
                        if not allowed_scopes or nbr_attrs.get("scope", "global") in allowed_scopes:
                            allowed_subgraph_nodes.add(nbr)
                    elif nbr_attrs.get("kind") == "entity" and len(allowed_subgraph_nodes) < 350:
                        allowed_subgraph_nodes.add(nbr)

            sub_view = self._graph.subgraph(allowed_subgraph_nodes)

            # Build clean isolated subgraph for PageRank skipping foreign-scope edges
            pr_graph = nx.DiGraph()
            for nid in allowed_subgraph_nodes:
                pr_graph.add_node(nid)
            for u, v, edata in sub_view.edges(data=True):
                edge_scopes = edata.get("scopes") or ({edata["scope"]} if edata.get("scope") else {"global"})
                if allowed_scopes and not (allowed_scopes & edge_scopes):
                    continue
                pr_graph.add_edge(u, v, weight=float(edata.get("weight", 1.0)))

            personalisation: dict[str, float] = {}
            for nid in allowed_subgraph_nodes:
                if nid in candidate_scores:
                    personalisation[nid] = float(candidate_scores[nid])
                elif nid in matched_entities:
                    personalisation[nid] = 1.0

            if not personalisation:
                ep_sub = [n for n in allowed_subgraph_nodes if self._graph.nodes.get(n, {}).get("kind") == "episode"]
                if not ep_sub:
                    return []
                uni = 1.0 / len(ep_sub)
                personalisation = {n: uni for n in ep_sub}

            tot = sum(personalisation.values()) or 1.0
            personalisation = {k: v / tot for k, v in personalisation.items()}

            try:
                scores = nx.pagerank(
                    pr_graph,
                    alpha=0.85,
                    personalization=personalisation,
                    max_iter=80,
                    weight="weight",
                )
            except (nx.PowerIterationFailedConvergence, Exception):
                scores = personalisation

            now = time.time()
            scored_episodes: list[tuple[str, float, dict]] = []
            for node_id, base_score in scores.items():
                attrs = self._graph.nodes.get(node_id, {})
                if attrs.get("kind") != "episode":
                    continue
                if allowed_scopes and attrs.get("scope", "global") not in allowed_scopes:
                    continue
                ts = float(attrs.get("timestamp", now))
                is_immortal = bool(attrs.get("immortal", False))
                decay = 1.0 if is_immortal else math.exp(-self._DECAY_LAMBDA * max((now - ts) / 3600.0, 0.0))
                lex_boost = float(candidate_scores.get(node_id, 0.0))
                vec_boost = float(vec_scores.get(node_id, 0.0))
                combined = (base_score * 1.5 + lex_boost * 0.4 + vec_boost * 0.6) * decay * float(attrs.get("decay_weight", 1.0))
                scored_episodes.append((node_id, combined, attrs))

            scored_episodes.sort(key=lambda x: x[1], reverse=True)

            results: list[dict] = []
            for node_id, score, attrs in scored_episodes[: max(1, top_k)]:
                raw_content = str(attrs.get("content") or "")
                clean_summary = raw_content
                if "## AgentScratchpad" in clean_summary:
                    parts = clean_summary.split("Execution:")
                    clean_summary = parts[1].split("\n")[0].strip() if len(parts) > 1 else clean_summary[:200]
                elif len(clean_summary) > 650:
                    clean_summary = clean_summary[:647] + "..."

                linked_entities: list[str] = []
                try:
                    for _, tgt, _ in self._graph.out_edges(node_id, data=True):
                        if tgt.startswith("entity:"):
                            lbl = self._graph.nodes.get(tgt, {}).get("label") or tgt.replace("entity:", "")
                            if lbl and lbl not in linked_entities:
                                linked_entities.append(lbl)
                except Exception:
                    pass

                results.append({
                    "id": node_id,
                    "content": clean_summary,
                    "summary": clean_summary,
                    "entities": linked_entities,
                    "scope": attrs.get("scope", "global"),
                    "immortal": bool(attrs.get("immortal", False)),
                    "timestamp": datetime.fromtimestamp(float(attrs.get("timestamp", 0) or 0), tz=timezone.utc).isoformat(),
                    "score": round(score, 6),
                    "metadata": attrs.get("metadata", {}),
                })

            return results

    def format_recalled_nodes(self, results: list[dict]) -> str:
        """Format recalled nodes into a razor-sharp compact prompt block."""
        if not results:
            return "(No relevant Hippograph memories)"
        lines = []
        for r in results:
            entities = r.get("entities", [])
            ent_str = f" [Entities: {', '.join(entities[:4])}]" if entities else ""
            lines.append(f"• {r.get('summary', r.get('content', ''))}{ent_str}")
        return "\n".join(lines)

    def record_error(self, task: str, error: str, context: dict) -> str:
        """Store a specialised episode for script failures."""
        content = f"ERROR during task '{task}': {error}"
        entities = [task.split()[0]] if task else ["error"]
        metadata = {**context, "type": "error", "error": error, "task": task}
        return self.store(content, entities, metadata)

    def clear(self) -> None:
        """Clear all episodes, edges, FTS entries, and chat buffer."""
        with self._io_lock:
            with self._conn:
                self._conn.execute("DELETE FROM edges")
                self._conn.execute("DELETE FROM episodes")
                self._conn.execute("DELETE FROM chat_messages")
                if self._has_fts5:
                    self._conn.execute("DELETE FROM episodes_fts")
            self._graph.clear()

    def clear_scope(self, scope: str) -> dict[str, int]:
        """Delete episodes, edges, FTS index entries, and chats belonging strictly to `scope`."""
        clean_scope = str(scope or "").strip()
        if not clean_scope:
            return {"episodes_deleted": 0, "chats_deleted": 0}
        with self._io_lock:
            with self._conn:
                ep_rows = self._conn.execute("SELECT id FROM episodes WHERE scope = ?", (clean_scope,)).fetchall()
                ep_ids = [r["id"] for r in ep_rows]
                cur_ep = self._conn.execute("DELETE FROM episodes WHERE scope = ?", (clean_scope,))
                cur_ch = self._conn.execute("DELETE FROM chat_messages WHERE scope = ?", (clean_scope,))
                self._conn.execute("DELETE FROM edges WHERE scope = ?", (clean_scope,))
                if self._has_fts5:
                    self._conn.execute("DELETE FROM episodes_fts WHERE scope = ?", (clean_scope,))
            for eid in ep_ids:
                if self._graph.has_node(eid):
                    self._graph.remove_node(eid)
            # Remove or trim stale edges in memory belonging to clean_scope
            to_remove = []
            for u, v, d in self._graph.edges(data=True):
                sc_set = set(d.get("scopes") or ())
                if d.get("scope"):
                    sc_set.add(d["scope"])
                if clean_scope in sc_set:
                    sc_set.discard(clean_scope)
                    if not sc_set:
                        to_remove.append((u, v))
                    else:
                        d["scopes"] = sc_set
                        d["scope"] = next(iter(sc_set))
            for u, v in to_remove:
                if self._graph.has_edge(u, v):
                    self._graph.remove_edge(u, v)
            return {
                "episodes_deleted": int(cur_ep.rowcount or 0),
                "chats_deleted": int(cur_ch.rowcount or 0),
            }

    def list_scopes(self) -> list[dict[str, Any]]:
        """List all distinct memory scopes (knowledge vs sender conversations) with counts."""
        with self._io_lock:
            ep_map: dict[str, dict[str, Any]] = {}
            for r in self._conn.execute(
                "SELECT scope, COUNT(*) AS cnt, MAX(timestamp) AS last_ts FROM episodes GROUP BY scope"
            ).fetchall():
                sc = r["scope"] or "global"
                ep_map[sc] = {"scope": sc, "episodes": int(r["cnt"]), "messages": 0, "unread": 0, "last_ts": float(r["last_ts"] or 0)}

            for r in self._conn.execute(
                "SELECT scope, COUNT(*) AS cnt, SUM(CASE WHEN is_read=0 THEN 1 ELSE 0 END) AS unread, MAX(timestamp) AS last_ts "
                "FROM chat_messages GROUP BY scope"
            ).fetchall():
                sc = r["scope"] or "global"
                entry = ep_map.setdefault(sc, {"scope": sc, "episodes": 0, "messages": 0, "unread": 0, "last_ts": 0.0})
                entry["messages"] = int(r["cnt"])
                entry["unread"] = int(r["unread"] or 0)
                entry["last_ts"] = max(float(entry["last_ts"]), float(r["last_ts"] or 0))

        out = list(ep_map.values())
        out.sort(key=lambda x: x["last_ts"], reverse=True)
        return out

    def get_stats(self) -> dict[str, Any]:
        """Return compact graph & scope statistics for UI inspection."""
        with self._io_lock:
            ep_total = self._conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
            kn_total = self._conn.execute("SELECT COUNT(*) FROM episodes WHERE scope = 'knowledge'").fetchone()[0]
            sender_eps = self._conn.execute("SELECT COUNT(*) FROM episodes WHERE scope LIKE 'sender:%'").fetchone()[0]
            sender_chats = self._conn.execute("SELECT COUNT(DISTINCT scope) FROM chat_messages WHERE scope LIKE 'sender:%'").fetchone()[0]
            edge_total = self._conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
            ent_total = sum(1 for _, d in self._graph.nodes(data=True) if d.get("kind") == "entity")
        return {
            "episodes": int(ep_total),
            "knowledge_episodes": int(kn_total),
            "sender_episodes": int(sender_eps),
            "active_senders": int(sender_chats),
            "entities": int(ent_total),
            "edges": int(edge_total),
            "fts5_enabled": self._has_fts5,
        }

    def get_history(self, limit: int = 30, scope: Optional[str] = None) -> list[dict]:
        """Retrieve recent episodes ordered by timestamp descending (optionally filtered by scope)."""
        self._ensure_fresh_graph()
        with self._io_lock:
            cur = self._conn.cursor()
            if scope:
                rows = cur.execute(
                    "SELECT id, timestamp, content, decay_weight, metadata_json, scope, immortal "
                    "FROM episodes WHERE scope = ? ORDER BY timestamp DESC LIMIT ?",
                    (scope, limit),
                ).fetchall()
            else:
                rows = cur.execute(
                    "SELECT id, timestamp, content, decay_weight, metadata_json, scope, immortal "
                    "FROM episodes ORDER BY timestamp DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        history = []
        for r in rows:
            meta = {}
            try:
                meta = json.loads(r["metadata_json"] or "{}")
            except Exception:
                pass
            history.append({
                "id": r["id"],
                "timestamp": r["timestamp"],
                "time_iso": datetime.fromtimestamp(r["timestamp"], tz=timezone.utc).isoformat(),
                "content": r["content"],
                "decay_weight": r["decay_weight"],
                "scope": r["scope"] or "global",
                "immortal": bool(r["immortal"]),
                "metadata": meta,
            })
        return history

    # ------------------------------------------------------------------
    # Persistence helpers
    # ------------------------------------------------------------------
    def _load_from_db(self) -> None:
        """Rebuild the in-memory graph from SQLite."""
        cur = self._conn.cursor()

        for row in cur.execute("SELECT * FROM episodes"):
            node_id = row["id"]
            meta = {}
            try:
                meta = json.loads(row["metadata_json"] or "{}")
            except (json.JSONDecodeError, TypeError):
                pass

            vec_bytes = row["embedding_vec"]
            if not vec_bytes and row["content"]:
                vec_bytes = _hash_embed_bytes(row["content"])

            self._graph.add_node(
                node_id,
                kind="episode",
                content=row["content"],
                timestamp=row["timestamp"],
                decay_weight=row["decay_weight"],
                metadata=meta,
                scope=row["scope"] or "global",
                immortal=bool(row["immortal"]),
                vec_bytes=vec_bytes,
            )

        for row in cur.execute("SELECT * FROM edges"):
            src, tgt = row["source_id"], row["target_id"]
            escope = row["scope"] or "global"
            for nid in (src, tgt):
                if nid.startswith("entity:") and not self._graph.has_node(nid):
                    label = nid.replace("entity:", "")
                    self._graph.add_node(nid, kind="entity", label=label)
            if self._graph.has_edge(src, tgt):
                ex = self._graph[src][tgt]
                sc_set = set(ex.get("scopes") or ())
                sc_set.add(escope)
                ex["scopes"] = sc_set
                ex["weight"] = max(float(ex.get("weight", 0.0)), float(row["weight"]))
            else:
                self._graph.add_edge(
                    src,
                    tgt,
                    relation=row["relation"],
                    weight=row["weight"],
                    scope=escope,
                    scopes={escope},
                )

    def _save_episode(self, episode: dict) -> None:
        """Persist a single episode dict to SQLite (used for batch imports)."""
        vec_bytes = _hash_embed_bytes(episode.get("content", ""))
        scope = str(episode.get("scope") or "global")
        with self._io_lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO episodes (id, timestamp, content, embedding_hash, decay_weight, metadata_json, scope, immortal, embedding_vec) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    episode["id"],
                    episode["timestamp"],
                    episode["content"],
                    episode.get("embedding_hash", ""),
                    episode.get("decay_weight", 1.0),
                    json.dumps(episode.get("metadata", {})),
                    scope,
                    1 if episode.get("immortal") else 0,
                    vec_bytes,
                ),
            )
            if self._has_fts5:
                self._conn.execute(
                    "INSERT INTO episodes_fts (episode_id, scope, content) VALUES (?, ?, ?)",
                    (episode["id"], scope, episode["content"]),
                )
            self._conn.commit()
