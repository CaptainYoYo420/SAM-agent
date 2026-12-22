from __future__ import annotations

import csv
import os
import time
from typing import Any, Optional
from workers.base_worker import BaseHeadlessWorker


class ExcelWorker(BaseHeadlessWorker):
    """Headless Data Worker for reading and summarizing CSV, TSV, and Excel spreadsheets.

    Processes large tabular files out-of-band so that multi-thousand row workbooks
    never pollute SAM's LLM context window.
    """

    def __init__(self) -> None:
        super().__init__(
            name="excel_worker",
            description="Reads and summarizes large CSV, TSV, and Excel workbooks, extracting schemas, row counts, column metrics, and filtered subsets.",
            capabilities=["csv_summary", "excel_inspection", "column_filtering", "outlier_detection"],
        )

    async def run(self, target: str, instructions: str = "") -> dict[str, Any]:
        start_time = time.time()
        file_path = os.path.expanduser(target.strip())

        if not os.path.isfile(file_path):
            return {
                "worker": self.name,
                "success": False,
                "summary": f"File not found: '{file_path}'",
                "metrics": {"duration_sec": round(time.time() - start_time, 3)},
                "data": {},
            }

        file_size_kb = round(os.path.getsize(file_path) / 1024, 1)
        ext = os.path.splitext(file_path)[1].lower()

        # Handle CSV / TSV
        if ext in (".csv", ".tsv", ".txt"):
            delimiter = "\t" if ext == ".tsv" else ","
            return self._process_delimited(file_path, delimiter, file_size_kb, instructions, start_time)

        # Handle XLSX / XLS
        elif ext in (".xlsx", ".xls"):
            return self._process_excel(file_path, file_size_kb, instructions, start_time)

        else:
            return {
                "worker": self.name,
                "success": False,
                "summary": f"Unsupported spreadsheet format '{ext}'. Supported: .csv, .tsv, .xlsx, .xls",
                "metrics": {"duration_sec": round(time.time() - start_time, 3)},
                "data": {},
            }

    def _process_delimited(
        self, file_path: str, delimiter: str, file_size_kb: float, instructions: str, start_time: float
    ) -> dict[str, Any]:
        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                reader = csv.reader(f, delimiter=delimiter)
                headers = next(reader, [])
                headers = [h.strip() for h in headers if h.strip()]

                rows: list[list[str]] = []
                total_rows = 0
                matching_rows: list[list[str]] = []
                keyword = instructions.lower().strip() if instructions else ""

                for r in reader:
                    total_rows += 1
                    if len(rows) < 5:
                        rows.append(r)
                    if keyword and any(keyword in str(cell).lower() for cell in r):
                        if len(matching_rows) < 10:
                            matching_rows.append(r)

            duration = round(time.time() - start_time, 3)
            headers_str = ", ".join(f"`{h}`" for h in headers[:15])
            if len(headers) > 15:
                headers_str += f" (+{len(headers) - 15} more)"

            summary_lines = [
                f"📊 **Spreadsheet Overview ({os.path.basename(file_path)})**",
                f"- **Size:** {file_size_kb} KB | **Rows:** {total_rows:,} | **Columns ({len(headers)}):** {headers_str}",
            ]

            if rows:
                sample_preview = " | ".join(headers[:5]) + "\n"
                sample_preview += "\n".join(" | ".join(r[:5]) for r in rows[:3])
                summary_lines.append(f"- **Sample Records:**\n```\n{sample_preview}\n```")

            if keyword and matching_rows:
                summary_lines.append(
                    f"- **Matches for '{keyword}' ({len(matching_rows)} sampled):**\n"
                    + "\n".join(f"  • {', '.join(r[:4])}" for r in matching_rows[:5])
                )
            elif keyword:
                summary_lines.append(f"- **Matches for '{keyword}':** No matching rows found.")

            full_summary = self.truncate_summary("\n".join(summary_lines))
            return {
                "worker": self.name,
                "success": True,
                "summary": full_summary,
                "metrics": {
                    "total_rows": total_rows,
                    "column_count": len(headers),
                    "file_size_kb": file_size_kb,
                    "duration_sec": duration,
                },
                "data": {
                    "headers": headers,
                    "sample_rows": rows,
                    "matching_rows": matching_rows,
                },
            }
        except Exception as e:
            return {
                "worker": self.name,
                "success": False,
                "summary": f"Failed reading CSV '{os.path.basename(file_path)}': {str(e)}",
                "metrics": {"duration_sec": round(time.time() - start_time, 3)},
                "data": {},
            }

    def _process_excel(
        self, file_path: str, file_size_kb: float, instructions: str, start_time: float
    ) -> dict[str, Any]:
        try:
            # Try openpyxl or pandas if installed
            import openpyxl

            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            sheet_names = wb.sheetnames
            first_sheet = wb[sheet_names[0]]

            headers: list[str] = []
            rows: list[list[str]] = []
            total_rows = 0

            for i, r in enumerate(first_sheet.iter_rows(values_only=True)):
                if i == 0:
                    headers = [str(cell) for cell in r if cell is not None]
                else:
                    total_rows += 1
                    if len(rows) < 5:
                        rows.append([str(c) if c is not None else "" for c in r])

            wb.close()
            duration = round(time.time() - start_time, 3)

            summary = (
                f"📊 **Excel Workbook Overview ({os.path.basename(file_path)})**\n"
                f"- **Sheets ({len(sheet_names)}):** {', '.join(sheet_names[:5])}\n"
                f"- **Active Sheet:** `{sheet_names[0]}` ({total_rows:,} rows, {len(headers)} columns)\n"
                f"- **Headers:** {', '.join(f'`{h}`' for h in headers[:12])}\n"
                f"- **Processed in:** {duration}s"
            )

            return {
                "worker": self.name,
                "success": True,
                "summary": self.truncate_summary(summary),
                "metrics": {
                    "sheet_count": len(sheet_names),
                    "total_rows": total_rows,
                    "duration_sec": duration,
                },
                "data": {"sheets": sheet_names, "headers": headers, "sample_rows": rows},
            }
        except ImportError:
            # Fallback if openpyxl is not installed
            return {
                "worker": self.name,
                "success": True,
                "summary": f"Excel file detected ({file_size_kb} KB). Install openpyxl for deep in-memory inspection.",
                "metrics": {"file_size_kb": file_size_kb, "duration_sec": round(time.time() - start_time, 3)},
                "data": {"file_path": file_path},
            }
        except Exception as e:
            return {
                "worker": self.name,
                "success": False,
                "summary": f"Error inspecting Excel file: {str(e)}",
                "metrics": {"duration_sec": round(time.time() - start_time, 3)},
                "data": {},
            }


