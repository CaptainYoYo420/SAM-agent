from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

os.environ["ANONYMIZED_TELEMETRY"] = "False"
os.environ["CHROMA_TELEMETRY"] = "False"
try:
    import chromadb.telemetry.product.posthog as _chroma_posthog
    _chroma_posthog.Posthog.capture = lambda *args, **kwargs: None
except Exception:
    pass

import chromadb


class ProceduralStore:
    """ChromaDB + SQLite procedural memory for UI automation procedures.

    ChromaDB provides semantic (embedding) search over task intents.
    SQLite provides exact-match lookup and structured metadata storage.
    Results from both backends are merged and deduplicated.
    """

    def __init__(self, db_dir: str | None = None) -> None:
        self._dir = Path(db_dir) if db_dir else Path.home() / ".sam"
        self._dir.mkdir(parents=True, exist_ok=True)

        # ChromaDB persistent store
        chroma_path = self._dir / "procedural_db"
        self._chroma = chromadb.PersistentClient(
            path=str(chroma_path),
            settings=chromadb.config.Settings(anonymized_telemetry=False),
        )
        self._collection = self._chroma.get_or_create_collection(
            name="ui_procedures",
            metadata={"hnsw:space": "cosine"},
        )

        # SQLite structured store
        self._db_path = self._dir / "procedural.db"
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._create_tables()

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------
    def _create_tables(self) -> None:
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS procedures (
                id                 TEXT PRIMARY KEY,
                task_intent        TEXT NOT NULL,
                target_app         TEXT NOT NULL DEFAULT '',
                accessibility_name TEXT NOT NULL DEFAULT '',
                control_type       TEXT NOT NULL DEFAULT '',
                control_id         TEXT NOT NULL DEFAULT '',
                last_used          REAL NOT NULL,
                success_count      INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_procedures_app ON procedures(target_app)"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_procedures_intent ON procedures(task_intent)"
        )
        self._conn.commit()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def store_procedure(
        self,
        task_intent: str,
        target_app: str = "",
        accessibility_name: str = "",
        control_type: str = "",
        control_id: str = "",
    ) -> str:
        """Upsert a procedure into both ChromaDB and SQLite."""
        # Check for existing exact match in SQLite
        existing = self._conn.execute(
            "SELECT id, success_count FROM procedures "
            "WHERE task_intent = ? AND target_app = ? AND accessibility_name = ?",
            (task_intent, target_app, accessibility_name),
        ).fetchone()

        now = time.time()

        if existing:
            proc_id = existing["id"]
            new_count = existing["success_count"] + 1
            self._conn.execute(
                "UPDATE procedures SET last_used = ?, success_count = ?, "
                "control_type = ?, control_id = ? WHERE id = ?",
                (now, new_count, control_type, control_id, proc_id),
            )
        else:
            proc_id = str(uuid.uuid4())
            self._conn.execute(
                "INSERT INTO procedures "
                "(id, task_intent, target_app, accessibility_name, control_type, control_id, last_used, success_count) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (proc_id, task_intent, target_app, accessibility_name, control_type, control_id, now, 1),
            )

        self._conn.commit()

        # Upsert into ChromaDB
        doc_text = f"{task_intent} | {target_app} | {accessibility_name} | {control_type}"
        metadata = {
            "target_app": target_app,
            "accessibility_name": accessibility_name,
            "control_type": control_type,
            "control_id": control_id,
            "last_used": now,
        }

        self._collection.upsert(
            ids=[proc_id],
            documents=[doc_text],
            metadatas=[metadata],
        )

        return proc_id

    def query(
        self,
        task_description: str,
        target_app: str = "",
        top_k: int = 5,
    ) -> list[dict]:
        """Semantic search via ChromaDB + exact match via SQLite, merged."""
        results_map: dict[str, dict] = {}

        # --- ChromaDB semantic search ---
        try:
            where_filter = None
            if target_app:
                where_filter = {"target_app": target_app}

            chroma_results = self._collection.query(
                query_texts=[task_description],
                n_results=min(top_k, max(self._collection.count(), 1)),
                where=where_filter if where_filter and self._collection.count() > 0 else None,
            )

            if chroma_results and chroma_results["ids"]:
                for i, doc_id in enumerate(chroma_results["ids"][0]):
                    meta = (
                        chroma_results["metadatas"][0][i]
                        if chroma_results["metadatas"]
                        else {}
                    )
                    distance = (
                        chroma_results["distances"][0][i]
                        if chroma_results["distances"]
                        else 1.0
                    )
                    results_map[doc_id] = {
                        "id": doc_id,
                        "target_app": meta.get("target_app", ""),
                        "accessibility_name": meta.get("accessibility_name", ""),
                        "control_type": meta.get("control_type", ""),
                        "control_id": meta.get("control_id", ""),
                        "semantic_score": round(1.0 - distance, 4),
                        "source": "chroma",
                    }
        except Exception:
            pass  # ChromaDB may be empty on first run

        # --- SQLite exact / LIKE match ---
        try:
            query_tokens = [
                t for t in task_description.lower().split() if len(t) > 2
            ]
            if query_tokens:
                like_clauses = " OR ".join(
                    ["task_intent LIKE ?"] * len(query_tokens)
                )
                params = [f"%{tok}%" for tok in query_tokens]

                if target_app:
                    like_clauses = f"({like_clauses}) AND target_app = ?"
                    params.append(target_app)

                rows = self._conn.execute(
                    f"SELECT * FROM procedures WHERE {like_clauses} "
                    "ORDER BY success_count DESC, last_used DESC LIMIT ?",
                    (*params, top_k),
                ).fetchall()

                for row in rows:
                    rid = row["id"]
                    if rid not in results_map:
                        results_map[rid] = {
                            "id": rid,
                            "task_intent": row["task_intent"],
                            "target_app": row["target_app"],
                            "accessibility_name": row["accessibility_name"],
                            "control_type": row["control_type"],
                            "control_id": row["control_id"],
                            "success_count": row["success_count"],
                            "last_used": datetime.fromtimestamp(
                                row["last_used"], tz=timezone.utc
                            ).isoformat(),
                            "source": "sqlite",
                        }
                    else:
                        # Enrich with SQLite metadata
                        results_map[rid]["success_count"] = row["success_count"]
                        results_map[rid]["task_intent"] = row["task_intent"]
                        results_map[rid]["last_used"] = datetime.fromtimestamp(
                            row["last_used"], tz=timezone.utc
                        ).isoformat()
                        results_map[rid]["source"] = "both"
        except Exception:
            pass

        # Sort: prefer items found in both stores, then by success_count / semantic_score
        merged = list(results_map.values())
        merged.sort(
            key=lambda x: (
                x.get("source") == "both",
                x.get("success_count", 0),
                x.get("semantic_score", 0),
            ),
            reverse=True,
        )

        return merged[:top_k]

    def record_success(self, procedure_id: str) -> None:
        """Increment success_count and update last_used for a procedure."""
        now = time.time()
        self._conn.execute(
            "UPDATE procedures SET success_count = success_count + 1, last_used = ? WHERE id = ?",
            (now, procedure_id),
        )
        self._conn.commit()

        # Also update ChromaDB metadata
        try:
            existing = self._collection.get(ids=[procedure_id])
            if existing and existing["metadatas"]:
                meta = existing["metadatas"][0]
                meta["last_used"] = now
                self._collection.update(
                    ids=[procedure_id],
                    metadatas=[meta],
                )
        except Exception:
            pass

    def clear(self) -> None:
        """Clear all procedures from SQLite and ChromaDB."""
        with self._conn:
            self._conn.execute("DELETE FROM procedures")
        try:
            self._chroma.delete_collection("ui_procedures")
            self._collection = self._chroma.get_or_create_collection(
                name="ui_procedures",
                metadata={"hnsw:space": "cosine"},
            )
        except Exception:
            pass
