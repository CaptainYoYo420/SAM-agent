from __future__ import annotations

import os
import time
from typing import Any, Optional
from workers.base_worker import BaseHeadlessWorker


class CodebaseWorker(BaseHeadlessWorker):
    """Headless Data Worker for repository and codebase architectural analysis.

    Traverses directories, categorizes language composition, inspects entry points,
    and returns dense structural maps without overflowing the primary ReAct context.
    """

    IGNORE_DIRS: set[str] = {
        ".git",
        "node_modules",
        "__pycache__",
        "venv",
        ".venv",
        "out",
        "dist",
        ".gemini",
        ".cache",
        "build",
    }

    def __init__(self) -> None:
        super().__init__(
            name="codebase_worker",
            description="Analyzes directories, file trees, language composition, entry points, and source code symbols.",
            capabilities=["tree_scan", "symbol_search", "tech_stack_detection", "line_count"],
        )

    async def run(self, target: str, instructions: str = "") -> dict[str, Any]:
        start_time = time.time()
        dir_path = os.path.expanduser(target.strip()) if target.strip() else os.getcwd()

        if not os.path.isdir(dir_path):
            if os.path.isfile(dir_path):
                # Inspect single source file
                return self._process_single_file(dir_path, instructions, start_time)
            return {
                "worker": self.name,
                "success": False,
                "summary": f"Directory not found: '{dir_path}'",
                "metrics": {"duration_sec": round(time.time() - start_time, 3)},
                "data": {},
            }

        ext_counts: dict[str, int] = {}
        file_tree: list[str] = []
        total_files = 0
        total_dirs = 0
        keyword = instructions.lower().strip() if instructions else ""
        matching_files: list[str] = []

        for root, dirs, files in os.walk(dir_path):
            # Prune ignored directories in-place
            dirs[:] = [d for d in dirs if d not in self.IGNORE_DIRS and not d.startswith(".")]
            total_dirs += len(dirs)

            rel_root = os.path.relpath(root, dir_path)
            depth = 0 if rel_root == "." else rel_root.count(os.sep) + 1

            for f in files:
                if f.startswith(".") and f != ".env.example":
                    continue
                total_files += 1
                ext = os.path.splitext(f)[1].lower() or "[no_ext]"
                ext_counts[ext] = ext_counts.get(ext, 0) + 1

                rel_file = os.path.join(rel_root, f) if rel_root != "." else f
                if depth <= 2 and len(file_tree) < 25:
                    file_tree.append(rel_file)

                if keyword and (keyword in f.lower() or keyword in rel_file.lower()):
                    if len(matching_files) < 15:
                        matching_files.append(rel_file)

        top_exts = sorted(ext_counts.items(), key=lambda x: x[1], reverse=True)[:6]
        ext_summary = ", ".join(f"`{ext}` ({cnt})" for ext, cnt in top_exts)
        duration = round(time.time() - start_time, 3)

        summary_lines = [
            f"📁 **Codebase Scan ({os.path.basename(dir_path)})**",
            f"- **Files:** {total_files:,} across {total_dirs} directories | **Scan Time:** {duration}s",
            f"- **Languages & Exts:** {ext_summary or 'None'}",
        ]

        if file_tree:
            preview_tree = "\n".join(f"  • {item}" for item in file_tree[:15])
            if total_files > 15:
                preview_tree += f"\n  • ... ({total_files - 15} additional files)"
            summary_lines.append(f"- **Key File Structure:**\n{preview_tree}")

        if keyword and matching_files:
            summary_lines.append(
                f"- **Matches for '{keyword}' ({len(matching_files)} found):**\n"
                + "\n".join(f"  • `{f}`" for f in matching_files[:10])
            )
        elif keyword:
            summary_lines.append(f"- **Matches for '{keyword}':** No filename matches found.")

        return {
            "worker": self.name,
            "success": True,
            "summary": self.truncate_summary("\n".join(summary_lines)),
            "metrics": {
                "total_files": total_files,
                "total_dirs": total_dirs,
                "duration_sec": duration,
                "extension_breakdown": ext_counts,
            },
            "data": {
                "top_files": file_tree[:25],
                "matching_files": matching_files,
            },
        }

    def _process_single_file(self, file_path: str, instructions: str, start_time: float) -> dict[str, Any]:
        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()

            lines = content.splitlines()
            size_kb = round(len(content.encode("utf-8")) / 1024, 1)
            duration = round(time.time() - start_time, 3)

            summary = (
                f"📄 **Source File Overview ({os.path.basename(file_path)})**\n"
                f"- **Path:** `{file_path}`\n"
                f"- **Size:** {size_kb} KB | **Lines:** {len(lines):,}\n"
                f"- **Preview (First 10 lines):**\n```\n"
                + "\n".join(lines[:10])
                + "\n```"
            )

            return {
                "worker": self.name,
                "success": True,
                "summary": self.truncate_summary(summary),
                "metrics": {"lines": len(lines), "size_kb": size_kb, "duration_sec": duration},
                "data": {"first_lines": lines[:10]},
            }
        except Exception as e:
            return {
                "worker": self.name,
                "success": False,
                "summary": f"Failed reading file: {str(e)}",
                "metrics": {"duration_sec": round(time.time() - start_time, 3)},
                "data": {},
            }

    async def analyze_with_subagent(
        self,
        target: str,
        question: str,
        ai_client: Optional[Any] = None,
        max_turns: int = 6,
    ) -> dict[str, Any]:
        """
        Isolated read-only subagent loop for analyzing large codebases (>400 lines)
        without polluting SAM's main context window. Returns a compact ~400-token answer
        with exact file:line citations.
        """
        import asyncio
        start_time = time.time()
        overview = await self.run(target, instructions=question)
        if not overview.get("success"):
            return overview

        if ai_client is None:
            try:
                try:
                    from core.gemini_client import GeminiClient
                except ImportError:
                    from backend.core.gemini_client import GeminiClient
                ai_client = GeminiClient()
            except Exception:
                ai_client = None

        if not ai_client or not getattr(ai_client, "is_configured", False):
            return overview

        try:
            try:
                from automation.extended_tools import get_extended_tools_executor
                from core.tool_registry import native_call_to_args_and_display
            except ImportError:
                from backend.automation.extended_tools import get_extended_tools_executor
                from backend.core.tool_registry import native_call_to_args_and_display

            ext = get_extended_tools_executor()
            sub_tools = [
                {
                    "name": "read_file",
                    "description": "Read a line-numbered slice of a file (max 200 lines per call).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string"},
                            "start_line": {"type": "integer"},
                            "end_line": {"type": "integer"},
                            "outline": {"type": "boolean"},
                        },
                        "required": ["path"],
                    },
                },
                {
                    "name": "grap_text",
                    "description": "Search regex/text in a file or directory to find exact line numbers.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string"},
                            "query": {"type": "string"},
                        },
                        "required": ["path", "query"],
                    },
                },
                {
                    "name": "explore_folder",
                    "description": "List files and directories inside a folder.",
                    "parameters": {
                        "type": "object",
                        "properties": {"path": {"type": "string"}},
                        "required": ["path"],
                    },
                },
            ]

            sys_inst = (
                "You are SAM's read-only Codebase Research Subagent. Locate relevant files with grap_text/explore_folder, "
                "read targeted 100-200 line slices with read_file, and return ONE dense summary (<400 words) answering the question "
                "with exact `file_path:line_number` citations."
            )
            messages: list[dict[str, Any]] = [
                {
                    "role": "user",
                    "text": (
                        f"Target: {target}\nQuestion: {question}\n\n"
                        f"Initial Scan Overview:\n{overview.get('summary', '')}"
                    ),
                }
            ]

            final_text = ""
            for _ in range(max_turns):
                res = await ai_client.generate_turn(
                    messages=messages,
                    system_instruction=sys_inst,
                    tool_schemas=sub_tools,
                    thinking_budget=256,
                    temperature=0.3,
                )
                t_calls = res.get("tool_calls") or []
                if not t_calls:
                    final_text = (res.get("text") or "").strip()
                    break

                messages.append({
                    "role": "model",
                    "text": res.get("text") or "",
                    "tool_calls": t_calls,
                    "raw_content": res.get("raw_content"),
                })

                async def _exec_read(tc):
                    t_name = tc["name"]
                    args_list, _ = native_call_to_args_and_display(t_name, tc.get("args"))
                    handler = getattr(ext, f"handle_{t_name}", None)
                    if not handler:
                        return {"id": tc["id"], "name": t_name, "result": f"Unsupported subagent tool: {t_name}"}
                    out = await asyncio.to_thread(handler, args_list)
                    r_val = out.get("result")
                    if isinstance(r_val, dict) and "content" in r_val:
                        txt = f"{out.get('remarks', '')}\n{r_val['content']}"
                    else:
                        txt = f"{out.get('remarks', '')}\n{str(r_val)[:3000]}"
                    return {"id": tc["id"], "name": t_name, "result": txt[:5500]}

                responses = list(await asyncio.gather(*(_exec_read(tc) for tc in t_calls)))
                messages.append({"role": "tool", "responses": responses})

            if not final_text:
                final_text = overview.get("summary", "")
            return {
                "worker": self.name,
                "success": True,
                "summary": self.truncate_summary(final_text, max_chars=2400),
                "metrics": {
                    **overview.get("metrics", {}),
                    "subagent_duration_sec": round(time.time() - start_time, 3),
                },
                "data": overview.get("data", {}),
            }
        except Exception as e:
            overview["summary"] = self.truncate_summary(
                f"{overview.get('summary', '')}\n\n[Subagent fallback note: {str(e)[:120]}]"
            )
            return overview
