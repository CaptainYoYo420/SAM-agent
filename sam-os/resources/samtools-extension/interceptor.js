// interceptor.js — SamTools Main-World Network, Auth & Console Interceptor v2.0
// ═══════════════════════════════════════════════════════════════════════════════════
// Injected into the page's MAIN execution world at document_start.
// Intercepts and deeply captures:
//   1. window.fetch & XMLHttpRequest requests:
//      - Full URL, pathname, parsed Query Parameters
//      - All Request Headers (normalized & raw)
//      - Full Request Body / Payload (JSON, Form, URLSearchParams, text)
//      - Complete Auth & Security: Authorization header, Bearer tokens,
//        JWT tokens (raw + decoded payload/header), Session IDs, API keys
//      - Response Status, Status Text, Duration, Response Headers & Response Body
//      - In-page document.cookie, localStorage & sessionStorage auth/session items
//   2. Console logs (log, info, warn, error, debug)
//   3. Global unhandled window errors and promise rejections
// ═══════════════════════════════════════════════════════════════════════════════════

(function () {
    if (window.__SAMTOOLS_INTERCEPTOR_INITIALIZED__) return;
    window.__SAMTOOLS_INTERCEPTOR_INITIALIZED__ = true;

    const MAX_REQUESTS = 500;
    const MAX_MEDIA = 300;
    const MAX_LOGS = 1000;
    const MAX_BODY_CAPTURE_BYTES = 500000; // 500KB cap to prevent RAM issues

    window.__samtools_api_requests__ = window.__samtools_api_requests__ || [];
    window.__samtools_media_urls__ = window.__samtools_media_urls__ || [];
    window.__samtools_console_logs__ = window.__samtools_console_logs__ || [];

    // ── Helper: Safe Base64URL JWT Decoder ──
    function decodeJWT(jwtStr) {
        if (!jwtStr || typeof jwtStr !== 'string') return null;
        const clean = jwtStr.trim();
        const parts = clean.split('.');
        if (parts.length < 2) return null;

        try {
            const base64UrlDecode = (str) => {
                let base64 = str.replace(/-/g, '+').replace(/_/g, '/');
                while (base64.length % 4) {
                    base64 += '=';
                }
                return decodeURIComponent(atob(base64).split('').map(c => {
                    return '%' + ('00' + c.charCodeAt(0).toString(16)).slice(-2);
                }).join(''));
            };

            const header = JSON.parse(base64UrlDecode(parts[0]));
            const payload = JSON.parse(base64UrlDecode(parts[1]));
            const isExpired = (payload && typeof payload.exp === 'number')
                ? (payload.exp * 1000 < Date.now())
                : null;

            return {
                header: header,
                payload: payload,
                isExpired: isExpired,
                expiresAt: (payload && typeof payload.exp === 'number')
                    ? new Date(payload.exp * 1000).toISOString()
                    : null
            };
        } catch (e) {
            return null;
        }
    }

    // ── Helper: Parse URL Query Parameters ──
    function parseQueryParams(url) {
        const params = {};
        if (!url || typeof url !== 'string') return params;
        try {
            const parsed = new URL(url, window.location.origin);
            parsed.searchParams.forEach((val, key) => {
                if (params[key] !== undefined) {
                    if (Array.isArray(params[key])) {
                        params[key].push(val);
                    } else {
                        params[key] = [params[key], val];
                    }
                } else {
                    params[key] = val;
                }
            });
        } catch (e) { }
        return params;
    }

    // ── Helper: Parse In-Page document.cookie ──
    function parseDocumentCookies() {
        const cookies = {};
        try {
            const raw = document.cookie || '';
            if (!raw) return cookies;
            const pairs = raw.split(';');
            for (const pair of pairs) {
                const eqIdx = pair.indexOf('=');
                if (eqIdx !== -1) {
                    const k = pair.substring(0, eqIdx).trim();
                    const v = pair.substring(eqIdx + 1).trim();
                    if (k) cookies[k] = decodeURIComponent(v);
                }
            }
        } catch (e) { }
        return cookies;
    }

    // ── Helper: Scan Web Storage for Auth & Session Tokens ──
    function scanWebStorage() {
        const storageData = { localStorage: {}, sessionStorage: {} };
        const authKeyPattern = /(token|auth|jwt|session|user|login|id_token|bearer|connect|sid|ticket)/i;

        // localStorage
        try {
            for (let i = 0; i < localStorage.length; i++) {
                const k = localStorage.key(i);
                if (!k) continue;
                const v = localStorage.getItem(k);
                if (!v) continue;

                if (authKeyPattern.test(k) || v.startsWith('eyJ') || v.includes('Bearer ')) {
                    try {
                        storageData.localStorage[k] = JSON.parse(v);
                    } catch (e) {
                        storageData.localStorage[k] = v;
                    }
                }
            }
        } catch (e) { }

        // sessionStorage
        try {
            for (let i = 0; i < sessionStorage.length; i++) {
                const k = sessionStorage.key(i);
                if (!k) continue;
                const v = sessionStorage.getItem(k);
                if (!v) continue;

                if (authKeyPattern.test(k) || v.startsWith('eyJ') || v.includes('Bearer ')) {
                    try {
                        storageData.sessionStorage[k] = JSON.parse(v);
                    } catch (e) {
                        storageData.sessionStorage[k] = v;
                    }
                }
            }
        } catch (e) { }

        return storageData;
    }

    // ── Helper: Comprehensive Auth & Token Extraction ──
    function extractAuthAndTokens(headers, queryParams, payload, url) {
        let authHeader = null;
        let authType = 'None';
        let primaryToken = null;
        let bearerToken = null;
        const tokensFound = [];
        const jwtTokens = [];
        const sessionIds = {};

        const JWT_REGEX = /eyJ[A-Za-z0-9-_=]+\.[A-Za-z0-9-_=]+\.?[A-Za-z0-9-_.+/=]*/g;
        const sessionKeyPattern = /(session_id|sessionId|sessionid|sid|JSESSIONID|PHPSESSID|connect\.sid|ASPSESSIONID|connectoid)/i;

        // 1. Scan Request Headers
        if (headers && typeof headers === 'object') {
            for (const [k, v] of Object.entries(headers)) {
                if (typeof k !== 'string' || typeof v !== 'string') continue;
                const lowerKey = k.toLowerCase();

                // Detect Primary Authorization Header
                if (lowerKey === 'authorization' || lowerKey === 'proxy-authorization' || lowerKey === 'x-authorization') {
                    if (!authHeader) authHeader = v;
                    if (/^bearer\s+/i.test(v)) {
                        authType = 'Bearer';
                        const match = v.match(/^Bearer\s+([A-Za-z0-9\-._~+/]+=*)/i);
                        if (match && match[1]) {
                            bearerToken = match[1];
                            primaryToken = match[1];
                        }
                    } else if (/^basic\s+/i.test(v)) {
                        authType = 'Basic';
                        primaryToken = v.replace(/^Basic\s+/i, '');
                    } else {
                        authType = 'Custom-Auth';
                        primaryToken = v;
                    }
                } else if (lowerKey === 'x-api-key' || lowerKey === 'apikey' || lowerKey === 'api-key') {
                    if (authType === 'None') authType = 'ApiKey';
                    if (!primaryToken) primaryToken = v;
                    sessionIds[k] = v;
                } else if (lowerKey === 'x-auth-token' || lowerKey === 'x-access-token' || lowerKey === 'authtoken' || lowerKey === 'token') {
                    if (authType === 'None') authType = 'Token';
                    if (!primaryToken) primaryToken = v;
                } else if (sessionKeyPattern.test(k)) {
                    sessionIds[k] = v;
                }

                // Scan header value for JWT pattern
                const matches = v.match(JWT_REGEX);
                if (matches) {
                    for (const m of matches) {
                        if (!tokensFound.includes(m)) tokensFound.push(m);
                        const decoded = decodeJWT(m);
                        if (decoded && !jwtTokens.find(j => j.raw === m)) {
                            jwtTokens.push({
                                raw: m,
                                source: `header (${k})`,
                                ...decoded
                            });
                            if (!primaryToken) primaryToken = m;
                            if (authType === 'None') authType = 'JWT';
                        }
                    }
                }
            }
        }

        // 2. Scan Query Parameters
        if (queryParams && typeof queryParams === 'object') {
            for (const [k, v] of Object.entries(queryParams)) {
                const valStr = String(v);
                if (sessionKeyPattern.test(k)) {
                    sessionIds[k] = valStr;
                }
                if (/(token|jwt|auth|access_token|id_token)/i.test(k)) {
                    if (!primaryToken) primaryToken = valStr;
                    if (authType === 'None') authType = 'Query-Token';
                }
                const matches = valStr.match(JWT_REGEX);
                if (matches) {
                    for (const m of matches) {
                        if (!tokensFound.includes(m)) tokensFound.push(m);
                        const decoded = decodeJWT(m);
                        if (decoded && !jwtTokens.find(j => j.raw === m)) {
                            jwtTokens.push({
                                raw: m,
                                source: `query (${k})`,
                                ...decoded
                            });
                            if (!primaryToken) primaryToken = m;
                            if (authType === 'None') authType = 'JWT';
                        }
                    }
                }
            }
        }

        // 3. Scan Request Payload
        if (payload) {
            try {
                const payloadStr = typeof payload === 'string' ? payload : JSON.stringify(payload);
                const matches = payloadStr.match(JWT_REGEX);
                if (matches) {
                    for (const m of matches) {
                        if (!tokensFound.includes(m)) tokensFound.push(m);
                        const decoded = decodeJWT(m);
                        if (decoded && !jwtTokens.find(j => j.raw === m)) {
                            jwtTokens.push({
                                raw: m,
                                source: 'payload',
                                ...decoded
                            });
                        }
                    }
                }
            } catch (e) { }
        }

        // 4. Scan in-page document.cookie for Session IDs & JWTs
        const docCookies = parseDocumentCookies();
        for (const [k, v] of Object.entries(docCookies)) {
            if (sessionKeyPattern.test(k)) {
                sessionIds[k] = v;
                if (authType === 'None') authType = 'Cookie-Session';
            }
            const matches = String(v).match(JWT_REGEX);
            if (matches) {
                for (const m of matches) {
                    if (!tokensFound.includes(m)) tokensFound.push(m);
                    const decoded = decodeJWT(m);
                    if (decoded && !jwtTokens.find(j => j.raw === m)) {
                        jwtTokens.push({
                            raw: m,
                            source: `cookie (${k})`,
                            ...decoded
                        });
                        if (!primaryToken) primaryToken = m;
                        if (authType === 'None') authType = 'JWT-Cookie';
                    }
                }
            }
        }

        // 5. Scan LocalStorage & SessionStorage
        const storage = scanWebStorage();
        for (const [k, v] of Object.entries(storage.localStorage)) {
            const valStr = typeof v === 'string' ? v : JSON.stringify(v);
            const matches = valStr.match(JWT_REGEX);
            if (matches) {
                for (const m of matches) {
                    if (!tokensFound.includes(m)) tokensFound.push(m);
                    const decoded = decodeJWT(m);
                    if (decoded && !jwtTokens.find(j => j.raw === m)) {
                        jwtTokens.push({
                            raw: m,
                            source: `localStorage (${k})`,
                            ...decoded
                        });
                        if (!primaryToken) primaryToken = m;
                        if (authType === 'None') authType = 'Storage-JWT';
                    }
                }
            }
        }

        return {
            authorization: authHeader,
            auth_type: authType,
            primary_token: primaryToken || bearerToken || (jwtTokens[0] ? jwtTokens[0].raw : null),
            bearer_token: bearerToken,
            authorizationTokens: tokensFound,
            jwt_tokens: jwtTokens,
            session_ids: sessionIds,
            document_cookies: docCookies,
            storage: storage
        };
    }

    // ── Helper: Safe Payload Parser ──
    function parsePayload(body) {
        if (!body) return null;
        if (typeof body === 'string') {
            try {
                return JSON.parse(body);
            } catch (e) {
                return body;
            }
        }
        if (body instanceof URLSearchParams) {
            const params = {};
            body.forEach((val, key) => { params[key] = val; });
            return params;
        }
        if (body instanceof FormData) {
            const data = {};
            body.forEach((val, key) => {
                data[key] = typeof val === 'string' ? val : `[File: ${val.name || 'blob'}]`;
            });
            return data;
        }
        if (typeof body === 'object') {
            return body;
        }
        return String(body);
    }

    // ── Helper: Normalize Headers ──
    function normalizeHeaders(headers) {
        const out = {};
        if (!headers) return out;
        if (headers instanceof Headers) {
            headers.forEach((val, key) => { out[key] = val; });
        } else if (Array.isArray(headers)) {
            for (const [k, v] of headers) {
                out[k] = v;
            }
        } else if (typeof headers === 'object') {
            for (const [k, v] of Object.entries(headers)) {
                out[k] = v;
            }
        }
        return out;
    }

    // ── Helper: Extract Clean Endpoint ──
    function extractEndpoint(url) {
        if (!url || typeof url !== 'string') return '';
        try {
            const parsed = new URL(url, window.location.origin);
            return parsed.pathname + parsed.search;
        } catch (e) {
            return url;
        }
    }

    // ── Helper: Store & Trim Request + Media Sniffer ──
    const _MEDIA_EXT_RE = /\.(mp4|webm|mov|m4v|m3u8|mpd|mp3|m4a|wav|ogg|jpg|jpeg|png|webp|gif)(\?|$)/i;
    const _MEDIA_KEY_RE = /^(video_url|playback_url|playable_url|playable_url_quality_hd|browser_native_hd_url|browser_native_sd_url|hd_src|sd_src|display_url|thumbnail_url|src|url)$/i;
    const _MEDIA_LIST_KEYS = new Set(['video_versions', 'image_versions2', 'formats', 'adaptiveFormats', 'candidates']);

    function recordMediaUrl(url, mediaType, source, extra) {
        if (!url || typeof url !== 'string') return;
        const clean = url.trim();
        const low = clean.toLowerCase();
        if (!clean || low.startsWith('data:image/svg') || low.startsWith('blob:') || /\.svg(\?|$)/i.test(low)) return;
        const existing = window.__samtools_media_urls__.find(m => m.url === clean);
        if (existing) return;
        window.__samtools_media_urls__.push(Object.assign({
            url: clean,
            type: mediaType || 'media',
            source: source || 'network',
            timestamp: new Date().toISOString()
        }, extra || {}));
        if (window.__samtools_media_urls__.length > MAX_MEDIA) {
            window.__samtools_media_urls__.shift();
        }
    }

    function inferMediaType(url, contentType) {
        const ct = String(contentType || '').toLowerCase();
        const u = String(url || '').toLowerCase();
        if (ct.includes('svg') || /\.svg(\?|$)/.test(u)) return '';
        if (ct.startsWith('video/') || ct.includes('mpegurl') || ct.includes('dash+xml') || /\.(mp4|mkv|mov|webm|m4v|m3u8|mpd)(\?|$)/.test(u)) return 'video';
        if (ct.startsWith('audio/') || /\.(mp3|m4a|wav|ogg)(\?|$)/.test(u)) return 'audio';
        if (ct.startsWith('image/') || /\.(jpg|jpeg|png|webp|gif)(\?|$)/.test(u)) return 'image';
        return '';
    }

    function sniffMediaFromObject(obj, depth, sourceUrl, parentKey) {
        if (depth > 6 || obj == null) return;
        if (typeof obj === 'string') {
            if (obj.startsWith('http://') || obj.startsWith('https://')) {
                const mt = inferMediaType(obj, '') || ((parentKey && /video|playback|playable/i.test(parentKey)) ? 'video' : ((parentKey && /thumb|image|display/i.test(parentKey)) ? 'image' : ''));
                if (mt) recordMediaUrl(obj, mt, 'network_json', { from: sourceUrl || '' });
            }
            return;
        }
        if (Array.isArray(obj)) {
            const limit = Math.min(obj.length, 40);
            for (let i = 0; i < limit; i++) {
                sniffMediaFromObject(obj[i], depth + 1, sourceUrl, parentKey);
            }
            return;
        }
        if (typeof obj === 'object') {
            for (const [k, v] of Object.entries(obj)) {
                if (_MEDIA_LIST_KEYS.has(k) || _MEDIA_KEY_RE.test(k) || /video|image|media|streaming|carousel|candidates/i.test(k)) {
                    sniffMediaFromObject(v, depth + 1, sourceUrl, k);
                }
            }
        }
    }

    function storeRequest(req) {
        window.__samtools_api_requests__.push(req);
        if (window.__samtools_api_requests__.length > MAX_REQUESTS) {
            window.__samtools_api_requests__.shift();
        }
        try {
            const ct = (req.responseHeaders && (req.responseHeaders['content-type'] || req.responseHeaders['Content-Type'])) || '';
            const mt = inferMediaType(req.url, ct);
            if (mt) recordMediaUrl(req.url, mt, 'network');
            if (req.responseBody && typeof req.responseBody === 'object') {
                sniffMediaFromObject(req.responseBody, 0, req.url, '');
            }
        } catch (e) { }
        try {
            window.dispatchEvent(new CustomEvent('__samtools_api_event__', { detail: req }));
        } catch (e) { }
    }

    // ═══════════════════════════════════════════════════════════
    // 1. INTERCEPT FETCH
    // ═══════════════════════════════════════════════════════════
    const originalFetch = window.fetch;
    window.fetch = async function (...args) {
        let input = args[0];
        let init = args[1] || {};

        let url = '';
        let method = 'GET';
        let headers = {};
        let body = null;
        let cache = init.cache || 'default';

        if (typeof input === 'string') {
            url = input;
        } else if (input instanceof URL) {
            url = input.toString();
        } else if (input && typeof input === 'object') {
            url = input.url || '';
            method = input.method || 'GET';
            headers = normalizeHeaders(input.headers);
            cache = input.cache || cache;
            if (!init.body && input.body && typeof input.clone === 'function' && !['GET', 'HEAD'].includes(method.toUpperCase())) {
                try {
                    body = await input.clone().text();
                } catch (e) { }
            }
        }

        if (init.method) method = init.method;
        if (init.headers) headers = Object.assign(headers, normalizeHeaders(init.headers));
        if (init.body) body = init.body;

        const fullUrl = url.startsWith('http') ? url : new URL(url, window.location.origin).href;
        const endpoint = extractEndpoint(url);
        const queryParams = parseQueryParams(fullUrl);
        const parsedBody = parsePayload(body);
        const authData = extractAuthAndTokens(headers, queryParams, parsedBody, fullUrl);

        const record = {
            id: 'req_' + Date.now() + '_' + Math.random().toString(36).substr(2, 6),
            timestamp: new Date().toISOString(),
            time: Date.now(),
            type: 'fetch',
            method: (method || 'GET').toUpperCase(),
            endpoint: endpoint,
            url: fullUrl,
            origin: window.location.origin,
            queryParams: queryParams,
            headers: headers,
            authorization: authData.authorization,
            authorizationTokens: authData.authorizationTokens,
            auth: authData,
            payload: parsedBody,
            cache: cache,
            status: null,
            statusText: null,
            durationMs: null,
            responseHeaders: {},
            responseBody: null
        };

        const startTime = performance.now();
        storeRequest(record);

        try {
            const response = await originalFetch.apply(this, args);
            record.status = response.status;
            record.statusText = response.statusText;
            record.durationMs = Math.round(performance.now() - startTime);

            // Capture response headers & response body safely
            try {
                const clonedResponse = response.clone();
                const respHeaders = {};
                if (clonedResponse.headers) {
                    clonedResponse.headers.forEach((val, key) => { respHeaders[key] = val; });
                }
                record.responseHeaders = respHeaders;

                const cType = (clonedResponse.headers && clonedResponse.headers.get('content-type')) || '';
                const detectedMedia = inferMediaType(fullUrl, cType);
                if (detectedMedia) {
                    recordMediaUrl(fullUrl, detectedMedia, 'fetch');
                }
                if (cType.includes('json') || cType.includes('text') || cType.includes('javascript') || cType.includes('xml')) {
                    const text = await clonedResponse.text();
                    if (text && text.length <= MAX_BODY_CAPTURE_BYTES) {
                        try {
                            record.responseBody = JSON.parse(text);
                            sniffMediaFromObject(record.responseBody, 0, fullUrl, '');
                        } catch (e) {
                            record.responseBody = text;
                        }
                    } else if (text) {
                        record.responseBody = `[Response truncated: ${text.length} bytes]`;
                    }
                }
            } catch (e) { }

            return response;
        } catch (error) {
            record.status = 'ERROR';
            record.statusText = error.message;
            record.durationMs = Math.round(performance.now() - startTime);
            throw error;
        }
    };

    // ═══════════════════════════════════════════════════════════
    // 2. INTERCEPT XMLHTTPREQUEST
    // ═══════════════════════════════════════════════════════════
    const OriginalXHR = window.XMLHttpRequest;
    const originalOpen = OriginalXHR.prototype.open;
    const originalSend = OriginalXHR.prototype.send;
    const originalSetRequestHeader = OriginalXHR.prototype.setRequestHeader;

    OriginalXHR.prototype.open = function (method, url, ...rest) {
        this.__samtools_meta__ = {
            method: (method || 'GET').toUpperCase(),
            url: url,
            headers: {},
            startTime: null
        };
        return originalOpen.call(this, method, url, ...rest);
    };

    OriginalXHR.prototype.setRequestHeader = function (header, value) {
        if (this.__samtools_meta__) {
            this.__samtools_meta__.headers[header] = value;
        }
        return originalSetRequestHeader.call(this, header, value);
    };

    OriginalXHR.prototype.send = function (body) {
        if (this.__samtools_meta__) {
            const meta = this.__samtools_meta__;
            const fullUrl = meta.url.startsWith('http') ? meta.url : new URL(meta.url, window.location.origin).href;
            const endpoint = extractEndpoint(meta.url);
            const queryParams = parseQueryParams(fullUrl);
            const parsedBody = parsePayload(body);
            const authData = extractAuthAndTokens(meta.headers, queryParams, parsedBody, fullUrl);

            const record = {
                id: 'xhr_' + Date.now() + '_' + Math.random().toString(36).substr(2, 6),
                timestamp: new Date().toISOString(),
                time: Date.now(),
                type: 'xhr',
                method: meta.method,
                endpoint: endpoint,
                url: fullUrl,
                origin: window.location.origin,
                queryParams: queryParams,
                headers: meta.headers,
                authorization: authData.authorization,
                authorizationTokens: authData.authorizationTokens,
                auth: authData,
                payload: parsedBody,
                cache: 'default',
                status: null,
                statusText: null,
                durationMs: null,
                responseHeaders: {},
                responseBody: null
            };

            meta.startTime = performance.now();
            storeRequest(record);

            this.addEventListener('loadend', () => {
                record.status = this.status;
                record.statusText = this.statusText;
                record.durationMs = Math.round(performance.now() - meta.startTime);

                // Capture XHR response headers
                try {
                    const rawHeaders = this.getAllResponseHeaders();
                    if (rawHeaders) {
                        const hMap = {};
                        rawHeaders.trim().split(/[\r\n]+/).forEach(line => {
                            const parts = line.split(': ');
                            const hName = parts.shift();
                            const hVal = parts.join(': ');
                            if (hName) hMap[hName.trim()] = hVal ? hVal.trim() : '';
                        });
                        record.responseHeaders = hMap;
                    }
                } catch (e) { }

                // Capture XHR response body
                try {
                    if (this.responseType === '' || this.responseType === 'text') {
                        const text = this.responseText;
                        if (text && text.length <= MAX_BODY_CAPTURE_BYTES) {
                            try {
                                record.responseBody = JSON.parse(text);
                            } catch (e) {
                                record.responseBody = text;
                            }
                        } else if (text) {
                            record.responseBody = `[Response truncated: ${text.length} bytes]`;
                        }
                    } else if (this.responseType === 'json' && this.response) {
                        record.responseBody = this.response;
                    }
                } catch (e) { }
            });
        }
        return originalSend.call(this, body);
    };

    // ═══════════════════════════════════════════════════════════
    // 3. INTERCEPT CONSOLE LOGS
    // ═══════════════════════════════════════════════════════════
    const consoleLevels = ['log', 'info', 'warn', 'error', 'debug'];
    const originalConsole = {};

    function serializeConsoleArg(arg) {
        if (arg === undefined) return 'undefined';
        if (arg === null) return 'null';
        if (typeof arg === 'function') return `[Function: ${arg.name || 'anonymous'}]`;
        if (typeof arg === 'symbol') return arg.toString();
        if (typeof arg === 'bigint') return arg.toString() + 'n';
        if (arg instanceof Error) return arg.stack || `${arg.name}: ${arg.message}`;
        if (arg instanceof Element) {
            return `<${arg.tagName.toLowerCase()}${arg.id ? ` id="${arg.id}"` : ''}${arg.className ? ` class="${arg.className}"` : ''}>`;
        }
        if (typeof arg === 'object') {
            try {
                return JSON.stringify(arg);
            } catch (e) {
                return '[Complex Object]';
            }
        }
        return String(arg);
    }

    consoleLevels.forEach(level => {
        originalConsole[level] = console[level];
        console[level] = function (...args) {
            try {
                const text = args.map(serializeConsoleArg).join(' ');
                const record = {
                    id: 'log_' + Date.now() + '_' + Math.random().toString(36).substr(2, 6),
                    timestamp: new Date().toISOString(),
                    time: Date.now(),
                    level: level,
                    text: text,
                    args: args.map(serializeConsoleArg),
                    url: window.location.href,
                    stack: level === 'error' ? (new Error().stack) : undefined
                };

                window.__samtools_console_logs__.push(record);
                if (window.__samtools_console_logs__.length > MAX_LOGS) {
                    window.__samtools_console_logs__.shift();
                }

                try {
                    window.dispatchEvent(new CustomEvent('__samtools_console_event__', { detail: record }));
                } catch (e) { }
            } catch (err) { }

            return originalConsole[level].apply(this, args);
        };
    });

    // ═══════════════════════════════════════════════════════════
    // 4. GLOBAL ERROR & PROMISE REJECTION LISTENERS
    // ═══════════════════════════════════════════════════════════
    window.addEventListener('error', (event) => {
        try {
            const record = {
                id: 'err_' + Date.now() + '_' + Math.random().toString(36).substr(2, 6),
                timestamp: new Date().toISOString(),
                time: Date.now(),
                level: 'error',
                text: event.message || 'Uncaught error',
                url: event.filename || window.location.href,
                line: event.lineno,
                col: event.colno,
                stack: event.error ? event.error.stack : undefined
            };
            window.__samtools_console_logs__.push(record);
            if (window.__samtools_console_logs__.length > MAX_LOGS) {
                window.__samtools_console_logs__.shift();
            }
        } catch (e) { }
    });

    window.addEventListener('unhandledrejection', (event) => {
        try {
            const reason = event.reason;
            const text = reason instanceof Error ? (reason.stack || reason.message) : serializeConsoleArg(reason);
            const record = {
                id: 'rej_' + Date.now() + '_' + Math.random().toString(36).substr(2, 6),
                timestamp: new Date().toISOString(),
                time: Date.now(),
                level: 'error',
                text: 'Unhandled Promise Rejection: ' + text,
                url: window.location.href,
                stack: reason instanceof Error ? reason.stack : undefined
            };
            window.__samtools_console_logs__.push(record);
            if (window.__samtools_console_logs__.length > MAX_LOGS) {
                window.__samtools_console_logs__.shift();
            }
        } catch (e) { }
    });

    // Expose Global Helper to retrieve current Tab Auth Context on demand
    window.__samtools_get_auth_context__ = function () {
        return {
            document_cookies: parseDocumentCookies(),
            storage: scanWebStorage()
        };
    };

    console.log('[SamTools] Deep Network, Auth, Token & Console Interceptor v2.0 initialized in MAIN world.');
})();
