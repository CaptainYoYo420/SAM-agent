from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import networkx as nx

logger = logging.getLogger("SkillMemory")

STOP_WORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and",
    "any", "are", "aren't", "as", "at", "be", "because", "been", "before", "being",
    "below", "between", "both", "but", "by", "can", "cannot", "could", "did", "do",
    "does", "doing", "don't", "down", "during", "each", "few", "for", "from", "further",
    "had", "has", "have", "having", "he", "her", "here", "hers", "herself", "him",
    "himself", "his", "how", "i", "if", "in", "into", "is", "isn't", "it", "its",
    "itself", "just", "me", "more", "most", "my", "myself", "no", "nor", "not", "of",
    "off", "on", "once", "only", "or", "other", "ought", "our", "ours", "ourselves",
    "out", "over", "own", "same", "she", "should", "so", "some", "such", "than", "that",
    "the", "their", "theirs", "them", "themselves", "then", "there", "these", "they",
    "this", "those", "through", "to", "too", "under", "until", "up", "very", "was",
    "we", "were", "what", "when", "where", "which", "while", "who", "whom", "why",
    "with", "won't", "would", "you", "your", "yours", "yourself", "yourselves", "sam",
    "please", "using", "use", "make", "always"
}


def extract_skill_entities(text: str) -> List[str]:
    """Extract informative keywords, commands, tools, and technical concepts from plain-text skill."""
    entities: List[str] = []

    # 1. Capitalized / Proper technical names (e.g. Tailwind, React, Vite, Python)
    words = re.findall(r"\b[A-Z][a-zA-Z0-9_\-]+\b", text)
    for w in words:
        if w.lower() not in STOP_WORDS and len(w) > 2 and w not in entities:
            entities.append(w)

    # 2. Command-like, hyphenated, dotted or code tokens (e.g. npm, npx, git, --port, 0.0.0.0, .tsx, .py)
    tech_tokens = re.findall(r"\b[a-zA-Z0-9_\-\.\/]{2,}\b", text)
    for t in tech_tokens:
        t_clean = t.strip(".,;:\"'()[]{}")
        t_lower = t_clean.lower()
        if (
            len(t_clean) >= 3
            and t_lower not in STOP_WORDS
            and not t_clean.isdigit()
            and t_clean not in entities
        ):
            if any(c in t_clean for c in ("_", "-", ".", "/")) or t_clean[0].isupper() or len(t_clean) >= 4:
                entities.append(t_clean)

    return entities[:12]


