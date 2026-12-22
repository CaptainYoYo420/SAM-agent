from __future__ import annotations

import json
import os
import urllib.request
import urllib.error
from pathlib import Path
from typing import Any, Optional


class MCPManager:
    """Manager for external Model Context Protocol (MCP) servers connected by URL or Command."""

    def __init__(self, config_path: Optional[str] = None) -> None:
        self.config_file = Path(
            config_path or (Path.home() / ".config" / "sam-os" / "mcp_servers.json")
        )
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        self.servers: dict[str, dict[str, Any]] = self._load_servers()

    def _load_servers(self) -> dict[str, dict[str, Any]]:
        if not self.config_file.exists():
            default_servers = {
                "browser_use": {
                    "type": "native_playwright",
                    "command": "playwright_browser_use",
                    "status": "connected",
                    "description": "Playwright CDP & browser-use Autonomous Agent",
                },
                "duckduckgo": {
                    "type": "native",
                    "command": "connectors.duckduckgo_search",
                    "status": "connected",
                    "description": "Native DuckDuckGo Web Search Tool",
                },
            }
            self._save_servers(default_servers)
            return default_servers
        try:
            return json.loads(self.config_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_servers(self, servers: dict[str, dict[str, Any]]) -> None:
        self.config_file.write_text(json.dumps(servers, indent=2), encoding="utf-8")
        self.servers = servers

    def add_server(
        self,
        name: str,
        url_or_cmd: str,
        server_type: str = "url",
        description: str = "",
    ) -> dict[str, Any]:
        """Register a new MCP server by URL (SSE) or Command (stdio)."""
        is_url = url_or_cmd.startswith("http://") or url_or_cmd.startswith("https://")
        stype = server_type if server_type != "url" else ("sse" if is_url else "stdio")

        server_entry = {
            "name": name,
            "type": stype,
            "target": url_or_cmd,
            "description": description or f"MCP Server ({stype})",
            "status": "configured",
            "tools": [],
        }

        # If SSE URL, attempt quick health ping
        if stype == "sse":
            try:
                req = urllib.request.Request(url_or_cmd, method="GET")
                with urllib.request.urlopen(req, timeout=3.0) as resp:
                    if resp.status in (200, 204):
                        server_entry["status"] = "connected"
            except Exception:
                server_entry["status"] = "offline"

        servers = self._load_servers()
        servers[name] = server_entry
        self._save_servers(servers)

        return {"success": True, "server": server_entry}

    def remove_server(self, name: str) -> bool:
        servers = self._load_servers()
        if name in servers:
            del servers[name]
            self._save_servers(servers)
            return True
        return False

    def list_servers(self) -> list[dict[str, Any]]:
        servers = self._load_servers()
        return list(servers.values())

    def list_tools(self, server_name: Optional[str] = None) -> list[dict[str, Any]]:
        """List available tools exposed across MCP servers."""
        tools = []
        s_clean = (server_name or "").lower().strip()
        if not s_clean or s_clean in ("browser_use", "playwright", "puppeteer", "chrome"):
            tools.extend([
                {"name": "playwright_navigate", "server": "browser_use", "description": "Navigate active Chrome tab to a URL via Playwright CDP", "parameters": {"url": "string"}},
                {"name": "playwright_click", "server": "browser_use", "description": "Click an element by selector, data-sam-id, or text", "parameters": {"selector": "string"}},
                {"name": "playwright_fill", "server": "browser_use", "description": "Type text into an input or contenteditable field", "parameters": {"selector": "string", "value": "string"}},
                {"name": "playwright_evaluate", "server": "browser_use", "description": "Execute JavaScript expression in active page", "parameters": {"script": "string"}},
                {"name": "playwright_screenshot", "server": "browser_use", "description": "Capture page screenshot via Playwright CDP", "parameters": {"path": "optional string"}},
                {"name": "playwright_fast_click", "server": "browser_use", "description": "Instant 2ms DOM element click by selector or visible text", "parameters": {"target": "string"}},
                {"name": "playwright_extract_table", "server": "browser_use", "description": "Scrape HTML table or data-grid into structured list of rows/dict", "parameters": {"selector": "optional string", "max_rows": "optional integer"}},
                {"name": "playwright_extract_cards", "server": "browser_use", "description": "Scrape repeating portal card/row elements into structured records", "parameters": {"container_selector": "string", "field_selectors": "optional object", "max_items": "optional integer"}},
                {"name": "playwright_copy_text", "server": "browser_use", "description": "Extract text from active page or selector and copy directly to system clipboard", "parameters": {"selector": "optional string"}},
                {"name": "browser_use_run_agent", "server": "browser_use", "description": "Execute autonomous multi-step Playwright browser task on active Chrome", "parameters": {"task": "string", "max_steps": "integer"}},
            ])
        if not s_clean or s_clean == "duckduckgo":
            tools.append(
                {"name": "duckduckgo_search", "server": "duckduckgo", "description": "Search the web using DuckDuckGo", "parameters": {"query": "string", "max_results": "integer"}}
            )
        return tools

    async def call_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Execute an MCP tool call against native drivers or connected server."""
        args = arguments or {}
        s_name = server_name.lower().strip()
        t_name = tool_name.lower().strip()

        # Playwright & browser-use bridge directly executing on live Chrome
        if s_name in ("browser_use", "playwright", "puppeteer") or t_name.startswith(("playwright_", "browser_use_", "puppeteer_")):
            from automation.chrome_connector import get_actual_chrome
            chrome = get_actual_chrome()
            try:
                res = chrome.mcp_call(t_name, **args)
                return {"success": True, "result": res}
            except Exception as e:
                return {"success": False, "error": str(e)}

        # DuckDuckGo Native Tool
        if s_name == "duckduckgo" or t_name in ("search", "duckduckgo_search"):
            try:
                from backend.connectors.duckduckgo_search import duckduckgo_search
            except ImportError:
                from connectors.duckduckgo_search import duckduckgo_search
            q = args.get("query") or args.get("q", "")
            max_r = int(args.get("max_results", 5))
            results = duckduckgo_search(q, max_results=max_r)
            return {"success": True, "result": results}

        return {"success": False, "error": f"Unknown MCP server or tool: '{server_name}:{tool_name}'"}

    def get_available_tools_prompt(self) -> str:
        """Format connected MCP tools for injection into SAM's supervisor prompt."""
        servers = self._load_servers()
        lines = []
        for name, s in servers.items():
            lines.append(f"- **{name}** ({s.get('type')}) [{s.get('status')}]: {s.get('description', '')}")
        return "\n".join(lines) if lines else "No external MCP servers registered."
