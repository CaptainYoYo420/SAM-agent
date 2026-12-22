from __future__ import annotations

import hashlib
import json
import re
import threading
from typing import Any, Dict, List

from automations.addon_registry import get_addon_registry
from automations.memorybase import MemorybaseStore, _hash_embed_text
from automations.store import list_workflows

INDEX_MEMORYBASE_ID = "sam_automations_catalog"
_INDEX_LOCK = threading.Lock()


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")


def _catalog_fingerprint(items: List[Dict[str, Any]]) -> str:
    raw = json.dumps(items, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _collect_catalog_items() -> List[Dict[str, Any]]:
    """Collect normalized metadata for all M-samscripts, Auto-samscripts, Tools, and Nodes."""
    reg = get_addon_registry()
    items: List[Dict[str, Any]] = []

    for wf in list_workflows():
        wf_type = str(wf.get("type") or "manual")
        vars_list = [str(v.get("name") or "") for v in (wf.get("variables") or []) if isinstance(v, dict) and v.get("name")]
        items.append({
            "item_type": "auto_samscript" if wf_type == "auto" else "m_samscript",
            "id": wf.get("id", ""),
            "title": wf.get("name", wf.get("id", "")),
            "group": str(wf.get("group") or ("auto_samscript" if wf_type == "auto" else "m_samscript")).strip(),
            "category": "Auto-samscript (CSV/Excel)" if wf_type == "auto" else "M-samscript (Tool)",
            "description": str(wf.get("description") or ""),
            "inputs": ", ".join(vars_list),
        })

    for t in reg.list_tools():
        m = t.get("manifest") or {}
        props = ((m.get("parameters") or {}).get("properties") or {})
        items.append({
            "item_type": "tool",
            "id": m.get("name", ""),
            "title": m.get("name", ""),
            "group": str(m.get("group") or "addon_tool").strip(),
            "category": "Tool Addon",
            "description": str(m.get("description") or ""),
            "inputs": ", ".join(props.keys()),
        })

    for n in reg.list_nodes():
        m = n.get("manifest") or {}
        fields = m.get("fields") or []
        field_summary = ", ".join(
            f"{f.get('key')}({f.get('type', 'string')})" for f in fields if isinstance(f, dict) and f.get("key")
        )
        items.append({
            "item_type": "node",
            "id": m.get("kind", ""),
            "title": m.get("title", m.get("kind", "")),
            "group": str(m.get("group") or m.get("category") or "builtin").strip(),
            "category": str(m.get("category") or ""),
            "description": str(m.get("description") or ""),
            "inputs": field_summary,
            "script_types": m.get("script_types") or ["manual", "auto"],
        })

    return items


def rebuild_automation_index(items: List[Dict[str, Any]] | None = None) -> Dict[str, Any]:
    """Rebuild the dedicated ChromaDB Memorybase indexing all samscripts, tools, and nodes."""
    with _INDEX_LOCK:
        catalog = items if items is not None else _collect_catalog_items()
        fp = _catalog_fingerprint(catalog)
        lines = []
        for it in catalog:
            lines.append(
                f"[{it['item_type']}] id={it['id']} | title={it['title']} | group={it['group']} | "
                f"category={it['category']} | inputs=[{it['inputs']}] | desc={it['description']}"
            )
        raw_text = "\n".join(lines) if lines else "[empty] no automations indexed yet"
        store = MemorybaseStore(INDEX_MEMORYBASE_ID)
        meta = store.ingest_rules(
            raw_text=raw_text,
            name="SAM Automations Catalog Index",
            description="Semantic & group index of all Samscripts, Nodes (API/MCP/Custom), and Tool Addons.",
            append=False,
        )
        meta["catalog_fingerprint"] = fp
        store.meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"status": "ok", "indexed_count": len(catalog), "memorybase": meta}


def _ensure_index_fresh(items: List[Dict[str, Any]]) -> MemorybaseStore:
    store = MemorybaseStore(INDEX_MEMORYBASE_ID)
    meta = store.get_meta()
    fp = _catalog_fingerprint(items)
    if meta.get("chunk_count", 0) == 0 or meta.get("catalog_fingerprint") != fp:
        rebuild_automation_index(items)
        store = MemorybaseStore(INDEX_MEMORYBASE_ID)
    return store


