"""
File, Media, Document & Research Tools for SAM-OS.

Implements handlers for:
1. Grap_text (path, "string") - Regex/text search like grep
2. Explore_folder (path, folder_name) - List all file names in a folder
3. Find_file ("file/folder name") - Search for files/folders across disk or workspace
4. Read file (folder_path, file_name) - Read plain text and code files
5. Read xlsx (folder_path, file_name, rows, columns, sheet_name) - Read Excel or CSV files via pandas
6. Read pptx (folder_path, file_name, slide_numbers) - Read PowerPoint presentations via python-pptx
7. Read pdf (folder_path, file_name, page_numbers) - Read PDF text/metadata via pypdf
8. Write xlsx (script) - Execute python script to modify or create Excel/CSV files via pandas/openpyxl
9. Write code (file_path, old_text, new_text) - Find and replace in text/code files
10. Write pptx (script) - Execute python script to create/edit PPTX files via python-pptx
11. Create pdf (html_code, [output_path]) - Render HTML/CSS/JS into PDF via WeasyPrint
12. View image (folder_path, file_name) - Load and display image (base64 data URI)
13. View video (folder_path, file_name) - Load video path/metadata/preview
14. listen file (folder_path, file_name) - Load audio (mp3/wav) file
15. Web research ("content") - Search web via DuckDuckGo / Search engine
16. edit_video (folder_path, file_name, script) - Video editing via ffmpeg / moviepy
"""

import os
import sys
import re
import glob
import json
import base64
import time
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


try:
    from core.workspace import get_sam_workspace_dir, resolve_workspace_output_path
except ImportError:
    from backend.core.workspace import get_sam_workspace_dir, resolve_workspace_output_path


def get_python_executable() -> str:
    """Returns the absolute path to a real python interpreter (never frozen sam-server.exe)."""
    try:
        from core.platform_utils import find_python_interpreter
        found = find_python_interpreter()
        if found:
            return found
    except Exception:
        pass
    if sys.executable and not getattr(sys, "frozen", False) and os.path.exists(sys.executable):
        return sys.executable
    rel_py = ("venv", "Scripts", "python.exe") if sys.platform == "win32" else ("venv", "bin", "python3")
    venv_py = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", *rel_py))
    if os.path.exists(venv_py):
        return venv_py
    return "python" if sys.platform == "win32" else "python3"


