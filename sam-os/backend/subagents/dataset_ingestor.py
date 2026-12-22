from __future__ import annotations

import csv
import io
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from memory.episodic_graph import EpisodicMemory, extract_auto_entities


_ENTITY_COL_HINTS = (
    "id", "sku", "code", "name", "title", "product", "item", "category",
    "brand", "model", "status", "plan", "tier", "city", "country", "email",
    "phone", "tag", "topic", "department", "order", "ticket",
)


def _chunk_text_blocks(raw_text: str, max_chars: int = 650, max_lines: int = 14) -> List[Dict[str, Any]]:
    """Split prose/markdown/PDF text into coherent chunks preserving active section headings as entities."""
    chunks: List[Dict[str, Any]] = []
    current_heading = ""
    buf: List[str] = []
    buf_len = 0

    def _flush() -> None:
        nonlocal buf, buf_len
        if not buf:
            return
        body = "\n".join(buf).strip()
        if body:
            ents = extract_auto_entities(body, max_entities=6)
            if current_heading:
                ents = [current_heading, *[e for e in ents if e.lower() != current_heading.lower()]]
            chunks.append({
                "content": f"[{current_heading}] {body}" if current_heading and not body.startswith(f"[{current_heading}]") else body,
                "entities": ents[:8],
            })
        buf = []
        buf_len = 0

    for raw_line in (raw_text or "").splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped:
            if buf and buf_len >= 220:
                _flush()
            continue

        # Detect Markdown headings or uppercase section labels
        if re.match(r"^#{1,4}\s+\S", stripped):
            _flush()
            current_heading = re.sub(r"^#{1,4}\s+", "", stripped)[:80].strip()
            continue

        if len(stripped) > max_chars:
            _flush()
            step = max(200, max_chars - 80)
            for start in range(0, len(stripped), step):
                piece = stripped[start : start + max_chars].strip()
                if piece:
                    ents = extract_auto_entities(piece, max_entities=6)
                    if current_heading:
                        ents = [current_heading, *ents]
                    chunks.append({
                        "content": f"[{current_heading}] {piece}" if current_heading else piece,
                        "entities": ents[:8],
                    })
            continue

        if buf and (buf_len + len(stripped) + 1 > max_chars or len(buf) >= max_lines):
            overlap = buf[-1] if len(buf[-1]) <= 140 else ""
            _flush()
            if overlap:
                buf.append(overlap)
                buf_len = len(overlap)

        buf.append(stripped)
        buf_len += len(stripped) + 1

    _flush()
    return chunks


def _extract_row_entities(row: Dict[str, Any], source_label: str) -> List[str]:
    ents: List[str] = []
    seen: set[str] = set()
    if source_label:
        seen.add(source_label.lower())
        ents.append(source_label)
    for k, v in row.items():
        val = str(v if v is not None else "").strip()
        if not val or val.lower() in ("none", "null", "nan", "n/a"):
            continue
        k_low = str(k or "").strip().lower()
        if any(h in k_low for h in _ENTITY_COL_HINTS) or (len(val) <= 42 and " " not in val):
            low = val.lower()
            if low not in seen and len(low) >= 2:
                seen.add(low)
                ents.append(val[:64])
                if len(ents) >= 8:
                    break
    if len(ents) <= 1:
        text_join = " ".join(str(v) for v in row.values() if v is not None)
        for auto_e in extract_auto_entities(text_join, max_entities=5):
            if auto_e.lower() not in seen:
                seen.add(auto_e.lower())
                ents.append(auto_e)
    return ents[:10]


def _rows_to_items(rows: List[Dict[str, Any]], source_name: str) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for idx, row in enumerate(rows, start=1):
        parts = []
        for k, v in row.items():
            sval = str(v if v is not None else "").strip()
            if sval and sval.lower() not in ("nan", "none"):
                parts.append(f"{str(k).strip()}: {sval}")
        if not parts:
            continue
        content = f"[{source_name} #{idx}] " + " | ".join(parts)
        items.append({
            "content": content[:1400],
            "entities": _extract_row_entities(row, source_name),
            "metadata": {"source": source_name, "row_index": idx, "kind": "dataset_row"},
        })
    return items


