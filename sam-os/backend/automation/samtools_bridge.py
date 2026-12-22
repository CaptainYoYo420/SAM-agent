"""
SamTools Bridge — AI Agent WebSocket Server for SamTools Chrome Extension (Manifest V3)
Implements ws://localhost:7331 bidirectional JSON protocol according to toolsuse.md.

Handles:
1. Extension connection & handshake:
   {"type": "handshake", "agent": "SamTools", "version": "1.0.0", "capabilities": [...]}
2. Request/Response correlation via unique request IDs.
3. Thread-safe synchronous & asynchronous call interfaces.
4. Auto-starting WebSocket server running in an isolated background thread.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

import websockets

logger = logging.getLogger("sam.samtools_bridge")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("[%(asctime)s] [SamTools] %(levelname)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


DEFAULT_PORT = 7331


class SamToolsBridge:
    """Manages the WebSocket server and communication with the SamTools Chrome Extension."""

    _instance: Optional["SamToolsBridge"] = None
    _lock = threading.Lock()

    def __init__(self, port: int = DEFAULT_PORT) -> None:
        self.host = "0.0.0.0"
        self.port = port
        self.connected_client: Optional[websockets.WebSocketServerProtocol] = None
        self.handshake_data: Dict[str, Any] = {}
        self.capabilities: List[str] = []
        self.connected_at: Optional[float] = None
        self.client_remote: Optional[str] = None

        self._pending_futures: Dict[str, asyncio.Future] = {}
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._server = None
        self._is_running = False

    @classmethod
    def get_instance(cls, port: int = DEFAULT_PORT) -> "SamToolsBridge":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls(port=port)
                cls._instance.start()
            return cls._instance

    @property
    def is_connected(self) -> bool:
        if self.connected_client is None:
            return False
        try:
            # websockets 14+ uses state enum (State.OPEN)
            if hasattr(self.connected_client, "state"):
                return getattr(self.connected_client.state, "name", "") == "OPEN"
            if hasattr(self.connected_client, "closed"):
                return not self.connected_client.closed
            if hasattr(self.connected_client, "open"):
                return bool(self.connected_client.open)
            return True
        except Exception:
            return False

    def get_status(self) -> Dict[str, Any]:
        """Returns connection and agent status for health checks and UI."""
        return {
            "running": self._is_running,
            "port": self.port,
            "connected": self.is_connected,
            "agent": self.handshake_data.get("agent", "Unknown"),
            "version": self.handshake_data.get("version", "Unknown"),
            "capabilities_count": len(self.capabilities),
            "capabilities": self.capabilities,
            "connected_at": self.connected_at,
            "client_remote": self.client_remote,
        }

    # -------------------------------------------------------------------------
    # Server Lifecycle
    # -------------------------------------------------------------------------

    def start(self) -> None:
        """Starts the WebSocket server in a background daemon thread."""
        if self._is_running:
            return

        self._is_running = True
        self._thread = threading.Thread(
            target=self._run_server_thread,
            daemon=True,
            name="samtools_ws_server",
        )
        self._thread.start()
        # Give the loop a short moment to initialize
        time.sleep(0.1)
        logger.info(f"SamTools server thread started on ws://localhost:{self.port}")

    def _run_server_thread(self) -> None:
        """Background thread target that creates its own event loop and runs the server."""
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)

        async def serve():
            try:
                self._server = await websockets.serve(
                    self._ws_handler,
                    "0.0.0.0",
                    self.port,
                    ping_interval=30,
                    ping_timeout=15,
                    max_size=32 * 1024 * 1024,  # Support large base64 screenshots and DOM dumps
                )
                logger.info(f"SamTools Agent Server listening on ws://localhost:{self.port}...")
                await asyncio.Future()  # run forever
            except asyncio.CancelledError:
                pass
            except Exception as e:
                logger.error(f"Error in SamTools WebSocket server: {e}")

        try:
            self._loop.run_until_complete(serve())
        except Exception as e:
            logger.error(f"SamTools server loop stopped: {e}")
        finally:
            self._is_running = False

    async def _ws_handler(self, websocket: websockets.WebSocketServerProtocol, path: str = "") -> None:
        """Handles incoming client connection from SamTools extension."""
        remote = str(websocket.remote_address)
        logger.info(f"Incoming connection from SamTools extension: {remote}")
        self.connected_client = websocket
        self.client_remote = remote
        self.connected_at = time.time()

        try:
            async for raw_message in websocket:
                try:
                    if isinstance(raw_message, bytes):
                        raw_message = raw_message.decode("utf-8")
                    data = json.loads(raw_message)
                except Exception as e:
                    logger.warning(f"Failed to parse incoming message as JSON: {e}")
                    continue

                msg_type = data.get("type", "").lower()

                # Handle Extension Handshake
                if msg_type == "handshake":
                    self.handshake_data = data
                    self.capabilities = data.get("capabilities", [])
                    logger.info(
                        f"Handshake accepted from {data.get('agent', 'SamTools')} "
                        f"v{data.get('version', '1.0.0')} with {len(self.capabilities)} capabilities."
                    )
                    continue

                # Handle Request Responses correlated by ID
                req_id = str(data.get("id", ""))
                if req_id and req_id in self._pending_futures:
                    fut = self._pending_futures[req_id]
                    if not fut.done():
                        fut.set_result(data)
                else:
                    # Log unsolicited or broadcast messages
                    logger.debug(f"Received message without pending ID: {list(data.keys())}")

        except websockets.exceptions.ConnectionClosed as e:
            logger.info(f"SamTools extension disconnected ({e})")
        except Exception as e:
            logger.error(f"Unexpected error in WebSocket handler: {e}")
        finally:
            if self.connected_client == websocket:
                self.connected_client = None
                self.client_remote = None

    # -------------------------------------------------------------------------
    # Command Dispatch Engine
    # -------------------------------------------------------------------------

    async def _call_action_internal(
        self,
        action: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: float = 25.0,
    ) -> Dict[str, Any]:
        """Internal coroutine that strictly executes on the SamTools server event loop."""
        if not self.is_connected or self.connected_client is None:
            return {
                "status": "FAILED",
                "error": "SamTools Chrome Extension is not connected to ws://localhost:7331. "
                         "Please ensure Google Chrome is open with the SamTools extension active.",
                "action": action,
            }

        # Dynamically respect payload timeout + 5s buffer
        if payload and isinstance(payload, dict) and "timeout" in payload:
            try:
                calc_timeout = (float(payload["timeout"]) / 1000.0) + 5.0
                if calc_timeout > timeout:
                    timeout = calc_timeout
            except Exception:
                pass

        req_id = f"sam-{int(time.time()*1000)}-{uuid.uuid4().hex[:6]}"
        msg: Dict[str, Any] = {"id": req_id, "action": action}
        if payload is not None:
            msg["payload"] = payload

        # Create future in our server event loop
        loop = self._loop or asyncio.get_event_loop()
        future: asyncio.Future = loop.create_future()
        self._pending_futures[req_id] = future

        try:
            await self.connected_client.send(json.dumps(msg))
            response = await asyncio.wait_for(future, timeout=timeout)
            return response
        except asyncio.TimeoutError:
            logger.warning(f"Timeout ({timeout}s) waiting for SamTools response to action: {action}")
            return {
                "id": req_id,
                "status": "FAILED",
                "error": f"Timeout ({timeout}s) waiting for response from SamTools for action '{action}'.",
                "action": action,
            }
        except Exception as e:
            logger.error(f"Error sending action '{action}' to SamTools: {e}")
            return {
                "id": req_id,
                "status": "FAILED",
                "error": str(e),
                "action": action,
            }
        finally:
            self._pending_futures.pop(req_id, None)

    async def call_action(
        self,
        action: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: float = 25.0,
    ) -> Dict[str, Any]:
        """
        Asynchronously sends a tool action to SamTools and waits for response.
        Thread-safe and cross-event-loop safe (works from FastAPI or any async loop).
        """
        if not self._is_running or self._loop is None:
            self.start()

        # Dynamically respect payload timeout
        if payload and isinstance(payload, dict) and "timeout" in payload:
            try:
                calc_timeout = (float(payload["timeout"]) / 1000.0) + 5.0
                if calc_timeout > timeout:
                    timeout = calc_timeout
            except Exception:
                pass

        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None

        if current_loop is not None and current_loop != self._loop:
            # Invoked from a different async loop (e.g. FastAPI uvicorn worker)
            concurrent_future = asyncio.run_coroutine_threadsafe(
                self._call_action_internal(action, payload, timeout),
                self._loop
            )
            return await asyncio.wrap_future(concurrent_future)
        else:
            return await self._call_action_internal(action, payload, timeout)

    def call_action_sync(
        self,
        action: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: float = 25.0,
    ) -> Dict[str, Any]:
        """Synchronously calls SamTools tool action. Safe to call from any thread or script."""
        if not self._is_running or self._loop is None:
            self.start()

        # Dynamically respect payload timeout
        if payload and isinstance(payload, dict) and "timeout" in payload:
            try:
                calc_timeout = (float(payload["timeout"]) / 1000.0) + 5.0
                if calc_timeout > timeout:
                    timeout = calc_timeout
            except Exception:
                pass

        if not self.is_connected:
            # Short grace period for connection check if just started
            for _ in range(5):
                if self.is_connected:
                    break
                time.sleep(0.1)

        if not self.is_connected:
            return {
                "status": "FAILED",
                "error": "SamTools Chrome Extension is not connected to ws://localhost:7331. "
                         "Please ensure Google Chrome is running with the SamTools extension connected.",
                "action": action,
            }

        concurrent_future = asyncio.run_coroutine_threadsafe(
            self._call_action_internal(action, payload, timeout),
            self._loop
        )
        try:
            return concurrent_future.result(timeout=timeout + 2.0)
        except Exception as e:
            logger.error(f"Sync call to SamTools failed: {e}")
            return {
                "status": "FAILED",
                "error": f"Sync execution error for '{action}': {e}",
                "action": action,
            }

    # -------------------------------------------------------------------------
    # High-Level Tool Wrappers (as specified in toolsuse.md)
    # -------------------------------------------------------------------------

    # --- 1. Browser & Window Navigation ---
    def navigate_chrome_window(self, url_or_name: str) -> Dict[str, Any]:
        """NAVIGATE_CHROME_WINDOW: Switch to existing window or open a new Chrome window."""
        return self.call_action_sync("NAVIGATE_CHROME_WINDOW", {"url_or_name": url_or_name})

    def navigate_tab(self, url_or_name: str) -> Dict[str, Any]:
        """NAVIGATE_TAB: Switch to existing tab by title/URL substring or open destination URL."""
        return self.call_action_sync("NAVIGATE_TAB", {"url_or_name": url_or_name})

    def get_tab_info(self) -> Dict[str, Any]:
        """GET_TAB_INFO: Returns all open Chrome tabs across all windows."""
        return self.call_action_sync("GET_TAB_INFO")

    def navigate_back(self) -> Dict[str, Any]:
        """NAVIGATE_BACK: Go back in active tab history."""
        return self.call_action_sync("NAVIGATE_BACK")

    def navigate_forward(self) -> Dict[str, Any]:
        """NAVIGATE_FORWARD: Go forward in active tab history."""
        return self.call_action_sync("NAVIGATE_FORWARD")

    def reload_tab(self, bypass_cache: bool = False) -> Dict[str, Any]:
        """RELOAD_TAB: Reload active tab."""
        return self.call_action_sync("RELOAD_TAB", {"bypassCache": bypass_cache})

    def close_tab(self, tab_id: Optional[int] = None) -> Dict[str, Any]:
        """CLOSE_TAB: Close specified tab or current tab."""
        payload = {"tabId": int(tab_id)} if tab_id is not None else {}
        return self.call_action_sync("CLOSE_TAB", payload)

    def duplicate_tab(self, count: int = 1) -> Dict[str, Any]:
        """DUPLICATE_TAB: Duplicate active tab."""
        return self.call_action_sync("DUPLICATE_TAB", {"count": count})

    @staticmethod
    def _tab_payload(tab_id: Optional[int | str] = None, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = dict(extra or {})
        if tab_id is not None and str(tab_id).strip():
            raw = str(tab_id).strip()
            payload["tab_name"] = raw
            if raw.isdigit():
                payload["tabId"] = int(raw)
        return payload

    # --- 2. Page Context & Scanning (LLM Optimized) ---
    def get_page_context(self, tab_id: Optional[int | str] = None) -> Dict[str, Any]:
        """
        GET_PAGE_CONTEXT: The primary observation tool for LLM agents.
        Returns URL, domain, title, and structured markdown summary containing:
        - [PAGE INFO]
        - [INTERACTIVE DOM ELEMENTS] (exact labels to target)
        - [PAGE TEXT CONTENT (Visible Viewport)]
        """
        payload = self._tab_payload(tab_id)
        return self.call_action_sync("GET_PAGE_CONTEXT", payload if payload else None)

    def scan_dom_elements(self, *args, tab_id: Optional[int | str] = None, **kwargs) -> Dict[str, Any]:
        """SCAN_DOM_ELEMENTS: Deep recursive extraction of interactive elements (inputs, buttons, dropdowns)."""
        payload = dict(kwargs.get("payload") or {})
        if tab_id is not None and str(tab_id).strip():
            payload.update(self._tab_payload(tab_id))
        return self.call_action_sync("SCAN_DOM_ELEMENTS", payload if payload else None)

    def scan_page_text(self, tab_id: Optional[int | str] = None) -> Dict[str, Any]:
        """SCAN_PAGE_TEXT: Extracts readable text blocks in viewport with coordinates."""
        payload = self._tab_payload(tab_id)
        return self.call_action_sync("SCAN_PAGE_TEXT", payload if payload else None)

    def test_dom_element(self, selector: str, tab_id: Optional[int | str] = None) -> Dict[str, Any]:
        """Visually highlight & validate a CSS selector/target inside the specified Chrome tab."""
        clean_sel = str(selector or "").strip()
        if not clean_sel:
            return {"status": "FAILED", "error": "Missing selector to test."}

        # Try native TEST_ELEMENT first if supported, else highlight via MAIN console in target tab
        payload = self._tab_payload(tab_id, {"selector": clean_sel, "target": clean_sel})
        if "TEST_ELEMENT" in (self.capabilities or []):
            res = self.call_action_sync("TEST_ELEMENT", payload)
            if res.get("status") == "SUCCESS":
                return res

        js = f"""(() => {{
  const sel = {json.dumps(clean_sel)};
  const els = document.querySelectorAll(sel);
  if (!els || els.length === 0) return {{ found: false, count: 0 }};
  const el = els[0];
  el.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
  const prevOutline = el.style.outline;
  const prevTransition = el.style.transition;
  el.style.transition = 'outline 0.15s ease';
  el.style.outline = '3px solid #06b6d4';
  setTimeout(() => {{ el.style.outline = prevOutline; el.style.transition = prevTransition; }}, 1800);
  return {{
    found: true,
    count: els.length,
    tag: el.tagName,
    text: (el.innerText || el.value || el.getAttribute('aria-label') || '').slice(0, 120)
  }};
}})()"""
        script_res = self.run_console_script(js, tab_name=str(tab_id).strip() if tab_id is not None else None)
        if script_res.get("status") == "SUCCESS":
            val = script_res.get("result") or {}
            if isinstance(val, dict) and val.get("found") is False:
                return {"status": "FAILED", "error": f"Selector '{clean_sel}' matched 0 elements.", "details": val}
            return {"status": "SUCCESS", "details": val, "message": f"Matched selector '{clean_sel}' cleanly."}
        return script_res

    def execute_css_action(
        self,
        selector: str,
        action: str = "click",
        value: Optional[str] = None,
        tab_id: Optional[int | str] = None,
    ) -> Dict[str, Any]:
        """Execute click or React-compatible input fill directly on a CSS selector in a target tab."""
        clean_sel = str(selector or "").strip()
        clean_act = str(action or "click").lower().strip()
        if not clean_sel:
            return {"status": "FAILED", "error": "Missing selector."}

        # Try SamTools native semantic/selector action first
        int_tab: Optional[int] = int(str(tab_id).strip()) if tab_id is not None and str(tab_id).strip().isdigit() else None
        dom_act = "type" if clean_act in ("fill", "type") else clean_act
        native_res = self.execute_dom_action(target=clean_sel, action=dom_act, value=value, tab_id=int_tab)
        if native_res.get("status") == "SUCCESS":
            return native_res

        # Fallback: target exact CSS selector in tab console context (handles complex CSS & React/Vue controlled inputs)
        if dom_act == "click":
            js = f"""(() => {{
  const el = document.querySelector({json.dumps(clean_sel)});
  if (!el) return {{ ok: false, error: 'Element not found' }};
  el.scrollIntoView({{ block: 'center' }});
  el.focus && el.focus();
  el.click();
  return {{ ok: true, tag: el.tagName }};
}})()"""
        elif dom_act == "type":
            js = f"""(() => {{
  const el = document.querySelector({json.dumps(clean_sel)});
  if (!el) return {{ ok: false, error: 'Element not found' }};
  el.scrollIntoView({{ block: 'center' }});
  el.focus && el.focus();
  const val = {json.dumps(str(value or ''))};
  const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
  if (setter) setter.call(el, val);
  else el.value = val;
  el.dispatchEvent(new Event('input', {{ bubbles: true }}));
  el.dispatchEvent(new Event('change', {{ bubbles: true }}));
  return {{ ok: true, value: el.value }};
}})()"""
        else:
            return native_res

        tab_ref = str(tab_id).strip() if tab_id is not None and str(tab_id).strip() else None
        js_res = self.run_console_script(js, tab_name=tab_ref)
        if js_res.get("status") == "SUCCESS":
            inner = js_res.get("result")
            if isinstance(inner, dict) and inner.get("ok") is False:
                return {"status": "FAILED", "error": inner.get("error", f"Selector '{clean_sel}' not found.")}
            return {"status": "SUCCESS", "result": inner}
        return native_res

    # --- 3. DOM & Page Actions ---
    def execute_dom_action(
        self,
        target: str,
        action: str,
        value: Optional[str] = None,
        tab_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        EXECUTE_DOM_ACTION: Performs semantic human-like actions on elements by label name.
        target: Exact label or visible name of element
        action: "click" | "type" | "clear" | "press_key" | "wait_for"
        value: Text to type or key to press
        tab_id: Optional Chrome tab ID to target
        """
        payload: Dict[str, Any] = {"target": str(target), "action": str(action).lower().strip()}
        if value is not None:
            payload["value"] = str(value)
        if tab_id is not None:
            try:
                payload["tabId"] = int(tab_id)
            except Exception:
                pass
        return self.call_action_sync("EXECUTE_DOM_ACTION", payload)

    def execute_coordinate_action(
        self,
        x: int,
        y: int,
        action_type: str = "click",
        text_value: Optional[str] = None,
        tab_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """EXECUTE_COORDINATE_ACTION: Interacts directly at screen (x, y) coordinates."""
        payload: Dict[str, Any] = {"x": int(x), "y": int(y), "actionType": action_type}
        if text_value is not None:
            payload["textValue"] = str(text_value)
        if tab_name is not None and str(tab_name).strip():
            payload.update(self._tab_payload(tab_name))
        return self.call_action_sync("EXECUTE_COORDINATE_ACTION", payload)

    def simulate_key(self, key: str) -> Dict[str, Any]:
        """SIMULATE_KEY: Dispatches keyboard events (Enter, Tab, Escape, ArrowDown, Backspace)."""
        return self.call_action_sync("SIMULATE_KEY", {"key": key})

    def scroll_page(self, direction: str = "down", amount: int = 500) -> Dict[str, Any]:
        """SCROLL_PAGE: Scrolls active tab up or down."""
        return self.call_action_sync("SCROLL_PAGE", {"direction": direction, "amount": int(amount)})

    # --- 4. DevTools Network & API Requests ---
    def get_api_requests(self, tab_name: Optional[str] = None) -> Dict[str, Any]:
        """GET_API_Requests: Returns all fetch/XHR API endpoints called by tab since it opened."""
        payload = {"tab_name": tab_name} if tab_name else {}
        return self.call_action_sync("GET_API_REQUESTS", payload)

    def get_api_request_details(self, endpoint: str, tab_name: Optional[str] = None) -> Dict[str, Any]:
        """GET_API_REQUEST_DETAILS: Extracts complete request details (headers, auth tokens, payload)."""
        payload: Dict[str, Any] = {"endpoint": endpoint}
        if tab_name:
            payload["tab_name"] = tab_name
        return self.call_action_sync("GET_API_REQUEST_DETAILS", payload)

    def get_auth_snapshot(
        self,
        domain: str = "",
        url: str = "",
        tab_id: Optional[int | str] = None,
    ) -> Dict[str, Any]:
        """GET_AUTH_SNAPSHOT: Harvest native cookies (including HttpOnly), captured headers, and storage tokens."""
        payload: Dict[str, Any] = {}
        if domain:
            payload["domain"] = str(domain).strip()
        if url:
            payload["url"] = str(url).strip()
        if tab_id is not None and str(tab_id).strip():
            raw = str(tab_id).strip()
            payload["tab_name"] = raw
            if raw.isdigit():
                payload["tabId"] = int(raw)
        return self.call_action_sync("GET_AUTH_SNAPSHOT", payload)

    def get_page_media(
        self,
        tab_name: Optional[str] = None,
        media_type: str = "all",
        limit: int = 30,
        media_name: str = "",
        mode: str = "",
        min_image_kb: int = 500,
    ) -> Dict[str, Any]:
        """GET_PAGE_MEDIA: Extract images (>= min_image_kb) / videos / audio in 'names_only' or 'download'/'urls_only' mode."""
        payload: Dict[str, Any] = {
            "media_type": str(media_type or "all").strip(),
            "limit": int(limit or 30),
            "min_image_kb": max(0, int(min_image_kb)),
        }
        if str(mode or "").strip():
            payload["mode"] = str(mode).strip().lower()
        if str(media_name or "").strip():
            payload["media_name"] = str(media_name).strip()
        if tab_name is not None and str(tab_name).strip():
            payload.update(self._tab_payload(tab_name))
        return self.call_action_sync("GET_PAGE_MEDIA", payload)

    def fetch_media_data(
        self,
        url: str,
        tab_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """FETCH_MEDIA_DATA: Download blob:/authenticated/CDN media inside Chrome session and return base64 bytes."""
        payload: Dict[str, Any] = {"url": str(url or "").strip()}
        if tab_name is not None and str(tab_name).strip():
            payload.update(self._tab_payload(tab_name))
        return self.call_action_sync("FETCH_MEDIA_DATA", payload)

    def upload_file_to_input(
        self,
        file_path: str,
        selector: str = "",
        target: str = "",
        tab_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """UPLOAD_FILE_TO_INPUT: Upload a local file (video/image/xlsx/pdf/etc.) into a web <input type='file'>."""
        import base64
        import mimetypes
        from pathlib import Path

        p = Path(str(file_path or "").strip()).expanduser()
        if not p.exists() or not p.is_file():
            return {"status": "FAILED", "error": f"File not found: {p}"}
        size = p.stat().st_size
        if size > 45 * 1024 * 1024:
            return {"status": "FAILED", "error": f"File too large ({size // (1024 * 1024)} MB > 45 MB limit) for DOM File transfer."}
        mime, _ = mimetypes.guess_type(str(p))
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        payload: Dict[str, Any] = {
            "selector": str(selector or "").strip(),
            "target": str(target or "").strip(),
            "fileName": p.name,
            "mimeType": mime or "application/octet-stream",
            "base64Data": b64,
        }
        if tab_name is not None and str(tab_name).strip():
            payload.update(self._tab_payload(tab_name))
        return self.call_action_sync("UPLOAD_FILE_TO_INPUT", payload, timeout=45.0)

    def send_api_request(
        self,
        tab_name: str,
        endpoint: str,
        method: str = "GET",
        auth_type: str = "none",
        auth_token: str = "",
        body_type: str = "json",
        body: Any = None,
        headers: Optional[Dict[str, Any]] = None,
        timeout: int = 15000,
    ) -> Dict[str, Any]:
        """
        send_api_request: Dispatches an HTTP/API request via SamTools Chrome Extension in tab context.
        Uses exact envelope expected by SamTools Chrome Extension on port 7331:
        {
          "tab_name": "...",
          "endpoint": "...",
          "method": "POST",
          "auth_type": "Bearer",
          "auth_token": "...",
          "body_type": "json",
          "body": {...},
          "headers": {...},
          "timeout": 15000
        }
        """
        payload: Dict[str, Any] = {
            "tab_name": tab_name,
            "endpoint": endpoint,
            "method": method.upper() if method else "GET",
            "body_type": body_type or "json",
            "timeout": int(timeout),
        }
        if auth_type and auth_type.lower() != "none":
            payload["auth_type"] = auth_type
            if auth_token:
                payload["auth_token"] = auth_token
        if body is not None:
            payload["body"] = body
        if headers:
            payload["headers"] = headers

        dyn_timeout = (float(timeout) / 1000.0) + 5.0
        return self.call_action_sync("SEND_API_REQUEST", payload, timeout=dyn_timeout)

    # --- 5. Console Logs & In-Page Script Execution ---
    def get_console_logs(self, tab_name: Optional[str] = None) -> Dict[str, Any]:
        """GET_CONSOLE_LOGS: Returns captured console logs, warnings, errors, and uncaught errors."""
        payload = {"tab_name": tab_name} if tab_name else {}
        return self.call_action_sync("GET_CONSOLE_LOGS", payload)

    def run_console_script(self, script: str, tab_name: Optional[str] = None) -> Dict[str, Any]:
        """RUN_CONSOLE_SCRIPT: Executes JavaScript in page's MAIN console context (DevTools Console)."""
        payload: Dict[str, Any] = {"script": script}
        if tab_name:
            payload["tab_name"] = tab_name
        return self.call_action_sync("RUN_CONSOLE_SCRIPT", payload)

    # --- 6. Element Inspection ---
    def get_inspect_element(
        self,
        selector: Optional[str] = None,
        tab_name: Optional[str] = None,
        action: Optional[str] = None,
        value: Optional[str] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
        pick: bool = False,
    ) -> Dict[str, Any]:
        """GET_INSPECT_ELEMENT: Inspects active/selector/point element with exact verified selectors and optional action."""
        payload: Dict[str, Any] = {}
        if selector:
            payload["selector"] = selector
        if tab_name:
            payload["tab_name"] = tab_name
        if action:
            payload["action"] = str(action).strip().lower()
        if value is not None:
            payload["value"] = str(value)
        if x is not None and y is not None:
            payload["x"] = int(x)
            payload["y"] = int(y)
        if pick:
            payload["pick"] = True
        return self.call_action_sync("GET_INSPECT_ELEMENT", payload)

    # --- 7. DevTools Browser Recorder ---
    def start_browser_recording(self, tab_name: Optional[str] = None) -> Dict[str, Any]:
        """Start_browser_recording: Starts recording user interactions in Chrome DevTools Recorder format."""
        payload = {"tab_name": tab_name} if tab_name else {}
        return self.call_action_sync("START_BROWSER_RECORDING", payload)

    def stop_browser_recording(self, tab_name: Optional[str] = None) -> Dict[str, Any]:
        """Stop_browser_recording: Stops recording and returns Puppeteer script and DevTools JSON."""
        payload = {"tab_name": tab_name} if tab_name else {}
        return self.call_action_sync("STOP_BROWSER_RECORDING", payload)

    # --- 8. Visual & Screenshot Tools ---
    def capture_screenshot(self, tab_name: Optional[str] = None) -> Dict[str, Any]:
        """CAPTURE_SCREENSHOT: Captures viewport screenshot as Base64-encoded PNG image."""
        payload = self._tab_payload(tab_name) if tab_name is not None and str(tab_name).strip() else None
        return self.call_action_sync("CAPTURE_SCREENSHOT", payload)

    async def capture_live_frame(self, tab_name: Optional[str] = None, quality: int = 68) -> Dict[str, Any]:
        """CAPTURE_LIVE_FRAME: Async lightweight JPEG viewport frame + tab metadata for Live Vision streaming."""
        payload: Dict[str, Any] = {"quality": int(quality or 68)}
        if tab_name is not None and str(tab_name).strip():
            payload.update(self._tab_payload(tab_name))
        return await self.call_action("CAPTURE_LIVE_FRAME", payload, timeout=3.0)

    def get_viewport_size(self, tab_name: Optional[str] = None) -> Dict[str, Any]:
        """GET_VIEWPORT_SIZE: Returns width and height of browser viewport."""
        payload = self._tab_payload(tab_name) if tab_name is not None and str(tab_name).strip() else None
        return self.call_action_sync("GET_VIEWPORT_SIZE", payload)

    def highlight_element(self, element_id: int) -> Dict[str, Any]:
        """HIGHLIGHT_ELEMENT: Highlights element by ID."""
        return self.call_action_sync("HIGHLIGHT_ELEMENT", {"elementId": element_id})

    def highlight_coordinate(self, x: int, y: int) -> Dict[str, Any]:
        """HIGHLIGHT_COORDINATE: Visual ripple at screen coordinates."""
        return self.call_action_sync("HIGHLIGHT_COORDINATE", {"x": x, "y": y})


def get_samtools_bridge(port: int = DEFAULT_PORT) -> SamToolsBridge:
    """Singleton factory for SamToolsBridge."""
    return SamToolsBridge.get_instance(port=port)