def _run_tool_python(script: str, cwd: Optional[str] = None, timeout: float = 30.0) -> Dict[str, Any]:
    try:
        from core.platform_utils import run_python_snippet
        return run_python_snippet(script, cwd=cwd, timeout=timeout)
    except Exception:
        py = get_python_executable()
        proc = subprocess.run(
            [py, "-c", script],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
        )
        return {"returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}


def cap_and_spill_output(
    tool_name: str,
    text: str,
    head_chars: int = 3500,
    tail_chars: int = 1500,
    threshold_chars: int = 5500,
) -> Tuple[str, Optional[str]]:
    """
    Bounds oversized tool text using deterministic head+tail pruning while writing
    the full raw output to ~/.sam/spill/ for optional line-ranged inspection.
    Returns (bounded_text, spill_file_path_or_None).
    """
    if not text or not isinstance(text, str):
        return text if text is not None else "", None
    if len(text) <= threshold_chars:
        return text, None

    spill_path_str: Optional[str] = None
    try:
        spill_dir = Path.home() / ".sam" / "spill"
        spill_dir.mkdir(parents=True, exist_ok=True)
        safe_tool = re.sub(r"[^a-zA-Z0-9_-]+", "_", tool_name.strip().lower()) or "tool"
        fname = f"{int(time.time() * 1000)}_{safe_tool}.log"
        spill_file = spill_dir / fname
        spill_file.write_text(text, encoding="utf-8", errors="replace")
        spill_path_str = str(spill_file)
    except Exception:
        spill_path_str = None

    omitted = len(text) - head_chars - tail_chars
    head = text[:head_chars].rstrip()
    tail = text[-tail_chars:].lstrip() if tail_chars > 0 else ""
    spill_note = (
        f"Full output ({len(text):,} chars) saved to '{spill_path_str}' — use read_file or grap_text to inspect."
        if spill_path_str
        else f"Total length {len(text):,} chars."
    )
    bounded = (
        f"{head}\n\n"
        f"[... pruned {omitted:,} middle chars | {spill_note} ...]\n\n"
        f"{tail}"
    ).strip()
    return bounded, spill_path_str


def load_sam_config() -> Dict[str, Any]:
    """Loads configuration from unified SAM config path if present."""
    try:
        from core.platform_utils import get_sam_config_path
        cfg_file = str(get_sam_config_path())
    except Exception:
        cfg_file = os.path.expanduser("~/.sam-config.json")
    if os.path.exists(cfg_file):
        try:
            with open(cfg_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def get_ai_credentials() -> Dict[str, Any]:
    """Retrieves AI keys and configured models for multimodal tools."""
    cfg = load_sam_config()
    gemini_key = cfg.get("geminiApiKey") or os.environ.get("GEMINI_API_KEY", "")
    if not gemini_key:
        flat = cfg.get("apiKey") or cfg.get("api_key")
        if flat and not str(flat).startswith("nvapi-"):
            gemini_key = flat

    nvidia_key = cfg.get("nvidiaApiKey") or os.environ.get("NVIDIA_API_KEY", "")
    if not nvidia_key:
        flat = cfg.get("apiKey") or cfg.get("api_key")
        if flat and str(flat).startswith("nvapi-"):
            nvidia_key = flat

    nvidia_base_url = cfg.get("nvidiaBaseUrl") or os.environ.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")

    openrouter_key = cfg.get("openrouterApiKey") or os.environ.get("OPENROUTER_API_KEY", "")
    if not openrouter_key:
        flat = cfg.get("apiKey") or cfg.get("api_key")
        if flat and str(flat).startswith("sk-or-"):
            openrouter_key = flat
    openrouter_model = cfg.get("openrouterModel") or "anthropic/claude-3.5-sonnet"
    openrouter_base_url = cfg.get("openrouterBaseUrl") or os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")

    agentrouter_key = cfg.get("agentrouterApiKey") or os.environ.get("AGENTROUTER_API_KEY", "")
    agentrouter_model = cfg.get("agentrouterModel") or "gpt-6.1-sol"
    agentrouter_base_url = cfg.get("agentrouterBaseUrl") or os.environ.get("AGENTROUTER_BASE_URL", "https://agentrouter.org/v1/responses")

    # Tool-specific configurations with smart defaults
    active_prov = cfg.get("provider", "gemini")
    view_img_prov = cfg.get("viewImageProvider") or active_prov
    listen_prov = cfg.get("listenFileProvider") or active_prov

    return {
        "gemini_key": gemini_key,
        "gemini_model": cfg.get("geminiModel") or "gemini-2.5-flash",
        "nvidia_key": nvidia_key,
        "nvidia_model": cfg.get("nvidiaModel") or "meta/llama-3.3-70b-instruct",
        "nvidia_base_url": nvidia_base_url,
        "openrouter_key": openrouter_key,
        "openrouter_model": openrouter_model,
        "openrouter_base_url": openrouter_base_url,
        "agentrouter_key": agentrouter_key,
        "agentrouter_model": agentrouter_model,
        "agentrouter_base_url": agentrouter_base_url,
        "view_image_provider": view_img_prov,
        "view_image_model": cfg.get("viewImageModel") or (
            cfg.get("geminiModel") if view_img_prov == "gemini" else
            cfg.get("nvidiaModel") if view_img_prov == "nvidia" else
            agentrouter_model if view_img_prov == "agentrouter" else
            openrouter_model
        ) or "gemini-2.5-flash",
        "view_video_model": cfg.get("viewVideoModel") or cfg.get("geminiModel") or "gemini-2.5-flash",
        "listen_file_provider": listen_prov,
        "listen_file_model": cfg.get("listenFileModel") or (
            cfg.get("geminiModel") if listen_prov == "gemini" else
            cfg.get("nvidiaModel") if listen_prov == "nvidia" else
            agentrouter_model if listen_prov == "agentrouter" else
            openrouter_model
        ) or "gemini-2.5-flash",
    }


def resolve_file_path(folder_path: str, file_name: Optional[str] = None) -> str:
    """Safely resolves folder_path and file_name into an absolute path with fallbacks."""
    fpath = folder_path.strip().strip("'\"")
    if file_name:
        fname = file_name.strip().strip("'\"")
        # If user passed full path in folder_path or file_name
        if not fname or fname in ('-', '.'):
            target = fpath
        elif os.path.isabs(fname):
            target = fname
        else:
            target = os.path.join(fpath, fname)
    else:
        target = fpath

    target = os.path.expanduser(target)
    target_abs = os.path.abspath(target)

    if os.path.exists(target_abs):
        return target_abs

    # Fallbacks for common shorthand like /home/downloads or /downloads
    home = str(Path.home())
    target_lower = target.lower()
    fname_part = os.path.basename(target)
    if "/home/downloads" in target_lower or target_lower.startswith("/downloads"):
        candidate = os.path.join(home, "Downloads", fname_part)
        if os.path.exists(candidate):
            return candidate
    if "/home/desktop" in target_lower or target_lower.startswith("/desktop"):
        candidate = os.path.join(home, "Desktop", fname_part)
        if os.path.exists(candidate):
            return candidate
    if "/home/documents" in target_lower or target_lower.startswith("/documents"):
        candidate = os.path.join(home, "Documents", fname_part)
        if os.path.exists(candidate):
            return candidate

    return target_abs


class ExtendedToolsExecutor:
    """Executes File, Document, Media, and Web Research Tools."""

    # 1. Grap_text (path, "string")
    def handle_grap_text(self, args: List[str]) -> Dict[str, Any]:
        if not args:
            return {
                "status": "failed",
                "remarks": 'Missing arguments. Usage: Grap_text [ path, "search string" ]',
                "result": None
            }

        target_path = resolve_file_path(args[0])
        search_query = args[1].strip() if len(args) >= 2 else ""

        if not os.path.exists(target_path):
            return {
                "status": "failed",
                "remarks": f"Path does not exist: '{target_path}'",
                "result": None
            }

        matches = []
        is_dir = os.path.isdir(target_path)

        try:
            if is_dir:
                # Use grep command recursively
                cmd = ["grep", "-rnI", "--max-count=200", search_query, target_path]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=10.0)
                lines = res.stdout.strip().splitlines()
                for line in lines[:200]:
                    parts = line.split(":", 2)
                    if len(parts) >= 3:
                        matches.append({
                            "file": parts[0],
                            "line": parts[1],
                            "content": parts[2].strip()
                        })
                    else:
                        matches.append({"content": line})
            else:
                with open(target_path, "r", errors="ignore") as f:
                    for line_num, line in enumerate(f, 1):
                        if search_query.lower() in line.lower():
                            matches.append({
                                "file": target_path,
                                "line": line_num,
                                "content": line.strip()
                            })
                            if len(matches) >= 200:
                                break

            total_matches = len(matches)
            preview_matches = matches[:60]
            spill_path = None
            if total_matches > 60 or len(json.dumps(preview_matches)) > 5500:
                full_lines = [
                    f"{m.get('file', '')}:{m.get('line', '')}: {m.get('content', '')}"
                    if isinstance(m, dict) and "file" in m
                    else str(m.get("content", m))
                    for m in matches
                ]
                _, spill_path = cap_and_spill_output("grap_text", "\n".join(full_lines))
                preview_matches = [
                    {
                        **m,
                        "content": (m.get("content", "")[:220] + "...") if len(str(m.get("content", ""))) > 220 else m.get("content", ""),
                    }
                    if isinstance(m, dict)
                    else m
                    for m in matches[:40]
                ]

            remarks = f"Found {total_matches} match(es) for '{search_query}' in {target_path}."
            if spill_path:
                remarks += f" Showing first {len(preview_matches)} matches; full list saved to '{spill_path}'."

            return {
                "status": "success",
                "remarks": remarks,
                "result": {
                    "path": target_path,
                    "query": search_query,
                    "count": total_matches,
                    "shown_count": len(preview_matches),
                    "spill_path": spill_path,
                    "matches": preview_matches
                }
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Grap_text search failed: {str(e)}",
                "result": None
            }

    # 2. Explore_folder (path, folder_name)
    def handle_explore_folder(self, args: List[str]) -> Dict[str, Any]:
        if not args:
            folder_path = os.getcwd()
        elif len(args) == 1:
            folder_path = resolve_file_path(args[0])
        else:
            folder_path = resolve_file_path(args[0], args[1])

        if not os.path.exists(folder_path):
            return {
                "status": "failed",
                "remarks": f"Folder does not exist: '{folder_path}'",
                "result": None
            }
        if not os.path.isdir(folder_path):
            return {
                "status": "failed",
                "remarks": f"Path is not a directory: '{folder_path}'",
                "result": None
            }

        try:
            entries = os.listdir(folder_path)
            files = []
            directories = []
            for item in sorted(entries):
                full = os.path.join(folder_path, item)
                try:
                    stat = os.stat(full)
                    info = {
                        "name": item,
                        "size_bytes": stat.st_size,
                        "is_dir": os.path.isdir(full),
                        "modified": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(stat.st_mtime))
                    }
                    if info["is_dir"]:
                        directories.append(info)
                    else:
                        files.append(info)
                except Exception:
                    pass

            return {
                "status": "success",
                "remarks": f"Explored '{folder_path}': found {len(directories)} folder(s) and {len(files)} file(s).",
                "result": {
                    "path": folder_path,
                    "total_entries": len(directories) + len(files),
                    "directories": directories,
                    "files": files
                }
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Failed to explore folder: {str(e)}",
                "result": None
            }

    # 3. Find_file ("file/folder name")
    def handle_find_file(self, args: List[str]) -> Dict[str, Any]:
        if not args or not args[0].strip():
            return {
                "status": "failed",
                "remarks": 'Missing search query. Usage: Find_file [ "file_name" ]',
                "result": None
            }

        target_name = args[0].strip()
        search_roots = [
            str(get_sam_workspace_dir()),
            os.getcwd(),
            os.path.expanduser("~/Downloads"),
            os.path.expanduser("~/Documents"),
            os.path.expanduser("~")
        ]

        found = []
        try:
            cmd = ["find", search_roots[0], "-iname", f"*{target_name}*", "-not", "-path", "*/.*"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=8.0)
            for line in res.stdout.strip().splitlines()[:50]:
                if line:
                    found.append(line)

            # If none found in cwd, search user home
            if not found and len(search_roots) > 1:
                cmd = ["find", search_roots[-1], "-maxdepth", "4", "-iname", f"*{target_name}*", "-not", "-path", "*/.*"]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=8.0)
                for line in res.stdout.strip().splitlines()[:50]:
                    if line:
                        found.append(line)

            return {
                "status": "success" if found else "failed",
                "remarks": f"Found {len(found)} file(s)/folder(s) matching '{target_name}'." if found else f"No file or folder found matching '{target_name}'.",
                "result": {
                    "query": target_name,
                    "count": len(found),
                    "matches": found
                }
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Find_file search failed: {str(e)}",
                "result": None
            }

    # 4. Read file (file_path, [start_line, end_line]) or (folder_path, file_name, [start_line, end_line])
    def handle_read_file(self, args: List[str]) -> Dict[str, Any]:
        if not args:
            return {
                "status": "failed",
                "remarks": "Missing arguments. Usage: read_file [ file_path, start_line=1, end_line=200 ] or read_file [ folder_path, file_name, start_line, end_line ]",
                "result": None
            }

        # Separate path arguments from optional line range / outline arguments
        raw_args = [str(a).strip() for a in args if str(a).strip()]
        start_line: Optional[int] = None
        end_line: Optional[int] = None
        outline_mode = False
        path_parts: List[str] = []

        for idx, tok in enumerate(raw_args):
            t_low = tok.lower().strip("'\"")
            if t_low in ("outline", "mode=outline", "--outline"):
                outline_mode = True
                continue
            m_range = re.match(r"^(?:lines?=)?(\d+)\s*[-:]\s*(\d+)$", t_low)
            if m_range and idx >= 1:
                start_line = max(1, int(m_range.group(1)))
                end_line = max(start_line, int(m_range.group(2)))
                continue
            m_start = re.match(r"^(?:start|start_line|from)\s*=\s*(\d+)$", t_low)
            if m_start and idx >= 1:
                start_line = max(1, int(m_start.group(1)))
                continue
            m_end = re.match(r"^(?:end|end_line|to)\s*=\s*(\d+)$", t_low)
            if m_end and idx >= 1:
                end_line = max(1, int(m_end.group(1)))
                continue
            if t_low.isdigit() and idx >= 1:
                val = max(1, int(t_low))
                if start_line is None:
                    start_line = val
                elif end_line is None:
                    end_line = max(start_line, val)
                continue
            path_parts.append(tok)

        if not path_parts:
            return {
                "status": "failed",
                "remarks": "Missing file path.",
                "result": None
            }

        full_path = resolve_file_path(path_parts[0], path_parts[1] if len(path_parts) >= 2 else None)
        if not os.path.exists(full_path):
            return {
                "status": "failed",
                "remarks": f"File does not exist: '{full_path}'",
                "result": None
            }
        if os.path.isdir(full_path):
            return {
                "status": "failed",
                "remarks": f"Path is a directory, not a file: '{full_path}'",
                "result": None
            }

        try:
            ext_lower = os.path.splitext(full_path)[1].lower()
            if ext_lower == ".pdf":
                from automation.pdf_reader import inspect_pdf_outline, read_pdf_pages
                if outline_mode:
                    return inspect_pdf_outline(full_path)
                return read_pdf_pages(full_path, start_page=start_line, end_page=end_line)
            if ext_lower in (".xlsx", ".xlsm", ".csv", ".tsv"):
                from automation.table_query import inspect_table_schema
                return inspect_table_schema(full_path)

            size = os.path.getsize(full_path)
            with open(full_path, "r", errors="replace") as f:
                all_lines = f.read().splitlines()

            total_lines = len(all_lines)
            if outline_mode:
                outline_rows = []
                sig_re = re.compile(
                    r"^\s*(?:async\s+def\s+|def\s+|class\s+|export\s+(?:async\s+)?function\s+|export\s+(?:const|class|interface|type)\s+|function\s+|interface\s+|type\s+|#+\s+)"
                )
                for lno, line in enumerate(all_lines, 1):
                    if sig_re.match(line):
                        outline_rows.append(f"L{lno}: {line.rstrip()[:160]}")
                outline_text = "\n".join(outline_rows[:150])
                if len(outline_rows) > 150:
                    outline_text += f"\n... ({len(outline_rows) - 150} more symbols)"
                if not outline_text:
                    outline_text = "\n".join(f"L{i}: {l[:160]}" for i, l in enumerate(all_lines[:40], 1))
                return {
                    "status": "success",
                    "remarks": f"Outline of '{os.path.basename(full_path)}' ({total_lines} lines, {len(outline_rows)} symbols).",
                    "result": {
                        "path": full_path,
                        "file_name": os.path.basename(full_path),
                        "size_bytes": size,
                        "total_lines": total_lines,
                        "mode": "outline",
                        "content": outline_text,
                    }
                }

            eff_start = start_line if start_line is not None else 1
            # Default window is 200 lines; explicit slice capped at 300 lines so context stays lean
            if end_line is not None:
                eff_end = min(total_lines, max(eff_start, min(end_line, eff_start + 299)))
            else:
                eff_end = min(total_lines, eff_start + 199)

            sliced = all_lines[eff_start - 1 : eff_end] if total_lines > 0 else []
            numbered_lines = [f"L{eff_start + i}: {ln}" for i, ln in enumerate(sliced)]
            raw_slice_text = "\n".join(numbered_lines)

            # Bound huge single-line / minified files to protect context budget
            bounded_text, spill_path = cap_and_spill_output(
                f"read_file_{os.path.basename(full_path)}",
                raw_slice_text,
                head_chars=4500,
                tail_chars=1500,
                threshold_chars=6500,
            )
            truncated = eff_end < total_lines or eff_start > 1 or spill_path is not None

            hint = (
                f" Showing lines {eff_start}-{eff_end} of {total_lines}. Pass start_line, end_line (or 'outline') to read other sections."
                if eff_end < total_lines
                else f" Showing lines {eff_start}-{eff_end} of {total_lines}."
            )
            if total_lines == 0:
                hint = " File is empty (0 lines)."

            return {
                "status": "success",
                "remarks": f"Read '{os.path.basename(full_path)}' ({size} bytes).{hint}",
                "result": {
                    "path": full_path,
                    "file_name": os.path.basename(full_path),
                    "size_bytes": size,
                    "total_lines": total_lines,
                    "start_line": eff_start,
                    "end_line": eff_end,
                    "lines": len(sliced),
                    "truncated": truncated,
                    "spill_path": spill_path,
                    "content": bounded_text,
                }
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Failed to read file: {str(e)}",
                "result": None
            }

    # 5. Read xlsx (folder_path, file_name, sheet_name) or (file_path, sheet_name)
    def handle_read_xlsx(self, args: List[str]) -> Dict[str, Any]:
        if not args:
            return {
                "status": "failed",
                "remarks": "Missing arguments. Usage: Read xlsx [ folder_path, file_name, sheet_name ] or Read xlsx [ file_path ]",
                "result": None,
            }

        # 1. Resolve full path flexibly
        arg0 = args[0].strip().strip("'\"")
        arg1 = args[1].strip().strip("'\"") if len(args) >= 2 else None

        excel_exts = (".xlsx", ".xls", ".xlsm", ".csv", ".xlsb")
        full_path = ""
        param_args = []

        if arg0.lower().endswith(excel_exts) or (not arg1 and os.path.isfile(os.path.expanduser(arg0))):
            full_path = os.path.expanduser(arg0)
            param_args = args[1:]
        elif arg1 and (arg1.lower().endswith(excel_exts) or os.path.isfile(os.path.expanduser(os.path.join(arg0, arg1)))):
            full_path = os.path.expanduser(os.path.join(arg0, arg1))
            param_args = args[2:]
        else:
            full_path = resolve_file_path(arg0, arg1)
            if os.path.isfile(full_path) and arg1 and os.path.basename(full_path) == os.path.basename(arg1):
                param_args = args[2:]
            else:
                param_args = args[1:]

        # Fallback search if path not found directly
        if not os.path.exists(full_path):
            base_fname = os.path.basename(full_path)
            for search_dir in [str(get_sam_workspace_dir()), os.path.expanduser("~/Desktop"), os.path.expanduser("~/Downloads"), os.getcwd()]:
                candidate = os.path.join(search_dir, base_fname)
                if os.path.exists(candidate):
                    full_path = candidate
                    break

        if not os.path.exists(full_path):
            return {
                "status": "failed",
                "remarks": f"File does not exist: '{full_path}'",
                "result": None,
            }

        # 2. Parse optional parameters (sheet, rows, cols)
        rows_param = None
        cols_param = None
        sheet_param = None

        for p in param_args:
            p_str = p.strip().strip("'\"")
            if not p_str:
                continue
            p_lower = p_str.lower()
            if p_lower.startswith("sheet="):
                sheet_param = p_str.split("=", 1)[1].strip().strip("'\"")
            elif p_lower.startswith("rows=") or p_lower.startswith("limit="):
                rows_param = p_str.split("=", 1)[1].strip().strip("'\"")
            elif p_lower.startswith("cols=") or p_lower.startswith("columns="):
                cols_param = p_str.split("=", 1)[1].strip().strip("'\"")
            elif p_str.isdigit() and rows_param is None:
                rows_param = p_str
            elif sheet_param is None and not p_str.isdigit():
                sheet_param = p_str

        import pandas as pd

        # 3. If NO sheet_param specified: return XLSX sheet structure with sheet names
        if sheet_param is None or sheet_param == "":
            try:
                # Handle CSV
                if full_path.lower().endswith(".csv"):
                    df_head = pd.read_csv(full_path, nrows=3)
                    cols = [str(c) for c in df_head.columns]
                    total_rows = 0
                    try:
                        with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                            total_rows = sum(1 for _ in f) - 1
                    except Exception:
                        total_rows = len(df_head)
                    structure = [{
                        "sheet_name": "CSV",
                        "total_rows": max(total_rows, 0),
                        "total_columns": len(cols),
                        "columns": cols,
                        "sample_preview": df_head.head(2).fillna("").to_dict(orient="records"),
                    }]
                    return {
                        "status": "success",
                        "remarks": f"CSV Structure for '{os.path.basename(full_path)}': 1 sheet, {len(cols)} columns: {cols[:6]}",
                        "result": {
                            "path": full_path,
                            "file_name": os.path.basename(full_path),
                            "format": "csv",
                            "sheet_count": 1,
                            "sheet_names": ["CSV"],
                            "sheets_structure": structure,
                        },
                    }

                # Handle Excel (.xlsx, .xls, .xlsm)
                sheet_names = []
                sheets_structure = []

                # Attempt openpyxl first for fast structure extraction
                opened_with_openpyxl = False
                try:
                    import openpyxl
                    wb = openpyxl.load_workbook(full_path, read_only=True, data_only=True)
                    sheet_names = list(wb.sheetnames)
                    for sname in sheet_names:
                        ws = wb[sname]
                        max_r = ws.max_row or 0
                        max_c = ws.max_column or 0
                        rows_data = [list(r) for r in ws.iter_rows(max_row=3, values_only=True) if any(c is not None for c in r)]
                        headers = []
                        sample_preview = []
                        if rows_data:
                            raw_h = rows_data[0]
                            headers = [str(h) if h is not None else f"Column_{i+1}" for i, h in enumerate(raw_h)]
                            for r_val in rows_data[1:]:
                                sample_preview.append({
                                    headers[i]: (str(r_val[i]) if i < len(r_val) and r_val[i] is not None else "")
                                    for i in range(len(headers))
                                })
                        sheets_structure.append({
                            "sheet_name": sname,
                            "total_rows": max_r,
                            "total_columns": max_c,
                            "columns": headers,
                            "sample_preview": sample_preview,
                        })
                    wb.close()
                    opened_with_openpyxl = True
                except Exception:
                    opened_with_openpyxl = False

                # Fallback to pandas ExcelFile if openpyxl failed (e.g. legacy .xls)
                if not opened_with_openpyxl:
                    xl = pd.ExcelFile(full_path)
                    sheet_names = list(xl.sheet_names)
                    for sname in sheet_names:
                        df_preview = xl.parse(sname, nrows=2)
                        cols = [str(c) for c in df_preview.columns]
                        sheets_structure.append({
                            "sheet_name": sname,
                            "total_rows": len(xl.parse(sname, usecols=[0])),
                            "total_columns": len(cols),
                            "columns": cols,
                            "sample_preview": df_preview.head(2).fillna("").to_dict(orient="records"),
                        })

                # Format remarks summary
                parts = []
                for s in sheets_structure:
                    col_str = f"[{', '.join(s['columns'][:4])}{'...' if len(s['columns']) > 4 else ''}]"
                    parts.append(f"'{s['sheet_name']}': {s['total_rows']} rows, {s['total_columns']} cols {col_str}")

                remarks_str = (
                    f"Workbook '{os.path.basename(full_path)}' has {len(sheet_names)} sheet(s) ({', '.join(sheet_names)}) -> "
                    + "; ".join(parts)
                )

                return {
                    "status": "success",
                    "remarks": remarks_str,
                    "result": {
                        "path": full_path,
                        "file_name": os.path.basename(full_path),
                        "sheet_count": len(sheet_names),
                        "sheet_names": sheet_names,
                        "sheets_structure": sheets_structure,
                    },
                }

            except Exception as e:
                return {
                    "status": "failed",
                    "remarks": f"Failed to read spreadsheet structure: {str(e)}",
                    "result": None,
                }

        # 4. If sheet_param IS specified: read the requested sheet data
        try:
            nrows = int(rows_param) if rows_param and rows_param.isdigit() else None
            target_sheet = sheet_param
            if isinstance(sheet_param, str) and sheet_param.isdigit():
                target_sheet = int(sheet_param)

            if full_path.lower().endswith(".csv"):
                df = pd.read_csv(full_path, nrows=nrows)
                sheet_names = ["CSV"]
            else:
                xl = pd.ExcelFile(full_path)
                sheet_names = list(xl.sheet_names)
                df = pd.read_excel(full_path, sheet_name=target_sheet, nrows=nrows)

            # Filter columns if specified
            if cols_param:
                col_list = [c.strip() for c in cols_param.split(",") if c.strip()]
                existing = [c for c in col_list if c in df.columns]
                if existing:
                    df = df[existing]

            columns = [str(c) for c in df.columns]
            all_records = df.head(200).fillna("").to_dict(orient="records")
            records = all_records[:25]
            spill_path = None
            raw_json = json.dumps(df.fillna("").to_dict(orient="records"), indent=2, ensure_ascii=False, default=str)
            if len(df) > 25 or len(json.dumps(records, default=str)) > 5500:
                _, spill_path = cap_and_spill_output("read_xlsx", raw_json)
                if len(json.dumps(records, default=str)) > 5500:
                    records = all_records[:10]

            remarks = f"Loaded sheet '{target_sheet}' from '{os.path.basename(full_path)}': {len(df)} row(s), {len(columns)} column(s). Showing {len(records)} sample row(s). Available sheets: {sheet_names}"
            if spill_path:
                remarks += f" Full sheet JSON saved to '{spill_path}'."

            return {
                "status": "success",
                "remarks": remarks,
                "result": {
                    "path": full_path,
                    "sheet": str(target_sheet),
                    "sheet_names": sheet_names,
                    "columns": columns,
                    "total_rows": len(df),
                    "spill_path": spill_path,
                    "rows_sample": records,
                },
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Failed to read sheet '{sheet_param}' from spreadsheet: {str(e)}",
                "result": None,
            }

    # 6. Read pptx (folder_path, file_name, slide_numbers)
    def handle_read_pptx(self, args: List[str]) -> Dict[str, Any]:
        if not args:
            return {
                "status": "failed",
                "remarks": "Missing arguments. Usage: Read pptx [ folder_path, file_name, slide_numbers ]",
                "result": None
            }

        full_path = resolve_file_path(args[0], args[1] if len(args) >= 2 else None)
        if not os.path.exists(full_path):
            return {
                "status": "failed",
                "remarks": f"File does not exist: '{full_path}'",
                "result": None
            }

        slide_filter = args[2].strip() if len(args) >= 3 and args[2].strip() else None
        target_slides = None
        if slide_filter:
            try:
                target_slides = [int(s.strip()) for s in slide_filter.split(",") if s.strip().isdigit()]
            except Exception:
                pass

        from pptx import Presentation

        try:
            prs = Presentation(full_path)
            slides_data = []

            for idx, slide in enumerate(prs.slides, 1):
                if target_slides and idx not in target_slides:
                    continue

                texts = []
                for shape in slide.shapes:
                    if shape.has_text_frame:
                        for paragraph in shape.text_frame.paragraphs:
                            t = paragraph.text.strip()
                            if t:
                                texts.append(t)

                slides_data.append({
                    "slide_number": idx,
                    "text_count": len(texts),
                    "content": "\n".join(texts)
                })

            return {
                "status": "success",
                "remarks": f"Read PPTX '{os.path.basename(full_path)}': extracted {len(slides_data)} slide(s) out of {len(prs.slides)} total.",
                "result": {
                    "path": full_path,
                    "total_slides": len(prs.slides),
                    "extracted_count": len(slides_data),
                    "slides": slides_data
                }
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Failed to read PowerPoint: {str(e)}",
                "result": None
            }

    # 7. Read pdf (folder_path, file_name, page_numbers)
    def handle_read_pdf(self, args: List[str]) -> Dict[str, Any]:
        if not args:
            return {
                "status": "failed",
                "remarks": "Missing arguments. Usage: Read pdf [ folder_path, file_name, page_numbers ]",
                "result": None
            }

        full_path = resolve_file_path(args[0], args[1] if len(args) >= 2 else None)
        if not os.path.exists(full_path):
            return {
                "status": "failed",
                "remarks": f"File does not exist: '{full_path}'",
                "result": None
            }

        page_filter = args[2].strip() if len(args) >= 3 and args[2].strip() else None
        target_pages = None
        if page_filter:
            try:
                target_pages = [int(p.strip()) for p in page_filter.split(",") if p.strip().isdigit()]
            except Exception:
                pass

        import pypdf

        try:
            reader = pypdf.PdfReader(full_path)
            total_pages = len(reader.pages)
            pages_data = []
            full_text_parts = []
            running_chars = 0

            for idx, page in enumerate(reader.pages, 1):
                if target_pages and idx not in target_pages:
                    continue

                txt = page.extract_text() or ""
                full_text_parts.append(f"--- Page {idx} ---\n{txt}")
                if running_chars < 6000:
                    take = min(2000, 6000 - running_chars)
                    pages_data.append({
                        "page_number": idx,
                        "char_count": len(txt),
                        "text": txt[:take] + ("... [truncated]" if len(txt) > take else "")
                    })
                    running_chars += len(pages_data[-1]["text"])

            _, spill_path = cap_and_spill_output("read_pdf", "\n\n".join(full_text_parts))
            remarks = f"Extracted text from {len(full_text_parts)} page(s) of '{os.path.basename(full_path)}' ({total_pages} total pages)."
            if spill_path:
                remarks += f" Full text saved to '{spill_path}'."

            return {
                "status": "success",
                "remarks": remarks,
                "result": {
                    "path": full_path,
                    "total_pages": total_pages,
                    "extracted_count": len(full_text_parts),
                    "spill_path": spill_path,
                    "pages": pages_data
                }
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Failed to read PDF: {str(e)}",
                "result": None
            }

    # 8. Write xlsx (folder_path, file_name, script)
    def handle_write_xlsx(self, args: List[str]) -> Dict[str, Any]:
        if not args:
            return {
                "status": "failed",
                "remarks": 'Missing arguments. Usage: Write xlsx [ folder_path, file_name, "script" ]',
                "result": None
            }

        ws_dir = str(get_sam_workspace_dir())
        if len(args) == 1:
            full_path = ""
            script_code = args[0]
        elif len(args) == 2:
            full_path = resolve_workspace_output_path(args[0])
            script_code = args[1]
        else:
            full_path = resolve_workspace_output_path(args[0], args[1])
            script_code = args[2]

        # Inject workspace_dir & target_file into script environment
        preamble = f"workspace_dir = {repr(ws_dir)}\n"
        if full_path:
            preamble += f"target_file = {repr(full_path)}\noutput_file = {repr(full_path)}\n"
        full_script = preamble + script_code

        # Execute script via cross-platform Python helper inside ~/sam_workspace
        try:
            p = _run_tool_python(full_script, cwd=ws_dir, timeout=30.0)
            is_success = p["returncode"] == 0
            return {
                "status": "success" if is_success else "failed",
                "remarks": f"Write xlsx executed successfully on '{os.path.basename(full_path)}'." if is_success and full_path else ("Write xlsx script executed successfully." if is_success else f"Write xlsx script failed: {p['stderr'].strip()}"),
                "result": {
                    "file_path": full_path or None,
                    "stdout": p["stdout"],
                    "stderr": p["stderr"],
                    "exit_code": p["returncode"]
                }
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Execution error in Write xlsx: {str(e)}",
                "result": None
            }

    # 9. Write code (file_path, new_text) or (file_path, old_text, new_text) or (folder_path, file_name, old_text, new_text)
    def handle_write_code(self, args: List[str]) -> Dict[str, Any]:
        if len(args) < 2:
            return {
                "status": "failed",
                "remarks": (
                    'Missing arguments. Usage: write_code [ file_path, "old_text", "new_text" ] '
                    'or write_code [ file_path, "", "new_text" ] (omit old_text to append new lines / create file).'
                ),
                "result": None,
            }

        if len(args) >= 4:
            full_path = resolve_file_path(args[0], args[1])
            old_text = "" if args[2] is None else str(args[2])
            new_text = "" if args[3] is None else str(args[3])
        elif len(args) == 3:
            full_path = resolve_file_path(args[0])
            old_text = "" if args[1] is None else str(args[1])
            new_text = "" if args[2] is None else str(args[2])
        else:
            full_path = resolve_file_path(args[0])
            old_text = ""
            new_text = "" if args[1] is None else str(args[1])

        # Append / create mode when old_text is omitted or empty
        if old_text == "":
            try:
                parent_dir = os.path.dirname(full_path)
                if parent_dir:
                    os.makedirs(parent_dir, exist_ok=True)
                existed = os.path.exists(full_path)
                existing = ""
                if existed:
                    with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                        existing = f.read()

                body = new_text.lstrip("\n")
                if existing.strip("\r\n") == "":
                    updated = body if (body == "" or body.endswith("\n")) else body + "\n"
                    start_line = 1
                else:
                    base = existing.rstrip("\r\n")
                    start_line = len(base.splitlines()) + 1
                    updated = base + "\n" + body
                    if updated and not updated.endswith("\n"):
                        updated += "\n"

                with open(full_path, "w", encoding="utf-8") as f:
                    f.write(updated)

                added_lines = max(1, len(body.splitlines())) if body else 0
                end_line = start_line + max(0, added_lines - 1)
                mode = "append" if (existed and existing.strip("\r\n") != "") else "create"
                return {
                    "status": "success",
                    "remarks": (
                        f"Successfully {'appended' if mode == 'append' else 'wrote'} {added_lines} line(s) "
                        f"(L{start_line}-L{end_line}) in '{os.path.basename(full_path)}'."
                    ),
                    "result": {
                        "file_path": full_path,
                        "mode": mode,
                        "start_line": start_line,
                        "end_line": end_line,
                        "lines_written": added_lines,
                    },
                }
            except Exception as e:
                return {
                    "status": "failed",
                    "remarks": f"Write code append/create failed: {str(e)}",
                    "result": None,
                }

        if not os.path.exists(full_path):
            return {
                "status": "failed",
                "remarks": f"File does not exist: '{full_path}'. Pass empty old_text to create a new file.",
                "result": None,
            }

        try:
            with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()

            if old_text not in content:
                return {
                    "status": "failed",
                    "remarks": f"Target string 'old_text' was not found in '{os.path.basename(full_path)}'.",
                    "result": None,
                }

            count = content.count(old_text)
            updated = content.replace(old_text, new_text)

            with open(full_path, "w", encoding="utf-8") as f:
                f.write(updated)

            return {
                "status": "success",
                "remarks": f"Successfully replaced {count} occurrence(s) in '{os.path.basename(full_path)}'.",
                "result": {
                    "file_path": full_path,
                    "mode": "replace",
                    "replacements_count": count,
                },
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Write code operation failed: {str(e)}",
                "result": None,
            }

    # 10. Write pptx (folder_path, file_name, script)
    def handle_write_pptx(self, args: List[str]) -> Dict[str, Any]:
        if not args:
            return {
                "status": "failed",
                "remarks": 'Missing arguments. Usage: Write pptx [ folder_path, file_name, "script" ]',
                "result": None
            }

        ws_dir = str(get_sam_workspace_dir())
        if len(args) == 1:
            full_path = ""
            script_code = args[0]
        elif len(args) == 2:
            full_path = resolve_workspace_output_path(args[0])
            script_code = args[1]
        else:
            full_path = resolve_workspace_output_path(args[0], args[1])
            script_code = args[2]

        # Inject workspace_dir & target_file into script environment
        preamble = f"workspace_dir = {repr(ws_dir)}\n"
        if full_path:
            preamble += f"target_file = {repr(full_path)}\noutput_file = {repr(full_path)}\n"
        full_script = preamble + script_code

        try:
            p = _run_tool_python(full_script, cwd=ws_dir, timeout=30.0)
            is_success = p["returncode"] == 0
            return {
                "status": "success" if is_success else "failed",
                "remarks": f"Write pptx executed successfully on '{os.path.basename(full_path)}'." if is_success and full_path else ("Write pptx script executed successfully." if is_success else f"Write pptx script failed: {p['stderr'].strip()}"),
                "result": {
                    "file_path": full_path or None,
                    "stdout": p["stdout"],
                    "stderr": p["stderr"],
                    "exit_code": p["returncode"]
                }
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Execution error in Write pptx: {str(e)}",
                "result": None
            }

    # 11. Create pdf (html code, [output_file])
    def handle_create_pdf(self, args: List[str]) -> Dict[str, Any]:
        if not args or not args[0].strip():
            return {
                "status": "failed",
                "remarks": 'Missing HTML code. Usage: Create pdf [ "<html>...</html>", "output.pdf" ]',
                "result": None
            }

        html_code = args[0]
        output_arg = args[1].strip() if len(args) >= 2 and args[1] else ""
        output_path = resolve_workspace_output_path(output_arg, default_name="generated_document.pdf")
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        weasy_err: Optional[str] = None
        try:
            import weasyprint
            weasyprint.HTML(string=html_code).write_pdf(output_path)
            size = os.path.getsize(output_path)
            return {
                "status": "success",
                "remarks": f"PDF successfully generated via WeasyPrint at '{output_path}' ({size} bytes).",
                "result": {"output_path": output_path, "file_size": size}
            }
        except Exception as e:
            weasy_err = str(e)

        # Fallback: headless Chrome/Edge --print-to-pdf (works reliably on Windows without GTK3 DLLs)
        import tempfile
        tmp_html_path = ""
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tf:
                tf.write(html_code)
                tmp_html_path = tf.name

            try:
                from automation.chrome_connector import find_chrome_executable
                from core.platform_utils import subprocess_kwargs
                chrome_bin = find_chrome_executable()
                html_uri = Path(tmp_html_path).resolve().as_uri()
                for headless_flag in ("--headless=new", "--headless"):
                    proc = subprocess.run(
                        [
                            chrome_bin,
                            headless_flag,
                            "--disable-gpu",
                            "--no-sandbox",
                            "--no-pdf-header-footer",
                            f"--print-to-pdf={output_path}",
                            html_uri,
                        ],
                        capture_output=True,
                        text=True,
                        timeout=30.0,
                        **subprocess_kwargs(),
                    )
                    if os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
                        size = os.path.getsize(output_path)
                        return {
                            "status": "success",
                            "remarks": f"PDF successfully generated at '{output_path}' ({size} bytes).",
                            "result": {"output_path": output_path, "file_size": size}
                        }
            except Exception as chrome_err:
                weasy_err = f"{weasy_err}; Chromium PDF fallback: {chrome_err}"

            try:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    try:
                        page = browser.new_page()
                        page.set_content(html_code, wait_until="load")
                        page.pdf(path=output_path, format="A4", print_background=True)
                    finally:
                        browser.close()
                size = os.path.getsize(output_path)
                return {
                    "status": "success",
                    "remarks": f"PDF successfully generated via Playwright at '{output_path}' ({size} bytes).",
                    "result": {"output_path": output_path, "file_size": size}
                }
            except Exception as pw_err:
                weasy_err = f"{weasy_err}; Playwright fallback: {pw_err}"

            return {
                "status": "failed",
                "remarks": f"PDF creation failed: {weasy_err}",
                "result": None
            }
        finally:
            if tmp_html_path and os.path.exists(tmp_html_path):
                try:
                    os.unlink(tmp_html_path)
                except OSError:
                    pass

    def _run_media_tool(self, args: List[str], media_type: str) -> Dict[str, Any]:
        """Execute standalone image/video/audio inspection via failover-aware native `media_inspector`."""
        try:
            from automation.media_inspector import (
                analyze_media_native,
                resolve_media_args,
                run_sync_media_coro,
            )
        except ImportError:
            from backend.automation.media_inspector import (
                analyze_media_native,
                resolve_media_args,
                run_sync_media_coro,
            )

        if not args:
            return {
                "status": "failed",
                "remarks": f"Missing {media_type} file path. Usage: {media_type} [ path, query ]",
                "result": None,
            }
        full_path, query = resolve_media_args(args)
        if not full_path:
            return {
                "status": "failed",
                "remarks": f"Missing {media_type} file path.",
                "result": None,
            }
        return run_sync_media_coro(analyze_media_native(full_path, query, media_type))

    # 12. View image (path, query)
    def handle_view_image(self, args: List[str]) -> Dict[str, Any]:
        """View image [ path, query ] via native multimodal failover engine."""
        return self._run_media_tool(args, "image")

    # 13. View video (path, query)
    def handle_view_video(self, args: List[str]) -> Dict[str, Any]:
        """View video [ path, query ] via native Gemini video failover engine."""
        return self._run_media_tool(args, "video")

    # 14. Listen file (path, query)
    def handle_listen_file(self, args: List[str]) -> Dict[str, Any]:
        """Listen file [ path, query ] via native Gemini audio failover engine."""
        return self._run_media_tool(args, "audio")

    # 14b. Permanent Media Notes (path, context_prompt, detail_level, start_sec, end_sec, save_notes_path, pin_to_notepad)
    def handle_inspect_media_notes(self, args: List[str]) -> Dict[str, Any]:
        from automation.media_inspector import inspect_media_notes, run_sync_media_coro

        if not args or not str(args[0]).strip():
            return {"status": "failed", "remarks": "Missing media file path.", "result": None}
        path = resolve_file_path(str(args[0]).strip())
        context_prompt = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
        detail_level = str(args[2]).strip().lower() if len(args) > 2 and str(args[2] or "").strip() else "balanced"
        start_sec = float(args[3]) if len(args) > 3 and str(args[3] or "").strip() not in ("", "None", "null") else None
        end_sec = float(args[4]) if len(args) > 4 and str(args[4] or "").strip() not in ("", "None", "null") else None
        save_notes_path = str(args[5]).strip() if len(args) > 5 and args[5] is not None else ""
        pin_raw = str(args[6]).strip().lower() if len(args) > 6 and args[6] is not None else "false"
        pin_to_notepad = pin_raw in ("1", "true", "yes")
        return run_sync_media_coro(
            inspect_media_notes(
                path=path,
                context_prompt=context_prompt,
                detail_level=detail_level,
                start_sec=start_sec,
                end_sec=end_sec,
                save_notes_path=save_notes_path,
                pin_to_notepad=pin_to_notepad,
            )
        )

    # 14c. Video frame slices & contact sheet (path, mode, interval_sec, timestamps_json, scene_threshold, start_sec, end_sec, max_frames, width, contact_sheet, output_dir)
    def handle_extract_video_frames(self, args: List[str]) -> Dict[str, Any]:
        import json as _json
        from automation.media_inspector import extract_video_frames

        if not args or not str(args[0]).strip():
            return {"status": "failed", "remarks": "Missing video file path.", "result": None}
        path = resolve_file_path(str(args[0]).strip())
        mode = str(args[1]).strip() if len(args) > 1 and str(args[1] or "").strip() else "scene_change"
        interval_sec = float(args[2]) if len(args) > 2 and str(args[2] or "").strip() not in ("", "None", "null") else 5.0
        timestamps: Optional[List[float]] = None
        if len(args) > 3 and str(args[3] or "").strip() not in ("", "None", "null", "[]"):
            raw_ts = args[3]
            if isinstance(raw_ts, list):
                timestamps = [float(x) for x in raw_ts]
            else:
                txt_ts = str(raw_ts).strip()
                try:
                    parsed = _json.loads(txt_ts)
                    if isinstance(parsed, list):
                        timestamps = [float(x) for x in parsed]
                except Exception:
                    timestamps = [float(x.strip()) for x in txt_ts.strip("[]").split(",") if x.strip()]
        scene_thr = float(args[4]) if len(args) > 4 and str(args[4] or "").strip() not in ("", "None", "null") else 0.3
        start_sec = float(args[5]) if len(args) > 5 and str(args[5] or "").strip() not in ("", "None", "null") else None
        end_sec = float(args[6]) if len(args) > 6 and str(args[6] or "").strip() not in ("", "None", "null") else None
        max_frames = int(float(args[7])) if len(args) > 7 and str(args[7] or "").strip() not in ("", "None", "null") else 12
        width = int(float(args[8])) if len(args) > 8 and str(args[8] or "").strip() not in ("", "None", "null") else 960
        cs_raw = str(args[9]).strip().lower() if len(args) > 9 and args[9] is not None and str(args[9]).strip() != "" else "true"
        contact_sheet = cs_raw not in ("0", "false", "no")
        out_dir = str(args[10]).strip() if len(args) > 10 and args[10] is not None else ""
        return extract_video_frames(
            path=path,
            mode=mode,
            interval_sec=interval_sec,
            timestamps=timestamps,
            scene_threshold=scene_thr,
            start_sec=start_sec,
            end_sec=end_sec,
            max_frames=max_frames,
            width=width,
            contact_sheet=contact_sheet,
            output_dir=out_dir,
        )

    # 14d. HTML -> PNG renderer (html, html_path, output_path, width, height, full_page, wait_ms)
    def handle_render_html_to_image(self, args: List[str]) -> Dict[str, Any]:
        from automation.html_renderer import render_html_to_image

        html = str(args[0]) if len(args) > 0 and args[0] is not None else ""
        html_path = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
        if html_path:
            html_path = resolve_file_path(html_path)
        output_path = str(args[2]).strip() if len(args) > 2 and args[2] is not None else ""
        width = int(float(args[3])) if len(args) > 3 and str(args[3] or "").strip() not in ("", "None", "null") else 1280
        height = int(float(args[4])) if len(args) > 4 and str(args[4] or "").strip() not in ("", "None", "null") else 720
        fp_raw = str(args[5]).strip().lower() if len(args) > 5 and args[5] is not None and str(args[5]).strip() != "" else "true"
        full_page = fp_raw not in ("0", "false", "no")
        wait_ms = int(float(args[6])) if len(args) > 6 and str(args[6] or "").strip() not in ("", "None", "null") else 300
        return render_html_to_image(
            html=html,
            html_path=html_path,
            output_path=output_path,
            width=width,
            height=height,
            full_page=full_page,
            wait_ms=wait_ms,
        )

    # 14e. Read-only SQL query over large Excel/CSV files (path, sql, limit)
    def handle_query_table(self, args: List[str]) -> Dict[str, Any]:
        from automation.table_query import run_table_query

        if not args or not str(args[0]).strip():
            return {"status": "failed", "remarks": "Missing spreadsheet file path.", "result": None}
        path = resolve_file_path(str(args[0]).strip())
        sql = str(args[1]).strip() if len(args) > 1 and args[1] is not None else ""
        limit = int(float(args[2])) if len(args) > 2 and str(args[2] or "").strip() not in ("", "None", "null") else 50
        return run_table_query(file_path=path, sql=sql, limit=limit)

    # 14f. Cross-platform full OS desktop screenshot (output_path)
    def handle_capture_desktop_screenshot(self, args: List[str]) -> Dict[str, Any]:
        import subprocess, sys, time
        from core.platform_utils import resolve_tool_binary, subprocess_kwargs

        cache_dir = Path.home() / ".sam" / "media_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        out_arg = str(args[0]).strip() if len(args) > 0 and args[0] is not None else ""
        out_path = Path(out_arg).expanduser().resolve() if out_arg else (cache_dir / f"desktop_{int(time.time() * 1000)}.png")
        out_path.parent.mkdir(parents=True, exist_ok=True)

        engine = ""
        errs: List[str] = []

        # 1. Try mss (cross-platform, bundled in sam-server)
        try:
            import mss
            import mss.tools

            with mss.mss() as sct:
                mon = sct.monitors[0]
                shot = sct.grab(mon)
                mss.tools.to_png(shot.rgb, shot.size, output=str(out_path))
            if out_path.exists() and out_path.stat().st_size > 0:
                engine = "mss"
        except Exception as e:
            errs.append(f"mss: {e}")

        # 2. Platform CLI fallbacks
        if not engine and sys.platform == "linux":
            for cmd in (
                ["gnome-screenshot", "-f", str(out_path)],
                ["scrot", str(out_path)],
                ["import", "-window", "root", str(out_path)],
                ["grim", str(out_path)],
            ):
                b = resolve_tool_binary(cmd[0])
                if not b:
                    continue
                try:
                    subprocess.run([b, *cmd[1:]], capture_output=True, timeout=10, **subprocess_kwargs())
                    if out_path.exists() and out_path.stat().st_size > 0:
                        engine = cmd[0]
                        break
                except Exception as e:
                    errs.append(f"{cmd[0]}: {e}")
        elif not engine and sys.platform == "darwin":
            try:
                subprocess.run(["screencapture", "-x", str(out_path)], capture_output=True, timeout=10)
                if out_path.exists() and out_path.stat().st_size > 0:
                    engine = "screencapture"
            except Exception as e:
                errs.append(f"screencapture: {e}")
        elif not engine and sys.platform == "win32":
            ps_script = (
                "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
                "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
                "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
                "$g=[System.Drawing.Graphics]::FromImage($bmp); "
                "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); "
                f"$bmp.Save('{str(out_path)}',[System.Drawing.Imaging.ImageFormat]::Png); "
                "$g.Dispose(); $bmp.Dispose();"
            )
            try:
                subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, timeout=12, **subprocess_kwargs())
                if out_path.exists() and out_path.stat().st_size > 0:
                    engine = "powershell"
            except Exception as e:
                errs.append(f"powershell: {e}")

        if not engine or not out_path.exists():
            return {"status": "failed", "remarks": "Desktop screenshot failed: " + "; ".join(errs or ["no capture backend"]), "result": None}

        dims = {}
        try:
            from PIL import Image
            with Image.open(out_path) as im:
                dims = {"width": im.width, "height": im.height}
        except Exception:
            pass
        return {
            "status": "success",
            "remarks": f"Captured desktop screenshot at '{out_path}' ({dims.get('width', '?')}x{dims.get('height', '?')}, engine={engine}).",
            "result": {"file_path": str(out_path), "engine": engine, **dims},
        }

    # 15. Web research ("content")
    def handle_web_research(self, args: List[str]) -> Dict[str, Any]:
        if not args or not args[0].strip():
            return {
                "status": "failed",
                "remarks": 'Missing search query. Usage: Web research [ "content/query" ]',
                "result": None
            }

        query = args[0].strip()
        results = []

        try:
            try:
                from connectors.duckduckgo_search import duckduckgo_search
            except ImportError:
                from backend.connectors.duckduckgo_search import duckduckgo_search
            ddg_res = duckduckgo_search(query, max_results=8, timeout=10.0)
            if ddg_res.get("success") and ddg_res.get("results"):
                for item in ddg_res["results"]:
                    results.append({
                        "title": item.get("title", ""),
                        "href": item.get("url", ""),
                        "body": item.get("snippet", ""),
                    })
        except Exception:
            pass

        if not results:
            try:
                from ddgs import DDGS
                with DDGS() as ddgs:
                    raw_results = ddgs.text(query, max_results=8)
                    for r in raw_results:
                        results.append({
                            "title": r.get("title"),
                            "href": r.get("href"),
                            "body": r.get("body"),
                        })
            except Exception:
                pass

        if results:
            return {
                "status": "success",
                "remarks": f"Web research retrieved {len(results)} result(s) for '{query}'.",
                "result": {
                    "query": query,
                    "count": len(results),
                    "results": results
                }
            }

        return {
            "status": "failed",
            "remarks": f"No web search results returned for '{query}'.",
            "result": None
        }

    # 16. edit_video (folder_path, file_name, script)
    def handle_edit_video(self, args: List[str]) -> Dict[str, Any]:
        if len(args) < 3:
            return {
                "status": "failed",
                "remarks": 'Missing arguments. Usage: edit_video [ folder_path, file_name, "python_moviepy_script" ]',
                "result": None
            }

        full_path = resolve_file_path(args[0], args[1])
        script_code = args[2]

        # Inject input_file variable into script environment
        preamble = f"input_file = {repr(full_path)}\n"
        full_script = preamble + script_code

        try:
            p = _run_tool_python(full_script, cwd=str(get_sam_workspace_dir()), timeout=60.0)
            is_success = p["returncode"] == 0
            return {
                "status": "success" if is_success else "failed",
                "remarks": "Video edit script executed successfully." if is_success else f"Video edit failed: {p['stderr'].strip()}",
                "result": {
                    "input_file": full_path,
                    "stdout": p["stdout"],
                    "stderr": p["stderr"],
                    "exit_code": p["returncode"]
                }
            }
        except Exception as e:
            return {
                "status": "failed",
                "remarks": f"Video edit error: {str(e)}",
                "result": None
            }


_extended_tools = None

def get_extended_tools_executor() -> ExtendedToolsExecutor:
    global _extended_tools
    if _extended_tools is None:
        _extended_tools = ExtendedToolsExecutor()
    return _extended_tools