class SkillMemory:
    """Hippograph-inspired Skill Memory using NetworkX DiGraph + SQLite.

    Dedicated exclusively to skills learned by SAM.
    Skills are stored as plain text without names or descriptions.
    The graph links skill nodes to entity/concept nodes with weighted directed edges.
    Recall uses personalised PageRank with temporal decay to retrieve the top matching skills.
    """

    _DECAY_LAMBDA: float = 0.005  # skills decay slower than transient episodes
    _instance: SkillMemory | None = None
    _lock = threading.Lock()

    def __new__(cls, db_dir: str | None = None) -> SkillMemory:
        if db_dir is not None:
            instance = super().__new__(cls)
            instance._initialized = False
            return instance
        with cls._lock:
            if cls._instance is None:
                instance = super().__new__(cls)
                instance._initialized = False
                cls._instance = instance
            return cls._instance

    def __init__(self, db_dir: str | None = None) -> None:
        if getattr(self, "_initialized", False):
            return

        self._dir = Path(db_dir) if db_dir else Path.home() / ".sam"
        self._dir.mkdir(parents=True, exist_ok=True)
        self._db_path = self._dir / "skill_memory.db"
        self._alt_db_path = self._dir / "skills_graph.db"

        # Maintain symlink so both skill_memory.db and skills_graph.db resolve identically
        try:
            if not self._alt_db_path.exists() and self._db_path.exists():
                os.symlink(self._db_path.name, self._alt_db_path)
        except Exception:
            pass

        self._graph = nx.DiGraph()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._create_tables()
        self._load_from_db()
        self._initialized = True

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------
    def _create_tables(self) -> None:
        cur = self._conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS skills (
                id             TEXT PRIMARY KEY,
                timestamp      REAL NOT NULL,
                content        TEXT NOT NULL,
                embedding_hash TEXT,
                decay_weight   REAL NOT NULL DEFAULT 1.0,
                metadata_json  TEXT
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS skill_edges (
                source_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                relation  TEXT NOT NULL,
                weight    REAL NOT NULL DEFAULT 1.0,
                PRIMARY KEY (source_id, target_id, relation)
            )
            """
        )
        self._conn.commit()

    def _ensure_fresh_graph(self) -> None:
        """Ensure in-memory NetworkX graph is in sync with SQLite tables."""
        try:
            cur = self._conn.cursor()
            cur.execute("SELECT COUNT(*) FROM skills")
            row = cur.fetchone()
            db_count = row[0] if row else 0
            mem_count = sum(1 for _, d in self._graph.nodes(data=True) if d.get("kind") == "skill")
            if db_count != mem_count or (db_count > 0 and self._graph.number_of_nodes() == 0):
                self._graph.clear()
                self._load_from_db()
        except Exception as e:
            logger.warning(f"Error ensuring fresh skill graph: {e}")

    def _load_from_db(self) -> None:
        """Rebuild in-memory graph from SQLite."""
        cur = self._conn.cursor()

        # Load skill nodes
        for row in cur.execute("SELECT * FROM skills"):
            node_id = row["id"]
            meta = {}
            try:
                meta = json.loads(row["metadata_json"] or "{}")
            except Exception:
                pass

            self._graph.add_node(
                node_id,
                kind="skill",
                content=row["content"],
                timestamp=row["timestamp"],
                decay_weight=row["decay_weight"],
                metadata=meta,
            )

        # Load edges and reconstruct entity nodes
        for row in cur.execute("SELECT * FROM skill_edges"):
            src, tgt = row["source_id"], row["target_id"]
            for nid in (src, tgt):
                if nid.startswith("entity:") and not self._graph.has_node(nid):
                    label = nid.replace("entity:", "")
                    self._graph.add_node(nid, kind="entity", label=label)

            self._graph.add_edge(src, tgt, relation=row["relation"], weight=row["weight"])

    # ------------------------------------------------------------------
    # Public Skill Memory API
    # ------------------------------------------------------------------
    def store(self, content: str, metadata: dict | None = None) -> str:
        """Save a new learned skill as plain text into HippoGraph Skill Memory."""
        self._ensure_fresh_graph()
        clean_text = content.strip()
        if not clean_text:
            raise ValueError("Skill content cannot be empty.")

        skill_id = str(uuid.uuid4())
        now = time.time()
        emb_hash = hashlib.sha256(clean_text.encode("utf-8")).hexdigest()[:16]
        meta = metadata or {}
        meta_json = json.dumps(meta)

        # Persist skill node to SQLite
        self._conn.execute(
            "INSERT INTO skills (id, timestamp, content, embedding_hash, decay_weight, metadata_json) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (skill_id, now, clean_text, emb_hash, 1.0, meta_json),
        )

        # Add skill node to NetworkX graph
        self._graph.add_node(
            skill_id,
            kind="skill",
            content=clean_text,
            timestamp=now,
            decay_weight=1.0,
            metadata=meta,
        )

        # Extract entities / keywords from plain text
        entities = extract_skill_entities(clean_text)
        ent_ids: List[str] = []

        for entity in entities:
            ent_id = f"entity:{entity.lower()}"
            ent_ids.append(ent_id)
            if not self._graph.has_node(ent_id):
                self._graph.add_node(ent_id, kind="entity", label=entity)

            edge_weight = 1.0
            self._graph.add_edge(skill_id, ent_id, relation="mentions", weight=edge_weight)
            self._graph.add_edge(ent_id, skill_id, relation="mentioned_in", weight=edge_weight)

            self._conn.execute(
                "INSERT OR REPLACE INTO skill_edges (source_id, target_id, relation, weight) VALUES (?, ?, ?, ?)",
                (skill_id, ent_id, "mentions", edge_weight),
            )
            self._conn.execute(
                "INSERT OR REPLACE INTO skill_edges (source_id, target_id, relation, weight) VALUES (?, ?, ?, ?)",
                (ent_id, skill_id, "mentioned_in", edge_weight),
            )

        # Add co-occurrence edges between entities
        for i in range(len(ent_ids)):
            for j in range(i + 1, len(ent_ids)):
                e1, e2 = ent_ids[i], ent_ids[j]
                self._graph.add_edge(e1, e2, relation="co_occurs", weight=0.8)
                self._graph.add_edge(e2, e1, relation="co_occurs", weight=0.8)
                self._conn.execute(
                    "INSERT OR REPLACE INTO skill_edges (source_id, target_id, relation, weight) VALUES (?, ?, ?, ?)",
                    (e1, e2, "co_occurs", 0.8),
                )
                self._conn.execute(
                    "INSERT OR REPLACE INTO skill_edges (source_id, target_id, relation, weight) VALUES (?, ?, ?, ?)",
                    (e2, e1, "co_occurs", 0.8),
                )

        self._conn.commit()
        return skill_id

    def recall(self, query: str, top_k: int = 2) -> list[dict]:
        """Match query tokens against HippoGraph skill nodes using personalized PageRank.

        Returns top_k (default 2) matched skills with plain-text content and scores.
        """
        self._ensure_fresh_graph()

        skill_nodes = [
            n for n, d in self._graph.nodes(data=True) if d.get("kind") == "skill"
        ]
        if not skill_nodes:
            return []

        # Tokenize query to construct personalization vector
        query_words = re.findall(r"\b[a-zA-Z0-9_\-\.]{2,}\b", query.lower())
        query_tokens = {w for w in query_words if w not in STOP_WORDS}

        personalisation: Dict[str, float] = {}

        for node_id, attrs in self._graph.nodes(data=True):
            if attrs.get("kind") == "entity":
                label = str(attrs.get("label", "")).lower()
                if label in query_tokens or any(tok in label for tok in query_tokens):
                    personalisation[node_id] = 1.0
            elif attrs.get("kind") == "skill":
                content = str(attrs.get("content", "")).lower()
                matched_count = sum(1 for tok in query_tokens if tok in content)
                if matched_count > 0:
                    personalisation[node_id] = 1.0 + (matched_count * 0.5)

        # If no entity/keyword matches, distribute uniformly across all skill nodes
        if not personalisation:
            uniform = 1.0 / len(skill_nodes)
            personalisation = {n: uniform for n in skill_nodes}

        # Normalize personalization vector
        total = sum(personalisation.values())
        if total > 0:
            personalisation = {k: v / total for k, v in personalisation.items()}

        # Run Personalized PageRank
        try:
            scores = nx.pagerank(
                self._graph,
                alpha=0.85,
                personalization=personalisation,
                max_iter=100,
                weight="weight",
            )
        except Exception:
            scores = personalisation

        # Filter to skill nodes and apply temporal decay
        now = time.time()
        scored_skills: List[tuple[str, float, dict]] = []

        for node_id, base_score in scores.items():
            attrs = self._graph.nodes.get(node_id, {})
            if attrs.get("kind") != "skill":
                continue
            ts = attrs.get("timestamp", now)
            hours_since = max((now - ts) / 3600.0, 0.0)
            decay = math.exp(-self._DECAY_LAMBDA * hours_since)
            final_score = base_score * decay * attrs.get("decay_weight", 1.0)
            scored_skills.append((node_id, final_score, attrs))

        scored_skills.sort(key=lambda x: x[1], reverse=True)

        results: List[dict] = []
        for node_id, score, attrs in scored_skills[:top_k]:
            content = attrs.get("content", "").strip()

            # Find linked entities for reference
            entities: List[str] = []
            try:
                for _, tgt, edata in self._graph.out_edges(node_id, data=True):
                    if tgt.startswith("entity:"):
                        lbl = self._graph.nodes.get(tgt, {}).get("label") or tgt.replace("entity:", "")
                        if lbl and lbl not in entities:
                            entities.append(lbl)
            except Exception:
                pass

            results.append({
                "id": node_id,
                "content": content,
                "score": round(score, 6),
                "timestamp": attrs.get("timestamp", now),
                "time_iso": datetime.fromtimestamp(attrs.get("timestamp", now), tz=timezone.utc).isoformat(),
                "entities": entities,
                "metadata": attrs.get("metadata", {}),
            })

        return results

    def get_history(self, limit: int = 30) -> list[dict]:
        """Retrieve recent skills ordered by timestamp descending."""
        self._ensure_fresh_graph()
        cur = self._conn.cursor()
        rows = cur.execute(
            "SELECT id, timestamp, content, decay_weight, metadata_json FROM skills ORDER BY timestamp DESC LIMIT ?",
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
                "metadata": meta,
            })
        return history

    def clear(self) -> None:
        """Clear all skills, edges, and reset in-memory graph."""
        with self._conn:
            self._conn.execute("DELETE FROM skill_edges")
            self._conn.execute("DELETE FROM skills")
        self._graph.clear()

    @property
    def number_of_nodes(self) -> int:
        self._ensure_fresh_graph()
        return self._graph.number_of_nodes()