def _parse_bytes_to_items(raw_bytes: bytes, filename: str, source_name: str = "") -> List[Dict[str, Any]]:
    ext = Path(filename or "dataset.txt").suffix.lower()
    label = (source_name or Path(filename or "dataset").stem or "dataset").strip()

    if ext in (".csv", ".tsv"):
        text = raw_bytes.decode("utf-8", errors="replace")
        delim = "\t" if ext == ".tsv" else ","
        reader = csv.DictReader(io.StringIO(text), delimiter=delim)
        rows = [dict(r) for r in reader]
        if rows:
            return _rows_to_items(rows, label)

    if ext in (".xlsx", ".xlsm", ".xls"):
        try:
            import openpyxl

            wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
            all_items: List[Dict[str, Any]] = []
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                rows_iter = ws.iter_rows(values_only=True)
                header_raw = next(rows_iter, None)
                if not header_raw:
                    continue
                headers = [str(h or f"col_{i}").strip() for i, h in enumerate(header_raw)]
                sheet_rows: List[Dict[str, Any]] = []
                for row_vals in rows_iter:
                    if not any(v is not None and str(v).strip() for v in row_vals):
                        continue
                    sheet_rows.append({
                        headers[i] if i < len(headers) else f"col_{i}": row_vals[i]
                        for i in range(len(row_vals))
                    })
                if sheet_rows:
                    sheet_label = f"{label}:{sheet_name}" if len(wb.sheetnames) > 1 else label
                    all_items.extend(_rows_to_items(sheet_rows, sheet_label))
            if all_items:
                return all_items
        except Exception as exc:
            raise ValueError(f"Failed parsing Excel spreadsheet '{filename}': {exc}") from exc

    if ext == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(raw_bytes))
            page_texts: List[str] = []
            for pidx, page in enumerate(reader.pages, start=1):
                txt = (page.extract_text() or "").strip()
                if txt:
                    page_texts.append(f"## Page {pidx}\n{txt}")
            joined = "\n\n".join(page_texts)
            chunks = _chunk_text_blocks(joined)
            return [
                {
                    "content": f"[{label}] {c['content']}",
                    "entities": [label, *[e for e in c["entities"] if e.lower() != label.lower()]][:10],
                    "metadata": {"source": label, "kind": "pdf_chunk"},
                }
                for c in chunks
            ]
        except Exception as exc:
            raise ValueError(f"Failed parsing PDF '{filename}': {exc}") from exc

    if ext in (".json", ".jsonl"):
        text = raw_bytes.decode("utf-8", errors="replace").strip()
        try:
            if ext == ".jsonl":
                records = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
            else:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    # Check common wrapper keys like {"items": [...]} or {"records": [...]}
                    list_val = next((v for v in parsed.values() if isinstance(v, list) and v and isinstance(v[0], dict)), None)
                    records = list_val if list_val is not None else [parsed]
                elif isinstance(parsed, list):
                    records = parsed
                else:
                    records = [{"value": parsed}]
            dict_rows = [r if isinstance(r, dict) else {"value": r} for r in records]
            if dict_rows:
                return _rows_to_items(dict_rows, label)
        except Exception:
            pass

    # Fallback: plain text / markdown / unknown text file
    text = raw_bytes.decode("utf-8", errors="replace")
    chunks = _chunk_text_blocks(text)
    return [
        {
            "content": c["content"],
            "entities": [label, *[e for e in c["entities"] if e.lower() != label.lower()]][:10] if label else c["entities"],
            "metadata": {"source": label, "kind": "text_chunk"},
        }
        for c in chunks
    ]


def _datasets_manifest_path(mem_dir: Path) -> Path:
    return mem_dir / "datasets.json"


def list_subagent_datasets(mem_dir: Path) -> List[Dict[str, Any]]:
    p = _datasets_manifest_path(mem_dir)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def ingest_subagent_dataset(
    *,
    mem_dir: Path,
    raw_bytes: Optional[bytes] = None,
    raw_text: Optional[str] = None,
    file_path: Optional[str] = None,
    filename: str = "dataset.txt",
    dataset_name: str = "",
    replace_knowledge: bool = False,
) -> Dict[str, Any]:
    """
    Ingest a small or large dataset (CSV, XLSX, PDF, JSON, Markdown, TXT) into a Subagent's
    permanent `knowledge` HippoGraph partition with transactional SQLite/FTS5/graph indexing.
    """
    mem_dir.mkdir(parents=True, exist_ok=True)
    resolved_name = dataset_name.strip()

    if file_path:
        src = Path(file_path).expanduser().resolve()
        if not src.exists() or not src.is_file():
            raise FileNotFoundError(f"Dataset file not found: {src}")
        raw_bytes = src.read_bytes()
        filename = src.name
        if not resolved_name:
            resolved_name = src.stem
    elif raw_bytes is None:
        raw_bytes = (raw_text or "").encode("utf-8")

    if not raw_bytes or not raw_bytes.strip():
        raise ValueError("Dataset content is empty.")

    if not resolved_name:
        resolved_name = Path(filename or "dataset").stem or "dataset"

    items = _parse_bytes_to_items(raw_bytes, filename=filename, source_name=resolved_name)
    if not items:
        raise ValueError(f"Could not extract any indexable records from '{filename}'.")

    episodic = EpisodicMemory(db_dir=str(mem_dir))
    if replace_knowledge:
        episodic.clear_scope("knowledge")
        _datasets_manifest_path(mem_dir).write_text("[]", encoding="utf-8")

    t0 = time.time()
    saved_ids = episodic.store_many(items, scope="knowledge", immortal=True)
    elapsed_ms = round((time.time() - t0) * 1000.0, 2)

    manifests = list_subagent_datasets(mem_dir)
    record = {
        "dataset_id": f"ds_{uuid.uuid4().hex[:8]}",
        "name": resolved_name,
        "filename": filename,
        "chunks_indexed": len(saved_ids),
        "bytes": len(raw_bytes),
        "elapsed_ms": elapsed_ms,
        "ingested_at": time.time(),
    }
    manifests.insert(0, record)
    _datasets_manifest_path(mem_dir).write_text(
        json.dumps(manifests[:100], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    return {
        **record,
        "stats": episodic.get_stats(),
    }
