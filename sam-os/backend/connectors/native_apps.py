from __future__ import annotations

import csv
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

from automation.chrome_connector import get_actual_chrome
from automation.terminal_runner import TerminalRunner


class NativeAppConnectors:
    """Pre-built native toolkits for WPS Office, Spreadsheets/Excel, Gmail, and Drive."""

    def __init__(self) -> None:
        self.terminal = TerminalRunner()
        self.chrome = get_actual_chrome()

    # ---- 1. WPS Office & Document Handling ----
    async def open_wps_file(self, file_path: str) -> dict[str, Any]:
        """Launch or focus WPS Office / default handler with specified document."""
        if not os.path.exists(file_path):
            return {"success": False, "error": f"File not found: {file_path}"}
        try:
            from automation.os_desktop_compat import focus_window, is_windows, open_file_or_app
        except ImportError:
            from backend.automation.os_desktop_compat import focus_window, is_windows, open_file_or_app

        base_name = Path(file_path).name
        if is_windows():
            ok = open_file_or_app(file_path)
            time.sleep(0.4)
            focus_window(target=base_name)
            return {"success": ok, "file": file_path, "action": "opened_default_app"}

        await self.terminal.run_command(f"wps '{file_path}' >/dev/null 2>&1 &")
        subprocess.run(["wmctrl", "-a", base_name], check=False)
        return {"success": True, "file": file_path, "action": "opened_in_wps"}

    # ---- 2. Spreadsheet & CSV Data Operations (Excel/WPS) ----
    def create_excel_file(
        self,
        filepath: Optional[str] = None,
        headers: Optional[list[str]] = None,
        rows: Optional[list[Any]] = None,
        auto_open: bool = True,
    ) -> dict[str, Any]:
        """Create a professional, styled Excel (.xlsx) file and optionally open it in WPS/Excel."""
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment

        rows_data = rows or []
        computed_headers = list(headers) if headers else []

        # Normalize rows
        matrix_rows = []
        if rows_data and isinstance(rows_data[0], dict):
            if not computed_headers:
                computed_headers = list(rows_data[0].keys())
            for r in rows_data:
                matrix_rows.append([r.get(h, "") for h in computed_headers])
        elif rows_data and isinstance(rows_data[0], (list, tuple)):
            if not computed_headers:
                computed_headers = [f"Col {i+1}" for i in range(len(rows_data[0]))]
            matrix_rows = [list(r) for r in rows_data]
        else:
            if not computed_headers:
                computed_headers = ["Item"]
            matrix_rows = [[r] for r in rows_data]

        try:
            from core.workspace import get_sam_workspace_dir, resolve_workspace_output_path
        except ImportError:
            from backend.core.workspace import get_sam_workspace_dir, resolve_workspace_output_path

        if not filepath:
            filepath = resolve_workspace_output_path(default_name="Spreadsheet_Output.xlsx")
        else:
            p = Path(filepath).expanduser()
            if not p.is_absolute():
                filepath = str((get_sam_workspace_dir() / p).resolve())

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"

        # Elegant Corporate Styling
        header_fill = PatternFill(start_color="1F497D", end_color="1F497D", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        center_align = Alignment(horizontal="center", vertical="center")

        ws.append(computed_headers)
        for col_idx in range(1, len(computed_headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = center_align

        for row in matrix_rows:
            ws.append(row)

        for col in ws.columns:
            max_len = max(len(str(cell.value or "")) for cell in col)
            col_letter = openpyxl.utils.get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 4, 12)

        resolved_path = str(Path(filepath).resolve())
        Path(resolved_path).parent.mkdir(parents=True, exist_ok=True)
        wb.save(resolved_path)

        # Auto open in WPS Office or OS default spreadsheet tool
        if auto_open:
            try:
                from automation.os_desktop_compat import focus_window, is_windows, open_file_or_app
            except ImportError:
                from backend.automation.os_desktop_compat import focus_window, is_windows, open_file_or_app

            if is_windows():
                open_file_or_app(resolved_path)
                time.sleep(0.5)
                focus_window(target=Path(resolved_path).name)
            else:
                subprocess.Popen(["wps", resolved_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                time.sleep(0.5)
                subprocess.run(["wmctrl", "-a", Path(resolved_path).name], check=False)

        return {
            "success": True,
            "filepath": resolved_path,
            "row_count": len(matrix_rows),
            "columns": computed_headers,
            "opened": auto_open,
        }

    def paste_table_into_active_window(
        self,
        headers: Optional[list[str]] = None,
        rows: Optional[list[Any]] = None,
    ) -> dict[str, Any]:
        """Convert table data to TSV clipboard format and trigger instant paste into active spreadsheet."""
        rows_data = rows or []
        computed_headers = list(headers) if headers else []
        lines = []

        if rows_data and isinstance(rows_data[0], dict):
            if not computed_headers:
                computed_headers = list(rows_data[0].keys())
            if computed_headers:
                lines.append("\t".join(str(h) for h in computed_headers))
            for r in rows_data:
                lines.append("\t".join(str(r.get(h, "")) for h in computed_headers))
        elif rows_data and isinstance(rows_data[0], (list, tuple)):
            if computed_headers:
                lines.append("\t".join(str(h) for h in computed_headers))
            for r in rows_data:
                lines.append("\t".join(str(val) for val in r))
        else:
            if computed_headers:
                lines.append("\t".join(str(h) for h in computed_headers))
            for r in rows_data:
                lines.append(str(r))

        tsv_data = "\n".join(lines)
        try:
            from automation.os_desktop_compat import copy_to_clipboard, key_press
        except ImportError:
            from backend.automation.os_desktop_compat import copy_to_clipboard, key_press

        copy_to_clipboard(tsv_data)
        time.sleep(0.08)
        key_press("ctrl+v")
        return {"success": True, "action": "pasted_tsv", "row_count": len(rows_data)}

    def read_excel_or_csv(self, file_path: str) -> dict[str, Any]:
        """Read any Excel (.xlsx, .xls) or CSV file into structured headers and records."""
        p = Path(file_path)
        if not p.exists():
            return {"success": False, "error": f"File does not exist: {file_path}"}

        if p.suffix.lower() in (".xlsx", ".xls"):
            import openpyxl
            wb = openpyxl.load_workbook(file_path, data_only=True)
            ws = wb.active
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                return {"success": True, "headers": [], "rows": []}
            headers = [str(c or "") for c in rows[0]]
            records = []
            for r in rows[1:]:
                records.append({headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers))})
            return {"success": True, "headers": headers, "rows": records, "count": len(records)}

        elif p.suffix.lower() == ".csv":
            with open(p, mode="r", encoding="utf-8", errors="ignore") as f:
                reader = csv.DictReader(f)
                headers = reader.fieldnames or []
                records = list(reader)
            return {"success": True, "headers": headers, "rows": records, "count": len(records)}

        return {"success": False, "error": f"Unsupported format: {p.suffix}"}

    def filter_csv_registered_users(self, file_path: str, output_path: Optional[str] = None) -> dict[str, Any]:
        """Convenience helper to extract registered users from spreadsheet/csv."""
        return self.filter_and_extract_sheet(
            file_path=file_path,
            filter_column="status",
            filter_value="registered",
            output_path=output_path,
        )

    def filter_and_extract_sheet(
        self,
        file_path: str,
        filter_column: str,
        filter_value: str,
        output_path: Optional[str] = None,
    ) -> dict[str, Any]:
        """Filter a CSV or Excel table on a specific column value and export matching rows."""
        p = Path(file_path)
        if not p.exists():
            return {"success": False, "error": f"File does not exist: {file_path}"}

        out_file = output_path or str(p.parent / f"filtered_{p.stem}.csv")
        matching_rows = []
        headers = []

        try:
            # Handle CSV
            if p.suffix.lower() == ".csv":
                with open(p, mode="r", encoding="utf-8", errors="ignore") as f:
                    reader = csv.DictReader(f)
                    headers = reader.fieldnames or []
                    # Case insensitive column matching
                    target_col = None
                    for col in headers:
                        if col.strip().lower() == filter_column.strip().lower():
                            target_col = col
                            break

                    if not target_col:
                        return {"success": False, "error": f"Column '{filter_column}' not found. Available: {headers}"}

                    for row in reader:
                        val = str(row.get(target_col, "")).strip().lower()
                        if filter_value.strip().lower() in val:
                            matching_rows.append(row)

                # Write out filtered CSV
                with open(out_file, mode="w", encoding="utf-8", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=headers)
                    writer.writeheader()
                    writer.writerows(matching_rows)

                return {
                    "success": True,
                    "total_matches": len(matching_rows),
                    "output_file": out_file,
                    "columns": headers,
                    "preview": matching_rows[:5],
                }

            return {"success": False, "error": "Only CSV/text files supported natively without external excel parser."}

        except Exception as e:
            return {"success": False, "error": str(e)}

    # ---- 3. Web Spreadsheet (Google Sheets) via Chrome ----
    async def create_google_spreadsheet(self, title: str = "New Sheet") -> dict[str, Any]:
        """Create a new Google Spreadsheet in user's active Chrome profile."""
        self.chrome.ensure_connected()
        res = self.chrome.new_tab("https://sheets.new")
        return {"success": True, "title": title, "url": "https://sheets.new", "tab": res}

    # ---- 4. Gmail Connector via Chrome ----
    async def compose_gmail(self, to: str, subject: str, body: str, send_now: bool = False) -> dict[str, Any]:
        """Open or focus Gmail in actual Chrome and compose message via Playwright."""
        return self.chrome.compose_gmail(to=to, subject=subject, body=body, send_now=send_now)


# Module-level singleton instance
native_apps = NativeAppConnectors()
