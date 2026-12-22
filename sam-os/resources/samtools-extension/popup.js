// popup.js — SAM Browser Extension Interface
// ═══════════════════════════════════════════════════════════

// ─── State ───
let cachedElements = [];
let cachedTextItems = [];
let lastScreenshotBase64 = null;

// ─── DOM References ───
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

// ─── Tab Navigation ───
$$('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
        $$('.tab-btn').forEach(b => b.classList.remove('active'));
        $$('.tab-content').forEach(t => t.classList.remove('active'));
        btn.classList.add('active');
        $(`#${btn.dataset.tab}-tab`).classList.add('active');
    });
});

// WS status pill opens WS tab
$('#wsStatusPill').addEventListener('click', () => {
    $$('.tab-btn').forEach(b => b.classList.remove('active'));
    $$('.tab-content').forEach(t => t.classList.remove('active'));
    document.querySelector('.tab-btn[data-tab="ws"]').classList.add('active');
    $('#ws-tab').classList.add('active');
});

// ═══════════════════════════════════════════════════════════
//  ELEMENT SCANNER
// ═══════════════════════════════════════════════════════════

$('#scanElementsBtn').addEventListener('click', async () => {
    showLoading('elements');
    hideResults('elements');
    hideStatus('elements');

    try {
        const response = await sendMessage({ action: 'SCAN_DOM_ELEMENTS' });
        if (response && response.elements) {
            cachedElements = response.elements;
            renderElements(response.elements);
            showResults('elements');
            $('#elementsCount').textContent = `${response.elements.length} elements found`;
        } else {
            showStatus('elements', 'error', response?.error || 'No elements returned');
        }
    } catch (err) {
        showStatus('elements', 'error', err.message);
    } finally {
        hideLoading('elements');
    }
});

$('#resetElementsBtn').addEventListener('click', () => {
    cachedElements = [];
    $('#elementsList').innerHTML = '';
    hideResults('elements');
    hideStatus('elements');
});

$('#simulateKeyBtn').addEventListener('click', async () => {
    const key = $('#simulateKeySelect').value;
    try {
        const response = await sendMessage({ action: 'SIMULATE_KEY', payload: { key } });
        showStatus('elements', 'success', `Key "${key}" pressed`);
        setTimeout(() => hideStatus('elements'), 2000);
    } catch (err) {
        showStatus('elements', 'error', err.message);
    }
});

function renderElements(elements) {
    const list = $('#elementsList');
    list.innerHTML = '';

    elements.forEach((el, i) => {
        const card = document.createElement('div');
        card.className = 'element-card';
        card.style.animationDelay = `${i * 0.02}s`;

        const typeClass = el.type || 'button';
        const label = sanitize(el.label || 'Unnamed Element');
        const truncatedLabel = label.length > 80 ? label.substring(0, 80) + '...' : label;

        let actionsHtml = '';
        if (el.type === 'textField') {
            actionsHtml = `
                <button class="test-click" data-id="${el.id}" title="Click this element">Click</button>
                <button class="test-type" data-id="${el.id}" title="Type test text">Type</button>
                <button class="test-clear" data-id="${el.id}" title="Clear this field">Clear</button>
            `;
        } else if (el.type === 'dropdown') {
            actionsHtml = `
                <button class="test-click" data-id="${el.id}" title="Click to open dropdown">Click</button>
            `;
            if (el.options && el.options.length > 0) {
                actionsHtml += `<span style="font-size:0.65rem;color:var(--text-muted);">${el.options.length} options</span>`;
            }
        } else {
            actionsHtml = `
                <button class="test-click" data-id="${el.id}" title="Click this element">Click</button>
            `;
        }

        const hoverBadge = el.isHoverReveal ? '<span class="type-badge" style="background:rgba(245,158,11,0.12);color:var(--accent-amber);border:1px solid rgba(245,158,11,0.25);font-size:0.6rem;">HOVER</span>' : '';

        card.innerHTML = `
            <div class="el-header">
                <span class="type-badge ${typeClass}">${typeClass}</span>
                ${hoverBadge}
                <span class="el-label" title="${sanitize(el.label || '')}">${truncatedLabel}</span>
            </div>
            <div class="el-actions">
                ${actionsHtml}
                <button class="test-highlight" data-id="${el.id}" title="Highlight on page">🔦</button>
            </div>
        `;

        list.appendChild(card);
    });

    // Attach event listeners
    list.querySelectorAll('.test-click').forEach(btn => {
        btn.addEventListener('click', async (e) => {
            const id = e.target.dataset.id;
            const el = cachedElements.find(e => e.id === id);
            if (!el) return;
            await sendMessage({
                action: 'TEST_ELEMENT',
                payload: { elementId: id, actionType: 'click', selector: el.selector }
            });
        });
    });

    list.querySelectorAll('.test-type').forEach(btn => {
        btn.addEventListener('click', async (e) => {
            const id = e.target.dataset.id;
            const el = cachedElements.find(e => e.id === id);
            if (!el) return;
            const text = prompt('Enter text to type:', 'SAM Test');
            if (text === null) return;
            await sendMessage({
                action: 'TEST_ELEMENT',
                payload: { elementId: id, actionType: 'type', testValue: text, selector: el.selector }
            });
        });
    });

    list.querySelectorAll('.test-clear').forEach(btn => {
        btn.addEventListener('click', async (e) => {
            const id = e.target.dataset.id;
            const el = cachedElements.find(e => e.id === id);
            if (!el) return;
            await sendMessage({
                action: 'TEST_ELEMENT',
                payload: { elementId: id, actionType: 'clear', selector: el.selector }
            });
        });
    });

    list.querySelectorAll('.test-highlight').forEach(btn => {
        btn.addEventListener('click', async (e) => {
            const id = e.target.dataset.id;
            await sendMessage({
                action: 'HIGHLIGHT_TEXT_ELEMENT',
                payload: { elementId: id }
            });
        });
    });
}

