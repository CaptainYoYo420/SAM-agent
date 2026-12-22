# SamTools — AI Agent Browser Control & DevTools Integration Guide

This guide describes how to connect and integrate **SamTools** (Chrome Extension Manifest V3) with an AI Agent via WebSocket. It documents the communication protocol, agent handshake, JSON schemas, every available tool, and ready-to-use Python and Node.js integration templates.

---

## Table of Contents

1. [Architecture & Communication Protocol](#1-architecture--communication-protocol)
2. [Connection Lifecycle & Handshake](#2-connection-lifecycle--handshake)
3. [Message Protocol & Payload Structure](#3-message-protocol--payload-structure)
4. [Target Tab & Window Resolution](#4-target-tab--window-resolution)
5. [Complete Tool Reference](#5-complete-tool-reference)
   - [Browser & Window Navigation](#browser--window-navigation)
   - [Page Context & Scanning (LLM Optimized)](#page-context--scanning-llm-optimized)
   - [DOM & Page Actions](#dom--page-actions)
   - [DevTools Network & API Requests](#devtools-network--api-requests)
   - [Console Logs & In-Page Script Execution](#console-logs--in-page-script-execution)
   - [Element Inspection](#element-inspection)
   - [DevTools Browser Recorder](#devtools-browser-recorder)
   - [Visual & Screenshot Tools](#visual--screenshot-tools)
6. [LLM Function Calling Schemas](#6-llm-function-calling-schemas)
7. [Agent Server Implementation Examples](#7-agent-server-implementation-examples)
   - [Python (asyncio + websockets)](#python-asyncio--websockets)
   - [Node.js (ws)](#nodejs-ws)

---

## 1. Architecture & Communication Protocol

SamTools runs inside Google Chrome. It acts as a **WebSocket client** that connects to your AI agent's WebSocket server (default port `7331`).

```
┌─────────────────────────────────┐
│     AI Agent Server             │
│  (Python, Node.js, Go, etc.)    │
│      ws://localhost:7331        │
└───────────────▲─────────────────┘
                │ Bidirectional WebSocket JSON
┌───────────────▼─────────────────┐
│ SamTools Background Worker      │
│ (background.js Service Worker)  │
└───────▲─────────────────▲───────┘
        │                 │
┌───────▼───────┐ ┌───────▼─────────────┐
│  content.js   │ │   interceptor.js    │
│  (DOM Engine) │ │(MAIN World DevTools)│
└───────────────┘ └─────────────────────┘
```

- **Protocol**: Standard WebSocket (`ws://` or `wss://`)
- **Format**: JSON UTF-8
- **Default Port**: `7331` (configurable in popup UI or `chrome.storage.local` key `st_ws_url`)

---

## 2. Connection Lifecycle & Handshake

When SamTools connects to your WebSocket server, it immediately sends a **handshake message** advertising its agent name, version, and supported capabilities.

### Handshake Message Sent by Extension:
```json
{
  "type": "handshake",
  "agent": "SamTools",
  "version": "1.0.0",
  "capabilities": [
    "SCAN_DOM_ELEMENTS",
    "SCAN_PAGE_TEXT",
    "GET_PAGE_CONTEXT",
    "EXECUTE_DOM_ACTION",
    "EXECUTE_COORDINATE_ACTION",
    "TEST_ELEMENT",
    "SIMULATE_KEY",
    "GET_VIEWPORT_SIZE",
    "CAPTURE_SCREENSHOT",
    "HIGHLIGHT_ELEMENT",
    "HIGHLIGHT_COORDINATE",
    "GET_TAB_INFO",
    "SCROLL_PAGE",
    "NAVIGATE_TAB",
    "NAVIGATE_CHROME_WINDOW",
    "GET_API_Requests",
    "GET_API_REQUEST_DETAILS",
    "GET_INSPECT_ELEMENT",
    "GET_CONSOLE_LOGS",
    "RUN_CONSOLE_SCRIPT",
    "Start_browser_recording",
    "Stop_browser_recording",
    "NAVIGATE_BACK",
    "NAVIGATE_FORWARD",
    "DUPLICATE_TAB",
    "CLOSE_TAB",
    "RELOAD_TAB"
  ]
}
```

---

## 3. Message Protocol & Payload Structure

### Command Request Envelope (Agent ➔ SamTools)
```json
{
  "id": "req-12345",
  "action": "<TOOL_NAME>",
  "payload": {
    "<parameter>": "<value>"
  }
}
```
*Note: `id` is an arbitrary string/number returned in the response for correlation.*

### Command Response Envelope (SamTools ➔ Agent)
```json
{
  "id": "req-12345",
  "status": "SUCCESS",
  "...additional tool outputs...": "..."
}
```
*(On failure, `"status": "FAILED"` with an `"error"` message string)*

---

## 4. Target Tab & Window Resolution

For all tools accepting `tab_name` or `url_or_name`, SamTools supports flexible targeting:
1. **Title Substring**: e.g. `"Google"`, `"Dashboard"`, `"Wikipedia"` (case-insensitive)
2. **URL Substring**: e.g. `"github.com"`, `"pos.insurancedekho.com"`, `"/channel/view"`
3. **Exact Tab ID**: e.g. `1234` or `"1234"`
4. **Omitted / Blank**: Automatically targets the currently **active, focused tab**.

---

## 5. Complete Tool Reference

---

### Browser & Window Navigation

#### `NAVIGATE_CHROME_WINDOW`
Navigates to an existing Chrome **Window** or opens a **New Chrome Window**.
- **When to use**: When you need to control, switch, or isolate tasks across distinct Chrome application windows instead of tab bars.
- **Payload**:
  - `url_or_name` *(string, required)*: Window title, tab title, URL substring, or destination URL.
- **Request Example**:
  ```json
  {
    "id": "win-1",
    "action": "NAVIGATE_CHROME_WINDOW",
    "payload": {
      "url_or_name": "https://pos.insurancedekho.com"
    }
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "win-1",
    "status": "SUCCESS",
    "message": "Navigated to existing window 12 (tab: \"POS Portal\")",
    "windowId": 12,
    "tabId": 45,
    "title": "POS Portal",
    "url": "https://pos.insurancedekho.com"
  }
  ```

---

#### `NAVIGATE_TAB`
Switches to an existing open tab matching title/URL, or creates a new tab if not found.
- **Payload**:
  - `url_or_name` *(string, required)*: URL or title substring.
- **Request Example**:
  ```json
  {
    "id": "tab-1",
    "action": "NAVIGATE_TAB",
    "payload": {
      "url_or_name": "https://en.wikipedia.org"
    }
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "tab-1",
    "status": "SUCCESS",
    "message": "Navigated to existing tab: Wikipedia",
    "tabId": 18
  }
  ```

---

#### `GET_TAB_INFO`
Returns a list of all open Chrome tabs across all windows.
- **Payload**: None
- **Request Example**:
  ```json
  {
    "id": "info-1",
    "action": "GET_TAB_INFO"
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "info-1",
    "status": "SUCCESS",
    "data": [
      {
        "id": 18,
        "url": "https://en.wikipedia.org",
        "title": "Wikipedia, the free encyclopedia",
        "active": true,
        "windowId": 1
      }
    ]
  }
  ```

---

#### `NAVIGATE_BACK` / `NAVIGATE_FORWARD` / `RELOAD_TAB` / `CLOSE_TAB` / `DUPLICATE_TAB`
- **`NAVIGATE_BACK`**: `{ "action": "NAVIGATE_BACK" }`
- **`NAVIGATE_FORWARD`**: `{ "action": "NAVIGATE_FORWARD" }`
- **`RELOAD_TAB`**: `{ "action": "RELOAD_TAB", "payload": { "bypassCache": true } }`
- **`CLOSE_TAB`**: `{ "action": "CLOSE_TAB", "payload": { "tabId": 18 } }`
- **`DUPLICATE_TAB`**: `{ "action": "DUPLICATE_TAB", "payload": { "count": 1 } }`

---

### Page Context & Scanning (LLM Optimized)

#### `GET_PAGE_CONTEXT`
**The primary observation tool for LLM agents.** Formats page metadata, clean deduplicated interactive elements, and viewport text into structured markdown.
- **Payload**: None
- **Request Example**:
  ```json
  {
    "id": "ctx-1",
    "action": "GET_PAGE_CONTEXT"
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "ctx-1",
    "url": "https://news.ycombinator.com",
    "domain": "news.ycombinator.com",
    "title": "Hacker News",
    "summary": "[PAGE INFO]\nDescription: Technology news.\n\n[INTERACTIVE DOM ELEMENTS — 32 unique elements found]\nIMPORTANT: These are the ONLY elements you can interact with. Use these EXACT labels as your DOM_ACTION targets.\n- [button] \"login\"\n- [textField] \"Search\" [filled_value=\"\"]\n- [link] \"past\"\n\n[PAGE TEXT CONTENT (Visible Viewport)]\n- [heading] Hacker News\n- [text] 1. Show HN: AI browser agent..."
  }
  ```

---

#### `SCAN_DOM_ELEMENTS`
Performs deep recursive extraction of all interactive elements (buttons, inputs, dropdowns, links, checkboxes) across Shadow DOM, iframes, and hover-revealed menus.
- **Payload**: None
- **Request Example**:
  ```json
  {
    "id": "scan-1",
    "action": "SCAN_DOM_ELEMENTS"
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "scan-1",
    "status": "SUCCESS",
    "elements": [
      {
        "id": 0,
        "type": "textField",
        "label": "Search Wikipedia",
        "selector": "input#searchInput",
        "description": "Search input field",
        "value": "",
        "isHoverReveal": false
      }
    ]
  }
  ```

---

#### `SCAN_PAGE_TEXT`
Extracts readable text blocks in viewport with coordinates and types (`heading`, `text`, `button`, `input`).
- **Payload**: None
- **Response**: `{ "status": "SUCCESS", "texts": [ { "type": "heading", "text": "...", "rect": { ... } } ] }`

---

### DOM & Page Actions

#### `EXECUTE_DOM_ACTION`
Executes semantic human-like actions on elements by label name. Disambiguates buttons vs inputs, scrolls elements smoothly into view, simulates focus/input/change events, and verifies execution with self-correction. For typing actions, input strings containing escape sequences like `\n` or `\t` are automatically parsed into Enter keystrokes and spaces instead of typing literal backslash characters.
- **Payload**:
  - `target` *(string, required)*: Label or visible name of element.
  - `action` *(string, required)*: `"click"` | `"type"` | `"clear"` | `"press_key"` | `"wait_for"`
  - `value` *(string, optional)*: Text to type (when action is `"type"` or `"press_key"`). Supports `\n` (Enter) and `\t` (spaces).
- **Request Example (Typing)**:
  ```json
  {
    "id": "act-1",
    "action": "EXECUTE_DOM_ACTION",
    "payload": {
      "target": "Search Wikipedia",
      "action": "type",
      "value": "Artificial Intelligence"
    }
  }
  ```
- **Request Example (Clicking)**:
  ```json
  {
    "id": "act-2",
    "action": "EXECUTE_DOM_ACTION",
    "payload": {
      "target": "Search",
      "action": "click"
    }
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "act-1",
    "status": "SUCCESS"
  }
  ```

---

#### `EXECUTE_COORDINATE_ACTION`
Interacts directly at `(x, y)` screen coordinates penetrating shadow DOM roots.
- **Payload**:
  - `x` *(number)*, `y` *(number)*
  - `actionType` *(string)*: `"click"` | `"type"` | `"clear"`
  - `textValue` *(string, optional)*
- **Request Example**:
  ```json
  {
    "id": "coord-1",
    "action": "EXECUTE_COORDINATE_ACTION",
    "payload": {
      "x": 450,
      "y": 280,
      "actionType": "click"
    }
  }
  ```

---

#### `SIMULATE_KEY`
Dispatches keyboard events (`keydown`, `keypress`, `keyup`) on the focused element or body.
- **Payload**:
  - `key` *(string, required)*: `"Enter"`, `"Tab"`, `"Escape"`, `"ArrowDown"`, `"ArrowUp"`, `"Space"`, `"Backspace"`.
- **Request Example**:
  ```json
  {
    "id": "key-1",
    "action": "SIMULATE_KEY",
    "payload": {
      "key": "Enter"
    }
  }
  ```

---

#### `SCROLL_PAGE`
Scrolls the active tab up or down by pixel amount.
- **Payload**:
  - `direction` *(string)*: `"down"` (default) or `"up"`
  - `amount` *(number)*: pixels (default `500`)
- **Request Example**:
  ```json
  {
    "id": "scroll-1",
    "action": "SCROLL_PAGE",
    "payload": {
      "direction": "down",
      "amount": 600
    }
  }
  ```

---

### DevTools Network & API Requests

#### `GET_API_Requests`
Returns all `fetch` and `XMLHttpRequest` endpoints called by a tab since it opened, with timestamp and HTTP method.
- **Payload**:
  - `tab_name` *(string, optional)*: Tab title or URL substring (omitted = active tab).
- **Request Example**:
  ```json
  {
    "id": "net-1",
    "action": "GET_API_Requests",
    "payload": {
      "tab_name": "InsuranceDekho"
    }
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "net-1",
    "status": "SUCCESS",
    "tab": { "id": 14, "title": "Insurance Portal", "url": "https://pos.insurancedekho.com/papp/channel/view/123" },
    "total": 2,
    "endpoints": [
      {
        "endpoint": "/api/v2/leads/search?q=John",
        "timestamp": "2026-11-14T12:15:30.120Z",
        "method": "GET",
        "type": "fetch",
        "status": 200
      },
      {
        "endpoint": "/api/v1/user/auth-token",
        "timestamp": "2026-11-14T12:15:32.450Z",
        "method": "POST",
        "type": "xhr",
        "status": 200
      }
    ]
  }
  ```

---

#### `GET_API_REQUEST_DETAILS`
Extracts complete details for an endpoint: URL, query parameters, request headers, comprehensive authentication (Authorization header, Bearer tokens, decoded JWT headers/payloads, session IDs across cookies/headers/storage), all browser cookies (including `HttpOnly`), storage items, response status, response headers, response body, and ready-to-run `curl` and `fetch` snippets.
- **Payload**:
  - `tab_name` *(string, optional)*: Tab title or URL.
  - `endpoint` *(string, required)*: Endpoint substring or path.
- **Request Example**:
  ```json
  {
    "id": "net-2",
    "action": "GET_API_REQUEST_DETAILS",
    "payload": {
      "tab_name": "InsuranceDekho",
      "endpoint": "/pos-bff/api/leads/v2/search"
    }
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "net-2",
    "status": "SUCCESS",
    "tab": { "id": 14, "title": "Insurance Portal", "url": "https://pos.insurancedekho.com/papp/channel/manage-leads" },
    "endpoint": "/pos-bff/api/leads/v2/search",
    "details": {
      "id": "xhr_1794892110677_gofiz5",
      "timestamp": "2026-11-17T05:08:30.677Z",
      "endpoint": "/pos-bff/api/leads/v2/search?limit=100",
      "url": "https://pos.insurancedekho.com/pos-bff/api/leads/v2/search?limit=100",
      "origin": "https://pos.insurancedekho.com",
      "method": "GET",
      "queryParams": { "limit": "100" },
      "headers": {
        "Accept": "application/json, text/plain, */*",
        "Authorization": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
        "source": "WEB"
      },
      "payload": null,
      "cache": "default",
      "auth": {
        "authorization": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
        "auth_type": "Bearer",
        "primary_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
        "bearer_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
        "authorizationTokens": [
          "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
        ],
        "jwt_tokens": [
          {
            "raw": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
            "source": "header (Authorization)",
            "header": { "alg": "HS256", "typ": "JWT" },
            "payload": { "sub": "usr_99182", "exp": 1794999999, "role": "agent" },
            "isExpired": false,
            "expiresAt": "2026-11-18T11:33:19.000Z"
          }
        ],
        "session_ids": {
          "connect.sid": "s%3A7a9b0c...",
          "session_id": "BkiZRIwAH0BV"
        },
        "cookies": {
          "cookie_header": "connect.sid=s%3A7a9b0c...; session_id=BkiZRIwAH0BV",
          "document_cookies": { "session_id": "BkiZRIwAH0BV" },
          "http_only_cookies": [
            { "name": "connect.sid", "value": "s%3A7a9b0c...", "domain": ".insurancedekho.com" }
          ]
        },
        "storage": {
          "localStorage": { "SUPPORT_Token": "eyJ..." },
          "sessionStorage": { "user_role": "channel_agent" }
        }
      },
      "response": {
        "status": 200,
        "statusText": "OK",
        "durationMs": 142,
        "headers": {
          "content-type": "application/json; charset=utf-8"
        },
        "body": {
          "success": true,
          "leads": []
        }
      },
      "replay_snippets": {
        "curl": "curl -X GET 'https://pos.insurancedekho.com/pos-bff/api/leads/v2/search?limit=100' ...",
        "fetch": "fetch('https://pos.insurancedekho.com/...', { ... })",
        "send_api_request": {
          "action": "send_api_request",
          "payload": {
            "endpoint": "/pos-bff/api/leads/v2/search",
            "method": "GET",
            "tab_name": "pos.insurancedekho.com"
          }
        }
      }
    }
  }
  ```

---

#### `send_api_request`
Dispatches an arbitrary HTTP/REST/GraphQL API request directly within the target tab's browser context. It automatically inherits the **exact same cookies (including `HttpOnly` and session cookies), local storage, and browser cache**, bypassing CORS and anti-CSRF protections just like a user action in the browser.

- **Payload Parameters**:
  | Parameter | Type | Required | Description |
  | :--- | :--- | :--- | :--- |
  | `endpoint` | string | **Yes** | Relative path (e.g. `/api/v2/leads`) or absolute URL (`https://...`). If relative, resolves against the tab's current origin. |
  | `method` | string | No | HTTP verb: `GET`, `POST`, `PUT`, `DELETE`, `PATCH`, `HEAD`, `OPTIONS`. (Default: `GET`) |
  | `auth_type` | string | No | Authentication scheme: `Bearer`, `ApiKey`, `Basic`, `Custom`, or `None`. (Default: `None`) |
  | `auth_token` | string | No | Token value or API key string. |
  | `auth_key_name` | string | No | Header name or query key (e.g. `Authorization`, `X-API-Key`, `api_key`). Auto-detected if omitted based on `auth_type`. |
  | `auth_location` | string | No | Where to place authentication: `header` (default), `query`, or `body`. |
  | `headers` | object | No | Custom headers map (e.g. `{"Accept": "application/json"}`). |
  | `query_params` | object / string | No | Query parameters to append to the URL (e.g. `{"page": 1, "limit": 20}`). |
  | `body_type` | string | No | Payload encoding: `json` (default), `x-www-form-urlencoded`, `form_data`, or `raw`. |
  | `body` | object / string | No | Request body for POST/PUT/PATCH. Auto-stringified if `json`. |
  | `timeout` | number | No | Request timeout in milliseconds (default: `30000`). |
  | `tab_name` | string | No | Target tab title or URL substring (omitted = active tab). Shares this tab's cookies and cache. |
  | `cache` | string | No | Cache mode: `default` (uses browser disk/memory cache), `no-cache`, `reload`, `force-cache`. |

- **Request Example (POST JSON with same-origin cookies and Bearer token)**:
  ```json
  {
    "id": "req-send-1",
    "action": "send_api_request",
    "payload": {
      "tab_name": "InsuranceDekho",
      "endpoint": "/api/v2/leads/create",
      "method": "POST",
      "auth_type": "Bearer",
      "auth_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
      "body_type": "json",
      "body": {
        "name": "Jane Doe",
        "mobile": "9876543210",
        "plan": "Comprehensive"
      },
      "headers": {
        "Accept": "application/json"
      },
      "timeout": 15000
    }
  }
  ```

- **Response Example**:
  ```json
  {
    "id": "req-send-1",
    "status": "SUCCESS",
    "tab": {
      "id": 14,
      "title": "Insurance Portal",
      "url": "https://pos.insurancedekho.com/dashboard"
    },
    "statusCode": 201,
    "statusText": "Created",
    "ok": true,
    "url": "https://pos.insurancedekho.com/api/v2/leads/create",
    "durationMs": 240,
    "headers": {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "x-request-id": "req_88192a"
    },
    "data": {
      "lead_id": "LEAD-99824",
      "status": "SAVED",
      "remark": "Lead created successfully"
    },
    "body_type": "json",
    "cookiesUsed": true,
    "cache": "default"
  }
  ```

---

### Console Logs & In-Page Script Execution

#### `GET_CONSOLE_LOGS`
Returns all `console.log`, `info`, `warn`, `error`, `debug`, and uncaught window errors captured since the page loaded.
- **Payload**:
  - `tab_name` *(string, optional)*: Tab title or URL.
- **Request Example**:
  ```json
  {
    "id": "log-1",
    "action": "GET_CONSOLE_LOGS",
    "payload": {
      "tab_name": "Dashboard"
    }
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "log-1",
    "status": "SUCCESS",
    "tab": { "id": 14, "title": "Dashboard", "url": "https://example.com/dashboard" },
    "total": 2,
    "logs": [
      {
        "id": "log_171001",
        "timestamp": "2026-11-14T12:10:00.000Z",
        "level": "info",
        "text": "User authenticated: user@example.com",
        "args": ["User authenticated: user@example.com"],
        "url": "https://example.com/dashboard"
      },
      {
        "id": "log_171002",
        "timestamp": "2026-11-14T12:10:05.120Z",
        "level": "error",
        "text": "Uncaught TypeError: Cannot read property of undefined",
        "stack": "TypeError: Cannot read property of undefined\n    at init (app.js:42)"
      }
    ]
  }
  ```

---

#### `RUN_CONSOLE_SCRIPT`
Executes JavaScript commands in the page's **MAIN console context** (DevTools Console) and returns the evaluated response. Supports top-level `await`, DOM elements, and statements.
- **Payload**:
  - `tab_name` *(string, optional)*: Target tab title or URL.
  - `script` *(string, required)*: JavaScript code to execute.
- **Request Example (Reading State / LocalStorage)**:
  ```json
  {
    "id": "script-1",
    "action": "RUN_CONSOLE_SCRIPT",
    "payload": {
      "tab_name": "Dashboard",
      "script": "localStorage.getItem('auth_token') || document.title"
    }
  }
  ```
- **Request Example (Async API Call in Page)**:
  ```json
  {
    "id": "script-2",
    "action": "RUN_CONSOLE_SCRIPT",
    "payload": {
      "tab_name": "Dashboard",
      "script": "await fetch('/api/user/profile').then(r => r.json())"
    }
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "script-2",
    "status": "SUCCESS",
    "response": {
      "userId": "usr_9981",
      "name": "Devashish",
      "role": "admin"
    },
    "type": "object",
    "tab": { "id": 14, "title": "Dashboard", "url": "https://example.com/dashboard" },
    "script": "await fetch('/api/user/profile').then(r => r.json())"
  }
  ```

---

### Element Inspection

#### `GET_INSPECT_ELEMENT`
Inspects elements on a webpage: returns active focused element, forms, inputs, buttons, landmarks, computed styles, XPaths, selectors, rects, and accessibility properties.
- **Payload**:
  - `tab_name` *(string, optional)*: Target tab.
  - `selector` *(string, optional)*: Specific CSS selector to inspect (e.g. `"#login-form"`).
- **Request Example**:
  ```json
  {
    "id": "insp-1",
    "action": "GET_INSPECT_ELEMENT",
    "payload": {
      "tab_name": "InsuranceDekho",
      "selector": "div.mobSpacer input"
    }
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "insp-1",
    "status": "SUCCESS",
    "page": {
      "title": "POS Portal",
      "url": "https://pos.insurancedekho.com/...",
      "viewport": { "width": 1280, "height": 800 }
    },
    "totalFound": 1,
    "elements": [
      {
        "tag": "INPUT",
        "id": "search-field",
        "name": "query",
        "type": "text",
        "selector": "input#search-field.mobInput",
        "xpath": "//*[@id=\"search-field\"]",
        "value": "",
        "placeholder": "Search By Name or Lead id or Email or Mobile Number or GCD Code",
        "rect": { "x": 120, "y": 85, "width": 450, "height": 38 },
        "styles": {
          "display": "block",
          "visibility": "visible",
          "color": "rgb(30, 41, 59)"
        },
        "accessibility": {
          "role": "textbox",
          "ariaLabel": "Search By Name or Lead id or Email or Mobile Number or GCD Code"
        },
        "isVisible": true,
        "isInViewport": true
      }
    ]
  }
  ```

---

### DevTools Browser Recorder

#### `Start_browser_recording`
Starts recording all user interactions on the tab according to the **Chrome DevTools Recorder** schema (`aria/`, `pierce/`, offsets, inputs, clicks, keys, navigations). Displays a floating `🔴 DevTools Recorder Active` indicator on the page.
- **Payload**:
  - `tab_name` *(string, optional)*: Tab title or URL.
- **Request Example**:
  ```json
  {
    "id": "rec-1",
    "action": "Start_browser_recording",
    "payload": {
      "tab_name": "InsuranceDekho"
    }
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "rec-1",
    "status": "SUCCESS",
    "remark": "success",
    "message": "Browser recording started successfully on tab: \"POS Portal\"",
    "tab": { "id": 14, "title": "POS Portal", "url": "https://pos.insurancedekho.com/..." },
    "recording": true
  }
  ```

---

#### `Stop_browser_recording`
Stops the active recording and returns the generated **Puppeteer Script** (`script`) and **DevTools Recorder JSON** (`recording`).
- **Payload**:
  - `tab_name` *(string, optional)*: Tab title or URL.
- **Request Example**:
  ```json
  {
    "id": "rec-2",
    "action": "Stop_browser_recording",
    "payload": {
      "tab_name": "InsuranceDekho"
    }
  }
  ```
- **Response Example**:
  ```json
  {
    "id": "rec-2",
    "status": "SUCCESS",
    "remark": "success",
    "script": "const puppeteer = require('puppeteer');\n\n(async () => {\n  const browser = await puppeteer.launch({ headless: false });\n  const page = await browser.newPage();\n  const timeout = 5000;\n  page.setDefaultTimeout(timeout);\n\n  {\n    const targetPage = page;\n    await targetPage.setViewport({ width: 1280, height: 800 });\n  }\n  {\n    const targetPage = page;\n    await targetPage.goto(\"https://pos.insurancedekho.com/...\");\n  }\n  {\n    const targetPage = page;\n    await puppeteer.Locator.race([\n      targetPage.locator('::-p-aria(Search By Name or Lead id or Email or Mobile Number or GCD Code)'),\n      targetPage.locator('div.mobSpacer input')\n    ])\n      .setTimeout(timeout)\n      .click({\n        offset: {\n          x: 163.52,\n          y: 34.61\n        }\n      });\n  }\n  {\n    const targetPage = page;\n    await targetPage.locator('::-p-aria(Search By Name or Lead id or Email or Mobile Number or GCD Code)')\n      .setTimeout(timeout)\n      .fill(\"Lead12345\");\n  }\n  {\n    const targetPage = page;\n    await targetPage.keyboard.down(\"Enter\");\n  }\n  await browser.close();\n})();",
    "recording": {
      "title": "Recording 14/11/2026 at 12:45:00",
      "steps": [
        { "type": "setViewport", "width": 1280, "height": 800 },
        { "type": "navigate", "url": "https://pos.insurancedekho.com/..." },
        {
          "type": "click",
          "target": "main",
          "selectors": [
            ["aria/Search By Name or Lead id or Email or Mobile Number or GCD Code"],
            ["pierce/div.mobSpacer input"]
          ],
          "offsetX": 163.52,
          "offsetY": 34.61
        },
        {
          "type": "change",
          "target": "main",
          "value": "Lead12345",
          "selectors": [
            ["aria/Search By Name or Lead id or Email or Mobile Number or GCD Code"],
            ["pierce/div.mobSpacer input"]
          ]
        },
        { "type": "keyDown", "target": "main", "key": "Enter" }
      ]
    },
    "playwright_script": "const { chromium } = require('playwright');...",
    "totalSteps": 5,
    "tab": { "id": 14, "title": "POS Portal", "url": "https://pos.insurancedekho.com/..." }
  }
  ```

---

### Visual & Screenshot Tools

#### `CAPTURE_SCREENSHOT`
Captures viewport of active tab as Base64-encoded PNG image.
- **Payload**: None
- **Response**: `{ "status": "SUCCESS", "screenshot": "<base64_png_string>" }`

#### `GET_VIEWPORT_SIZE`
- **Payload**: None
- **Response**: `{ "width": 1920, "height": 1080 }`

#### `HIGHLIGHT_ELEMENT` / `HIGHLIGHT_COORDINATE`
- **`HIGHLIGHT_ELEMENT`**: `{ "action": "HIGHLIGHT_ELEMENT", "payload": { "elementId": 0 } }`
- **`HIGHLIGHT_COORDINATE`**: `{ "action": "HIGHLIGHT_COORDINATE", "payload": { "x": 200, "y": 300 } }`

---

## 6. LLM Function Calling Schemas

Here are ready-to-use function declarations (compatible with OpenAI, Gemini, Claude tool use):

```json
[
  {
    "name": "navigate_window",
    "description": "Switch to an existing Chrome window or open a new window by URL/name.",
    "parameters": {
      "type": "object",
      "properties": {
        "url_or_name": { "type": "string", "description": "URL or title substring of window" }
      },
      "required": ["url_or_name"]
    }
  },
  {
    "name": "get_page_context",
    "description": "Get structured LLM summary of active webpage, unique interactive elements, and visible text.",
    "parameters": { "type": "object", "properties": {} }
  },
  {
    "name": "execute_dom_action",
    "description": "Perform human-like click, type, clear, or wait on element by its label.",
    "parameters": {
      "type": "object",
      "properties": {
        "target": { "type": "string", "description": "Exact label of the interactive element" },
        "action": { "type": "string", "enum": ["click", "type", "clear", "press_key", "wait_for"] },
        "value": { "type": "string", "description": "Text to type or key to press" }
      },
      "required": ["target", "action"]
    }
  },
  {
    "name": "get_api_requests",
    "description": "List all fetch/XHR API endpoints called by a tab since opened.",
    "parameters": {
      "type": "object",
      "properties": {
        "tab_name": { "type": "string", "description": "Title or URL substring of target tab" }
      }
    }
  },
  {
    "name": "get_api_request_details",
    "description": "Get full details of an API request including headers, tokens, payload, and cache.",
    "parameters": {
      "type": "object",
      "properties": {
        "tab_name": { "type": "string", "description": "Title or URL of target tab" },
        "endpoint": { "type": "string", "description": "Endpoint URL or path to inspect" }
      },
      "required": ["endpoint"]
    }
  },
  {
    "name": "send_api_request",
    "description": "Send an HTTP/REST/GraphQL API request using the same origin, cookies, session, and cache as the target browser tab.",
    "parameters": {
      "type": "object",
      "properties": {
        "endpoint": { "type": "string", "description": "Relative endpoint path (e.g. /api/v2/items) or full URL" },
        "method": { "type": "string", "enum": ["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"], "description": "HTTP method (default GET)" },
        "auth_type": { "type": "string", "enum": ["Bearer", "ApiKey", "Basic", "Custom", "None"], "description": "Auth scheme" },
        "auth_token": { "type": "string", "description": "Token value, api key, or credentials" },
        "auth_key_name": { "type": "string", "description": "Header or query param name (e.g. Authorization, X-API-Key)" },
        "auth_location": { "type": "string", "enum": ["header", "query", "body"], "description": "Placement of authentication" },
        "headers": { "type": "object", "description": "Custom headers key-value map" },
        "query_params": { "type": "object", "description": "URL query parameters object" },
        "body_type": { "type": "string", "enum": ["json", "x-www-form-urlencoded", "form_data", "raw"], "description": "Payload body encoding" },
        "body": { "description": "Request payload (JSON object, string, or form data)" },
        "timeout": { "type": "number", "description": "Timeout in milliseconds (default 30000)" },
        "tab_name": { "type": "string", "description": "Target tab title or URL substring (defaults to active tab)" },
        "cache": { "type": "string", "enum": ["default", "no-cache", "reload", "force-cache"], "description": "Cache mode" }
      },
      "required": ["endpoint"]
    }
  },
  {
    "name": "run_console_script",
    "description": "Execute JavaScript command in the page's DevTools console context.",
    "parameters": {
      "type": "object",
      "properties": {
        "tab_name": { "type": "string", "description": "Title or URL of tab" },
        "script": { "type": "string", "description": "JavaScript code to execute" }
      },
      "required": ["script"]
    }
  },
  {
    "name": "start_browser_recording",
    "description": "Start recording user actions on the tab in DevTools Recorder format.",
    "parameters": {
      "type": "object",
      "properties": {
        "tab_name": { "type": "string", "description": "Title or URL of tab" }
      }
    }
  },
  {
    "name": "stop_browser_recording",
    "description": "Stop recording user actions and return generated Puppeteer & DevTools scripts.",
    "parameters": {
      "type": "object",
      "properties": {
        "tab_name": { "type": "string", "description": "Title or URL of tab" }
      }
    }
  }
]
```

---

## 7. Agent Server Implementation Examples

### Python (asyncio + websockets)

```python
import asyncio
import json
import websockets

PORT = 7331
CONNECTED_CLIENT = None

async def call_samtools(action: str, payload: dict = None) -> dict:
    """Send command to SamTools and wait for the result."""
    global CONNECTED_CLIENT
    if not CONNECTED_CLIENT:
        raise RuntimeError("No SamTools Chrome extension connected!")

    req_id = f"agent-{asyncio.get_event_loop().time()}"
    msg = {"id": req_id, "action": action}
    if payload is not None:
        msg["payload"] = payload

    await CONNECTED_CLIENT.send(json.dumps(msg))
    raw_response = await CONNECTED_CLIENT.recv()
    return json.loads(raw_response)

async def ws_handler(websocket):
    global CONNECTED_CLIENT
    CONNECTED_CLIENT = websocket
    print("SamTools Chrome Extension connected!")

    # 1. Receive Handshake
    handshake = json.loads(await websocket.recv())
    print(f"Handshake: {handshake.get('agent')} v{handshake.get('version')}")

    # 2. Example Autonomous Flow
    try:
        # Navigate to a window
        await call_samtools("NAVIGATE_CHROME_WINDOW", {"url_or_name": "https://en.wikipedia.org"})
        await asyncio.sleep(2)

        # Get LLM context
        context = await call_samtools("GET_PAGE_CONTEXT")
        print("Page Title:", context.get("title"))

        # Type into search
        await call_samtools("EXECUTE_DOM_ACTION", {
            "target": "Search Wikipedia",
            "action": "type",
            "value": "Autonomous agent"
        })
        await call_samtools("SIMULATE_KEY", {"key": "Enter"})
        await asyncio.sleep(2)

        # Inspect API requests
        apis = await call_samtools("GET_API_Requests", {"tab_name": "wikipedia"})
        print("API Endpoints:", len(apis.get("endpoints", [])))

        # Start browser recording
        print("Starting recording...")
        await call_samtools("Start_browser_recording", {"tab_name": "wikipedia"})
        await asyncio.sleep(5)  # Let user or script interact

        # Stop browser recording & get script
        recording_result = await call_samtools("Stop_browser_recording", {"tab_name": "wikipedia"})
        print("Generated Puppeteer Script:\n", recording_result.get("script")[:300], "...")

    except Exception as e:
        print("Error during execution:", e)

    # Keep connection open for incoming requests
    await asyncio.Future()

async def main():
    print(f"SamTools Agent Server listening on ws://localhost:{PORT}...")
    async with websockets.serve(ws_handler, "localhost", PORT):
        await asyncio.Future()

if __name__ == "__main__":
    # pip install websockets
    asyncio.run(main())
```

---

### Node.js (ws)

```javascript
const WebSocket = require('ws');

const PORT = 7331;
const wss = new WebSocket.Server({ port: PORT });
let clientSocket = null;

function callSamTools(action, payload = null) {
    return new Promise((resolve, reject) => {
        if (!clientSocket || clientSocket.readyState !== WebSocket.OPEN) {
            return reject(new Error('SamTools extension not connected'));
        }

        const id = `req_${Date.now()}`;
        const msg = JSON.stringify({ id, action, payload });

        const onMessage = (data) => {
            try {
                const res = JSON.parse(data.toString());
                if (res.id === id) {
                    clientSocket.off('message', onMessage);
                    resolve(res);
                }
            } catch (e) { }
        };

        clientSocket.on('message', onMessage);
        clientSocket.send(msg);
    });
}

wss.on('connection', (ws) => {
    clientSocket = ws;
    console.log('[Agent Server] SamTools extension connected!');

    ws.once('message', async (data) => {
        const handshake = JSON.parse(data.toString());
        console.log(`[Handshake] ${handshake.agent} v${handshake.version}`);

        // Example: Open window and inspect elements
        const win = await callSamTools('NAVIGATE_CHROME_WINDOW', { url_or_name: 'https://news.ycombinator.com' });
        console.log('Window status:', win.message);

        const insp = await callSamTools('GET_INSPECT_ELEMENT', { tab_name: 'Hacker News' });
        console.log('Inspected Elements:', insp.total);

        // Run console script
        const jsRes = await callSamTools('RUN_CONSOLE_SCRIPT', {
            tab_name: 'Hacker News',
            script: 'document.querySelectorAll(".titleline > a").length'
        });
        console.log('Articles on page:', jsRes.response);
    });
});

console.log(`SamTools Agent Server running on ws://localhost:${PORT}`);
```
