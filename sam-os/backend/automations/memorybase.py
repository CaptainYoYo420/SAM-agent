from __future__ import annotations

import hashlib
import json
import math
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from automations.store import get_automations_dir

try:
    import chromadb
except ImportError:
    chromadb = None


def _hash_embed_text(text: str, dims: int = 384) -> List[float]:
    """
    Deterministic zero-network dense embedding vector using unigrams, bigrams,
    and character trigrams projected onto a normalized 384-d unit sphere.
    """
    vec = [0.0] * dims
    clean = re.sub(r"\s+", " ", (text or "").lower()).strip()
    if not clean:
        vec[0] = 1.0
        return vec

    words = re.findall(r"[a-z0-9_]+", clean)
    features: List[tuple[str, float]] = []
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
    return [v / norm for v in vec]


def _chunk_rules_by_lines(raw_text: str, max_chars: int = 650, max_lines: int = 12) -> List[str]:
    """
    Chunk huge rule documents (200K+ tokens) cleanly on line boundaries so individual
    rules stay intact and searchable in ChromaDB.
    """
    lines = [ln.rstrip() for ln in (raw_text or "").splitlines()]
    chunks: List[str] = []
    buf: List[str] = []
    buf_len = 0

    for ln in lines:
        stripped = ln.strip()
        if not stripped:
            if buf and buf_len >= 180:
                chunks.append("\n".join(buf))
                buf = []
                buf_len = 0
            continue

        # If a single line itself exceeds max_chars, slice cleanly by sentence/length
        if len(stripped) > max_chars:
            if buf:
                chunks.append("\n".join(buf))
                buf = []
                buf_len = 0
            for start in range(0, len(stripped), max_chars - 80):
                chunks.append(stripped[start : start + max_chars])
            continue

        if buf and (buf_len + len(stripped) + 1 > max_chars or len(buf) >= max_lines):
            chunks.append("\n".join(buf))
            # Keep last line as 1-line overlap context if small
            overlap = buf[-1] if len(buf[-1]) <= 160 else ""
            buf = [overlap] if overlap else []
            buf_len = len(overlap)

        buf.append(stripped)
        buf_len += len(stripped) + 1

    if buf:
        chunks.append("\n".join(buf))
    return chunks