// ═══════════════════════════════════════════════════════════
//  TEXT SCANNER
// ═══════════════════════════════════════════════════════════

$('#scanTextBtn').addEventListener('click', async () => {
    showLoading('text');
    hideResults('text');
    hideStatus('text');

    try {
        const response = await sendMessage({ action: 'SCAN_PAGE_TEXT' });
        const textItems = response && (response.texts || response.textContent);
        if (textItems) {
            cachedTextItems = textItems;
            renderTextItems(textItems);
            showResults('text');
            $('#textCount').textContent = `${textItems.length} text blocks found`;
        } else {
            showStatus('text', 'error', response?.error || 'No text returned');
        }
    } catch (err) {
        showStatus('text', 'error', err.message);
    } finally {
        hideLoading('text');
    }
});

$('#resetTextBtn').addEventListener('click', () => {
    cachedTextItems = [];
    $('#textList').innerHTML = '';
    hideResults('text');
    hideStatus('text');
});

$('#copyAllTextBtn').addEventListener('click', () => {
    const allText = cachedTextItems.map(t => t.text).join('\n\n');
    navigator.clipboard.writeText(allText);
    showStatus('text', 'success', 'All text copied to clipboard!');
    setTimeout(() => hideStatus('text'), 2000);
});

$('#textSearchInput').addEventListener('input', () => filterTextItems());
$('#textFilterSelect').addEventListener('change', () => filterTextItems());

function filterTextItems() {
    const searchVal = $('#textSearchInput').value.toLowerCase();
    const filterVal = $('#textFilterSelect').value;

    const filtered = cachedTextItems.filter(item => {
        const matchesSearch = !searchVal || item.text.toLowerCase().includes(searchVal);
        const matchesFilter = filterVal === 'all' || item.type === filterVal;
        return matchesSearch && matchesFilter;
    });

    renderTextItems(filtered);
    $('#textCount').textContent = `${filtered.length} of ${cachedTextItems.length} text blocks`;
}

function renderTextItems(items) {
    const list = $('#textList');
    list.innerHTML = '';

    items.forEach((item, i) => {
        const entry = document.createElement('div');
        entry.className = 'text-entry';
        entry.style.animationDelay = `${i * 0.015}s`;

        const typeLabel = item.type || 'text';
        const text = sanitize(item.text || '');
        const truncatedText = text.length > 200 ? text.substring(0, 200) + '...' : text;

        entry.innerHTML = `
            <div class="el-header">
                <span class="type-badge ${typeLabel}">${typeLabel}</span>
            </div>
            <div class="text-content">${truncatedText}</div>
        `;

        entry.addEventListener('click', () => {
            navigator.clipboard.writeText(item.text);
            entry.style.borderColor = 'var(--accent-emerald)';
            setTimeout(() => entry.style.borderColor = '', 800);
        });

        list.appendChild(entry);
    });
}

// ═══════════════════════════════════════════════════════════
//  BROWSER RECORDER
// ═══════════════════════════════════════════════════════════

let lastGeneratedScript = '';
let lastRecordingJson = null;