def search_automations(
    query: str = "",
    kind: str = "all",
    group: str = "",
    top_k: int = 8,
) -> Dict[str, Any]:
    """
    Search the Automation Memorybase for matching Samscripts, Nodes, or Tools.
    Auto-rebuilds the index if the live catalog changed, and surfaces Samscripts first when browsing.
    """
    items = _collect_catalog_items()
    kind_l = str(kind or "all").lower().strip()
    group_l = str(group or "").lower().strip()
    query_l = str(query or "").lstrip("/").lower().strip()

    def _matches_kind(it: Dict[str, Any]) -> bool:
        if kind_l in ("", "all"):
            return True
        if kind_l in ("samscript", "samscripts", "workflow", "workflows"):
            return it["item_type"] in ("m_samscript", "auto_samscript")
        return it["item_type"] == kind_l

    filtered = [it for it in items if _matches_kind(it)]

    # 1. Exact/substring group match returns ALL items in that API/MCP group!
    group_hits: List[Dict[str, Any]] = []
    if group_l:
        group_hits = [it for it in filtered if group_l in str(it.get("group") or "").lower()]
        if group_hits and not query_l:
            return {"status": "ok", "match_mode": "group", "count": len(group_hits), "results": group_hits}

    # Check if query directly names a registered group
    if query_l and not group_hits:
        direct_grp = [
            it for it in filtered
            if str(it.get("group") or "").lower() not in ("", "builtin", "m_samscript", "auto_samscript", "addon_tool")
            and (str(it.get("group") or "").lower() == query_l or str(it.get("group") or "").lower() in query_l)
        ]
        if direct_grp:
            group_hits = direct_grp

    # 2. Hybrid metadata + ChromaDB Memorybase semantic retrieval
    scored: Dict[str, tuple[float, Dict[str, Any]]] = {}
    for it in group_hits:
        scored[f"{it['item_type']}:{it['id']}"] = (2.0, it)

    if query_l:
        store = _ensure_index_fresh(items)
        sem_matches = store.query_rules(query_l, top_k=max(4, min(int(top_k or 8), 15)))
        sem_line_scores: Dict[str, float] = {}
        q_vec = _hash_embed_text(query_l)
        for m in sem_matches:
            for line in str(m.get("text", "")).splitlines():
                id_match = re.search(r"id=([^\s|]+)", line)
                if not id_match:
                    continue
                line_low = line.lower()
                l_vec = _hash_embed_text(line_low)
                cos = sum(a * b for a, b in zip(q_vec, l_vec))
                item_id_low = id_match.group(1).strip().lower()
                if cos > sem_line_scores.get(item_id_low, 0.0):
                    sem_line_scores[item_id_low] = cos

        q_slug = _slugify(query_l)
        q_space = q_slug.replace("_", " ")
        tokens = [t for t in q_space.split() if len(t) >= 2] or ([q_space] if q_space else [])

        for it in filtered:
            key = f"{it['item_type']}:{it['id']}"
            id_l = str(it.get("id") or "").lower().strip()
            title_l = str(it.get("title") or "").lower().strip()
            title_slug = _slugify(title_l)
            title_space = title_slug.replace("_", " ")
            title_id_blob = f"{id_l} {title_l} {title_space}"
            meta_blob = f"{it['group']} {it['category']} {it['description']} {it['inputs']}".lower()
            is_samscript = it["item_type"] in ("m_samscript", "auto_samscript")

            score = 0.0
            if query_l in (id_l, title_l) or (q_slug and q_slug in (id_l, title_slug)):
                score += 10.0
            elif title_l.startswith(query_l) or (q_slug and (title_slug.startswith(q_slug) or id_l.startswith(q_slug))):
                score += 6.0
            elif query_l in title_l or (q_slug and (q_slug in title_slug or q_slug in id_l)) or (q_space and q_space in title_space):
                score += 4.0

            if tokens:
                title_hits = sum(1 for tok in tokens if tok in title_id_blob)
                if title_hits > 0:
                    score += 1.2 * (title_hits / len(tokens))
                    if title_hits == len(tokens):
                        score += 1.5
                meta_hits = sum(1 for tok in tokens if tok in meta_blob)
                if meta_hits > 0:
                    score += 0.55 * (meta_hits / len(tokens))

            sem_cos = sem_line_scores.get(id_l, 0.0)
            if sem_cos >= 0.18:
                score += 0.65 * sem_cos

            if score > 0:
                if is_samscript:
                    score += 0.25
                prev = scored.get(key)
                if prev is None or score > prev[0]:
                    scored[key] = (score, it)

        ordered = [v[1] for v in sorted(scored.values(), key=lambda x: -x[0])]
        limit = max(len(group_hits), int(top_k or 8))
        return {"status": "ok", "match_mode": "semantic+group" if group_hits else "semantic", "count": len(ordered[:limit]), "results": ordered[:limit]}

    _ensure_index_fresh(items)
    res_list = filtered[: int(top_k or 12)]
    return {"status": "ok", "match_mode": "list", "count": len(res_list), "results": res_list}
