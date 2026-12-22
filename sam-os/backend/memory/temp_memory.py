from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Optional


class TempMemory:
    """Temporary working task memory for multi-item batch workflows.

    Persisted at ~/.config/sam-os/temp_memory.json to survive step/process boundaries,
    allowing SAM to maintain state across multi-turn workflows (e.g. processing 20 leads one-by-one).
    """

    def __init__(self, file_path: str | Path | None = None) -> None:
        if file_path:
            self._file_path = Path(file_path)
        else:
            self._file_path = Path.home() / ".config" / "sam-os" / "temp_memory.json"

        self._ensure_dir()
        self._data: dict[str, Any] = {
            "store": {},
            "queues": {},
            "results": {},
            "tables": {},
        }
        self._load()

    def _ensure_dir(self) -> None:
        try:
            self._file_path.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

    def _load(self) -> None:
        if self._file_path.exists():
            try:
                with open(self._file_path, "r", encoding="utf-8") as f:
                    content = json.load(f)
                    if isinstance(content, dict):
                        self._data = {
                            "store": content.get("store", {}),
                            "queues": content.get("queues", {}),
                            "results": content.get("results", {}),
                            "tables": content.get("tables", {}),
                        }
            except Exception:
                # Corrupted or locked; start fresh
                self._data = {"store": {}, "queues": {}, "results": {}, "tables": {}}

    def _save(self) -> None:
        self._ensure_dir()
        try:
            temp_path = self._file_path.with_suffix(".tmp")
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2, ensure_ascii=False)
            temp_path.replace(self._file_path)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------
    @property
    def tables(self) -> dict[str, list[dict[str, Any]]]:
        """Returns mapping of table_name -> list of records."""
        self._load()
        tables_dict: dict[str, list[dict[str, Any]]] = {}
        for tname, tinfo in self._data.get("tables", {}).items():
            if isinstance(tinfo, dict):
                tables_dict[tname] = list(tinfo.get("records", []))
            elif isinstance(tinfo, list):
                tables_dict[tname] = list(tinfo)
        return tables_dict

    @property
    def data(self) -> dict[str, Any]:
        """Returns internal raw data dictionary."""
        self._load()
        return self._data

    # ------------------------------------------------------------------
    # Key-Value Storage
    # ------------------------------------------------------------------
    def set(self, key: str, value: Any) -> None:
        """Save any key-value data (strings, dicts, extracted numbers, cursor)."""
        self._load()
        self._data["store"][str(key)] = value
        self._save()

    def get(self, key: str, default: Any = None) -> Any:
        """Read saved data."""
        self._load()
        return self._data["store"].get(str(key), default)

    def delete(self, key: str) -> None:
        """Delete a saved key."""
        self._load()
        if str(key) in self._data["store"]:
            del self._data["store"][str(key)]
            self._save()

    # ------------------------------------------------------------------
    # Batch Queue Operations
    # ------------------------------------------------------------------
    def set_queue(self, queue_name: str, items: list[Any]) -> None:
        """Stores a batch list (e.g. 20 leads: [{'name': '...', 'id': '...'}, ...])."""
        self._load()
        self._data["queues"][queue_name] = {
            "items": list(items),
            "cursor": 0,
            "total": len(items),
        }
        self._save()

    def next_in_queue(self, queue_name: str) -> dict[str, Any]:
        """Pops/advances the pointer to the next pending item.

        Returns:
            {'current_item': item, 'index': idx, 'remaining': count, 'total': total}
        """
        self._load()
        q = self._data["queues"].get(queue_name)
        if not q or not isinstance(q, dict):
            return {"current_item": None, "index": -1, "remaining": 0, "total": 0}

        items = q.get("items", [])
        total = len(items)
        cursor = q.get("cursor", 0)

        if cursor >= total:
            return {"current_item": None, "index": cursor, "remaining": 0, "total": total}

        current_item = items[cursor]
        next_cursor = cursor + 1
        q["cursor"] = next_cursor
        remaining = total - next_cursor

        self._data["queues"][queue_name] = q
        self._save()

        return {
            "current_item": current_item,
            "index": cursor,
            "remaining": remaining,
            "total": total,
        }

    def peek_queue(self, queue_name: str) -> dict[str, Any]:
        """Look at the next item in the queue without advancing cursor."""
        self._load()
        q = self._data["queues"].get(queue_name)
        if not q or not isinstance(q, dict):
            return {"current_item": None, "index": -1, "remaining": 0, "total": 0}

        items = q.get("items", [])
        total = len(items)
        cursor = q.get("cursor", 0)

        if cursor >= total:
            return {"current_item": None, "index": cursor, "remaining": 0, "total": total}

        return {
            "current_item": items[cursor],
            "index": cursor,
            "remaining": total - cursor,
            "total": total,
        }

    def has_active_queue(self) -> bool:
        """Check if any queue has remaining items to process."""
        self._load()
        for q_name, q in self._data.get("queues", {}).items():
            if isinstance(q, dict):
                items = q.get("items", [])
                cursor = q.get("cursor", 0)
                if cursor < len(items):
                    return True
        return False

    def get_queue_remaining(self, queue_name: str | None = None) -> int:
        """Return count of remaining items across queues or for a specific queue."""
        self._load()
        if queue_name:
            q = self._data.get("queues", {}).get(queue_name)
            if q and isinstance(q, dict):
                items = q.get("items", [])
                cursor = q.get("cursor", 0)
                return max(0, len(items) - cursor)
            return 0

        total_rem = 0
        for q in self._data.get("queues", {}).values():
            if isinstance(q, dict):
                items = q.get("items", [])
                cursor = q.get("cursor", 0)
                total_rem += max(0, len(items) - cursor)
        return total_rem

    # ------------------------------------------------------------------
    # Results Accumulator
    # ------------------------------------------------------------------
    def append_result(self, list_key: str, item_result: Any) -> None:
        """Appends a processed result (e.g. status of Lead #1) to an accumulator list."""
        self._load()
        if list_key not in self._data["results"] or not isinstance(self._data["results"][list_key], list):
            self._data["results"][list_key] = []
        self._data["results"][list_key].append(item_result)
        self._save()

    def get_results(self, list_key: str) -> list[Any]:
        """Get accumulated results for a list key."""
        self._load()
        return list(self._data["results"].get(list_key, []))

    # ------------------------------------------------------------------
    # Structured Tabular Data Store & Operations
    # ------------------------------------------------------------------
    def store_table(self, table_name: str, records: list[Any], headers: Optional[list[str]] = None) -> int:
        """Store structured records (list of dicts or list of lists) under table_name."""
        self._load()
        if not isinstance(records, list):
            records = list(records)

        computed_headers = list(headers) if headers else []
        norm_records: list[dict[str, Any]] = []
        if records and isinstance(records[0], dict):
            if not computed_headers:
                computed_headers = list(records[0].keys())
            norm_records = records
        elif records and isinstance(records[0], (list, tuple)):
            if not computed_headers:
                computed_headers = [f"col_{i+1}" for i in range(len(records[0]))]
            for r in records:
                norm_records.append({col: (r[idx] if idx < len(r) else "") for idx, col in enumerate(computed_headers)})
        else:
            computed_headers = computed_headers or ["value"]
            for r in records:
                norm_records.append({"value": r})

        if "tables" not in self._data:
            self._data["tables"] = {}

        self._data["tables"][table_name] = {
            "headers": computed_headers,
            "records": norm_records,
            "updated_at": time.time(),
        }
        self._save()
        return len(norm_records)

    def get_table(self, table_name: str) -> list[dict[str, Any]]:
        """Retrieve all records for a stored table."""
        self._load()
        t = self._data.get("tables", {}).get(table_name)
        if not t or not isinstance(t, dict):
            return []
        return list(t.get("records", []))

    def get_table_headers(self, table_name: str) -> list[str]:
        """Get column headers for a stored table."""
        self._load()
        t = self._data.get("tables", {}).get(table_name)
        if not t or not isinstance(t, dict):
            return []
        return list(t.get("headers", []))

    def add_record(self, table_name: str, record: dict[str, Any]) -> None:
        """Append a single record to a stored table."""
        self._load()
        if "tables" not in self._data:
            self._data["tables"] = {}
        if table_name not in self._data["tables"]:
            headers = list(record.keys()) if isinstance(record, dict) else ["value"]
            self._data["tables"][table_name] = {"headers": headers, "records": []}
        t = self._data["tables"][table_name]
        t["records"].append(record)
        if isinstance(record, dict):
            for k in record.keys():
                if k not in t["headers"]:
                    t["headers"].append(k)
        self._save()

    def filter_table(self, table_name: str, filter_func=None, **conditions) -> list[dict[str, Any]]:
        """Filter table records by exact or substring match (e.g. region='india') or custom function."""
        records = self.get_table(table_name)
        if filter_func and callable(filter_func):
            return [r for r in records if filter_func(r)]

        if not conditions:
            return records

        filtered = []
        for r in records:
            match = True
            for k, target_val in conditions.items():
                val = r.get(k)
                if val is None:
                    match = False
                    break
                target_str = str(target_val).strip().lower()
                val_str = str(val).strip().lower()
                if target_str not in val_str:
                    match = False
                    break
            if match:
                filtered.append(r)
        return filtered

    def export_table_to_excel(self, table_name: str, filepath: Optional[str] = None) -> str:
        """Export stored table to a nicely formatted Excel (.xlsx) file."""
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment

        records = self.get_table(table_name)
        headers = self.get_table_headers(table_name)

        if not filepath:
            desktop_dir = Path.home() / "Desktop"
            if not desktop_dir.exists():
                desktop_dir = Path.home()
            filepath = str(desktop_dir / f"{table_name}.xlsx")

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = table_name[:31]

        header_fill = PatternFill(start_color="1F497D", end_color="1F497D", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        center_align = Alignment(horizontal="center", vertical="center")

        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = center_align

        for r in records:
            row_vals = [r.get(h, "") for h in headers]
            ws.append(row_vals)

        for col in ws.columns:
            max_len = max(len(str(cell.value or "")) for cell in col)
            col_letter = openpyxl.utils.get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 4, 12)

        wb.save(filepath)
        return filepath

    def export_table_to_csv(self, table_name: str, filepath: Optional[str] = None) -> str:
        """Export stored table to CSV file."""
        import csv
        records = self.get_table(table_name)
        headers = self.get_table_headers(table_name)

        if not filepath:
            desktop_dir = Path.home() / "Desktop"
            if not desktop_dir.exists():
                desktop_dir = Path.home()
            filepath = str(desktop_dir / f"{table_name}.csv")

        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=headers)
            writer.writeheader()
            writer.writerows(records)
        return filepath

    def copy_table_to_clipboard(self, table_name: str, headers: bool = True) -> str:
        """Format table as Tab-Separated Values (TSV) and copy to system clipboard for instant pasting."""
        records = self.get_table(table_name)
        col_headers = self.get_table_headers(table_name)

        lines = []
        if headers and col_headers:
            lines.append("\t".join(str(h) for h in col_headers))
        for r in records:
            lines.append("\t".join(str(r.get(h, "")) for h in col_headers))

        tsv_content = "\n".join(lines)
        try:
            from automation.os_desktop_compat import copy_to_clipboard
        except ImportError:
            from backend.automation.os_desktop_compat import copy_to_clipboard
        copy_to_clipboard(tsv_content)
        return tsv_content

    # ------------------------------------------------------------------
    # Summary & Reset
    # ------------------------------------------------------------------
    def get_prompt_summary(self) -> str:
        """Returns a compact, structured summary of all active keys, queue progress, tables, and results."""
        self._load()
        sections: list[str] = []

        tables = self._data.get("tables", {})
        if tables:
            t_lines: list[str] = []
            for tname, tinfo in tables.items():
                if isinstance(tinfo, dict):
                    recs = tinfo.get("records", [])
                    cols = tinfo.get("headers", [])
                    col_str = ", ".join(cols[:5]) + (f" (+{len(cols)-5} more)" if len(cols) > 5 else "")
                    sample = f" (Sample: {json.dumps(recs[0])[:60]})" if recs else ""
                    t_lines.append(f"• Table '{tname}': {len(recs)} records | Columns: [{col_str}]{sample}")
            if t_lines:
                sections.append("STRUCTURED TABLES & DATASETS:\n" + "\n".join(t_lines))

        queues = self._data.get("queues", {})
        if queues:
            q_lines: list[str] = []
            for name, q in queues.items():
                if not isinstance(q, dict):
                    continue
                items = q.get("items", [])
                total = len(items)
                cursor = q.get("cursor", 0)
                remaining = max(0, total - cursor)
                next_item_desc = ""
                if cursor < total:
                    next_item = items[cursor]
                    if isinstance(next_item, dict):
                        next_desc = next_item.get("name") or next_item.get("title") or next_item.get("id") or str(next_item)[:40]
                    else:
                        next_desc = str(next_item)[:40]
                    next_item_desc = f", next is Item #{cursor + 1}: {next_desc}"
                q_lines.append(f"• Queue '{name}': {cursor}/{total} completed (remaining: {remaining}){next_item_desc}")
            if q_lines:
                sections.append("ACTIVE QUEUES:\n" + "\n".join(q_lines))

        store = self._data.get("store", {})
        if store:
            s_lines = [f"• {k}: {json.dumps(v)[:120]}" for k, v in list(store.items())[:8]]
            sections.append("SAVED STATE / CURSORS:\n" + "\n".join(s_lines))

        results = self._data.get("results", {})
        if results:
            r_lines: list[str] = []
            for rk, rlist in results.items():
                if isinstance(rlist, list):
                    sample = f" (latest: {str(rlist[-1])[:60]})" if rlist else ""
                    r_lines.append(f"• '{rk}': {len(rlist)} results recorded{sample}")
            if r_lines:
                sections.append("ACCUMULATED RESULTS:\n" + "\n".join(r_lines))

        if not sections:
            return "(Temporary working memory is empty)"

        return "\n\n".join(sections)

    def clear(self) -> None:
        """Clears temporary memory when a task finishes or when requested."""
        self._data = {"store": {}, "queues": {}, "results": {}, "tables": {}}
        self._save()


# Singleton instance pre-created for direct import
temp_memory = TempMemory()
