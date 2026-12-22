// background.js — SamTools WebSocket Bridge v1.0
// ═══════════════════════════════════════════════════════════
// Lightweight background service worker that:
//   1. Routes messages between popup UI ↔ content script
//   2. Connects as a WebSocket CLIENT to an AI agent's server
//   3. Forwards WebSocket commands to content script and returns results
//   4. Provides advanced window navigation, DevTools API requests,
//      console logs, console script evaluation, and element inspection.
// ═══════════════════════════════════════════════════════════

let ws = null;
let wsUrl = 'ws://localhost:7331';
let wsReconnectTimer = null;
let wsAutoReconnect = true;
const WS_RECONNECT_DELAY = 5000;

// Active DevTools recording sessions: tabId -> { tabId, startTime, title, steps: [] }
const activeRecordings = new Map();

// ─── WebSocket Connection Manager ───

async function connectWebSocket(url) {
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        ws.close();
    }

    if (url) wsUrl = url;

    // Persist the URL (save under both st_ws_url and nt_ws_url for backward compatibility)
    await chrome.storage.local.set({ 'st_ws_url': wsUrl, 'nt_ws_url': wsUrl });

    try {
        ws = new WebSocket(wsUrl);

        ws.onopen = () => {
            console.log(`[SamTools] WebSocket connected to ${wsUrl}`);
            broadcastWSStatus('connected');
            // Send handshake
            ws.send(JSON.stringify({
                type: 'handshake',
                agent: 'SamTools',
                version: '1.0.0',
                capabilities: [
                    'SCAN_DOM_ELEMENTS',
                    'SCAN_PAGE_TEXT',
                    'GET_PAGE_CONTEXT',
                    'EXECUTE_DOM_ACTION',
                    'EXECUTE_COORDINATE_ACTION',
                    'TEST_ELEMENT',
                    'SIMULATE_KEY',
                    'GET_VIEWPORT_SIZE',
                    'CAPTURE_SCREENSHOT',
                    'CAPTURE_LIVE_FRAME',
                    'HIGHLIGHT_ELEMENT',
                    'HIGHLIGHT_COORDINATE',
                    'GET_TAB_INFO',
                    'SCROLL_PAGE',
                    'NAVIGATE_TAB',
                    'NAVIGATE_CHROME_WINDOW',
                    'GET_API_REQUESTS',
                    'GET_API_REQUEST_DETAILS',
                    'GET_AUTH_SNAPSHOT',
                    'GET_PAGE_MEDIA',
                    'FETCH_MEDIA_DATA',
                    'UPLOAD_FILE_TO_INPUT',
                    'SEND_API_REQUEST',
                    'GET_INSPECT_ELEMENT',
                    'GET_CONSOLE_LOGS',
                    'RUN_CONSOLE_SCRIPT',
                    'START_BROWSER_RECORDING',
                    'STOP_BROWSER_RECORDING',
                    'NAVIGATE_BACK',
                    'NAVIGATE_FORWARD',
                    'DUPLICATE_TAB',
                    'CLOSE_TAB',
                    'RELOAD_TAB',
                    'RELOAD_EXTENSION'
                ]
            }));
        };

        ws.onmessage = async (event) => {
            try {
                const message = JSON.parse(event.data);
                console.log('[SamTools] WS received:', message.action || message.type);
                broadcastWSLog('in', message);

                const result = await handleToolCommand(message);

                const response = {
                    id: message.id || null,
                    ...result
                };

                ws.send(JSON.stringify(response));
                broadcastWSLog('out', response);
            } catch (err) {
                console.error('[SamTools] WS message error:', err);
                const errResponse = {
                    id: null,
                    status: 'ERROR',
                    error: err.message
                };
                ws.send(JSON.stringify(errResponse));
                broadcastWSLog('out', errResponse);
            }
        };

        ws.onclose = (event) => {
            console.log(`[SamTools] WebSocket closed: ${event.code} ${event.reason}`);
            broadcastWSStatus('disconnected');
            ws = null;

            if (wsAutoReconnect) {
                wsReconnectTimer = setTimeout(() => connectWebSocket(), WS_RECONNECT_DELAY);
            }
        };

        ws.onerror = (error) => {
            console.error('[SamTools] WebSocket error:', error);
            broadcastWSStatus('error');
        };

    } catch (err) {
        console.error('[SamTools] Failed to create WebSocket:', err);
        broadcastWSStatus('error');
    }
}

function disconnectWebSocket() {
    wsAutoReconnect = false;
    if (wsReconnectTimer) {
        clearTimeout(wsReconnectTimer);
        wsReconnectTimer = null;
    }
    if (ws) {
        ws.close();
        ws = null;
    }
    broadcastWSStatus('disconnected');
}

function broadcastWSStatus(status) {
    chrome.runtime.sendMessage({
        action: 'WS_STATUS',
        payload: { status, url: wsUrl }
    }).catch(() => { });
}

function broadcastWSLog(direction, data) {
    chrome.runtime.sendMessage({
        action: 'WS_LOG',
        payload: { direction, data, timestamp: Date.now() }
    }).catch(() => { });
}

// ─── Target Tab Resolver ───

async function resolveTargetTab(query) {
    let target = query;
    if (query && typeof query === 'object') {
        if (query.tabId) return parseInt(query.tabId, 10);
        target = query.tab_name || query.tabName || query.window_name || query.windowName || query.url || query.tab || query.name || query.target;
    }

    if (typeof target === 'number') {
        try {
            const tab = await chrome.tabs.get(target);
            if (tab) return tab.id;
        } catch (e) { }
    }

    if (typeof target === 'string' && target.trim() !== '') {
        const queryStr = target.trim().toLowerCase();
        const parsedInt = parseInt(queryStr, 10);
        if (!isNaN(parsedInt) && parsedInt > 0 && queryStr === parsedInt.toString()) {
            try {
                const tab = await chrome.tabs.get(parsedInt);
                if (tab) return tab.id;
            } catch (e) { }
        }

        const tabs = await chrome.tabs.query({});
        const normalTabs = tabs.filter(t => t.url && !t.url.startsWith('chrome://') && !t.url.startsWith('chrome-extension://'));

        // 1. Exact match on URL
        let match = normalTabs.find(t => t.url && t.url.toLowerCase() === queryStr);
        if (match) return match.id;

        // 2. Exact match on Title
        match = normalTabs.find(t => t.title && t.title.toLowerCase() === queryStr);
        if (match) return match.id;

        // 3. Substring match on URL
        match = normalTabs.find(t => t.url && t.url.toLowerCase().includes(queryStr));
        if (match) return match.id;

        // 4. Substring match on Title
        match = normalTabs.find(t => t.title && t.title.toLowerCase().includes(queryStr));
        if (match) return match.id;
    }

    // Default: Fallback to active tab
    return await getActiveTabId();
}

// ── Helpers: Cookies & Snippets Harvesting ──

async function harvestCookiesForTab(tabUrl, targetUrl) {
    const result = {
        cookie_header: '',
        cookie_map: {},
        all_cookies: [],
        http_only_cookies: [],
        session_ids: {}
    };

    if (!chrome.cookies) return result;

    try {
        const urlsToTry = [];
        if (targetUrl && targetUrl.startsWith('http')) urlsToTry.push(targetUrl);
        if (tabUrl && tabUrl.startsWith('http') && tabUrl !== targetUrl) urlsToTry.push(tabUrl);

        const seenNames = new Set();
        const cookiePairs = [];

        for (const u of urlsToTry) {
            try {
                const list = await chrome.cookies.getAll({ url: u });
                if (list && Array.isArray(list)) {
                    for (const c of list) {
                        if (!seenNames.has(c.name)) {
                            seenNames.add(c.name);
                            result.all_cookies.push({
                                name: c.name,
                                value: c.value,
                                domain: c.domain,
                                path: c.path,
                                httpOnly: c.httpOnly,
                                secure: c.secure,
                                sameSite: c.sameSite,
                                session: c.session
                            });
                            result.cookie_map[c.name] = c.value;
                            cookiePairs.push(`${c.name}=${c.value}`);

                            if (c.httpOnly) {
                                result.http_only_cookies.push({
                                    name: c.name,
                                    value: c.value,
                                    domain: c.domain
                                });
                            }

                            if (/(session|sid|token|connect|jwt|auth)/i.test(c.name)) {
                                result.session_ids[c.name] = c.value;
                            }
                        }
                    }
                }
            } catch (err) { }
        }
        result.cookie_header = cookiePairs.join('; ');
    } catch (e) { }

    return result;
}

function generateCurlSnippet(req, cookieHeader) {
    const method = (req.method || 'GET').toUpperCase();
    const parts = ['curl'];
    parts.push(`-X ${method}`);
    parts.push(`'${req.url}'`);

    const headers = req.headers || {};
    for (const [k, v] of Object.entries(headers)) {
        if (k.toLowerCase() === 'cookie') continue;
        parts.push(`-H '${k}: ${v}'`);
    }

    const finalCookie = headers['cookie'] || headers['Cookie'] || cookieHeader;
    if (finalCookie) {
        parts.push(`-H 'Cookie: ${finalCookie}'`);
    }

    if (req.payload && ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
        const bodyStr = typeof req.payload === 'string' ? req.payload : JSON.stringify(req.payload);
        parts.push(`--data-raw '${bodyStr.replace(/'/g, "'\\''")}'`);
    }

    return parts.join(' \\\n  ');
}

function generateFetchSnippet(req, cookieHeader) {
    const method = (req.method || 'GET').toUpperCase();
    const headers = { ...(req.headers || {}) };
    if (!headers['cookie'] && !headers['Cookie'] && cookieHeader) {
        headers['Cookie'] = cookieHeader;
    }
    const opts = {
        method: method,
        headers: headers,
        credentials: 'include'
    };
    if (req.payload && ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
        opts.body = typeof req.payload === 'string' ? req.payload : JSON.stringify(req.payload);
    }
    return `fetch('${req.url}', ${JSON.stringify(opts, null, 2)});`;
}

// ─── Tool Command Handler ───