class MemorybaseStore:
    """
    Persistent vector knowledge base for AI_Mind nodes supporting 200K+ token
    line-structured rule sets with top-K semantic retrieval.
    """

    def __init__(self, memorybase_id: str) -> None:
        safe_id = "".join(c for c in memorybase_id if c.isalnum() or c in ("_", "-")) or f"mb_{uuid.uuid4().hex[:8]}"
        self.id = safe_id
        self.dir = get_automations_dir() / "memorybases" / safe_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.meta_path = self.dir / "meta.json"
        self.raw_path = self.dir / "rules.txt"
        self.chunks_path = self.dir / "chunks.json"

    def _get_chroma_collection(self):
        if chromadb is None:
            return None
        chroma_dir = self.dir / "chroma"
        chroma_dir.mkdir(parents=True, exist_ok=True)
        settings = chromadb.config.Settings(anonymized_telemetry=False)
        client = chromadb.PersistentClient(path=str(chroma_dir), settings=settings)
        return client.get_or_create_collection(name=f"mb_{self.id}", metadata={"hnsw:space": "cosine"})

    def get_meta(self) -> Dict[str, Any]:
        if self.meta_path.exists():
            try:
                return json.loads(self.meta_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {
            "id": self.id,
            "name": self.id,
            "description": "",
            "chunk_count": 0,
            "line_count": 0,
            "approx_tokens": 0,
            "updated_at": 0.0,
        }

    def ingest_rules(
        self,
        raw_text: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        append: bool = False,
    ) -> Dict[str, Any]:
        text = raw_text or ""
        if append and self.raw_path.exists():
            prev = self.raw_path.read_text(encoding="utf-8")
            text = f"{prev.rstrip()}\n{text}" if prev.strip() else text

        self.raw_path.write_text(text, encoding="utf-8")
        chunks = _chunk_rules_by_lines(text)
        line_count = len([ln for ln in text.splitlines() if ln.strip()])
        approx_tokens = max(1, len(text) // 4) if text.strip() else 0

        # Persist raw chunk index cleanly as backup + hybrid keyword scorer
        chunk_records = [
            {
                "id": f"rule_{idx}",
                "text": chunk,
                "vec": _hash_embed_text(chunk),
            }
            for idx, chunk in enumerate(chunks)
        ]
        self.chunks_path.write_text(
            json.dumps([{"id": r["id"], "text": r["text"]} for r in chunk_records], ensure_ascii=False),
            encoding="utf-8",
        )

        # Index into ChromaDB in batches (handles 200K+ tokens smoothly)
        chroma_ok = False
        if chromadb is not None:
            try:
                chroma_dir = self.dir / "chroma"
                chroma_dir.mkdir(parents=True, exist_ok=True)
                settings = chromadb.config.Settings(anonymized_telemetry=False)
                client = chromadb.PersistentClient(path=str(chroma_dir), settings=settings)
                col_name = f"mb_{self.id}"
                try:
                    client.delete_collection(col_name)
                except Exception:
                    pass
                col = client.get_or_create_collection(name=col_name, metadata={"hnsw:space": "cosine"})

                batch_size = 250
                for start in range(0, len(chunk_records), batch_size):
                    batch = chunk_records[start : start + batch_size]
                    col.add(
                        ids=[b["id"] for b in batch],
                        documents=[b["text"] for b in batch],
                        embeddings=[b["vec"] for b in batch],
                        metadatas=[{"chunk_index": start + i} for i in range(len(batch))],
                    )
                chroma_ok = True
            except Exception:
                chroma_ok = False

        prev_meta = self.get_meta()
        meta = {
            "id": self.id,
            "name": name or prev_meta.get("name") or self.id,
            "description": description if description is not None else prev_meta.get("description", ""),
            "chunk_count": len(chunks),
            "line_count": line_count,
            "approx_tokens": approx_tokens,
            "backend": "chromadb" if chroma_ok else "local_dense",
            "updated_at": time.time(),
        }
        self.meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        return meta

    def query_rules(self, query_text: str, top_k: int = 3) -> List[Dict[str, Any]]:
        """Retrieve top-K most relevant rule blocks combining vector similarity and keyword overlap."""
        q_clean = (query_text or "").strip()
        if not q_clean:
            return []
        q_vec = _hash_embed_text(q_clean)
        q_tokens = {w for w in re.findall(r"[a-z0-9_]+", q_clean.lower()) if len(w) >= 2}

        candidates: Dict[str, Dict[str, Any]] = {}

        # 1. ChromaDB HNSW vector query (oversample slightly for hybrid rerank)
        col = self._get_chroma_collection()
        if col is not None:
            try:
                count = col.count()
                if count > 0:
                    fetch_n = min(count, max(top_k * 4, 12))
                    res = col.query(query_embeddings=[q_vec], n_results=fetch_n)
                    ids = (res.get("ids") or [[]])[0]
                    docs = (res.get("documents") or [[]])[0]
                    dists = (res.get("distances") or [[]])[0]
                    for cid, doc, dist in zip(ids, docs, dists):
                        cos_sim = max(0.0, 1.0 - float(dist))
                        candidates[cid] = {"id": cid, "text": doc, "vec_score": cos_sim}
            except Exception:
                pass

        # 2. Fallback or augment from local chunks.json
        if not candidates and self.chunks_path.exists():
            try:
                chunks = json.loads(self.chunks_path.read_text(encoding="utf-8"))
                for rec in chunks:
                    vec = _hash_embed_text(rec["text"])
                    cos_sim = sum(a * b for a, b in zip(q_vec, vec))
                    candidates[rec["id"]] = {"id": rec["id"], "text": rec["text"], "vec_score": cos_sim}
            except Exception:
                pass

        if not candidates:
            return []

        # Hybrid score: dense cosine + exact token recall bonus
        scored: List[Dict[str, Any]] = []
        for rec in candidates.values():
            doc_low = rec["text"].lower()
            doc_tokens = set(re.findall(r"[a-z0-9_]+", doc_low))
            overlap = len(q_tokens & doc_tokens) / max(1, len(q_tokens)) if q_tokens else 0.0
            final_score = (0.62 * float(rec["vec_score"])) + (0.38 * overlap)
            scored.append({
                "id": rec["id"],
                "text": rec["text"],
                "score": round(final_score, 4),
            })

        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[: max(1, top_k)]


def list_memorybases() -> List[Dict[str, Any]]:
    mb_root = get_automations_dir() / "memorybases"
    items: List[Dict[str, Any]] = []
    for d in sorted(mb_root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if d.is_dir():
            store = MemorybaseStore(d.name)
            items.append(store.get_meta())
    return items


def delete_memorybase(memorybase_id: str) -> bool:
    import shutil
    safe_id = "".join(c for c in memorybase_id if c.isalnum() or c in ("_", "-"))
    target = get_automations_dir() / "memorybases" / safe_id
    if target.exists() and target.is_dir():
        shutil.rmtree(target)
        return True
    return False