$('#startRecordingBtn').addEventListener('click', async () => {
    try {
        $('#recorderStatusBox').classList.remove('hidden');
        $('#startRecordingBtn').classList.add('hidden');
        $('#stopRecordingBtn').classList.remove('hidden');
        $('#recorderResults').classList.add('hidden');
        hideStatus('recorder');

        const response = await sendMessage({ action: 'START_BROWSER_RECORDING' });
        if (response && response.status === 'SUCCESS') {
            showStatus('recorder', 'success', 'Recording started. Interact with the page, then click Stop.');
        } else {
            showStatus('recorder', 'error', response?.error || 'Failed to start recording');
            $('#recorderStatusBox').classList.add('hidden');
            $('#startRecordingBtn').classList.remove('hidden');
            $('#stopRecordingBtn').classList.add('hidden');
        }
    } catch (err) {
        showStatus('recorder', 'error', err.message);
    }
});

$('#stopRecordingBtn').addEventListener('click', async () => {
    try {
        const response = await sendMessage({ action: 'STOP_BROWSER_RECORDING' });
        $('#recorderStatusBox').classList.add('hidden');
        $('#startRecordingBtn').classList.remove('hidden');
        $('#stopRecordingBtn').classList.add('hidden');

        if (response && response.status === 'SUCCESS') {
            lastGeneratedScript = response.script || '';
            lastRecordingJson = response.recording || null;

            $('#recorderStepCount').textContent = `${response.totalSteps || 0} steps recorded`;
            $('#recorderScriptOutput').value = response.script || JSON.stringify(response.recording, null, 2);
            $('#recorderResults').classList.remove('hidden');
            showStatus('recorder', 'success', 'Recording finished and script generated!');
        } else {
            showStatus('recorder', 'error', response?.error || 'Failed to stop recording');
        }
    } catch (err) {
        showStatus('recorder', 'error', err.message);
    }
});

$('#copyScriptBtn').addEventListener('click', () => {
    if (lastGeneratedScript) {
        navigator.clipboard.writeText(lastGeneratedScript);
        showStatus('recorder', 'success', 'Puppeteer script copied to clipboard!');
        setTimeout(() => hideStatus('recorder'), 2000);
    }
});

$('#copyJsonBtn').addEventListener('click', () => {
    if (lastRecordingJson) {
        navigator.clipboard.writeText(JSON.stringify(lastRecordingJson, null, 2));
        showStatus('recorder', 'success', 'DevTools Recorder JSON copied to clipboard!');
        setTimeout(() => hideStatus('recorder'), 2000);
    }
});

// ═══════════════════════════════════════════════════════════
//  VISION SCANNER
// ═══════════════════════════════════════════════════════════

$('#captureScreenshotBtn').addEventListener('click', async () => {
    showLoading('vision');
    hideResults('vision');
    hideStatus('vision');
    $('#screenshotPreview').classList.remove('active');

    try {
        const response = await sendMessage({ action: 'CAPTURE_SCREENSHOT' });
        const b64 = response && (response.screenshot || response.base64);
        if (b64) {
            lastScreenshotBase64 = b64;
            $('#screenshotImg').src = `data:image/png;base64,${b64}`;
            $('#screenshotPreview').classList.add('active');
            showResults('vision');
            $('#screenshotInfo').textContent = `Screenshot captured. Base64 length: ${b64.length} characters. Ready to send to AI for visual analysis.`;
        } else {
            showStatus('vision', 'error', response?.error || 'Screenshot failed');
        }
    } catch (err) {
        showStatus('vision', 'error', err.message);
    } finally {
        hideLoading('vision');
    }
});

$('#copyScreenshotBtn').addEventListener('click', () => {
    if (lastScreenshotBase64) {
        navigator.clipboard.writeText(lastScreenshotBase64);
        showStatus('vision', 'success', 'Base64 copied to clipboard!');
        setTimeout(() => hideStatus('vision'), 2000);
    }
});

$('#resetVisionBtn').addEventListener('click', () => {
    lastScreenshotBase64 = null;
    $('#screenshotPreview').classList.remove('active');
    hideResults('vision');
    hideStatus('vision');
});

// ═══════════════════════════════════════════════════════════
//  WEBSOCKET BRIDGE UI
// ═══════════════════════════════════════════════════════════

let wsLogEntries = [];

// Load saved WS URL
sendMessage({ action: 'GET_WS_CONFIG' }).then(res => {
    if (res && res.url) {
        $('#wsUrlInput').value = res.url;
    }
});