class BatchPortalWorker:
    """High-speed, durable batch execution engine for repetitive spreadsheet automation (50 to 1,000+ rows).

    Supports:
    - mode = 'api_replay': Direct HTTP/REST requests via SamToolsBridge.call_action_sync('send_api_request', ...)
    - mode = 'dom_macro': Browser UI macro playback via SamToolsBridge / RecordingCompiler
    Features automatic checkpointing, row status tracking (sam_batch_status), crash recovery, and progress callbacks.
    """

    def __init__(self) -> None:
        pass

    @staticmethod
    def _substitute_string(template: str, row_dict: dict[str, Any]) -> str:
        """Replaces {{col_name}} placeholders with values from row_dict (case-insensitive)."""
        if not template or "{{" not in template:
            return template

        result = template
        pattern = re.compile(r"\{\{([A-Za-z0-9_\-\. ]+)\}\}")

        def repl(match: re.Match) -> str:
            key = match.group(1).strip()
            # Exact match
            if key in row_dict:
                return str(row_dict[key])
            # Case-insensitive match
            key_lower = key.lower()
            for rk, rv in row_dict.items():
                if str(rk).strip().lower() == key_lower:
                    return str(rv)
            return match.group(0)

        return pattern.sub(repl, result)

    @classmethod
    def _substitute_obj(cls, obj: Any, row_dict: dict[str, Any]) -> Any:
        """Recursively substitutes placeholders across strings, dictionaries, and lists."""
        if isinstance(obj, str):
            return cls._substitute_string(obj, row_dict)
        elif isinstance(obj, dict):
            return {k: cls._substitute_obj(v, row_dict) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [cls._substitute_obj(item, row_dict) for item in obj]
        return obj

    @staticmethod
    def _extract_json_path(data: Any, path: str) -> Any:
        """Extracts nested value using dot notation e.g. 'data.user.id'."""
        if not path or not isinstance(data, (dict, list)):
            return data
        parts = path.strip().split(".")
        curr = data
        for p in parts:
            if isinstance(curr, dict) and p in curr:
                curr = curr[p]
            elif isinstance(curr, list) and p.isdigit() and int(p) < len(curr):
                curr = curr[int(p)]
            else:
                return None
        return curr

    def run_batch(
        self,
        excel_path: str,
        mode: str = "api_replay",
        config: Optional[dict[str, Any]] = None,
        progress_callback: Optional[Any] = None,
    ) -> dict[str, Any]:
        """Executes high-speed batch automation across spreadsheet rows with durability checkpointing."""
        start_t = time.time()
        file_path = os.path.abspath(os.path.expanduser(excel_path.strip()))
        if not os.path.exists(file_path):
            return {
                "status": "failed",
                "remarks": f"Target spreadsheet file not found: {file_path}",
                "result": None,
            }

        cfg = config or {}
        mode = mode.lower().strip()
        rate_limit_ms = int(cfg.get("rate_limit_ms", 200 if mode == "api_replay" else 500))

        ext = os.path.splitext(file_path)[1].lower()
        if ext in (".xlsx", ".xls"):
            return self._run_excel_batch(file_path, mode, cfg, rate_limit_ms, progress_callback, start_t)
        elif ext in (".csv", ".tsv"):
            return self._run_csv_batch(file_path, mode, cfg, rate_limit_ms, progress_callback, start_t)
        else:
            return {
                "status": "failed",
                "remarks": f"Unsupported spreadsheet format '{ext}'. Must be .xlsx or .csv",
                "result": None,
            }

    def _run_excel_batch(
        self,
        file_path: str,
        mode: str,
        cfg: dict[str, Any],
        rate_limit_ms: int,
        progress_callback: Optional[Any],
        start_t: float,
    ) -> dict[str, Any]:
        import openpyxl

        wb = openpyxl.load_workbook(file_path)
        sheet = wb.active

        # Read header row
        headers = []
        for col_idx in range(1, sheet.max_column + 1):
            val = sheet.cell(row=1, column=col_idx).value
            headers.append(str(val).strip() if val is not None else f"Column_{col_idx}")

        # Check / add sam_batch_status column
        status_col_idx = None
        for idx, h in enumerate(headers, 1):
            if h.lower() == "sam_batch_status":
                status_col_idx = idx
                break

        if status_col_idx is None:
            status_col_idx = len(headers) + 1
            sheet.cell(row=1, column=status_col_idx, value="sam_batch_status")
            headers.append("sam_batch_status")

        # Response extraction column mapping
        response_paths = cfg.get("response_json_path") or {}
        extracted_col_map: dict[str, int] = {}
        if isinstance(response_paths, dict):
            for col_name in response_paths.keys():
                col_name_clean = str(col_name).strip()
                found_idx = None
                for idx, h in enumerate(headers, 1):
                    if h.lower() == col_name_clean.lower():
                        found_idx = idx
                        break
                if found_idx is None:
                    found_idx = len(headers) + 1
                    sheet.cell(row=1, column=found_idx, value=col_name_clean)
                    headers.append(col_name_clean)
                extracted_col_map[col_name_clean] = found_idx

        from automation.samtools_bridge import get_samtools_bridge
        bridge = get_samtools_bridge()

        total_rows = sheet.max_row - 1
        processed = 0
        succeeded = 0
        failed = 0
        skipped = 0

        for row_idx in range(2, sheet.max_row + 1):
            status_val = sheet.cell(row=row_idx, column=status_col_idx).value
            if status_val and str(status_val).strip() == "DONE":
                skipped += 1
                continue

            # Build row dict
            row_dict = {}
            for col_idx, h in enumerate(headers, 1):
                cell_val = sheet.cell(row=row_idx, column=col_idx).value
                row_dict[h] = "" if cell_val is None else str(cell_val).strip()

            processed += 1
            row_success = False
            row_err = ""
            resp_body_data = None

            if mode == "api_replay":
                tab_name = self._substitute_string(cfg.get("tab_name", ""), row_dict)
                endpoint = self._substitute_string(cfg.get("endpoint", ""), row_dict)
                method = cfg.get("method", "GET").upper()
                auth_type = cfg.get("auth_type", "none")
                auth_token = self._substitute_string(cfg.get("auth_token", ""), row_dict)
                body_type = cfg.get("body_type", "json")
                body_tpl = cfg.get("body_template") or cfg.get("body")
                body = self._substitute_obj(body_tpl, row_dict) if body_tpl is not None else None
                headers_tpl = cfg.get("headers") or {}
                req_headers = self._substitute_obj(headers_tpl, row_dict)
                timeout_val = int(cfg.get("timeout", 15000))

                api_payload = {
                    "tab_name": tab_name,
                    "endpoint": endpoint,
                    "method": method,
                    "body_type": body_type,
                    "timeout": timeout_val,
                }
                if auth_type and auth_type.lower() != "none":
                    api_payload["auth_type"] = auth_type
                    if auth_token:
                        api_payload["auth_token"] = auth_token
                if body is not None:
                    api_payload["body"] = body
                if req_headers:
                    api_payload["headers"] = req_headers

                dyn_to = (float(timeout_val) / 1000.0) + 5.0
                res = bridge.call_action_sync("send_api_request", api_payload, timeout=dyn_to)

                status_code = res.get("statusCode") or res.get("status_code") or res.get("responseStatus") or 200
                if res.get("status") == "SUCCESS" and int(status_code) < 400:
                    row_success = True
                    resp_body_data = res.get("body") or res.get("data") or res.get("result")
                else:
                    row_err = res.get("error") or f"HTTP {status_code}"

            elif mode == "dom_macro":
                macro_name = cfg.get("macro_name", "")
                steps_tpl = cfg.get("steps_template") or []

                if macro_name:
                    from automation.recording_compiler import get_recording_compiler
                    compiler = get_recording_compiler()
                    macro_data = compiler.load_macro(macro_name)
                    if macro_data:
                        _, resolved_steps = compiler.substitute_params(macro_data, row_dict)
                    else:
                        resolved_steps = []
                else:
                    resolved_steps = self._substitute_obj(steps_tpl, row_dict)

                macro_all_ok = True
                for step in resolved_steps:
                    target = step.get("target") or (step.get("args", [""])[0] if step.get("args") else "")
                    action = step.get("action") or (step.get("args", ["", "click"])[1] if len(step.get("args", [])) > 1 else "click")
                    value = step.get("value") or (step.get("args", ["", "", ""])[2] if len(step.get("args", [])) > 2 else None)

                    step_res = bridge.execute_dom_action(target=target, action=action, value=value)
                    if step_res.get("status") != "SUCCESS":
                        macro_all_ok = False
                        row_err = step_res.get("error") or f"Failed {action} on '{target}'"
                        break

                if macro_all_ok:
                    row_success = True
                    # Optional extraction
                    extract_sel = cfg.get("extract_selector")
                    if extract_sel:
                        scan_res = bridge.scan_dom_elements(payload={"selector": extract_sel})
                        resp_body_data = scan_res.get("elements")

            # Update row status
            if row_success:
                succeeded += 1
                sheet.cell(row=row_idx, column=status_col_idx, value="DONE")
                # Extract response fields into columns
                if resp_body_data and extracted_col_map:
                    for col_name, col_i in extracted_col_map.items():
                        path = response_paths.get(col_name, col_name)
                        extracted_val = self._extract_json_path(resp_body_data, path)
                        if extracted_val is not None:
                            sheet.cell(row=row_idx, column=col_i, value=str(extracted_val))
            else:
                failed += 1
                sheet.cell(row=row_idx, column=status_col_idx, value=f"FAILED: {row_err[:100]}")

            # Checkpoint save every 5 rows
            if processed % 5 == 0:
                wb.save(file_path)
                progress_msg = f"[Batch {processed}/{total_rows - skipped} — {succeeded} succeeded, {failed} failed]"
                if progress_callback:
                    progress_callback(progress_msg)
                logger.info(progress_msg)

            if rate_limit_ms > 0:
                time.sleep(rate_limit_ms / 1000.0)

        # Final save
        wb.save(file_path)
        wb.close()
        dur = round(time.time() - start_t, 3)

        remarks = (
            f"Batch execution completed ({mode}) for '{os.path.basename(file_path)}' in {dur}s:\n"
            f"- Total Rows: {total_rows}\n"
            f"- Processed: {processed}\n"
            f"- Succeeded: {succeeded}\n"
            f"- Failed: {failed}\n"
            f"- Skipped (already DONE): {skipped}\n"
            f"- File updated with sam_batch_status at: {file_path}"
        )
        return {
            "status": "success" if failed == 0 else ("partial" if succeeded > 0 else "failed"),
            "remarks": remarks,
            "result": {
                "file_path": file_path,
                "mode": mode,
                "total_rows": total_rows,
                "processed": processed,
                "succeeded": succeeded,
                "failed": failed,
                "skipped": skipped,
                "duration_sec": dur,
            },
        }

    def _run_csv_batch(
        self,
        file_path: str,
        mode: str,
        cfg: dict[str, Any],
        rate_limit_ms: int,
        progress_callback: Optional[Any],
        start_t: float,
    ) -> dict[str, Any]:
        """Processes CSV files with row checkpointing."""
        import csv

        rows = []
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            reader = csv.reader(f)
            headers = next(reader, [])
            rows = [list(r) for r in reader]

        status_col_idx = None
        for idx, h in enumerate(headers):
            if h.lower() == "sam_batch_status":
                status_col_idx = idx
                break

        if status_col_idx is None:
            status_col_idx = len(headers)
            headers.append("sam_batch_status")
            for r in rows:
                r.append("PENDING")

        from automation.samtools_bridge import get_samtools_bridge
        bridge = get_samtools_bridge()

        total_rows = len(rows)
        processed = 0
        succeeded = 0
        failed = 0
        skipped = 0

        def save_csv():
            with open(file_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(headers)
                writer.writerows(rows)

        for r_idx, r in enumerate(rows):
            while len(r) < len(headers):
                r.append("")

            if r[status_col_idx] == "DONE":
                skipped += 1
                continue

            row_dict = {headers[i]: r[i] for i in range(len(headers))}
            processed += 1
            row_success = False
            row_err = ""

            if mode == "api_replay":
                tab_name = self._substitute_string(cfg.get("tab_name", ""), row_dict)
                endpoint = self._substitute_string(cfg.get("endpoint", ""), row_dict)
                method = cfg.get("method", "GET").upper()
                auth_type = cfg.get("auth_type", "none")
                auth_token = self._substitute_string(cfg.get("auth_token", ""), row_dict)
                body_type = cfg.get("body_type", "json")
                body_tpl = cfg.get("body_template") or cfg.get("body")
                body = self._substitute_obj(body_tpl, row_dict) if body_tpl is not None else None
                timeout_val = int(cfg.get("timeout", 15000))

                api_payload = {
                    "tab_name": tab_name,
                    "endpoint": endpoint,
                    "method": method,
                    "body_type": body_type,
                    "timeout": timeout_val,
                }
                if auth_type and auth_type.lower() != "none":
                    api_payload["auth_type"] = auth_type
                    if auth_token:
                        api_payload["auth_token"] = auth_token
                if body is not None:
                    api_payload["body"] = body

                dyn_to = (float(timeout_val) / 1000.0) + 5.0
                res = bridge.call_action_sync("send_api_request", api_payload, timeout=dyn_to)
                status_code = res.get("statusCode") or res.get("status_code") or res.get("responseStatus") or 200
                if res.get("status") == "SUCCESS" and int(status_code) < 400:
                    row_success = True
                else:
                    row_err = res.get("error") or f"HTTP {status_code}"

            elif mode == "dom_macro":
                macro_name = cfg.get("macro_name", "")
                steps_tpl = cfg.get("steps_template") or []
                if macro_name:
                    from automation.recording_compiler import get_recording_compiler
                    compiler = get_recording_compiler()
                    macro_data = compiler.load_macro(macro_name)
                    _, resolved_steps = compiler.substitute_params(macro_data, row_dict) if macro_data else ("", [])
                else:
                    resolved_steps = self._substitute_obj(steps_tpl, row_dict)

                macro_all_ok = True
                for step in resolved_steps:
                    target = step.get("target") or (step.get("args", [""])[0] if step.get("args") else "")
                    action = step.get("action") or (step.get("args", ["", "click"])[1] if len(step.get("args", [])) > 1 else "click")
                    value = step.get("value") or (step.get("args", ["", "", ""])[2] if len(step.get("args", [])) > 2 else None)
                    step_res = bridge.execute_dom_action(target=target, action=action, value=value)
                    if step_res.get("status") != "SUCCESS":
                        macro_all_ok = False
                        row_err = step_res.get("error") or f"Failed {action} on '{target}'"
                        break
                if macro_all_ok:
                    row_success = True

            if row_success:
                succeeded += 1
                r[status_col_idx] = "DONE"
            else:
                failed += 1
                r[status_col_idx] = f"FAILED: {row_err[:100]}"

            if processed % 5 == 0:
                save_csv()
                progress_msg = f"[Batch {processed}/{total_rows - skipped} — {succeeded} succeeded, {failed} failed]"
                if progress_callback:
                    progress_callback(progress_msg)

            if rate_limit_ms > 0:
                time.sleep(rate_limit_ms / 1000.0)

        save_csv()
        dur = round(time.time() - start_t, 3)
        remarks = (
            f"CSV Batch completed ({mode}) for '{os.path.basename(file_path)}' in {dur}s:\n"
            f"- Total Rows: {total_rows}\n"
            f"- Processed: {processed}\n"
            f"- Succeeded: {succeeded}\n"
            f"- Failed: {failed}\n"
            f"- Skipped: {skipped}\n"
            f"- Updated: {file_path}"
        )
        return {
            "status": "success" if failed == 0 else ("partial" if succeeded > 0 else "failed"),
            "remarks": remarks,
            "result": {
                "file_path": file_path,
                "mode": mode,
                "total_rows": total_rows,
                "processed": processed,
                "succeeded": succeeded,
                "failed": failed,
                "skipped": skipped,
                "duration_sec": dur,
            },
        }