async function handleToolCommand(message) {
    if (!message || typeof message !== 'object') {
        return { status: 'FAILED', error: 'Invalid message payload' };
    }

    // 1. Universal Action Extraction & Normalization
    let rawAction = message.action || message.tool || message.name || message.command || message.type || message.function?.name || '';
    if (typeof rawAction !== 'string') rawAction = String(rawAction || '');

    // Strip namespace prefixes like "samtools:", "samtools.", "samtools/", "nicktools:", etc.
    const cleanAction = rawAction.replace(/^(samtools|tools|nicktools)[:_./]/i, '').trim();
    // Normalized alphanumeric uppercase key:
    // "GET_API_Requests" -> "GETAPIREQUESTS"
    // "get_api_requests" -> "GETAPIREQUESTS"
    // "start_browser_recording" -> "STARTBROWSERRECORDING"
    const actionKey = cleanAction.toUpperCase().replace(/[^A-Z0-9]/g, '');

    // 2. Universal Payload Extraction & Normalization
    let rawPayload = message.payload ?? message.arguments ?? message.args ?? message.parameters ?? message.params ?? message.data ?? message.input ?? message.tool_input;

    if (typeof rawPayload === 'string') {
        try {
            rawPayload = JSON.parse(rawPayload);
        } catch (e) {
            // Keep as string if not JSON
        }
    }

    // Merge top-level fields for agents sending flat dictionaries like { action: "GET_API_Requests", tab_name: "test" }
    let payload = (rawPayload && typeof rawPayload === 'object' && !Array.isArray(rawPayload)) ? { ...rawPayload } : (rawPayload !== undefined ? rawPayload : {});

    if (typeof payload === 'object' && !Array.isArray(payload) && payload !== null && typeof message === 'object') {
        for (const [k, v] of Object.entries(message)) {
            if (!['action', 'tool', 'name', 'command', 'type', 'id', 'payload', 'arguments', 'args', 'parameters', 'params', 'data', 'function', 'input', 'tool_input'].includes(k)) {
                if (payload[k] === undefined) {
                    payload[k] = v;
                }
            }
        }
    }

    // ── Extension Lifecycle ──
    if (actionKey === 'RELOADEXTENSION' || actionKey === 'RESTARTEXTENSION' || actionKey === 'RELOADTOOLS') {
        setTimeout(() => {
            chrome.runtime.reload();
        }, 150);
        return { status: 'SUCCESS', message: 'SamTools extension reloading...' };
    }

    // ── Windows / Navigation Commands that do not require an existing active tab upfront ──
    if (actionKey === 'NAVIGATECHROMEWINDOW' || actionKey === 'NAVIGATEWINDOW') {
        const target = payload?.url_or_name || payload?.window_name || payload?.url || payload?.name || payload?.target || (typeof payload === 'string' ? payload : '');
        if (!target || typeof target !== 'string') {
            return { status: 'FAILED', error: 'Missing or invalid url_or_name/window_name in payload' };
        }
        try {
            const windows = await chrome.windows.getAll({ populate: true, windowTypes: ['normal'] });
            const lowerTarget = target.toLowerCase().trim();
            let foundWindow = null;
            let matchingTab = null;

            for (const win of windows) {
                if (!win.tabs || win.tabs.length === 0) continue;
                if (win.id.toString() === lowerTarget) {
                    foundWindow = win;
                    matchingTab = win.tabs.find(t => t.active) || win.tabs[0];
                    break;
                }
                const tab = win.tabs.find(t =>
                    (t.url && t.url.toLowerCase().includes(lowerTarget)) ||
                    (t.title && t.title.toLowerCase().includes(lowerTarget))
                );
                if (tab) {
                    foundWindow = win;
                    matchingTab = tab;
                    break;
                }
            }

            if (foundWindow && matchingTab) {
                await chrome.windows.update(foundWindow.id, { focused: true });
                await chrome.tabs.update(matchingTab.id, { active: true });
                return {
                    status: 'SUCCESS',
                    message: `Navigated to existing window ${foundWindow.id} (tab: "${matchingTab.title}")`,
                    windowId: foundWindow.id,
                    tabId: matchingTab.id,
                    title: matchingTab.title,
                    url: matchingTab.url
                };
            } else {
                let newUrl = target;
                if (!newUrl.startsWith('http://') && !newUrl.startsWith('https://')) {
                    if (newUrl.includes('.') && !newUrl.includes(' ')) {
                        newUrl = 'https://' + newUrl;
                    } else {
                        newUrl = 'https://www.google.com/search?q=' + encodeURIComponent(target);
                    }
                }
                const newWindow = await chrome.windows.create({ url: newUrl, focused: true });
                const createdTab = (newWindow.tabs && newWindow.tabs[0]) || null;
                return {
                    status: 'SUCCESS',
                    message: `Opened new window: ${newUrl}`,
                    windowId: newWindow.id,
                    tabId: createdTab ? createdTab.id : null,
                    url: newUrl
                };
            }
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    if (actionKey === 'NAVIGATETAB') {
        const target = payload?.url_or_name || payload?.url || payload?.name || payload;
        if (!target || typeof target !== 'string') {
            return { status: 'FAILED', error: 'Missing or invalid url_or_name in payload' };
        }
        try {
            const tabs = await chrome.tabs.query({});
            const lowerTarget = target.toLowerCase();
            let foundTab = tabs.find(t =>
                (t.url && t.url.toLowerCase().includes(lowerTarget)) ||
                (t.title && t.title.toLowerCase().includes(lowerTarget))
            );

            if (foundTab) {
                await chrome.tabs.update(foundTab.id, { active: true });
                await chrome.windows.update(foundTab.windowId, { focused: true });
                return { status: 'SUCCESS', message: `Navigated to existing tab: ${foundTab.title}`, tabId: foundTab.id };
            } else {
                let newUrl = target;
                if (!newUrl.startsWith('http://') && !newUrl.startsWith('https://')) {
                    if (newUrl.includes('.') && !newUrl.includes(' ')) {
                        newUrl = 'https://' + newUrl;
                    } else {
                        newUrl = 'https://www.google.com/search?q=' + encodeURIComponent(target);
                    }
                }
                const newTab = await chrome.tabs.create({ url: newUrl, active: true });
                return { status: 'SUCCESS', message: `Opened new tab: ${newUrl}`, tabId: newTab.id };
            }
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    if (actionKey === 'GETTABINFO' || actionKey === 'LISTTABS' || actionKey === 'GETTABS') {
        try {
            const tabs = await chrome.tabs.query({});
            const tabData = tabs.map(t => ({
                id: t.id,
                url: t.url,
                title: t.title,
                active: t.active,
                windowId: t.windowId
            }));
            return {
                status: 'SUCCESS',
                data: tabData
            };
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    // ── API Requests & Network Tools ──

    if (actionKey === 'GETAPIREQUESTS' || actionKey === 'GETAPIREQUEST') {
        const targetTabId = await resolveTargetTab(payload?.tab_name || payload);
        if (!targetTabId) {
            return { status: 'FAILED', error: 'Target tab not found' };
        }

        try {
            const tab = await chrome.tabs.get(targetTabId);
            const execResults = await chrome.scripting.executeScript({
                target: { tabId: targetTabId },
                world: 'MAIN',
                func: () => {
                    const recorded = window.__samtools_api_requests__ || [];
                    if (recorded.length > 0) {
                        return recorded.map(r => ({
                            endpoint: r.endpoint,
                            method: r.method,
                            status: r.status,
                            timestamp: r.timestamp,
                            type: r.type,
                            durationMs: r.durationMs,
                            has_auth: !!(r.authorization || (r.authorizationTokens && r.authorizationTokens.length > 0) || (r.auth?.jwt_tokens && r.auth.jwt_tokens.length > 0) || (r.auth?.session_ids && Object.keys(r.auth.session_ids).length > 0)),
                            auth_type: r.auth?.auth_type || (r.authorization ? 'Bearer' : 'None'),
                            primary_token_preview: r.auth?.primary_token ? (String(r.auth.primary_token).substring(0, 16) + '...') : null
                        }));
                    }

                    // Fallback to PerformanceResourceTiming API
                    const perfEntries = performance.getEntriesByType('resource')
                        .filter(e => e.initiatorType === 'fetch' || e.initiatorType === 'xmlhttprequest');

                    return perfEntries.map(e => {
                        let ep = e.name;
                        try {
                            const u = new URL(e.name);
                            ep = u.pathname + u.search;
                        } catch (err) { }
                        return {
                            endpoint: ep,
                            method: 'UNKNOWN',
                            status: 200,
                            timestamp: new Date(performance.timeOrigin + e.startTime).toISOString(),
                            type: e.initiatorType,
                            durationMs: Math.round(e.duration),
                            has_auth: false,
                            auth_type: 'None',
                            primary_token_preview: null
                        };
                    });
                }
            });

            const endpoints = (execResults && execResults[0]?.result) || [];
            return {
                status: 'SUCCESS',
                tab: { id: tab.id, title: tab.title, url: tab.url },
                total: endpoints.length,
                endpoints: endpoints
            };
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    if (actionKey === 'GETAPIREQUESTDETAILS' || actionKey === 'GETAPIREQUESTDETAIL') {
        const targetTabId = await resolveTargetTab(payload?.tab_name || payload);
        const targetEndpoint = payload?.endpoint || (typeof payload === 'string' ? payload : '');
        if (!targetTabId) {
            return { status: 'FAILED', error: 'Target tab not found' };
        }
        if (!targetEndpoint) {
            return { status: 'FAILED', error: 'Missing endpoint in payload' };
        }

        try {
            const tab = await chrome.tabs.get(targetTabId);
            const execResults = await chrome.scripting.executeScript({
                target: { tabId: targetTabId },
                world: 'MAIN',
                func: (epQuery) => {
                    const recorded = window.__samtools_api_requests__ || [];
                    const lowerQuery = epQuery.toLowerCase().trim();

                    const matches = recorded.filter(r =>
                        (r.endpoint && r.endpoint.toLowerCase() === lowerQuery) ||
                        (r.url && r.url.toLowerCase() === lowerQuery) ||
                        (r.endpoint && r.endpoint.toLowerCase().includes(lowerQuery)) ||
                        (r.url && r.url.toLowerCase().includes(lowerQuery))
                    );

                    if (matches.length === 0) return null;

                    const match = matches[matches.length - 1];

                    let liveAuthContext = {};
                    if (typeof window.__samtools_get_auth_context__ === 'function') {
                        try {
                            liveAuthContext = window.__samtools_get_auth_context__();
                        } catch (e) { }
                    }

                    return {
                        match: match,
                        liveAuthContext: liveAuthContext,
                        totalMatches: matches.length
                    };
                },
                args: [targetEndpoint]
            });

            const resultData = execResults && execResults[0]?.result;
            if (!resultData || !resultData.match) {
                return {
                    status: 'FAILED',
                    error: `No API request found matching endpoint: "${targetEndpoint}" in tab "${tab.title}"`
                };
            }

            const rawReq = resultData.match;
            const liveAuth = resultData.liveAuthContext || {};

            // Harvest native Chrome cookies (including HttpOnly session cookies)
            const cookieData = await harvestCookiesForTab(tab.url, rawReq.url);

            // Merge session IDs from request auth, document.cookie, and native cookies
            const mergedSessionIds = Object.assign(
                {},
                rawReq.auth?.session_ids || {},
                cookieData.session_ids || {}
            );

            // Merge JWT tokens from request and storage
            const mergedJwtTokens = (rawReq.auth?.jwt_tokens || []).slice();

            // Construct unified Auth object
            const authSummary = {
                authorization: rawReq.authorization || rawReq.auth?.authorization || (rawReq.headers?.['authorization'] || rawReq.headers?.['Authorization'] || null),
                auth_type: rawReq.auth?.auth_type || (rawReq.authorization ? 'Bearer' : (cookieData.all_cookies.length > 0 ? 'Cookie-Session' : 'None')),
                primary_token: rawReq.auth?.primary_token || rawReq.authorization || (mergedJwtTokens[0] ? mergedJwtTokens[0].raw : null),
                bearer_token: rawReq.auth?.bearer_token || null,
                authorizationTokens: rawReq.authorizationTokens || rawReq.auth?.authorizationTokens || [],
                jwt_tokens: mergedJwtTokens,
                session_ids: mergedSessionIds,
                cookies: {
                    cookie_header: cookieData.cookie_header || (Object.entries(liveAuth.document_cookies || {}).map(([k, v]) => `${k}=${v}`).join('; ')),
                    document_cookies: liveAuth.document_cookies || {},
                    all_browser_cookies: cookieData.all_cookies,
                    http_only_cookies: cookieData.http_only_cookies
                },
                storage: liveAuth.storage || rawReq.auth?.storage || { localStorage: {}, sessionStorage: {} }
            };

            // Generate ready-to-run snippets
            const curlSnippet = generateCurlSnippet(rawReq, authSummary.cookies.cookie_header);
            const fetchSnippet = generateFetchSnippet(rawReq, authSummary.cookies.cookie_header);
            const sendApiRequestPayload = {
                action: 'send_api_request',
                payload: {
                    endpoint: rawReq.url || rawReq.endpoint,
                    method: rawReq.method,
                    tab_name: tab.title,
                    headers: rawReq.headers || {},
                    auth_type: authSummary.auth_type,
                    auth_token: authSummary.primary_token || '',
                    query_params: rawReq.queryParams || null,
                    body: rawReq.payload || null,
                    cache: rawReq.cache || 'default'
                }
            };

            const fullDetails = {
                id: rawReq.id,
                timestamp: rawReq.timestamp,
                endpoint: rawReq.endpoint,
                url: rawReq.url,
                origin: rawReq.origin || tab.url,
                method: rawReq.method,
                queryParams: rawReq.queryParams || {},
                headers: rawReq.headers || {},
                payload: rawReq.payload || null,
                cache: rawReq.cache || 'default',
                auth: authSummary,
                // Top-level backward compatibility fields
                authorization: authSummary.authorization,
                authorizationTokens: authSummary.authorizationTokens,
                response: {
                    status: rawReq.status,
                    statusText: rawReq.statusText,
                    durationMs: rawReq.durationMs,
                    headers: rawReq.responseHeaders || {},
                    body: rawReq.responseBody || null
                },
                status: rawReq.status,
                statusText: rawReq.statusText,
                durationMs: rawReq.durationMs,
                totalMatches: resultData.totalMatches,
                replay_snippets: {
                    curl: curlSnippet,
                    fetch: fetchSnippet,
                    send_api_request: sendApiRequestPayload
                }
            };

            return {
                status: 'SUCCESS',
                tab: { id: tab.id, title: tab.title, url: tab.url },
                endpoint: targetEndpoint,
                details: fullDetails
            };
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    if (actionKey === 'GETAUTHSNAPSHOT' || actionKey === 'HARVESTPAGEAUTH' || actionKey === 'GETCOOKIES') {
        try {
            const rawDomain = String(payload?.domain || '').trim().toLowerCase();
            const rawUrl = String(payload?.url || (rawDomain ? `https://${rawDomain}/` : '')).trim();
            const explicitTabId = payload?.tabId ? parseInt(payload.tabId, 10) : (payload?.tab_id ? parseInt(payload.tab_id, 10) : null);

            const allTabs = await chrome.tabs.query({});
            const normalTabs = allTabs.filter(
                t => t.url && !t.url.startsWith('chrome://') && !t.url.startsWith('chrome-extension://') && !t.url.startsWith('chrome-error://')
            );

            let targetTab = null;
            if (explicitTabId) {
                const candidate = normalTabs.find(t => t.id === explicitTabId);
                if (candidate && (!rawDomain || candidate.url.toLowerCase().includes(rawDomain))) {
                    targetTab = candidate;
                }
            }
            if (!targetTab && rawDomain) {
                const domainTabs = normalTabs.filter(t => t.url.toLowerCase().includes(rawDomain));
                targetTab = domainTabs.find(t => t.active && !t.discarded)
                    || domainTabs.find(t => !t.discarded)
                    || domainTabs[0]
                    || null;
            }
            if (!targetTab && !rawDomain && payload?.tab_name) {
                const resolvedId = await resolveTargetTab(payload.tab_name);
                if (resolvedId) {
                    targetTab = normalTabs.find(t => t.id === resolvedId) || null;
                }
            }

            const targetUrlForCookies = (targetTab && targetTab.url) || rawUrl || (rawDomain ? `https://${rawDomain}/` : '');
            const cookieData = targetUrlForCookies ? await harvestCookiesForTab(targetTab?.url || '', targetUrlForCookies) : {
                cookie_header: '', cookie_map: {}, all_cookies: [], http_only_cookies: [], session_ids: {}
            };

            // Also gather parent/wildcard domain cookies via chrome.cookies.getAll({ domain })
            if (chrome.cookies && rawDomain) {
                try {
                    const domainCookies = await chrome.cookies.getAll({ domain: rawDomain });
                    const existingNames = new Set((cookieData.all_cookies || []).map(c => c.name));
                    const extraPairs = [];
                    for (const c of (domainCookies || [])) {
                        if (!existingNames.has(c.name)) {
                            existingNames.add(c.name);
                            cookieData.all_cookies.push({
                                name: c.name,
                                value: c.value,
                                domain: c.domain,
                                path: c.path,
                                httpOnly: c.httpOnly,
                                secure: c.secure,
                                sameSite: c.sameSite,
                                session: c.session
                            });
                            cookieData.cookie_map[c.name] = c.value;
                            extraPairs.push(`${c.name}=${c.value}`);
                            if (c.httpOnly) {
                                cookieData.http_only_cookies.push({
                                    name: c.name,
                                    value: c.value,
                                    domain: c.domain
                                });
                            }
                        }
                    }
                    if (extraPairs.length > 0) {
                        cookieData.cookie_header = [cookieData.cookie_header, ...extraPairs].filter(Boolean).join('; ');
                    }
                } catch (e) { }
            }

            let inPage = null;
            if (targetTab && targetTab.id) {
                try {
                    const execRes = await chrome.scripting.executeScript({
                        target: { tabId: targetTab.id },
                        world: 'MAIN',
                        func: (domainHint) => {
                            const AUTH_HEADER_RE = /^(authorization|proxy-authorization|x-authorization|x-auth-token|x-access-token|x-api-key|apikey|api-key|x-token|x-auth|authtoken|token|connectoid|sessionid|x-session-id|x-csrf-token|x-xsrf-token)$/i;
                            const AUTH_KEY_RE = /(token|auth|jwt|session|access|bearer|connectoid|sid|csrf|xsrf|api_?key)/i;
                            const JWT_RE = /eyJ[A-Za-z0-9\-_=]+\.[A-Za-z0-9\-_=]+\.?[A-Za-z0-9\-_.+/=]*/;

                            const capturedHeaders = {};
                            let primaryToken = '';
                            let headerName = '';
                            let authType = '';
                            const jwtTokens = [];

                            const recorded = window.__samtools_api_requests__ || [];
                            for (let i = recorded.length - 1; i >= 0; i--) {
                                const req = recorded[i];
                                if (!req) continue;
                                const u = String(req.url || req.endpoint || '').toLowerCase();
                                if (domainHint && u.startsWith('http') && !u.includes(domainHint)) continue;

                                const hdrs = req.headers || {};
                                for (const [hk, hv] of Object.entries(hdrs)) {
                                    const hks = String(hk || '').trim();
                                    const hvs = String(hv || '').trim();
                                    if (!hks || !hvs) continue;
                                    const hkl = hks.toLowerCase();
                                    if (AUTH_HEADER_RE.test(hkl) || hkl.includes('auth') || hkl.includes('token') || hkl.includes('session')) {
                                        if (!(hks in capturedHeaders)) capturedHeaders[hks] = hvs;
                                        if (!primaryToken && (hkl === 'authorization' || hkl === 'x-auth-token' || hkl === 'x-access-token' || hkl === 'x-api-key' || hkl === 'token' || hkl === 'authtoken') && hvs.length > 6) {
                                            primaryToken = hvs;
                                            headerName = hks;
                                            authType = /^bearer\s+/i.test(hvs) ? 'jwt_bearer' : (hkl === 'x-api-key' ? 'api_key' : 'custom_header');
                                        }
                                    }
                                }
                                if (req.authorization && !primaryToken) {
                                    primaryToken = String(req.authorization).trim();
                                    headerName = headerName || 'Authorization';
                                }
                                if (req.auth?.primary_token && !primaryToken) {
                                    primaryToken = String(req.auth.primary_token).trim();
                                }
                                if (Array.isArray(req.auth?.jwt_tokens)) {
                                    for (const jt of req.auth.jwt_tokens) {
                                        if (jt && jt.raw && !jwtTokens.includes(jt.raw)) jwtTokens.push(jt.raw);
                                    }
                                }
                                if (Object.keys(capturedHeaders).length > 0 && primaryToken) break;
                            }

                            const storageTokens = [];
                            const walkJson = (obj, path, depth) => {
                                if (depth > 4 || obj == null) return;
                                if (typeof obj === 'string') {
                                    const s = obj.trim();
                                    if (!s || s.length > 4096) return;
                                    if (JWT_RE.test(s) || (AUTH_KEY_RE.test(path) && s.length >= 12)) {
                                        storageTokens.push({ key: path, value: s, isJwt: JWT_RE.test(s) });
                                    }
                                    return;
                                }
                                if (typeof obj === 'object') {
                                    for (const [k, v] of Object.entries(obj)) {
                                        walkJson(v, path ? `${path}.${k}` : k, depth + 1);
                                    }
                                }
                            };

                            for (const [storeName, store] of [['localStorage', localStorage], ['sessionStorage', sessionStorage]]) {
                                try {
                                    for (let i = 0; i < store.length; i++) {
                                        const k = store.key(i);
                                        if (!k) continue;
                                        const raw = store.getItem(k);
                                        if (!raw) continue;
                                        let parsed = raw;
                                        if ((raw.startsWith('{') || raw.startsWith('[')) && raw.length < 20000) {
                                            try { parsed = JSON.parse(raw); } catch (e) { parsed = raw; }
                                        }
                                        walkJson(parsed, `${storeName}.${k}`, 0);
                                    }
                                } catch (e) { }
                            }

                            if (!primaryToken && jwtTokens.length > 0) primaryToken = jwtTokens[0];
                            if (!primaryToken && storageTokens.length > 0) {
                                const jwtSt = storageTokens.find(x => x.isJwt);
                                primaryToken = (jwtSt || storageTokens[0]).value;
                            }

                            return {
                                href: window.location.href,
                                document_cookie: document.cookie || '',
                                captured_headers: capturedHeaders,
                                primary_token: primaryToken,
                                header_name: headerName,
                                auth_type: authType,
                                jwt_tokens: jwtTokens,
                                storage_tokens: storageTokens.slice(0, 25),
                                request_count: recorded.length
                            };
                        },
                        args: [rawDomain]
                    });
                    inPage = execRes && execRes[0]?.result ? execRes[0].result : null;
                } catch (e) { }
            }

            let cookieHeader = cookieData.cookie_header || '';
            if (!cookieHeader && inPage?.document_cookie) {
                cookieHeader = inPage.document_cookie;
            }

            return {
                status: 'SUCCESS',
                tab: targetTab ? { id: targetTab.id, title: targetTab.title, url: targetTab.url, discarded: !!targetTab.discarded } : null,
                url: inPage?.href || targetTab?.url || targetUrlForCookies,
                cookies: {
                    cookie_header: cookieHeader,
                    http_only_cookies: cookieData.http_only_cookies || [],
                    all_browser_cookies: cookieData.all_cookies || [],
                    count: (cookieData.all_cookies || []).length,
                    http_only_count: (cookieData.http_only_cookies || []).length
                },
                captured_headers: inPage?.captured_headers || {},
                auth: {
                    token: inPage?.primary_token || '',
                    header_name: inPage?.header_name || '',
                    auth_type: inPage?.auth_type || '',
                    jwt_tokens: inPage?.jwt_tokens || [],
                    session_ids: cookieData.session_ids || {}
                },
                storage_tokens: inPage?.storage_tokens || [],
                request_count: inPage?.request_count || 0
            };
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    // ── Grab Page Media Tool ──

    if (actionKey === 'GETPAGEMEDIA' || actionKey === 'GRABPAGEMEDIA') {
        const targetTabId = await resolveTargetTab(payload?.tab_name || payload?.tabId || payload);
        if (!targetTabId) {
            return { status: 'FAILED', error: 'Target tab not found' };
        }
        const mediaTypeFilter = String(payload?.media_type || payload?.type || 'all').toLowerCase().trim();
        const mediaNameQuery = String(payload?.media_name || payload?.query || payload?.name || '').trim();
        const rawMode = String(payload?.mode || '').toLowerCase().trim();
        const effectiveMode = (rawMode === 'names_only' || rawMode === 'download' || rawMode === 'urls_only')
            ? rawMode
            : (mediaNameQuery ? 'matched_media' : 'names_only');
        const maxLimit = Math.min(Math.max(parseInt(payload?.limit || 30, 10) || 30, 1), 200);
        const parsedMinKb = payload?.min_image_kb !== undefined && payload?.min_image_kb !== null && String(payload.min_image_kb).trim() !== ''
            ? parseInt(payload.min_image_kb, 10)
            : 500;
        const minImageKb = Number.isFinite(parsedMinKb) && parsedMinKb >= 0 ? parsedMinKb : 500;
        const minImageBytes = minImageKb * 1024;

        const probeImageSizeBytes = async (url) => {
            const ctrl = new AbortController();
            const timer = setTimeout(() => ctrl.abort(), 3500);
            try {
                const headResp = await fetch(url, { method: 'HEAD', credentials: 'include', redirect: 'follow', signal: ctrl.signal });
                const ct = String(headResp.headers.get('content-type') || '').toLowerCase();
                if (headResp.ok && ct && !ct.includes('text/html') && !ct.includes('svg')) {
                    const cl = parseInt(headResp.headers.get('content-length') || '0', 10);
                    if (cl > 0) return { size: cl, contentType: ct };
                }
            } catch (e) { } finally {
                clearTimeout(timer);
            }
            const ctrl2 = new AbortController();
            const timer2 = setTimeout(() => ctrl2.abort(), 4500);
            try {
                const rangeResp = await fetch(url, {
                    method: 'GET',
                    credentials: 'include',
                    redirect: 'follow',
                    headers: { Range: 'bytes=0-0' },
                    signal: ctrl2.signal,
                });
                const ct2 = String(rangeResp.headers.get('content-type') || '').toLowerCase();
                if (!rangeResp.ok || ct2.includes('text/html') || ct2.includes('svg')) {
                    try { rangeResp.body?.cancel(); } catch (e) { }
                    return { size: -1, contentType: ct2 };
                }
                const cr = rangeResp.headers.get('content-range') || '';
                const m = cr.match(/\/(\d+)\s*$/);
                if (m) {
                    try { rangeResp.body?.cancel(); } catch (e) { }
                    return { size: parseInt(m[1], 10), contentType: ct2 };
                }
                const cl2 = parseInt(rangeResp.headers.get('content-length') || '0', 10);
                if (cl2 > 0) {
                    try { rangeResp.body?.cancel(); } catch (e) { }
                    return { size: cl2, contentType: ct2 };
                }
                const buf = await rangeResp.arrayBuffer();
                return { size: buf.byteLength, contentType: ct2 };
            } catch (e) { } finally {
                clearTimeout(timer2);
            }
            return { size: -1, contentType: '' };
        };

        try {
            const tab = await chrome.tabs.get(targetTabId);
            let tabOrigin = '';
            try { tabOrigin = new URL(tab.url || '').origin; } catch (e) { }
            const candidateCap = minImageBytes > 0 ? Math.min(Math.max(maxLimit * 5, 100), 300) : maxLimit;
            const execResults = await chrome.scripting.executeScript({
                target: { tabId: targetTabId },
                world: 'MAIN',
                func: async (filterType, minImgBytes, maxCandidates, originHint) => {
                    const out = [];
                    const seen = new Set();
                    const ALLOWED_EXT_RE = /\.(mp4|mkv|mov|webm|m4v|m3u8|mpd|mp3|m4a|wav|ogg|jpg|jpeg|png|webp|gif)(\?|$)/i;
                    const SVG_RE = /\.svg(\?|$)/i;
                    const BANNER_NOISE_RE = /\/banners\/|social\/og-|og-flow-|aurora_thumbnail|favicon|apple-touch-icon|\/avatars?\/|profile_photo|sprite|badge|emoji/i;

                    const perfSizeMap = new Map();
                    try {
                        performance.getEntriesByType('resource').forEach(r => {
                            const sz = r.encodedBodySize || r.transferSize || 0;
                            if (r.name && sz > 0) perfSizeMap.set(r.name, sz);
                        });
                    } catch (e) { }

                    const upgradeGoogleMediaUrl = (rawUrl) => {
                        const u = String(rawUrl || '').trim();
                        if (/^https:\/\/flow\.google\.com\/asb\/[^=]+=[sw]\d+/i.test(u)) {
                            return u.replace(/=[^/?#]+/, '=s0');
                        }
                        return u;
                    };

                    const canonicalAssetKey = (rawUrl) => {
                        const u = String(rawUrl || '').trim();
                        if (/^https:\/\/(?:flow\.google\.com\/asb\/|lh\d+\.googleusercontent\.com\/)/i.test(u)) {
                            return u.split('=')[0].split('?')[0];
                        }
                        return u;
                    };

                    const urlPriority = (u) => {
                        if (/=s0(?:-d-I)?(?:[?#]|$)/i.test(u)) return 3;
                        if (/=s\d{4,}/i.test(u)) return 2;
                        return 1;
                    };

                    const dataUrlByteSize = (dataUrl) => {
                        const commaIdx = dataUrl.indexOf(',');
                        if (commaIdx === -1) return 0;
                        const header = dataUrl.slice(0, commaIdx).toLowerCase();
                        const body = dataUrl.slice(commaIdx + 1);
                        if (header.includes(';base64')) {
                            const pad = body.endsWith('==') ? 2 : (body.endsWith('=') ? 1 : 0);
                            return Math.max(0, Math.floor((body.length * 3) / 4) - pad);
                        }
                        try { return decodeURIComponent(body).length; } catch (e) { return body.length; }
                    };

                    const deriveName = (rawName, u, fallbackPrefix) => {
                        const cleaned = String(rawName || '').replace(/^[,;\-\s]+/, '').replace(/\s+/g, ' ').trim();
                        if (cleaned) return cleaned.slice(0, 120);
                        try {
                            const parsed = new URL(u, window.location.href);
                            const p = parsed.pathname.split('/').filter(Boolean).pop() || '';
                            if (p && p.length <= 48 && !/^A[A-Za-z0-9_-]{24,}$/.test(p)) {
                                return decodeURIComponent(p).slice(0, 120);
                            }
                            const hashTag = p.split('=')[0].slice(-8) || 'item';
                            return `${fallbackPrefix || parsed.hostname}_${hashTag}`.slice(0, 120);
                        } catch (e) { }
                        return fallbackPrefix || 'media_item';
                    };

                    const seenKeyToIndex = new Map();
                    const pushItem = (item) => {
                        if (!item || !item.url) return;
                        const upgradedUrl = upgradeGoogleMediaUrl(item.url);
                        const low = upgradedUrl.toLowerCase();
                        if (!upgradedUrl || low.startsWith('data:image/svg') || SVG_RE.test(low) || seen.has(upgradedUrl)) return;
                        if (item.source !== 'dom_video' && BANNER_NOISE_RE.test(low)) return;
                        if (filterType !== 'all' && item.type !== filterType) return;

                        const cKey = canonicalAssetKey(upgradedUrl);
                        if (seenKeyToIndex.has(cKey)) {
                            const prevIdx = seenKeyToIndex.get(cKey);
                            const prevItem = out[prevIdx];
                            if (prevItem && urlPriority(upgradedUrl) > urlPriority(prevItem.url)) {
                                seen.delete(prevItem.url);
                                seen.add(upgradedUrl);
                                prevItem.url = upgradedUrl;
                                prevItem.size_bytes = 0;
                            }
                            return;
                        }

                        let knownSize = Number(item.size_bytes || 0);
                        if (knownSize <= 0 && low.startsWith('data:image/')) {
                            knownSize = dataUrlByteSize(upgradedUrl);
                        }
                        if (knownSize <= 0 && perfSizeMap.has(upgradedUrl)) {
                            knownSize = perfSizeMap.get(upgradedUrl) || 0;
                        }
                        const w = Number(item.width || 0);
                        const h = Number(item.height || 0);
                        const isHdDom = item.source === 'dom_img' && Math.max(w, h) >= 720 && Math.min(w, h) >= 480;
                        if (item.type === 'image' && minImgBytes > 0 && knownSize > 0 && knownSize < minImgBytes && !(isHdDom && knownSize >= 50 * 1024)) {
                            return;
                        }
                        const prefix = item.type === 'video' ? 'video' : (item.type === 'audio' ? 'audio' : 'image');
                        const itemName = deriveName(item.name || item.alt || item.title, upgradedUrl, prefix);
                        seen.add(upgradedUrl);
                        seenKeyToIndex.set(cKey, out.length);
                        out.push(Object.assign({ url: upgradedUrl, name: itemName, isBlob: low.startsWith('blob:') }, item, { url: upgradedUrl }, knownSize > 0 ? { size_bytes: knownSize } : {}));
                    };

                    // 1. DOM <video> and <source> (keep page link_url for blob: players like YouTube/Reels)
                    document.querySelectorAll('video').forEach(v => {
                        const card = v.closest('ytd-watch-flexy, ytd-rich-item-renderer, article, main') || document;
                        const linkEl = v.closest('a[href]') || card.querySelector('a#video-title[href], a[href*="/watch"], a[href*="/reel/"]');
                        const titleNode = card.querySelector('h1, #title h1, #video-title, [aria-label]');
                        const vName = v.getAttribute('aria-label') || v.getAttribute('title') || (titleNode && titleNode.textContent) || document.title || '';
                        const src = v.currentSrc || v.src || '';
                        const pageFallback = (linkEl && linkEl.href) ? linkEl.href : window.location.href;
                        if (src) pushItem({ url: src, link_url: pageFallback, type: 'video', source: 'dom_video', name: vName, width: v.videoWidth || v.clientWidth || 0, height: v.videoHeight || v.clientHeight || 0 });
                        if (v.poster) pushItem({ url: v.poster, type: 'image', source: 'video_poster', name: vName });
                        v.querySelectorAll('source').forEach(s => {
                            if (s.src) pushItem({ url: s.src, link_url: pageFallback, type: 'video', source: 'dom_source', name: vName });
                        });
                    });

                    // 2. DOM <audio>
                    document.querySelectorAll('audio').forEach(a => {
                        const aName = a.getAttribute('aria-label') || a.getAttribute('title') || document.title || '';
                        const src = a.currentSrc || a.src || '';
                        if (src) pushItem({ url: src, type: 'audio', source: 'dom_audio', name: aName });
                        a.querySelectorAll('source').forEach(s => {
                            if (s.src) pushItem({ url: s.src, type: 'audio', source: 'dom_source', name: aName });
                        });
                    });

                    // 3. DOM <img> (PNG/JPEG/WEBP/GIF/blob only, skip SVG & tiny icons)
                    document.querySelectorAll('img').forEach(img => {
                        const w = img.naturalWidth || img.clientWidth || 0;
                        const h = img.naturalHeight || img.clientHeight || 0;
                        if (w > 0 && w < 80 && h > 0 && h < 80) return;
                        let bestUrl = img.currentSrc || img.src || '';
                        if (img.srcset) {
                            const parts = img.srcset.split(',').map(p => p.trim().split(/\s+/));
                            if (parts.length > 0) bestUrl = parts[parts.length - 1][0] || bestUrl;
                        }
                        if (!bestUrl) return;
                        const clickEl = img.closest('a[href], button, [role="button"], [role="link"], [onclick]');
                        const cardEl = img.closest('ytd-rich-item-renderer, ytd-video-renderer, ytd-compact-video-renderer, ytd-grid-video-renderer, article, li, response-container');
                        const titleEl = cardEl ? cardEl.querySelector('#video-title, h3, h2, [aria-label]') : null;
                        const iName = img.alt || (titleEl && (titleEl.textContent || titleEl.getAttribute('aria-label'))) || (clickEl && (clickEl.getAttribute('aria-label') || clickEl.getAttribute('title'))) || '';
                        pushItem({
                            url: bestUrl,
                            link_url: (clickEl && clickEl.href) ? clickEl.href : '',
                            name: iName,
                            type: 'image',
                            source: 'dom_img',
                            width: w,
                            height: h,
                            alt: iName
                        });
                    });

                    // 4. Direct media links <a href> (mp4/mkv/mov/mp3/png/jpeg etc.)
                    document.querySelectorAll('a[href]').forEach(a => {
                        const href = a.href || '';
                        if (!ALLOWED_EXT_RE.test(href)) return;
                        let mt = 'image';
                        if (/\.(mp4|mkv|mov|webm|m4v|m3u8|mpd)(\?|$)/i.test(href)) mt = 'video';
                        else if (/\.(mp3|wav|m4a|ogg)(\?|$)/i.test(href)) mt = 'audio';
                        pushItem({ url: href, type: mt, source: 'dom_link', name: (a.innerText || a.title || a.getAttribute('aria-label') || '').trim() });
                    });

                    // 5. Sniffed network/JSON media URLs (dedup same lh3 asset variations when DOM already has them, keep original/download URLs)
                    const netMedia = window.__samtools_media_urls__ || [];
                    for (let i = netMedia.length - 1; i >= 0; i--) {
                        const m = netMedia[i];
                        pushItem({ url: m.url, type: m.type || 'video', source: m.source || 'network', name: m.name || '' });
                    }

                    // 6. PerformanceResourceTiming fallback for strict media formats
                    try {
                        const minPerfImg = minImgBytes > 0 ? minImgBytes : 25000;
                        performance.getEntriesByType('resource').forEach(r => {
                            if (SVG_RE.test(r.name) || BANNER_NOISE_RE.test(r.name)) return;
                            const rSize = r.encodedBodySize || r.transferSize || 0;
                            if (/\.(mp4|mkv|mov|webm|m4v|m3u8)(\?|$)/i.test(r.name)) {
                                pushItem({ url: r.name, type: 'video', source: 'perf_resource', name: '', size_bytes: rSize });
                            } else if (/\.(mp3|m4a|wav|ogg)(\?|$)/i.test(r.name)) {
                                pushItem({ url: r.name, type: 'audio', source: 'perf_resource', name: '', size_bytes: rSize });
                            } else if (/\.(jpg|jpeg|png|webp|gif)(\?|$)/i.test(r.name) && rSize >= minPerfImg) {
                                pushItem({ url: r.name, type: 'image', source: 'perf_resource', size_bytes: rSize });
                            }
                        });
                    } catch (e) { }

                    // 7. Only include OpenGraph / Twitter meta tags if no DOM/network items were found
                    if (out.length === 0) {
                        const ogSelectors = [
                            ['meta[property="og:video:secure_url"], meta[property="og:video"], meta[property="og:video:url"]', 'video'],
                            ['meta[property="og:image"], meta[name="twitter:image"]', 'image'],
                            ['meta[property="og:audio"]', 'audio']
                        ];
                        for (const [sel, mt] of ogSelectors) {
                            document.querySelectorAll(sel).forEach(el => {
                                const c = el.getAttribute('content');
                                if (c) pushItem({ url: c, type: mt, source: 'meta', name: document.title || '' });
                            });
                        }
                    }

                    // Measure blob: and same-origin authenticated image sizes directly inside page context
                    if (minImgBytes > 0) {
                        const inTabImgs = out.filter(it => {
                            if (it.type !== 'image' || (it.size_bytes && it.size_bytes > 0)) return false;
                            if (it.isBlob) return true;
                            try {
                                return Boolean(originHint && new URL(it.url, window.location.href).origin === originHint);
                            } catch (e) {
                                return false;
                            }
                        }).slice(0, 30);
                        await Promise.all(inTabImgs.map(async (it) => {
                            try {
                                const r = await fetch(it.url, { credentials: 'include' });
                                const ct = String(r.headers.get('content-type') || '').toLowerCase();
                                if (!r.ok || ct.includes('text/html')) {
                                    it.size_bytes = -1;
                                    return;
                                }
                                const b = await r.blob();
                                if (String(b.type || '').toLowerCase().includes('text/html')) {
                                    it.size_bytes = -1;
                                    return;
                                }
                                it.size_bytes = b.size || 0;
                                it.content_type = b.type || ct;
                            } catch (e) {
                                it.size_bytes = 0;
                            }
                        }));
                    }

                    return {
                        pageUrl: window.location.href,
                        pageTitle: document.title,
                        candidates: out.slice(0, maxCandidates),
                    };
                },
                args: [mediaTypeFilter, minImageBytes, candidateCap, tabOrigin]
            });

            const resData = (execResults && execResults[0]?.result) || { candidates: [] };
            let candidates = Array.isArray(resData.candidates) ? resData.candidates : [];

            const q = mediaNameQuery.toLowerCase();
            if (q) {
                const tokens = q.split(/\s+/).filter(Boolean);
                candidates = candidates.filter(item => {
                    const hay = `${item.name || ''} ${item.alt || ''} ${item.url || ''} ${item.link_url || ''}`.toLowerCase();
                    return hay.includes(q) || tokens.every(t => hay.includes(t));
                });
            }

            // Probe HTTP/HTTPS image sizes in extension service worker (<all_urls> + cookies) when minImageBytes > 0
            if (minImageBytes > 0) {
                const unknownHttpImgs = candidates.filter(
                    it => it.type === 'image' && (!it.size_bytes || it.size_bytes <= 0) && it.size_bytes !== -1 && /^https?:\/\//i.test(it.url || '')
                );
                const CONCURRENCY = 8;
                let cursor = 0;
                const workers = Array.from({ length: Math.min(CONCURRENCY, unknownHttpImgs.length) }, async () => {
                    while (cursor < unknownHttpImgs.length) {
                        const item = unknownHttpImgs[cursor++];
                        const probed = await probeImageSizeBytes(item.url);
                        item.size_bytes = probed.size;
                        if (probed.contentType) item.content_type = probed.contentType;
                    }
                });
                await Promise.all(workers);

                candidates = candidates.filter(it => {
                    if (it.type !== 'image') return true;
                    const sb = Number(it.size_bytes || 0);
                    if (sb >= minImageBytes) return true;
                    const w = Number(it.width || 0);
                    const h = Number(it.height || 0);
                    const isHdDom = it.source === 'dom_img' && Math.max(w, h) >= 720 && Math.min(w, h) >= 480;
                    return isHdDom && sb >= 50 * 1024;
                });
            }

            const enriched = candidates.map((it, idx) => {
                const sb = Number(it.size_bytes || 0);
                return {
                    ...it,
                    index: idx + 1,
                    ...(sb > 0 ? { size_bytes: sb, size_kb: Math.round((sb / 1024) * 10) / 10 } : {}),
                };
            });

            const limited = enriched.slice(0, maxLimit);
            if (effectiveMode === 'names_only') {
                const namesOnly = limited.map((item, idx) => ({
                    index: idx + 1,
                    name: item.name,
                    type: item.type,
                    ...(item.size_bytes ? { size_bytes: item.size_bytes, size_kb: item.size_kb } : {}),
                    ...(item.width && item.height ? { width: item.width, height: item.height } : {}),
                }));
                return {
                    status: 'SUCCESS',
                    tab: { id: tab.id, title: tab.title, url: tab.url },
                    pageUrl: resData.pageUrl || tab.url,
                    pageTitle: resData.pageTitle || tab.title,
                    mode: 'names_only',
                    min_image_kb: minImageKb,
                    total: enriched.length,
                    media: namesOnly,
                };
            }

            return {
                status: 'SUCCESS',
                tab: { id: tab.id, title: tab.title, url: tab.url },
                pageUrl: resData.pageUrl || tab.url,
                pageTitle: resData.pageTitle || tab.title,
                mode: effectiveMode,
                min_image_kb: minImageKb,
                total: enriched.length,
                media: limited,
            };
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    // ── Authenticated / Blob Media Fetcher (runs inside Chrome session or Tab MAIN world) ──

    if (actionKey === 'FETCHMEDIADATA' || actionKey === 'FETCHPAGEMEDIADATA') {
        const mediaUrl = String(payload?.url || '').trim();
        if (!mediaUrl) {
            return { status: 'FAILED', error: 'Missing url for FETCH_MEDIA_DATA.' };
        }
        const MAX_BYTES = 45 * 1024 * 1024;
        const targetTabId = await resolveTargetTab(payload?.tab_name || payload?.tabId || payload);

        const arrayBufferToBase64 = (buf) => {
            const bytes = new Uint8Array(buf);
            const chunk = 0x8000;
            let binary = '';
            for (let i = 0; i < bytes.length; i += chunk) {
                binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
            }
            return btoa(binary);
        };

        try {
            if (mediaUrl.startsWith('data:')) {
                const commaIdx = mediaUrl.indexOf(',');
                if (commaIdx === -1) return { status: 'FAILED', error: 'Invalid data URL' };
                const hdr = mediaUrl.slice(5, commaIdx);
                const ct = (hdr.split(';')[0] || 'application/octet-stream').trim().toLowerCase();
                const isB64 = hdr.toLowerCase().includes(';base64');
                const body = mediaUrl.slice(commaIdx + 1);
                const b64 = isB64 ? body : btoa(unescape(encodeURIComponent(decodeURIComponent(body))));
                const approxBytes = Math.floor((b64.length * 3) / 4);
                return { status: 'SUCCESS', url: mediaUrl, contentType: ct, size_bytes: approxBytes, base64Data: b64 };
            }

            let tabObj = null;
            let tabOrigin = '';
            if (targetTabId) {
                try {
                    tabObj = await chrome.tabs.get(targetTabId);
                    tabOrigin = new URL(tabObj.url || '').origin;
                } catch (e) { }
            }

            let urlOrigin = '';
            try { urlOrigin = new URL(mediaUrl).origin; } catch (e) { }
            const useInTab = mediaUrl.startsWith('blob:') || (tabObj && tabOrigin && urlOrigin === tabOrigin);

            const fetchInsideTab = async () => {
                if (!targetTabId) return { status: 'FAILED', error: 'Target tab not found for in-tab media fetch' };
                const execRes = await chrome.scripting.executeScript({
                    target: { tabId: targetTabId },
                    world: 'MAIN',
                    func: async (u, maxB) => {
                        try {
                            const r = await fetch(u, { credentials: 'include' });
                            if (!r.ok) return { status: 'FAILED', error: `HTTP ${r.status}` };
                            const hdrCt = String(r.headers.get('content-type') || '').toLowerCase();
                            if (hdrCt.includes('text/html')) return { status: 'FAILED', error: 'Received text/html instead of media (auth required)' };
                            const blob = await r.blob();
                            const ct = String(blob.type || hdrCt || 'application/octet-stream').toLowerCase();
                            if (ct.includes('text/html')) return { status: 'FAILED', error: 'Received text/html blob instead of media' };
                            if (blob.size > maxB) return { status: 'FAILED', error: `Media exceeds ${Math.round(maxB / (1024 * 1024))} MB limit` };
                            const dataUrl = await new Promise((resolve, reject) => {
                                const fr = new FileReader();
                                fr.onload = () => resolve(String(fr.result || ''));
                                fr.onerror = () => reject(new Error('FileReader failed'));
                                fr.readAsDataURL(blob);
                            });
                            const comma = dataUrl.indexOf(',');
                            return {
                                status: 'SUCCESS',
                                url: u,
                                contentType: ct,
                                size_bytes: blob.size,
                                base64Data: comma >= 0 ? dataUrl.slice(comma + 1) : '',
                            };
                        } catch (e) {
                            return { status: 'FAILED', error: e.message };
                        }
                    },
                    args: [mediaUrl, MAX_BYTES]
                });
                return (execRes && execRes[0]?.result) || { status: 'FAILED', error: 'In-tab script returned no result' };
            };

            if (useInTab) {
                return await fetchInsideTab();
            }

            // Cross-origin authenticated fetch via extension service worker (<all_urls> + Chrome cookies)
            const resp = await fetch(mediaUrl, { credentials: 'include', redirect: 'follow' });
            const ct = String(resp.headers.get('content-type') || 'application/octet-stream').split(';')[0].trim().toLowerCase();
            if (!resp.ok || ct.includes('text/html')) {
                // Fallback to in-tab fetch if targetTabId exists
                if (targetTabId) {
                    const tabTry = await fetchInsideTab();
                    if (tabTry.status === 'SUCCESS') return tabTry;
                }
                return { status: 'FAILED', error: `Fetch failed: HTTP ${resp.status} (${ct || 'unknown'})` };
            }
            const buf = await resp.arrayBuffer();
            if (buf.byteLength > MAX_BYTES) {
                return { status: 'FAILED', error: `Media exceeds ${Math.round(MAX_BYTES / (1024 * 1024))} MB limit` };
            }
            return {
                status: 'SUCCESS',
                url: mediaUrl,
                contentType: ct,
                size_bytes: buf.byteLength,
                base64Data: arrayBufferToBase64(buf),
            };
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    // ── Direct Web File Upload Tool (<input type="file">) ──

    if (actionKey === 'UPLOADFILETOINPUT' || actionKey === 'BROWSERUPLOADFILE' || actionKey === 'UPLOADFILE') {
        const targetTabId = await resolveTargetTab(payload?.tab_name || payload?.tabId || payload);
        if (!targetTabId) {
            return { status: 'FAILED', error: 'Target tab not found' };
        }
        const selector = String(payload?.selector || '').trim();
        const targetLabel = String(payload?.target || '').trim();
        const fileName = String(payload?.fileName || 'upload.bin').trim();
        const mimeType = String(payload?.mimeType || 'application/octet-stream').trim();
        const base64Data = String(payload?.base64Data || '').trim();

        if (!base64Data) {
            return { status: 'FAILED', error: 'Missing file base64Data payload.' };
        }

        try {
            const tab = await chrome.tabs.get(targetTabId);
            const execResults = await chrome.scripting.executeScript({
                target: { tabId: targetTabId },
                world: 'MAIN',
                func: (sel, lbl, fname, mtype, b64) => {
                    const findFileInputs = (root = document) => {
                        const found = [];
                        root.querySelectorAll('input[type="file"]').forEach(el => found.push(el));
                        root.querySelectorAll('*').forEach(el => {
                            if (el.shadowRoot) found.push(...findFileInputs(el.shadowRoot));
                        });
                        return found;
                    };

                    const findTargetElement = (s, l) => {
                        if (s) {
                            const el = document.querySelector(s);
                            if (el) return el;
                        }
                        if (l) {
                            const q = l.toLowerCase();
                            const candidates = Array.from(document.querySelectorAll('textarea, [contenteditable="true"], [role="textbox"], button, [role="button"], label, div, span'));
                            const exact = candidates.find(el => {
                                const txt = (el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.innerText || el.getAttribute('title') || '').trim().toLowerCase();
                                return txt === q;
                            });
                            if (exact) return exact;
                            const partial = candidates.find(el => {
                                const txt = (el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.innerText || el.getAttribute('title') || '').trim().toLowerCase();
                                return txt && txt.includes(q);
                            });
                            if (partial) return partial;
                        }
                        return null;
                    };

                    const binStr = atob(b64);
                    const len = binStr.length;
                    const bytes = new Uint8Array(len);
                    for (let i = 0; i < len; i++) bytes[i] = binStr.charCodeAt(i);
                    const file = new File([bytes], fname, { type: mtype, lastModified: Date.now() });
                    const dt = new DataTransfer();
                    dt.items.add(file);

                    let explicitTarget = findTargetElement(sel, lbl);
                    let fileInput = null;
                    if (explicitTarget) {
                        if (explicitTarget.tagName === 'INPUT' && explicitTarget.type === 'file') {
                            fileInput = explicitTarget;
                        } else {
                            fileInput = explicitTarget.querySelector('input[type="file"]') || explicitTarget.closest('label')?.querySelector('input[type="file"]') || null;
                        }
                    }

                    const allInputs = findFileInputs(document);
                    // Only search page-wide <input type="file"> if caller didn't point at an explicit dropzone/textbox
                    const isDropOrTextTarget = !!(explicitTarget && !fileInput && (
                        explicitTarget.isContentEditable ||
                        explicitTarget.tagName === 'TEXTAREA' ||
                        ['textbox', 'combobox'].includes((explicitTarget.getAttribute('role') || '').toLowerCase()) ||
                        /drop|prompt|create|message|chat|upload/i.test((explicitTarget.getAttribute('aria-label') || explicitTarget.getAttribute('placeholder') || explicitTarget.innerText || ''))
                    ));

                    if (!fileInput && !isDropOrTextTarget) {
                        if (lbl) {
                            const q = lbl.toLowerCase();
                            fileInput = allInputs.find(inp => {
                                const aria = (inp.getAttribute('aria-label') || '').toLowerCase();
                                const name = (inp.getAttribute('name') || '').toLowerCase();
                                const id = (inp.id || '').toLowerCase();
                                const labelEl = inp.id ? document.querySelector(`label[for="${CSS.escape(inp.id)}"]`) : inp.closest('label');
                                const labelTxt = (labelEl?.innerText || '').toLowerCase();
                                const parentTxt = (inp.parentElement?.innerText || '').toLowerCase();
                                return aria.includes(q) || name.includes(q) || id.includes(q) || labelTxt.includes(q) || parentTxt.includes(q);
                            }) || null;
                        }
                        if (!fileInput && allInputs.length > 0) {
                            fileInput = allInputs.find(i => !i.disabled) || allInputs[0];
                        }
                    }

                    if (fileInput) {
                        try {
                            const nativeSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'files')?.set;
                            if (nativeSetter) nativeSetter.call(fileInput, dt.files);
                            else fileInput.files = dt.files;
                        } catch (e) {
                            fileInput.files = dt.files;
                        }
                        if (fileInput._valueTracker) {
                            try { fileInput._valueTracker.setValue(''); } catch (e) { }
                        }
                        fileInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
                        fileInput.dispatchEvent(new Event('change', { bubbles: true, composed: true }));
                        return {
                            ok: true,
                            method: 'file_input',
                            fileName: fname,
                            sizeBytes: len,
                            inputId: fileInput.id || '',
                            inputName: fileInput.name || ''
                        };
                    }

                    // Fallback: Drag-and-Drop + Paste onto target message box / dropzone (e.g. Google Flow, Gemini, ChatGPT)
                    const dropTarget = explicitTarget || document.querySelector('[contenteditable="true"], textarea, [role="textbox"]') || document.body;
                    if (!dropTarget) {
                        return { ok: false, error: 'No <input type="file"> or dropzone target found on page.' };
                    }
                    try { dropTarget.focus(); } catch (e) { }
                    for (const evType of ['dragenter', 'dragover', 'drop']) {
                        try {
                            const dragEv = new DragEvent(evType, {
                                bubbles: true,
                                cancelable: true,
                                composed: true,
                                dataTransfer: dt
                            });
                            dropTarget.dispatchEvent(dragEv);
                        } catch (e) { }
                    }
                    try {
                        const pasteEv = new ClipboardEvent('paste', {
                            bubbles: true,
                            cancelable: true,
                            composed: true,
                            clipboardData: dt
                        });
                        dropTarget.dispatchEvent(pasteEv);
                    } catch (e) { }

                    return {
                        ok: true,
                        method: 'drag_drop_and_paste',
                        fileName: fname,
                        sizeBytes: len,
                        targetTag: dropTarget.tagName || '',
                        targetLabel: (dropTarget.getAttribute('aria-label') || dropTarget.getAttribute('placeholder') || '').slice(0, 60)
                    };
                },
                args: [selector, targetLabel, fileName, mimeType, base64Data]
            });

            const resData = execResults && execResults[0]?.result;
            if (!resData || !resData.ok) {
                return { status: 'FAILED', error: (resData && resData.error) || 'File input assignment failed.' };
            }
            return {
                status: 'SUCCESS',
                tab: { id: tab.id, title: tab.title, url: tab.url },
                ...resData
            };
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    // ── Send API Request Tool ──

    if (actionKey === 'SENDAPIREQUEST' || actionKey === 'SENDREQUEST' || actionKey === 'APIREQUEST' || actionKey === 'FETCHAPI') {
        const endpoint = payload?.endpoint || payload?.url || '';
        if (!endpoint || typeof endpoint !== 'string') {
            return { status: 'FAILED', error: 'Missing or invalid "endpoint" in payload' };
        }

        const targetTabId = await resolveTargetTab(payload?.tab_name || payload?.tabName || payload?.window_name || payload?.url || payload);

        const requestConfig = {
            endpoint: endpoint.trim(),
            method: (payload?.method || 'GET').toUpperCase().trim(),
            auth_type: payload?.auth_type || payload?.authType || 'None',
            auth_token: payload?.auth_token || payload?.authToken || '',
            auth_key_name: payload?.auth_key_name || payload?.authKeyName || '',
            auth_location: (payload?.auth_location || payload?.authLocation || 'header').toLowerCase().trim(),
            headers: (payload?.headers && typeof payload?.headers === 'object' && !Array.isArray(payload?.headers)) ? payload.headers : {},
            query_params: payload?.query_params || payload?.queryParams || null,
            body_type: (payload?.body_type || payload?.bodyType || 'json').toLowerCase().trim(),
            body: payload?.body !== undefined ? payload.body : null,
            timeout: payload?.timeout || 30000,
            cache: payload?.cache || 'default'
        };

        try {
            let tabInfo = null;
            let executionResult = null;

            // Attempt to execute inside target tab's MAIN world to share cookies, cache, storage, and origin context
            if (targetTabId) {
                try {
                    const tab = await chrome.tabs.get(targetTabId);
                    if (tab && tab.url && !tab.url.startsWith('chrome://') && !tab.url.startsWith('chrome-extension://')) {
                        tabInfo = { id: tab.id, title: tab.title, url: tab.url };

                        const execResults = await chrome.scripting.executeScript({
                            target: { tabId: targetTabId },
                            world: 'MAIN',
                            func: async (cfg) => {
                                const startTime = performance.now();

                                // 1. Resolve target URL against window origin if relative
                                let targetUrl;
                                try {
                                    targetUrl = new URL(cfg.endpoint, window.location.href);
                                } catch (e) {
                                    try {
                                        targetUrl = new URL(cfg.endpoint, window.location.origin);
                                    } catch (e2) {
                                        targetUrl = new URL(cfg.endpoint, 'https://' + window.location.host);
                                    }
                                }

                                // 2. Process query_params
                                if (cfg.query_params) {
                                    if (typeof cfg.query_params === 'object' && !Array.isArray(cfg.query_params)) {
                                        for (const [k, v] of Object.entries(cfg.query_params)) {
                                            if (v !== undefined && v !== null) {
                                                targetUrl.searchParams.set(k, String(v));
                                            }
                                        }
                                    } else if (typeof cfg.query_params === 'string') {
                                        const rawQp = cfg.query_params.startsWith('?') ? cfg.query_params.slice(1) : cfg.query_params;
                                        const qp = new URLSearchParams(rawQp);
                                        for (const [k, v] of qp.entries()) {
                                            targetUrl.searchParams.set(k, v);
                                        }
                                    }
                                }

                                // 3. Process Authentication
                                const headers = { ...(cfg.headers || {}) };
                                const authType = (cfg.auth_type || 'none').toLowerCase().trim();
                                const authToken = (cfg.auth_token || '').trim();
                                const authLocation = (cfg.auth_location || 'header').toLowerCase().trim();
                                let authKey = (cfg.auth_key_name || '').trim();

                                if (authToken) {
                                    if (!authKey) {
                                        if (authType === 'bearer') authKey = 'Authorization';
                                        else if (authType === 'basic') authKey = 'Authorization';
                                        else if (authType === 'apikey' || authType === 'api_key') {
                                            authKey = authLocation === 'query' ? 'api_key' : 'X-API-Key';
                                        } else {
                                            authKey = 'Authorization';
                                        }
                                    }

                                    if (authLocation === 'query') {
                                        targetUrl.searchParams.set(authKey, authToken);
                                    } else if (authLocation === 'header') {
                                        if (authType === 'bearer') {
                                            headers[authKey] = authToken.toLowerCase().startsWith('bearer ') ? authToken : `Bearer ${authToken}`;
                                        } else if (authType === 'basic') {
                                            headers[authKey] = authToken.toLowerCase().startsWith('basic ') ? authToken : `Basic ${authToken}`;
                                        } else {
                                            headers[authKey] = authToken;
                                        }
                                    }
                                }

                                // 4. Process Request Body
                                let requestBody = undefined;
                                const isMethodWithBody = !['GET', 'HEAD'].includes(cfg.method.toUpperCase());

                                if (isMethodWithBody && cfg.body !== null && cfg.body !== undefined) {
                                    let bodyData = cfg.body;

                                    // If auth_location is 'body' and body is an object, attach token
                                    if (authLocation === 'body' && authToken && typeof bodyData === 'object' && !Array.isArray(bodyData)) {
                                        bodyData = { ...bodyData, [authKey || 'token']: authToken };
                                    }

                                    const bType = (cfg.body_type || (typeof bodyData === 'object' ? 'json' : 'raw')).toLowerCase();

                                    if (bType === 'json') {
                                        requestBody = typeof bodyData === 'string' ? bodyData : JSON.stringify(bodyData);
                                        if (!Object.keys(headers).some(h => h.toLowerCase() === 'content-type')) {
                                            headers['Content-Type'] = 'application/json';
                                        }
                                    } else if (bType === 'x-www-form-urlencoded' || bType === 'urlencoded') {
                                        if (typeof bodyData === 'object' && !Array.isArray(bodyData)) {
                                            const usp = new URLSearchParams();
                                            for (const [k, v] of Object.entries(bodyData)) {
                                                usp.append(k, String(v));
                                            }
                                            requestBody = usp.toString();
                                        } else {
                                            requestBody = String(bodyData);
                                        }
                                        if (!Object.keys(headers).some(h => h.toLowerCase() === 'content-type')) {
                                            headers['Content-Type'] = 'application/x-www-form-urlencoded';
                                        }
                                    } else if (bType === 'form_data' || bType === 'formdata') {
                                        const fd = new FormData();
                                        if (typeof bodyData === 'object' && !Array.isArray(bodyData)) {
                                            for (const [k, v] of Object.entries(bodyData)) {
                                                fd.append(k, v);
                                            }
                                        }
                                        requestBody = fd;
                                        for (const h of Object.keys(headers)) {
                                            if (h.toLowerCase() === 'content-type') delete headers[h];
                                        }
                                    } else {
                                        requestBody = typeof bodyData === 'string' ? bodyData : String(bodyData);
                                        if (!Object.keys(headers).some(h => h.toLowerCase() === 'content-type')) {
                                            headers['Content-Type'] = 'text/plain';
                                        }
                                    }
                                }

                                // 5. Setup Timeout via AbortController
                                const controller = new AbortController();
                                let timeoutMs = Number(cfg.timeout) || 30000;
                                if (timeoutMs < 1000 && timeoutMs > 0) timeoutMs = timeoutMs * 1000;
                                const timeoutTimer = setTimeout(() => controller.abort(), timeoutMs);

                                try {
                                    const fetchOptions = {
                                        method: cfg.method.toUpperCase(),
                                        headers: headers,
                                        body: requestBody,
                                        credentials: 'include', // Guarantees cookies & session are sent
                                        cache: cfg.cache || 'default', // Uses same browser cache
                                        signal: controller.signal
                                    };

                                    const res = await window.fetch(targetUrl.href, fetchOptions);
                                    clearTimeout(timeoutTimer);

                                    const durationMs = Math.round(performance.now() - startTime);

                                    // Extract response headers
                                    const respHeaders = {};
                                    res.headers.forEach((val, key) => {
                                        respHeaders[key] = val;
                                    });

                                    // Parse response body
                                    const contentType = (res.headers.get('content-type') || '').toLowerCase();
                                    let parsedData = null;
                                    let detectedType = 'text';

                                    if (contentType.includes('application/json') || contentType.includes('+json')) {
                                        try {
                                            parsedData = await res.json();
                                            detectedType = 'json';
                                        } catch (e) {
                                            parsedData = await res.text();
                                        }
                                    } else {
                                        parsedData = await res.text();
                                        try {
                                            parsedData = JSON.parse(parsedData);
                                            detectedType = 'json';
                                        } catch (e) {
                                            detectedType = 'text';
                                        }
                                    }

                                    return {
                                        success: true,
                                        statusCode: res.status,
                                        statusText: res.statusText,
                                        ok: res.ok,
                                        url: res.url || targetUrl.href,
                                        durationMs: durationMs,
                                        headers: respHeaders,
                                        data: parsedData,
                                        body_type: detectedType,
                                        cookiesUsed: true,
                                        cache: cfg.cache || 'default'
                                    };
                                } catch (fetchErr) {
                                    clearTimeout(timeoutTimer);
                                    const durationMs = Math.round(performance.now() - startTime);
                                    return {
                                        success: false,
                                        error: fetchErr.name === 'AbortError' ? `Request timed out after ${timeoutMs}ms` : fetchErr.message,
                                        durationMs: durationMs,
                                        url: targetUrl.href
                                    };
                                }
                            },
                            args: [requestConfig]
                        });

                        executionResult = execResults && execResults[0]?.result;
                    }
                } catch (tabErr) {
                    // Fall through to background fetch if scripting on tab fails
                }
            }

            // Fallback: If not executed in tab, execute via background service worker fetch
            if (!executionResult) {
                let targetUrl = requestConfig.endpoint;
                if (!targetUrl.startsWith('http://') && !targetUrl.startsWith('https://')) {
                    targetUrl = 'https://' + targetUrl;
                }
                const parsedUrl = new URL(targetUrl);

                if (requestConfig.query_params) {
                    if (typeof requestConfig.query_params === 'object' && !Array.isArray(requestConfig.query_params)) {
                        for (const [k, v] of Object.entries(requestConfig.query_params)) {
                            if (v !== undefined && v !== null) {
                                parsedUrl.searchParams.set(k, String(v));
                            }
                        }
                    } else if (typeof requestConfig.query_params === 'string') {
                        const rawQp = requestConfig.query_params.startsWith('?') ? requestConfig.query_params.slice(1) : requestConfig.query_params;
                        const qp = new URLSearchParams(rawQp);
                        for (const [k, v] of qp.entries()) {
                            parsedUrl.searchParams.set(k, v);
                        }
                    }
                }

                const headers = { ...requestConfig.headers };
                const authType = (requestConfig.auth_type || 'none').toLowerCase().trim();
                const authToken = (requestConfig.auth_token || '').trim();
                const authLocation = (requestConfig.auth_location || 'header').toLowerCase().trim();
                let authKey = (requestConfig.auth_key_name || '').trim();

                if (authToken) {
                    if (!authKey) {
                        if (authType === 'bearer') authKey = 'Authorization';
                        else if (authType === 'basic') authKey = 'Authorization';
                        else if (authType === 'apikey' || authType === 'api_key') authKey = authLocation === 'query' ? 'api_key' : 'X-API-Key';
                        else authKey = 'Authorization';
                    }
                    if (authLocation === 'query') {
                        parsedUrl.searchParams.set(authKey, authToken);
                    } else if (authLocation === 'header') {
                        headers[authKey] = authType === 'bearer' ? `Bearer ${authToken}` : authToken;
                    }
                }

                let reqBody = undefined;
                if (!['GET', 'HEAD'].includes(requestConfig.method) && requestConfig.body !== null && requestConfig.body !== undefined) {
                    reqBody = typeof requestConfig.body === 'string' ? requestConfig.body : JSON.stringify(requestConfig.body);
                    if (!Object.keys(headers).some(h => h.toLowerCase() === 'content-type')) {
                        headers['Content-Type'] = 'application/json';
                    }
                }

                const startTime = performance.now();
                const controller = new AbortController();
                let timeoutMs = Number(requestConfig.timeout) || 30000;
                if (timeoutMs < 1000 && timeoutMs > 0) timeoutMs = timeoutMs * 1000;
                const timeoutTimer = setTimeout(() => controller.abort(), timeoutMs);

                try {
                    const res = await fetch(parsedUrl.href, {
                        method: requestConfig.method,
                        headers: headers,
                        body: reqBody,
                        credentials: 'include',
                        cache: requestConfig.cache,
                        signal: controller.signal
                    });
                    clearTimeout(timeoutTimer);
                    const durationMs = Math.round(performance.now() - startTime);

                    const respHeaders = {};
                    res.headers.forEach((val, key) => { respHeaders[key] = val; });

                    let parsedData = null;
                    let detectedType = 'text';
                    const cType = (res.headers.get('content-type') || '').toLowerCase();
                    if (cType.includes('application/json')) {
                        parsedData = await res.json().catch(() => res.text());
                        detectedType = 'json';
                    } else {
                        parsedData = await res.text();
                        try {
                            parsedData = JSON.parse(parsedData);
                            detectedType = 'json';
                        } catch (e) { }
                    }

                    executionResult = {
                        success: true,
                        statusCode: res.status,
                        statusText: res.statusText,
                        ok: res.ok,
                        url: res.url || parsedUrl.href,
                        durationMs: durationMs,
                        headers: respHeaders,
                        data: parsedData,
                        body_type: detectedType,
                        cookiesUsed: true,
                        cache: requestConfig.cache
                    };
                } catch (fetchErr) {
                    clearTimeout(timeoutTimer);
                    executionResult = {
                        success: false,
                        error: fetchErr.name === 'AbortError' ? `Request timed out after ${timeoutMs}ms` : fetchErr.message,
                        durationMs: Math.round(performance.now() - startTime),
                        url: parsedUrl.href
                    };
                }
            }

            if (executionResult && executionResult.success) {
                return {
                    status: 'SUCCESS',
                    tab: tabInfo,
                    statusCode: executionResult.statusCode,
                    statusText: executionResult.statusText,
                    ok: executionResult.ok,
                    url: executionResult.url,
                    durationMs: executionResult.durationMs,
                    headers: executionResult.headers,
                    data: executionResult.data,
                    body_type: executionResult.body_type,
                    cookiesUsed: executionResult.cookiesUsed,
                    cache: executionResult.cache
                };
            } else {
                return {
                    status: 'FAILED',
                    tab: tabInfo,
                    error: (executionResult && executionResult.error) || 'Unknown fetch error',
                    durationMs: executionResult ? executionResult.durationMs : 0,
                    url: (executionResult && executionResult.url) || endpoint
                };
            }
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    // ── Inspect Element Tool ──

    if (actionKey === 'GETINSPECTELEMENT' || actionKey === 'GETINSPECTEDELEMENT' || actionKey === 'INSPECTELEMENT') {
        const targetTabId = await resolveTargetTab(payload?.tab_name || payload?.tabName || payload?.url || payload);
        if (!targetTabId) {
            return { status: 'FAILED', error: 'Target tab not found' };
        }

        try {
            return await sendToContentScript(targetTabId, {
                action: 'GET_INSPECT_ELEMENT',
                payload: payload
            });
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    // ── Console Logs & Script Execution Tools ──

    if (actionKey === 'GETCONSOLELOGS' || actionKey === 'GETCONSOLELOG' || actionKey === 'CONSOLELOGS') {
        const targetTabId = await resolveTargetTab(payload?.tab_name || payload?.window_name || payload?.tab || payload?.url || payload);
        if (!targetTabId) {
            return { status: 'FAILED', error: 'Target tab not found' };
        }

        try {
            const tab = await chrome.tabs.get(targetTabId);
            const execResults = await chrome.scripting.executeScript({
                target: { tabId: targetTabId },
                world: 'MAIN',
                func: () => {
                    return (window.__samtools_console_logs__ || []).map(log => ({
                        id: log.id,
                        timestamp: log.timestamp,
                        level: log.level,
                        text: log.text,
                        args: log.args,
                        stack: log.stack,
                        url: log.url
                    }));
                }
            });

            const logs = (execResults && execResults[0]?.result) || [];
            return {
                status: 'SUCCESS',
                tab: { id: tab.id, title: tab.title, url: tab.url },
                total: logs.length,
                logs: logs
            };
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    if (actionKey === 'RUNCONSOLESCRIPT' || actionKey === 'RUNSCRIPT' || actionKey === 'EXECUTESCRIPT') {
        const targetTabId = await resolveTargetTab(payload?.tab_name || payload?.window_name || payload?.tab || payload?.url);
        const script = payload?.script || payload?.command || payload?.code || (typeof payload === 'string' ? payload : '');

        if (!targetTabId) {
            return { status: 'FAILED', error: 'Target tab not found' };
        }
        if (!script || typeof script !== 'string') {
            return { status: 'FAILED', error: 'Missing or invalid "script" in payload' };
        }

        try {
            const tab = await chrome.tabs.get(targetTabId);
            const execResults = await chrome.scripting.executeScript({
                target: { tabId: targetTabId },
                world: 'MAIN',
                func: async (code) => {
                    try {
                        let result;
                        const AsyncFunction = Object.getPrototypeOf(async function () { }).constructor;
                        try {
                            const fn = new AsyncFunction(`return (${code});`);
                            result = await fn();
                        } catch (syntaxErr) {
                            const fn = new AsyncFunction(`${code}`);
                            result = await fn();
                        }

                        function serialize(val, depth = 0, seen = new WeakSet()) {
                            if (val === undefined) return '__UNDEFINED__';
                            if (val === null) return null;
                            if (typeof val === 'function') return `[Function: ${val.name || 'anonymous'}]`;
                            if (typeof val === 'symbol') return val.toString();
                            if (typeof val === 'bigint') return val.toString() + 'n';
                            if (val instanceof Element) {
                                return {
                                    __type__: 'DOM_ELEMENT',
                                    tag: val.tagName,
                                    id: val.id || undefined,
                                    className: val.className || undefined,
                                    text: (val.textContent || '').trim().substring(0, 100)
                                };
                            }
                            if (val instanceof Error) {
                                return {
                                    __type__: 'ERROR',
                                    name: val.name,
                                    message: val.message,
                                    stack: val.stack
                                };
                            }
                            if (depth > 4) return '[Deep Object]';
                            if (typeof val === 'object') {
                                if (seen.has(val)) return '[Circular Reference]';
                                seen.add(val);
                                if (Array.isArray(val)) {
                                    return val.map(item => serialize(item, depth + 1, seen));
                                }
                                const out = {};
                                for (const k of Object.keys(val)) {
                                    try {
                                        out[k] = serialize(val[k], depth + 1, seen);
                                    } catch (e) {
                                        out[k] = '[Unserializable]';
                                    }
                                }
                                return out;
                            }
                            return val;
                        }

                        return {
                            status: 'SUCCESS',
                            response: serialize(result),
                            type: result === null ? 'null' : (result === undefined ? 'undefined' : typeof result)
                        };
                    } catch (err) {
                        return {
                            status: 'ERROR',
                            error: err.message,
                            stack: err.stack
                        };
                    }
                },
                args: [script]
            });

            const outcome = execResults && execResults[0]?.result;
            if (!outcome) {
                return { status: 'FAILED', error: 'Script produced no response' };
            }

            return {
                ...outcome,
                tab: { id: tab.id, title: tab.title, url: tab.url },
                script: script
            };
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    // ── DevTools Browser Recorder Tools ──

    if (actionKey === 'STARTBROWSERRECORDING' || actionKey === 'STARTRECORDING') {
        const targetTabId = await resolveTargetTab(payload?.tab_name || payload);
        if (!targetTabId) {
            return { status: 'FAILED', error: 'Target tab not found' };
        }

        try {
            const tab = await chrome.tabs.get(targetTabId);
            const now = new Date();
            const session = {
                tabId: targetTabId,
                startTime: now.toISOString(),
                title: `Recording ${now.toLocaleDateString('en-GB')} at ${now.toLocaleTimeString()}`,
                steps: []
            };
            activeRecordings.set(targetTabId, session);

            await sendToContentScript(targetTabId, {
                action: 'START_BROWSER_RECORDING',
                payload: payload
            });

            return {
                status: 'SUCCESS',
                remark: 'success',
                message: `Browser recording started successfully on tab: "${tab.title}"`,
                tab: { id: tab.id, title: tab.title, url: tab.url },
                recording: true
            };
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    if (actionKey === 'STOPBROWSERRECORDING' || actionKey === 'STOPRECORDING') {
        const targetTabId = await resolveTargetTab(payload?.tab_name || payload);
        if (!targetTabId) {
            return { status: 'FAILED', error: 'Target tab not found' };
        }

        try {
            const tab = await chrome.tabs.get(targetTabId);
            const contentRes = await sendToContentScript(targetTabId, {
                action: 'STOP_BROWSER_RECORDING',
                payload: payload
            }).catch(() => null);

            const session = activeRecordings.get(targetTabId);
            activeRecordings.delete(targetTabId);

            let allSteps = (session && session.steps && session.steps.length > 0) ? session.steps : [];
            if (contentRes && contentRes.steps && contentRes.steps.length > allSteps.length) {
                allSteps = contentRes.steps;
            }

            const now = new Date();
            const recordingSchema = {
                title: session?.title || `Recording ${now.toLocaleDateString('en-GB')} at ${now.toLocaleTimeString()}`,
                steps: allSteps
            };

            const puppeteerScript = generatePuppeteerScript(recordingSchema);
            const playwrightScript = generatePlaywrightScript(recordingSchema);

            return {
                status: 'SUCCESS',
                remark: 'success',
                script: puppeteerScript,
                recording: recordingSchema,
                recording_json: recordingSchema,
                playwright_script: playwrightScript,
                totalSteps: allSteps.length,
                tab: { id: tab.id, title: tab.title, url: tab.url }
            };
        } catch (err) {
            return { status: 'FAILED', error: err.message };
        }
    }

    // ── Active Tab Required Tools (respect explicit tabId / tab_name when provided) ──

    const tabId = await resolveTargetTab(payload);
    if (!tabId) {
        return { status: 'FAILED', error: 'No active tab found' };
    }

    switch (actionKey) {
        case 'SCANDOMELEMENTS':
        case 'SCANDOM':
            return await sendToContentScript(tabId, {
                action: 'SCAN_DOM_ELEMENTS',
                payload: (payload && typeof payload === 'object') ? payload : {}
            });

        case 'SCANPAGETEXT':
        case 'SCANTEXT':
            return await sendToContentScript(tabId, { action: 'SCAN_PAGE_TEXT' });

        case 'GETPAGECONTEXT':
        case 'PAGECONTEXT':
            return await sendToContentScript(tabId, { action: 'GET_PAGE_CONTEXT' });

        case 'GETVIEWPORTSIZE':
        case 'VIEWPORTSIZE':
            return await sendToContentScript(tabId, { action: 'GET_VIEWPORT_SIZE' });

        case 'ACTIVATESCANNER':
            return await sendToContentScript(tabId, { action: 'ACTIVATE_SCANNER' });

        case 'EXECUTEDOMACTION': {
            const rawInst = payload || message;
            const domRes = await sendToContentScript(tabId, {
                action: 'EXECUTE_DOM_ACTION',
                payload: { instruction: rawInst }
            });
            if (domRes && domRes.status === 'NEEDS_TRUSTED_CLICK' && typeof domRes.x === 'number' && typeof domRes.y === 'number') {
                const dbgRes = await dispatchTrustedMouseClick(tabId, domRes.x, domRes.y);
                if (dbgRes.status === 'SUCCESS') {
                    return { status: 'SUCCESS', trusted: true, x: domRes.x, y: domRes.y };
                }
                const fallbackInst = (typeof rawInst === 'string')
                    ? { ...JSON.parse(rawInst), useSyntheticOnly: true }
                    : { ...(rawInst || {}), useSyntheticOnly: true };
                return await sendToContentScript(tabId, {
                    action: 'EXECUTE_DOM_ACTION',
                    payload: { instruction: fallbackInst }
                });
            }
            return domRes;
        }

        case 'EXECUTECOORDINATEACTION': {
            const act = String((payload && (payload.actionType || payload.action)) || 'click').toLowerCase();
            if (act === 'click' && payload && typeof payload.x === 'number' && typeof payload.y === 'number') {
                const dbgRes = await dispatchTrustedMouseClick(tabId, payload.x, payload.y);
                if (dbgRes.status === 'SUCCESS') {
                    return { status: 'SUCCESS', trusted: true, x: payload.x, y: payload.y };
                }
            }
            return await sendToContentScript(tabId, {
                action: 'EXECUTE_COORDINATE_ACTION',
                payload: payload
            });
        }

        case 'TESTELEMENT':
            return await sendToContentScript(tabId, {
                action: 'TEST_ELEMENT',
                payload: payload
            });

        case 'SIMULATEKEY':
            return await sendToContentScript(tabId, {
                action: 'SIMULATE_KEY',
                payload: { key: payload?.key || payload }
            });

        case 'HIGHLIGHTELEMENT':
        case 'HIGHLIGHTTEXTELEMENT':
            return await sendToContentScript(tabId, {
                action: 'HIGHLIGHT_TEXT_ELEMENT',
                payload: { elementId: payload?.elementId || payload }
            });

        case 'HIGHLIGHTCOORDINATE':
            return await sendToContentScript(tabId, {
                action: 'HIGHLIGHT_COORDINATE',
                payload: { x: payload?.x, y: payload?.y }
            });

        case 'CAPTURESCREENSHOT':
        case 'SCREENSHOT':
            try {
                const fmt = payload?.format === 'jpeg' ? 'jpeg' : 'png';
                const q = typeof payload?.quality === 'number' ? payload.quality : 70;
                const base64 = await captureActiveTabViewport(tabId, fmt, q);
                return { status: 'SUCCESS', screenshot: base64, mimeType: fmt === 'jpeg' ? 'image/jpeg' : 'image/png' };
            } catch (err) {
                return { status: 'FAILED', error: err.message };
            }

        case 'CAPTURELIVEFRAME':
            try {
                const resolvedId = tabId || await getActiveTabId();
                if (!resolvedId) throw new Error('No active Chrome tab');
                const tab = await chrome.tabs.get(resolvedId);
                const q = typeof payload?.quality === 'number' ? payload.quality : 68;
                const dataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, { format: 'jpeg', quality: q });
                return {
                    status: 'SUCCESS',
                    screenshot: dataUrl.split(',')[1],
                    mimeType: 'image/jpeg',
                    tabId: tab.id,
                    url: tab.url || '',
                    title: tab.title || '',
                    width: tab.width || 0,
                    height: tab.height || 0,
                };
            } catch (err) {
                return { status: 'FAILED', error: err.message };
            }

        case 'NAVIGATEBACK':
        case 'GOBACK': {
            try {
                await chrome.tabs.goBack(tabId);
                return { status: 'SUCCESS', message: 'Navigated back' };
            } catch (err) {
                return { status: 'FAILED', error: 'Cannot go back further: ' + err.message };
            }
        }

        case 'NAVIGATEFORWARD':
        case 'GOFORWARD': {
            try {
                await chrome.tabs.goForward(tabId);
                return { status: 'SUCCESS', message: 'Navigated forward' };
            } catch (err) {
                return { status: 'FAILED', error: 'Cannot go forward: ' + err.message };
            }
        }

        case 'DUPLICATETAB': {
            const count = payload?.count || (typeof payload === 'number' ? payload : 1);
            const parsedCount = parseInt(count, 10);
            const duplicatesToMake = (isNaN(parsedCount) || parsedCount < 1) ? 1 : parsedCount;
            try {
                const results = [];
                for (let i = 0; i < duplicatesToMake; i++) {
                    const newTab = await chrome.tabs.duplicate(tabId);
                    results.push({ id: newTab.id, title: newTab.title });
                }
                return { status: 'SUCCESS', message: `Duplicated tab ${duplicatesToMake} times`, duplicates: results };
            } catch (err) {
                return { status: 'FAILED', error: err.message };
            }
        }

        case 'CLOSETAB': {
            const targetTabId = await resolveTargetTab(payload?.tab_name || payload?.tabId || payload);
            try {
                await chrome.tabs.remove(parseInt(targetTabId || tabId, 10));
                return { status: 'SUCCESS', message: 'Tab closed' };
            } catch (err) {
                return { status: 'FAILED', error: err.message };
            }
        }

        case 'RELOADTAB': {
            const bypassCache = payload?.bypassCache || false;
            try {
                await chrome.tabs.reload(tabId, { bypassCache });
                return { status: 'SUCCESS', message: 'Tab reloaded' };
            } catch (err) {
                return { status: 'FAILED', error: err.message };
            }
        }

        case 'SCROLLPAGE':
        case 'SCROLL': {
            const direction = payload?.direction || 'down';
            const amount = payload?.amount || 500;
            try {
                await chrome.scripting.executeScript({
                    target: { tabId },
                    func: (dir, amt) => {
                        window.scrollBy(0, dir === 'up' ? -amt : amt);
                    },
                    args: [direction, amount]
                });
                return { status: 'SUCCESS' };
            } catch (err) {
                return { status: 'FAILED', error: err.message };
            }
        }

        default:
            return { status: 'FAILED', error: `Unknown action: ${rawAction || 'undefined'}` };
    }
}

// ─── Trusted Native Click via Chrome Debugger (isTrusted: true) ───

async function dispatchTrustedMouseClick(tabId, x, y) {
    const target = { tabId };
    let attached = false;
    try {
        await new Promise((resolve, reject) => {
            chrome.debugger.attach(target, '1.3', () => {
                if (chrome.runtime.lastError) {
                    reject(new Error(chrome.runtime.lastError.message));
                } else {
                    attached = true;
                    resolve();
                }
            });
        });

        const sendCmd = (method, params) => new Promise((resolve, reject) => {
            chrome.debugger.sendCommand(target, method, params, (res) => {
                if (chrome.runtime.lastError) {
                    reject(new Error(chrome.runtime.lastError.message));
                } else {
                    resolve(res);
                }
            });
        });

        const cx = Math.round(x);
        const cy = Math.round(y);
        await sendCmd('Input.dispatchMouseEvent', { type: 'mouseMoved', x: cx, y: cy, button: 'none', clickCount: 0 });
        await new Promise(r => setTimeout(r, 25));
        await sendCmd('Input.dispatchMouseEvent', { type: 'mousePressed', x: cx, y: cy, button: 'left', buttons: 1, clickCount: 1 });
        await new Promise(r => setTimeout(r, 30));
        await sendCmd('Input.dispatchMouseEvent', { type: 'mouseReleased', x: cx, y: cy, button: 'left', buttons: 0, clickCount: 1 });

        return { status: 'SUCCESS', x: cx, y: cy };
    } catch (err) {
        console.warn('[SamTools] Trusted debugger click unavailable, falling back:', err.message);
        return { status: 'FAILED', error: err.message };
    } finally {
        if (attached) {
            try {
                await new Promise((resolve) => chrome.debugger.detach(target, () => resolve()));
            } catch (_) { }
        }
    }
}

// ─── Content Script Communication ───

async function sendToContentScript(tabId, message) {
    return new Promise((resolve) => {
        chrome.tabs.sendMessage(tabId, message, (response) => {
            if (chrome.runtime.lastError) {
                console.log(`[SamTools] Content script not ready on tab ${tabId}, injecting...`);
                chrome.scripting.executeScript({
                    target: { tabId, allFrames: false },
                    files: ['content.js']
                }, () => {
                    if (chrome.runtime.lastError) {
                        resolve({ status: 'FAILED', error: 'Failed to inject content script: ' + chrome.runtime.lastError.message });
                    } else {
                        setTimeout(() => {
                            chrome.tabs.sendMessage(tabId, message, (res) => {
                                if (chrome.runtime.lastError) {
                                    resolve({ status: 'FAILED', error: 'Content script communication failed' });
                                } else {
                                    resolve(res || { status: 'FAILED', error: 'No response from content script' });
                                }
                            });
                        }, 300);
                    }
                });
            } else {
                resolve(response || { status: 'FAILED', error: 'No response from content script' });
            }
        });
    });
}

async function getActiveTabId() {
    try {
        const lastFocusedNormal = await chrome.windows.getLastFocused({ windowTypes: ['normal'] });
        if (lastFocusedNormal) {
            const activeTabs = await chrome.tabs.query({ active: true, windowId: lastFocusedNormal.id });
            if (activeTabs && activeTabs.length > 0) {
                const tab = activeTabs[0];
                if (tab && tab.id && !tab.url?.startsWith('chrome://') && !tab.url?.startsWith('chrome-extension://')) {
                    return tab.id;
                }
            }
        }
    } catch (e) { }

    try {
        const tabs = await chrome.tabs.query({ active: true, windowType: 'normal' });
        if (tabs && tabs.length > 0) {
            const tab = tabs.find(t => t.url && !t.url.startsWith('chrome://') && !t.url.startsWith('chrome-extension://'));
            if (tab) return tab.id;
        }
    } catch (e) { }

    return null;
}

async function captureActiveTabViewport(tabId, format = 'png', quality = 75) {
    if (!tabId) {
        const id = await getActiveTabId();
        if (!id) throw new Error('No active tab');
        tabId = id;
    }
    const tab = await chrome.tabs.get(tabId);
    const opts = format === 'jpeg' ? { format: 'jpeg', quality } : { format: 'png' };
    const dataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, opts);
    return dataUrl.split(',')[1]; // Return base64 without data URI prefix
}

// ─── Chrome Message Router (Popup ↔ Background) ───

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message.action === 'RECORD_STEP') {
        const senderTabId = sender.tab ? sender.tab.id : null;
        if (senderTabId && activeRecordings.has(senderTabId)) {
            activeRecordings.get(senderTabId).steps.push(message.payload);
        }
        sendResponse({ status: 'ACK' });
        return false;
    }
    handleMessage(message, sender, sendResponse);
    return true; // Keep channel open for async
});

// Resume recording on tab navigation if recording is active
chrome.tabs.onUpdated.addListener(async (tabId, changeInfo, tab) => {
    if (activeRecordings.has(tabId) && changeInfo.status === 'complete' && tab.url && !tab.url.startsWith('chrome://') && !tab.url.startsWith('chrome-extension://')) {
        const session = activeRecordings.get(tabId);
        session.steps.push({
            type: 'navigate',
            url: tab.url,
            assertedEvents: [{ type: 'navigation', url: tab.url, title: tab.title }]
        });
        sendToContentScript(tabId, { action: 'START_BROWSER_RECORDING' }).catch(() => {});
    }
});

async function handleMessage(message, sender, sendResponse) {
    try {
        const rawAction = message?.action || message?.tool || message?.name || message?.command || message?.type || '';
        const actionUpper = String(rawAction).toUpperCase().replace(/[^A-Z0-9]/g, '');

        // Extension internal controls
        if (actionUpper === 'PING') {
            sendResponse({ status: 'PONG' });
            return;
        }
        if (actionUpper === 'WSCONNECT') {
            wsAutoReconnect = true;
            await connectWebSocket(message.payload?.url);
            sendResponse({ status: 'SUCCESS' });
            return;
        }
        if (actionUpper === 'WSDISCONNECT') {
            disconnectWebSocket();
            sendResponse({ status: 'SUCCESS' });
            return;
        }
        if (actionUpper === 'WSSTATUS') {
            const status = ws ? (ws.readyState === WebSocket.OPEN ? 'connected' : 'connecting') : 'disconnected';
            sendResponse({ status, url: wsUrl });
            return;
        }
        if (actionUpper === 'WSSEND') {
            if (ws && ws.readyState === WebSocket.OPEN) {
                ws.send(JSON.stringify(message.payload));
                sendResponse({ status: 'SUCCESS' });
            } else {
                sendResponse({ status: 'FAILED', error: 'WebSocket not connected' });
            }
            return;
        }
        if (actionUpper === 'GETWSCONFIG' || actionUpper === 'WSCONFIG') {
            const data = await chrome.storage.local.get(['st_ws_url', 'nt_ws_url']);
            sendResponse({ url: data.st_ws_url || data.nt_ws_url || 'ws://localhost:7331' });
            return;
        }

        // Forward all tool actions directly to handleToolCommand
        const result = await handleToolCommand(message);
        sendResponse(result);
    } catch (err) {
        console.error('[SamTools] Background error:', err);
        sendResponse({ status: 'FAILED', error: err.message });
    }
}

// ─── Service Worker Keep-Alive ───

const KEEP_ALIVE_INTERVAL = 25000;
setInterval(() => {
    chrome.runtime.getPlatformInfo(() => { });
}, KEEP_ALIVE_INTERVAL);

// ─── Auto-connect on startup ───

chrome.storage.local.get(['st_ws_url', 'nt_ws_url'], (data) => {
    if (data.st_ws_url) {
        wsUrl = data.st_ws_url;
    } else if (data.nt_ws_url) {
        wsUrl = data.nt_ws_url;
    }
    console.log('[SamTools] Background service worker started. WS URL:', wsUrl);
});

// ═══════════════════════════════════════════════════════════
//  DEVTOOLS RECORDER SCRIPT GENERATOR
// ═══════════════════════════════════════════════════════════

function generatePuppeteerScript(recording) {
    const lines = [];
    lines.push(`const puppeteer = require('puppeteer'); // v23.0.0 or later`);
    lines.push(``);
    lines.push(`(async () => {`);
    lines.push(`    const browser = await puppeteer.launch({ headless: false });`);
    lines.push(`    const page = await browser.newPage();`);
    lines.push(`    const timeout = 5000;`);
    lines.push(`    page.setDefaultTimeout(timeout);`);
    lines.push(``);

    const steps = recording.steps || [];
    for (const step of steps) {
        if (step.type === 'setViewport') {
            lines.push(`    {`);
            lines.push(`        const targetPage = page;`);
            lines.push(`        await targetPage.setViewport({`);
            lines.push(`            width: ${step.width || 1280},`);
            lines.push(`            height: ${step.height || 800}`);
            lines.push(`        });`);
            lines.push(`    }`);
        } else if (step.type === 'navigate') {
            lines.push(`    {`);
            lines.push(`        const targetPage = page;`);
            lines.push(`        await targetPage.goto(${JSON.stringify(step.url)});`);
            lines.push(`    }`);
        } else if (step.type === 'click') {
            const locators = (step.selectors || []).map(selArr => {
                const s = Array.isArray(selArr) ? selArr[0] : selArr;
                if (s.startsWith('aria/')) {
                    return `targetPage.locator('::-p-aria(${s.substring(5).replace(/'/g, "\\'")})')`;
                }
                if (s.startsWith('xpath/')) {
                    return `targetPage.locator('::-p-xpath(${s.substring(6).replace(/'/g, "\\'")})')`;
                }
                if (s.startsWith('text/')) {
                    return `targetPage.locator('::-p-text(${s.substring(5).replace(/'/g, "\\'")})')`;
                }
                if (s.startsWith('pierce/')) {
                    return `targetPage.locator('${s.substring(7).replace(/'/g, "\\'")}')`;
                }
                return `targetPage.locator('${s.replace(/'/g, "\\'")}')`;
            });

            lines.push(`    {`);
            lines.push(`        const targetPage = page;`);
            if (locators.length > 1) {
                lines.push(`        await puppeteer.Locator.race([`);
                locators.forEach((loc, i) => {
                    lines.push(`            ${loc}${i < locators.length - 1 ? ',' : ''}`);
                });
                lines.push(`        ])`);
            } else if (locators.length === 1) {
                lines.push(`        await ${locators[0]}`);
            } else {
                lines.push(`        await targetPage.locator('body')`);
            }
            lines.push(`            .setTimeout(timeout)`);
            if (step.offsetX !== undefined && step.offsetY !== undefined) {
                lines.push(`            .click({`);
                lines.push(`                offset: {`);
                lines.push(`                    x: ${step.offsetX},`);
                lines.push(`                    y: ${step.offsetY}`);
                lines.push(`                }`);
                lines.push(`            });`);
            } else {
                lines.push(`            .click();`);
            }
            lines.push(`    }`);
        } else if (step.type === 'change') {
            const locators = (step.selectors || []).map(selArr => {
                const s = Array.isArray(selArr) ? selArr[0] : selArr;
                if (s.startsWith('aria/')) return `targetPage.locator('::-p-aria(${s.substring(5).replace(/'/g, "\\'")})')`;
                if (s.startsWith('xpath/')) return `targetPage.locator('::-p-xpath(${s.substring(6).replace(/'/g, "\\'")})')`;
                return `targetPage.locator('${s.replace(/'/g, "\\'")}')`;
            });

            lines.push(`    {`);
            lines.push(`        const targetPage = page;`);
            if (locators.length > 1) {
                lines.push(`        await puppeteer.Locator.race([`);
                locators.forEach((loc, i) => {
                    lines.push(`            ${loc}${i < locators.length - 1 ? ',' : ''}`);
                });
                lines.push(`        ])`);
            } else if (locators.length === 1) {
                lines.push(`        await ${locators[0]}`);
            } else {
                lines.push(`        await targetPage.locator('input')`);
            }
            lines.push(`            .setTimeout(timeout)`);
            lines.push(`            .fill(${JSON.stringify(String(step.value || ''))});`);
            lines.push(`    }`);
        } else if (step.type === 'keyDown') {
            lines.push(`    {`);
            lines.push(`        const targetPage = page;`);
            lines.push(`        await targetPage.keyboard.down(${JSON.stringify(step.key)});`);
            lines.push(`    }`);
        } else if (step.type === 'keyUp') {
            lines.push(`    {`);
            lines.push(`        const targetPage = page;`);
            lines.push(`        await targetPage.keyboard.up(${JSON.stringify(step.key)});`);
            lines.push(`    }`);
        } else if (step.type === 'scroll') {
            lines.push(`    {`);
            lines.push(`        const targetPage = page;`);
            lines.push(`        await targetPage.evaluate((x, y) => window.scrollTo(x, y), ${step.x || 0}, ${step.y || 0});`);
            lines.push(`    }`);
        }
    }

    lines.push(``);
    lines.push(`    await browser.close();`);
    lines.push(`})();`);
    return lines.join('\n');
}

function generatePlaywrightScript(recording) {
    const lines = [];
    lines.push(`const { chromium } = require('playwright');`);
    lines.push(``);
    lines.push(`(async () => {`);
    lines.push(`    const browser = await chromium.launch({ headless: false });`);
    lines.push(`    const page = await browser.newPage();`);
    lines.push(``);

    const steps = recording.steps || [];
    for (const step of steps) {
        if (step.type === 'setViewport') {
            lines.push(`    await page.setViewportSize({ width: ${step.width || 1280}, height: ${step.height || 800} });`);
        } else if (step.type === 'navigate') {
            lines.push(`    await page.goto(${JSON.stringify(step.url)});`);
        } else if (step.type === 'click') {
            const sel = (step.selectors && step.selectors[0] && step.selectors[0][0]) || 'button';
            if (sel.startsWith('aria/')) {
                lines.push(`    await page.getByRole('button', { name: ${JSON.stringify(sel.substring(5))} }).click();`);
            } else if (sel.startsWith('text/')) {
                lines.push(`    await page.getByText(${JSON.stringify(sel.substring(5))}).click();`);
            } else {
                lines.push(`    await page.locator(${JSON.stringify(sel.replace(/^pierce\//, ''))}).click();`);
            }
        } else if (step.type === 'change') {
            const sel = (step.selectors && step.selectors[0] && step.selectors[0][0]) || 'input';
            lines.push(`    await page.locator(${JSON.stringify(sel.replace(/^pierce\//, '').replace(/^aria\//, ''))}).fill(${JSON.stringify(String(step.value || ''))});`);
        } else if (step.type === 'keyDown' && step.key === 'Enter') {
            lines.push(`    await page.keyboard.press('Enter');`);
        }
    }

    lines.push(``);
    lines.push(`    await browser.close();`);
    lines.push(`})();`);
    return lines.join('\n');
}
