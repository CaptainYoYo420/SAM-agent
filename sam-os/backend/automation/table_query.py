"""SQLite-backed schema inspection & fast read-only SQL querying for large Excel/CSV files."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


_FORBIDDEN_SQL_RE = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|VACUUM|REINDEX|BEGIN|COMMIT|ROLLBACK)\b",
    re.IGNORECASE,
)


def _tables_cache_dir() -> Path:
    root = Path.home() / ".sam" / "spill" / "tables"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe_ident(raw: str, fallback: str = "col") -> str:
    clean = re.sub(r"[^a-zA-Z0-9_]+", "_", str(raw or "").strip()).strip("_")
    if not clean:
        clean = fallback
    if clean[0].isdigit():
        clean = f"c_{clean}"
    return clean.lower()


def _dedupe_headers(raw_headers: List[Any]) -> List[str]:
    seen: Dict[str, int] = {}
    out: List[str] = []
    for idx, h in enumerate(raw_headers):
        base = _safe_ident(str(h if h is not None else ""), fallback=f"col_{idx + 1}")
        cnt = seen.get(base, 0)
        seen[base] = cnt + 1
        out.append(base if cnt == 0 else f"{base}_{cnt + 1}")
    return out


def _infer_sqlite_type(samples: List[Any]) -> str:
    non_empty = [v for v in samples if v is not None and str(v).strip() != ""]
    if not non_empty:
        return "TEXT"
    int_ok = 0
    float_ok = 0
    for v in non_empty[:50]:
        if isinstance(v, bool):
            return "TEXT"
        if isinstance(v, int):
            int_ok += 1
            float_ok += 1
            continue
        if isinstance(v, float):
            float_ok += 1
            continue
        s = str(v).strip().replace(",", "")
        try:
            int(s)
            int_ok += 1
            float_ok += 1
        except ValueError:
            try:
                float(s)
                float_ok += 1
            except ValueError:
                return "TEXT"
    if int_ok == len(non_empty[:50]):
        return "INTEGER"
    if float_ok == len(non_empty[:50]):
        return "REAL"
    return "TEXT"


def _coerce_value(val: Any, col_type: str) -> Any:
    if val is None:
        return None
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return val
    s = str(val).strip()
    if s == "":
        return None
    if col_type == "INTEGER":
        try:
            return int(s.replace(",", ""))
        except ValueError:
            return s
    if col_type == "REAL":
        try:
            return float(s.replace(",", ""))
        except ValueError:
            return s
    return str(val)


def _table_cache_paths(file_path: Path) -> Tuple[Path, Path]:
    st = file_path.stat()
    key = f"{file_path.resolve()}|{st.st_mtime_ns}|{st.st_size}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]
    base = _tables_cache_dir() / digest
    return base.with_suffix(".sqlite"), base.with_suffix(".meta.json")


def _load_spreadsheet_to_sqlite(file_path: Path) -> Tuple[Path, Dict[str, Any]]:
    db_path, meta_path = _table_cache_paths(file_path)
    if db_path.exists() and meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(meta, dict) and meta.get("tables"):
                return db_path, meta
        except Exception:
            pass

    ext = file_path.suffix.lower()
    tmp_db = db_path.with_suffix(".sqlite.tmp")
    if tmp_db.exists():
        tmp_db.unlink(missing_ok=True)

    conn = sqlite3.connect(str(tmp_db))
    tables_meta: List[Dict[str, Any]] = []
    try:
        cur = conn.cursor()

        def _ingest_sheet(
            sheet_label: str,
            table_name: str,
            rows_iter: Any,
        ) -> None:
            raw_header_row: Optional[List[Any]] = None
            sample_rows: List[List[Any]] = []
            buffered_all: List[List[Any]] = []

            for row in rows_iter:
                r_list = list(row) if row is not None else []
                if raw_header_row is None:
                    if not any(v is not None and str(v).strip() != "" for v in r_list):
                        continue
                    raw_header_row = r_list
                    continue
                if len(sample_rows) < 60:
                    sample_rows.append(r_list)
                buffered_all.append(r_list)
                if len(buffered_all) >= 2000:
                    break

            if raw_header_row is None:
                return

            num_cols = max(
                len(raw_header_row),
                max((len(r) for r in sample_rows), default=0),
            )
            padded_headers = raw_header_row + [None] * (num_cols - len(raw_header_row))
            sql_cols = _dedupe_headers(padded_headers)
            display_headers = [
                str(padded_headers[i] if padded_headers[i] is not None else sql_cols[i]).strip()
                for i in range(num_cols)
            ]
            col_types = [
                _infer_sqlite_type([r[i] if i < len(r) else None for r in sample_rows])
                for i in range(num_cols)
            ]

            cols_ddl = ", ".join(f'"{sql_cols[i]}" {col_types[i]}' for i in range(num_cols))
            cur.execute(f'CREATE TABLE "{table_name}" ({cols_ddl})')
            placeholders = ", ".join("?" for _ in range(num_cols))
            insert_sql = f'INSERT INTO "{table_name}" VALUES ({placeholders})'

            total_rows = 0
            batch: List[Tuple[Any, ...]] = []

            def _row_to_tuple(r: List[Any]) -> Tuple[Any, ...]:
                return tuple(
                    _coerce_value(r[i] if i < len(r) else None, col_types[i])
                    for i in range(num_cols)
                )

            for r in buffered_all:
                batch.append(_row_to_tuple(r))
                total_rows += 1
            if batch:
                cur.executemany(insert_sql, batch)
                batch.clear()

            for row in rows_iter:
                r_list = list(row) if row is not None else []
                batch.append(_row_to_tuple(r_list))
                total_rows += 1
                if len(batch) >= 2000:
                    cur.executemany(insert_sql, batch)
                    batch.clear()
            if batch:
                cur.executemany(insert_sql, batch)
                batch.clear()

            preview_rows = [
                ["" if (i >= len(r) or r[i] is None) else str(r[i])[:120] for i in range(num_cols)]
                for r in sample_rows[:5]
            ]
            tables_meta.append({
                "sheet": sheet_label,
                "table_name": table_name,
                "row_count": total_rows,
                "col_count": num_cols,
                "columns": [
                    {"name": sql_cols[i], "label": display_headers[i], "type": col_types[i]}
                    for i in range(num_cols)
                ],
                "sample_rows": preview_rows,
            })

        if ext in (".xlsx", ".xlsm"):
            import openpyxl

            wb = openpyxl.load_workbook(str(file_path), data_only=True, read_only=True)
            try:
                used_names: Dict[str, int] = {}
                for idx, sname in enumerate(wb.sheetnames[:30]):
                    base_t = _safe_ident(sname, fallback=f"sheet_{idx + 1}")
                    cnt = used_names.get(base_t, 0)
                    used_names[base_t] = cnt + 1
                    tname = base_t if cnt == 0 else f"{base_t}_{cnt + 1}"
                    ws = wb[sname]
                    _ingest_sheet(sname, tname, ws.iter_rows(values_only=True))
            finally:
                wb.close()
        elif ext in (".csv", ".tsv"):
            delim = "\t" if ext == ".tsv" else ","
            with open(file_path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
                reader = csv.reader(f, delimiter=delim)
                _ingest_sheet(file_path.stem, "data", reader)
        else:
            raise ValueError(f"Unsupported spreadsheet extension '{ext}'. Use .xlsx, .xlsm, .csv, or .tsv.")

        # Alias first table as `data` if not already named `data`
        if tables_meta and tables_meta[0]["table_name"] != "data":
            first_t = tables_meta[0]["table_name"]
            cur.execute(f'CREATE VIEW "data" AS SELECT * FROM "{first_t}"')

        conn.commit()
    finally:
        conn.close()

    tmp_db.replace(db_path)
    meta = {
        "path": str(file_path.resolve()),
        "file_name": file_path.name,
        "size_bytes": file_path.stat().st_size,
        "tables": tables_meta,
        "default_table": "data" if tables_meta else "",
    }
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return db_path, meta


def inspect_table_schema(file_path: str) -> Dict[str, Any]:
    """Return compact schema card (sheets, row counts, column types, 5 sample rows) without dumping all rows."""
    p = Path(str(file_path or "").strip()).expanduser().resolve()
    if not p.exists() or not p.is_file():
        return {"status": "failed", "remarks": f"Spreadsheet does not exist: '{file_path}'", "result": None}
    try:
        db_path, meta = _load_spreadsheet_to_sqlite(p)
        lines = [
            f"Table Schema Card for '{p.name}' ({meta['size_bytes']} bytes, cached SQLite ready):",
        ]
        for t in meta.get("tables") or []:
            cols_txt = ", ".join(f"{c['name']}:{c['type']}" for c in t["columns"][:25])
            if len(t["columns"]) > 25:
                cols_txt += f", ... (+{len(t['columns']) - 25} more)"
            lines.append(
                f"\nSheet '{t['sheet']}' -> SQL table `{t['table_name']}` ({t['row_count']} rows x {t['col_count']} cols)"
            )
            lines.append(f"  Columns: {cols_txt}")
            if t.get("sample_rows"):
                headers = [c["name"] for c in t["columns"][:12]]
                lines.append("  Sample (first rows): " + " | ".join(headers))
                for sr in t["sample_rows"][:5]:
                    lines.append("    " + " | ".join(str(x)[:40] for x in sr[:12]))
        lines.append(
            "\nTip: Use `query_table [path, sql]` with read-only SELECT SQL (alias `data` points to the first sheet) "
            "to filter, aggregate, GROUP BY, SUM, COUNT, or sort across all rows."
        )
        summary_txt = "\n".join(lines)
        return {
            "status": "success",
            "remarks": summary_txt,
            "result": {**meta, "db_path": str(db_path), "content": summary_txt},
        }
    except Exception as exc:
        return {"status": "failed", "remarks": f"Failed to inspect spreadsheet '{p.name}': {exc}", "result": None}


def run_table_query(
    file_path: str,
    sql: str,
    limit: int = 50,
) -> Dict[str, Any]:
    """Execute a safe read-only SQL query against a cached SQLite representation of an Excel/CSV file."""
    p = Path(str(file_path or "").strip()).expanduser().resolve()
    if not p.exists() or not p.is_file():
        return {"status": "failed", "remarks": f"Spreadsheet does not exist: '{file_path}'", "result": None}

    q = str(sql or "").strip().rstrip(";").strip()
    if not q:
        return inspect_table_schema(str(p))

    first_tok = q.split(None, 1)[0].upper()
    if first_tok not in ("SELECT", "WITH", "PRAGMA", "EXPLAIN"):
        return {
            "status": "failed",
            "remarks": "Only read-only SELECT / WITH / PRAGMA / EXPLAIN SQL queries are allowed in query_table.",
            "result": None,
        }
    if _FORBIDDEN_SQL_RE.search(q):
        return {
            "status": "failed",
            "remarks": "Mutating SQL keywords are blocked in query_table (read-only engine).",
            "result": None,
        }

    eff_limit = max(1, min(200, int(limit or 50)))
    try:
        db_path, meta = _load_spreadsheet_to_sqlite(p)
        uri = f"file:{db_path}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=10.0)
        try:
            cur = conn.cursor()
            cur.execute(q)
            col_names = [d[0] for d in (cur.description or [])]
            fetched = cur.fetchmany(eff_limit + 1)
            truncated = len(fetched) > eff_limit
            rows = fetched[:eff_limit]
        finally:
            conn.close()

        str_rows = [["" if v is None else str(v) for v in r] for r in rows]
        if not col_names:
            return {"status": "success", "remarks": "Query executed (0 columns returned).", "result": {"columns": [], "rows": []}}

        md_lines = [
            f"Query on '{p.name}' returned {len(str_rows)} row(s)" + (f" (capped at {eff_limit}; add WHERE/LIMIT for more)." if truncated else "."),
            "| " + " | ".join(col_names) + " |",
            "| " + " | ".join("---" for _ in col_names) + " |",
        ]
        for r in str_rows:
            md_lines.append("| " + " | ".join(c.replace("\n", " ")[:120] for c in r) + " |")

        table_md = "\n".join(md_lines)
        if len(table_md) > 6000:
            spill_file = _tables_cache_dir() / f"query_{os.getpid()}_{abs(hash(q)) % 100000}.txt"
            spill_file.write_text(table_md, encoding="utf-8")
            table_md = table_md[:5600] + f"\n... (truncated; full result saved at {spill_file})"

        return {
            "status": "success",
            "remarks": table_md,
            "result": {
                "path": str(p),
                "sql": q,
                "columns": col_names,
                "rows": str_rows,
                "row_count": len(str_rows),
                "truncated": truncated,
                "tables": [t["table_name"] for t in (meta.get("tables") or [])],
            },
        }
    except Exception as exc:
        return {"status": "failed", "remarks": f"SQL query error on '{p.name}': {exc}", "result": None}