// Check initial WS status
sendMessage({ action: 'WS_STATUS' }).then(res => {
    if (res) updateWSStatusUI(res.status);
});

$('#wsConnectBtn').addEventListener('click', async () => {
    const url = $('#wsUrlInput').value.trim();
    if (!url) {
        showStatus('ws', 'error', 'Please enter a WebSocket URL');
        return;
    }
    await sendMessage({ action: 'WS_CONNECT', payload: { url } });
    addWSLog('system', `Connecting to ${url}...`);
});

$('#wsDisconnectBtn').addEventListener('click', async () => {
    await sendMessage({ action: 'WS_DISCONNECT' });
    addWSLog('system', 'Disconnected');
});

$('#wsSendTestBtn').addEventListener('click', async () => {
    const text = $('#wsTestInput').value.trim();
    if (!text) return;

    try {
        const parsed = JSON.parse(text);
        // Send via background to content script
        const result = await sendMessage(parsed);
        addWSLog('out', JSON.stringify(parsed, null, 0));
        addWSLog('in', JSON.stringify(result, null, 0));
    } catch (err) {
        showStatus('ws', 'error', 'Invalid JSON: ' + err.message);
    }
});

function updateWSStatusUI(status) {
    const pill = $('#wsStatusPill');
    const label = $('#wsStatusLabel');
    const connectBtn = $('#wsConnectBtn');
    const disconnectBtn = $('#wsDisconnectBtn');

    pill.classList.remove('connected');

    if (status === 'connected') {
        pill.classList.add('connected');
        label.textContent = 'Connected';
        connectBtn.classList.add('hidden');
        disconnectBtn.classList.remove('hidden');
    } else {
        label.textContent = status === 'connecting' ? 'Connecting...' : 'Disconnected';
        connectBtn.classList.remove('hidden');
        disconnectBtn.classList.add('hidden');
    }
}

function addWSLog(direction, data) {
    const log = $('#wsLog');
    const time = new Date().toLocaleTimeString();

    // Clear placeholder
    if (wsLogEntries.length === 0) {
        log.innerHTML = '';
    }

    const entry = document.createElement('div');
    entry.className = 'ws-log-entry';

    let dirClass = direction;
    let dirLabel = direction === 'in' ? '⬇ IN' : direction === 'out' ? '⬆ OUT' : '● SYS';

    entry.innerHTML = `
        <span class="timestamp">${time}</span>
        <span class="direction ${dirClass}">${dirLabel}</span>
        <span class="data">${sanitize(typeof data === 'string' ? data : JSON.stringify(data))}</span>
    `;

    log.appendChild(entry);
    log.scrollTop = log.scrollHeight;
    wsLogEntries.push({ direction, data, time });

    // Keep max 100 entries
    if (wsLogEntries.length > 100) {
        wsLogEntries.shift();
        log.removeChild(log.firstChild);
    }
}

// Listen for WS status updates from background
chrome.runtime.onMessage.addListener((message) => {
    if (message.action === 'WS_STATUS') {
        updateWSStatusUI(message.payload.status);
    } else if (message.action === 'WS_LOG') {
        addWSLog(message.payload.direction, message.payload.data);
    }
});

// ═══════════════════════════════════════════════════════════
//  HELPERS
// ═══════════════════════════════════════════════════════════

function sendMessage(msg) {
    return new Promise((resolve) => {
        chrome.runtime.sendMessage(msg, (response) => {
            if (chrome.runtime.lastError) {
                console.error('[SAM Extension Popup] Message error:', chrome.runtime.lastError.message);
                resolve({ status: 'FAILED', error: chrome.runtime.lastError.message });
            } else {
                resolve(response);
            }
        });
    });
}

function showLoading(section) {
    $(`#${section}Loading`).classList.add('active');
}

function hideLoading(section) {
    $(`#${section}Loading`).classList.remove('active');
}

function showResults(section) {
    $(`#${section}Results`).classList.remove('hidden');
}

function hideResults(section) {
    $(`#${section}Results`).classList.add('hidden');
}

function showStatus(section, type, message) {
    const el = $(`#${section}Status`);
    el.textContent = message;
    el.className = `status-msg ${type}`;
    el.style.display = 'block';
}

function hideStatus(section) {
    const el = $(`#${section}Status`);
    el.style.display = 'none';
    el.className = 'status-msg';
}

function sanitize(str) {
    if (typeof DOMPurify !== 'undefined') {
        return DOMPurify.sanitize(str, { ALLOWED_TAGS: [], ALLOWED_ATTR: [] });
    }
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}
