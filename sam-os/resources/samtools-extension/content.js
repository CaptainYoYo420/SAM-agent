// content.js — SamTools DOM Engine v1.0
// Standalone scanner & interaction toolkit for AI agent WebSocket bridge

let isScanning = false;
let highlightOverlay = null;
let preActionUrl = null; // Track URL before actions for self-correction
let elementRegistry = new Map(); // Store references to scanned elements
let textElementRegistry = new Map(); // Separate registry for scanPageText so it never wipes elementRegistry
let labelRegistry = new Map(); // Store direct label-to-element mapping for AI precision
const optionTextCache = new Map(); // Cache option texts before they disappear on blur/close

/**
 * Score an element for deduplication priority.
 * Higher score = better candidate to keep when two elements share the same label.
 * This ensures contenteditable ProseMirror editors always beat hidden fallback textareas.
 */
function dedupScore(elInfo) {
    let score = 0;
    const domEl = elementRegistry.get(elInfo.id);
    if (!domEl) return score;
    // Prefer contenteditable elements (ProseMirror, Slate, Draft.js editors)
    if (domEl.hasAttribute && domEl.hasAttribute('contenteditable')) score += 20;
    // Prefer elements with role="textbox" that are NOT plain textareas
    if (domEl.getAttribute && domEl.getAttribute('role') === 'textbox' && domEl.tagName?.toLowerCase() !== 'textarea') score += 10;
    // Penalize elements with "fallback" in their class name
    const cls = typeof domEl.className === 'string' ? domEl.className : '';
    if (cls.toLowerCase().includes('fallback')) score -= 30;
    // Prefer elements with a real id attribute
    if (domEl.id) score += 5;
    // Bonus for having a description
    if (elInfo.description) score += 1;
    return score;
}

console.log('[SamTools] Content script loaded on:', window.location.href);

// ─── PAGE GLOW VISUALIZER ──────────────────────────────
// Shows a futuristic neon-violet glow over the page whenever
// SamTools is DOM scanning or performing an action.
const NR_GLOW_ID = 'nick-robin-glow-overlay';

function ensureGlowStyles() {
    if (document.getElementById('nick-robin-glow-styles')) return;
    const style = document.createElement('style');
    style.id = 'nick-robin-glow-styles';
    style.textContent = `
      @keyframes nr-infinity-linear {
        0% { background-position: 200% 0; }
        100% { background-position: -200% 0; }
      }
      @keyframes nr-sweep {
        0%   { transform: translateX(-120%); }
        100% { transform: translateX(120%); }
      }
      @keyframes nr-fade-in  { from { opacity: 0; } to { opacity: 1; } }
      @keyframes nr-fade-out { from { opacity: 1; } to { opacity: 0; } }
    `;
    (document.head || document.documentElement).appendChild(style);
}

function highlightTargetElement(el) {
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const highlight = document.createElement('div');
    highlight.id = 'nick-robin-target-highlight';
    highlight.style.cssText = `
        position: fixed;
        z-index: 2147483647;
        pointer-events: none;
        top: ${rect.top - 4}px;
        left: ${rect.left - 4}px;
        width: ${rect.width + 8}px;
        height: ${rect.height + 8}px;
        border-radius: 8px;
        border: 2px solid #00ffff;
        box-shadow: 0 0 15px rgba(0, 255, 255, 0.6), inset 0 0 10px rgba(0, 200, 255, 0.4);
        background: rgba(0, 255, 255, 0.1);
        backdrop-filter: blur(2px);
        -webkit-backdrop-filter: blur(2px);
        transition: all 0.2s ease-in-out;
        animation: nr-fade-in 0.2s ease forwards;
    `;
    document.body.appendChild(highlight);
    setTimeout(() => {
        highlight.style.animation = 'nr-fade-out 0.3s ease forwards';
        setTimeout(() => highlight.remove(), 300);
    }, 2000);
}

/**
 * Show the page glow.
 * @param {string} mode - 'scan' (DOM scanning) or 'action' (performing action)
 * @param {number} duration - ms to keep it visible (0 = until hidePageGlow called)
 */
let isTaskGlowActive = false;

function showPageGlow(mode = 'scan', duration = 0) {
    ensureGlowStyles();

    const existingOverlay = document.getElementById(NR_GLOW_ID);
    if (existingOverlay && isTaskGlowActive && mode !== 'task') {
        const badge = existingOverlay.querySelector('.nr-badge-label');
        if (badge) {
            badge.textContent = mode === 'action' ? '⚡ Performing Action' : '🔍 Scanning Page';
        }
        return;
    }

    // Remove any existing overlay first so we get a fresh animation
    hidePageGlow(true, true);

    const overlay = document.createElement('div');
    overlay.id = NR_GLOW_ID;
    let color1 = '#0604e4ff'; // violet
    let color2 = '#40ecf7ff'; // violet
    let label = '🔍 Scanning Page';

    if (mode === 'action') {
        color1 = '#3b82f6';
        color2 = '#22d3ee';
        label = '⚡ Performing Action';
    } else if (mode === 'task') {
        color1 = '#02fcdaff';
        color2 = '#05c1faff';
        color3 = '#00e0f0ff';
        label = '🤖 SamTools is working...';
    }

    overlay.style.cssText = `
      position: fixed; inset: 0; z-index: 2147483646;
      pointer-events: none; overflow: hidden;
      animation: nr-fade-in 0.25s ease forwards;
    `;

    // 1) Soft full-screen neon tint
    const tint = document.createElement('div');
    tint.style.cssText = `
      position: absolute; inset: -10%;
      background:
        radial-gradient(circle at 50% 0%, ${hexA(color1, 0.16)} 0%, transparent 45%),
        radial-gradient(circle at 50% 100%, ${hexA(color2, 0.13)} 0%, transparent 45%);
    `;
    overlay.appendChild(tint);

    // 2) Neon corner frame (liquid-glass border)
    const frame = document.createElement('div');
    frame.style.cssText = `
      position: absolute; inset: 8px;
      border-radius: 14px;
      border: 2px solid ${hexA(color1, 0.7)};
      box-shadow:
        0 0 22px ${hexA(color1, 0.55)},
        inset 0 0 22px ${hexA(color2, 0.28)};
      backdrop-filter: blur(0.4px);
      -webkit-backdrop-filter: blur(0.4px);
    `;
    overlay.appendChild(frame);

    // Removed the 3 pulsing rings (water drops) as requested by user.

    // 3) Infinity Liquid Glass linear wave overlay
    const liquidGlass = document.createElement('div');
    liquidGlass.style.cssText = `
      position: absolute; inset: 0;
      background: linear-gradient(90deg, transparent 0%, rgba(0, 255, 255, 0.1) 25%, rgba(0, 150, 255, 0.4) 50%, rgba(0, 255, 255, 0.1) 75%, transparent 100%);
      background-size: 200% 100%;
      animation: nr-infinity-linear 3s linear infinite;
      mix-blend-mode: screen;
      pointer-events: none;
    `;
    overlay.appendChild(liquidGlass);

    // 4) A sweeping scanline beam
    const sweep = document.createElement('div');
    sweep.style.cssText = `
      position: absolute; top: 0; left: 0; width: 40%; height: 100%;
      background: linear-gradient(90deg, transparent, ${hexA(color1, 0.12)}, transparent);
      animation: nr-sweep 2.4s linear infinite;
    `;
    overlay.appendChild(sweep);

    // 5) Status badge
    const badge = document.createElement('div');
    badge.className = 'nr-badge-label';
    badge.textContent = label;
    badge.style.cssText = `
      position: absolute; top: 18px; left: 50%; transform: translateX(-50%);
      padding: 7px 16px; border-radius: 999px;
      font: 700 0.8rem/1 'Inter', system-ui, -apple-system, sans-serif;
      color: #fff; letter-spacing: 0.04em; white-space: nowrap;
      background: linear-gradient(135deg, ${color1}, ${color2});
      box-shadow: 0 6px 20px ${hexA(color1, 0.5)}, 0 0 24px ${hexA(color2, 0.5)};
      border: 1px solid rgba(255,255,255,0.35);
    `;
    overlay.appendChild(badge);

    (document.body || document.documentElement).appendChild(overlay);

    if (duration > 0) {
        setTimeout(() => hidePageGlow(), duration);
    }
}

/** Remove the page glow overlay. */
function hidePageGlow(immediate = false, overrideTaskGlow = false) {
    if (isTaskGlowActive && !overrideTaskGlow) {
        const existingOverlay = document.getElementById(NR_GLOW_ID);
        if (existingOverlay) {
            const badge = existingOverlay.querySelector('.nr-badge-label');
            if (badge) badge.textContent = '🤖 SamTools is Thinking...';
        }
        return;
    }

    const overlay = document.getElementById(NR_GLOW_ID);
    if (!overlay) return;
    if (immediate) {
        overlay.remove();
        return;
    }
    overlay.style.animation = 'nr-fade-out 0.3s ease forwards';
    setTimeout(() => overlay.remove(), 300);
}

/** Convert #rrggbb + alpha(0..1) into rgba(). Falls back gracefully. */
function hexA(hex, alpha) {
    const m = /^#?([0-9a-f]{6})$/i.exec(hex || '');
    if (!m) return `rgba(124,58,237,${alpha})`;
    const n = parseInt(m[1], 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
}
// ─── END PAGE GLOW VISUALIZER ──────────────────────────

// ─── Page Media Scanner (Images, Videos, Audio, OpenGraph, Media Links) ───
function scanPageMedia(limit = 60) {
    const items = [];
    const seen = new Set();
    const pushItem = (item) => {
        if (!item || !item.url) return;
        const u = String(item.url).trim();
        const low = u.toLowerCase();
        if (!u || low.startsWith('data:image/svg') || /\.svg(\?|$)/i.test(low) || seen.has(u)) return;
        seen.add(u);
        items.push({ ...item, url: u, isBlob: u.startsWith('blob:') });
    };

    const ogPairs = [
        ['meta[property="og:video:secure_url"], meta[property="og:video"], meta[property="og:video:url"]', 'video'],
        ['meta[property="og:image"], meta[name="twitter:image"]', 'image'],
        ['meta[property="og:audio"]', 'audio']
    ];
    for (const [sel, mt] of ogPairs) {
        document.querySelectorAll(sel).forEach(el => {
            const c = el.getAttribute('content');
            if (c) pushItem({ url: c, type: mt, source: 'meta' });
        });
    }

    document.querySelectorAll('video').forEach(v => {
        const src = v.currentSrc || v.src || '';
        if (src) pushItem({ url: src, type: 'video', source: 'dom_video', width: v.videoWidth || v.clientWidth || 0, height: v.videoHeight || v.clientHeight || 0 });
        if (v.poster) pushItem({ url: v.poster, type: 'image', source: 'video_poster' });
        v.querySelectorAll('source').forEach(s => { if (s.src) pushItem({ url: s.src, type: 'video', source: 'dom_source' }); });
    });

    document.querySelectorAll('audio').forEach(a => {
        const src = a.currentSrc || a.src || '';
        if (src) pushItem({ url: src, type: 'audio', source: 'dom_audio' });
        a.querySelectorAll('source').forEach(s => { if (s.src) pushItem({ url: s.src, type: 'audio', source: 'dom_source' }); });
    });

    document.querySelectorAll('img').forEach(img => {
        const w = img.naturalWidth || img.clientWidth || 0;
        const h = img.naturalHeight || img.clientHeight || 0;
        if (w > 0 && w < 80 && h > 0 && h < 80) return;
        let bestUrl = img.currentSrc || img.src || '';
        if (img.srcset) {
            const parts = img.srcset.split(',').map(p => p.trim().split(/\s+/));
            if (parts.length > 0) bestUrl = parts[parts.length - 1][0] || bestUrl;
        }
        if (bestUrl) {
            const clickEl = img.closest('a[href], button, [role="button"], [role="link"], [onclick]') || img;
            const cardEl = img.closest('ytd-rich-item-renderer, ytd-video-renderer, ytd-compact-video-renderer, ytd-grid-video-renderer, article, li');
            const titleEl = cardEl ? cardEl.querySelector('#video-title, h3, h2, [aria-label]') : null;
            const itemName = (
                img.alt ||
                (titleEl && (titleEl.textContent || titleEl.getAttribute('aria-label'))) ||
                clickEl.getAttribute('aria-label') ||
                clickEl.getAttribute('title') ||
                ''
            ).replace(/\s+/g, ' ').trim();
            let sel = '';
            try { sel = getCssSelector ? getCssSelector(clickEl) : ''; } catch (e) { }
            pushItem({
                url: bestUrl,
                link_url: (clickEl && clickEl.href) ? clickEl.href : '',
                name: itemName,
                type: 'image',
                source: 'dom_img',
                width: w,
                height: h,
                alt: itemName,
                selector: sel
            });
        }
    });

    const FILE_RE = /\.(mp4|mkv|mov|webm|m4v|mp3|wav|m4a|ogg|jpg|jpeg|png|webp|gif)(\?|$)/i;
    document.querySelectorAll('a[href]').forEach(a => {
        const href = a.href || '';
        if (!FILE_RE.test(href)) return;
        let mt = 'image';
        if (/\.(mp4|mkv|mov|webm|m4v)(\?|$)/i.test(href)) mt = 'video';
        else if (/\.(mp3|wav|m4a|ogg)(\?|$)/i.test(href)) mt = 'audio';
        const nm = (a.innerText || a.title || a.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 100);
        pushItem({ url: href, name: nm, type: mt, source: 'dom_link', alt: nm });
    });

    return items.slice(0, limit);
}

// ─── Message Router ───
chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
    // Ignore agent commands in iframes to prevent them from hijacking the active tab's context
    if (window !== window.top) return;

    console.log('[SamTools] Message received:', request.action || request.name || request.tool);

    const rawAction = request.action || request.tool || request.name || request.command || '';
    const actUpper = String(rawAction).toUpperCase().replace(/[^A-Z0-9]/g, '');

    if (actUpper === 'PING') {
        console.log('[SamTools] PING received, responding PONG');
        sendResponse({ status: 'PONG' });
    } else if (request.action === 'SET_TASK_GLOW') {
        const isActive = request.payload && request.payload.active;
        isTaskGlowActive = isActive;
        if (isActive) {
            showPageGlow('task', 0);
        } else {
            hidePageGlow(false, true); // Override the task glow guard
        }
        sendResponse({ status: 'SUCCESS' });
    } else if (request.action === 'ACTIVATE_SCANNER') {
        startScanner();
        sendResponse({ status: 'Scanner Activated' });
    } else if (request.action === 'SCAN_DOM_ELEMENTS') {
        try {
            console.log('[SamTools] Starting DOM scan...');
            showPageGlow('scan', 0); // glow ON while scanning
            let elements = scanDOMElements();
            const pageMedia = scanPageMedia();
            const filterTypes = request.payload?.types;
            const filterSelector = request.payload?.selector;
            if (filterTypes && typeof filterTypes === 'string') {
                const allowed = filterTypes.toLowerCase().split(',').map(s => s.trim()).filter(Boolean);
                if (allowed.length > 0) {
                    elements = elements.filter(el => {
                        const t = (el.type || '').toLowerCase();
                        return allowed.some(a => t.includes(a) || a.includes(t));
                    });
                }
            }
            if (filterSelector && typeof filterSelector === 'string') {
                elements = elements.filter(el => {
                    const domEl = elementRegistry.get(el.id);
                    try {
                        return (domEl && domEl.matches(filterSelector)) || (el.selector && el.selector.includes(filterSelector));
                    } catch (e) {
                        return el.selector && el.selector.includes(filterSelector);
                    }
                });
            }
            console.log('[SamTools] Scan complete, found', elements.length, 'elements,', pageMedia.length, 'media');
            hidePageGlow();
            sendResponse({ status: 'SUCCESS', elements: elements, media: pageMedia });
        } catch (error) {
            console.error('[SamTools] Scanner error:', error);
            hidePageGlow();
            sendResponse({ status: 'FAILED', error: error.message });
        }
        return true; // Keep message channel open
    } else if (request.action === 'TEST_ELEMENT') {
        showPageGlow('action', 0); // glow ON while performing action
        testElementById(
            request.payload?.elementId,
            request.payload?.actionType,
            request.payload?.testValue,
            request.payload?.selector,
            request.payload?.target
        )
            .then(result => { hidePageGlow(); sendResponse(result); })
            .catch(err => { hidePageGlow(); sendResponse({ status: 'FAILED', error: err.message }); });
        return true;
    } else if (request.action === 'EXECUTE_DOM_ACTION') {
        showPageGlow('action', 0); // glow ON while performing autonomous action
        const instruction = request.payload?.instruction || request.payload || request;
        executeDomAction(instruction)
            .then(result => { hidePageGlow(); sendResponse(result); })
            .catch(err => { hidePageGlow(); sendResponse({ status: 'FAILED', error: err.message }); });
        return true; // Keep message channel open for async response
    } else if (request.action === 'EXECUTE_COORDINATE_ACTION') {
        const { x, y, actionType, textValue } = request.payload;
        const targetElement = elementFromPointShadows(x, y);
        if (targetElement) {
            showPageGlow('action', 0); // glow ON while performing coordinate action
            (async () => {
                try {
                    await ensureElementHoverVisible(targetElement);
                    if (actionType.toLowerCase() === 'type') {
                        await simulateTyping(targetElement, textValue);
                    } else if (actionType.toLowerCase() === 'clear') {
                        await simulateClear(targetElement);
                    } else {
                        await simulateClick(targetElement);
                    }
                    hidePageGlow();
                    sendResponse({ status: 'SUCCESS' });
                } catch (err) {
                    hidePageGlow();
                    sendResponse({ status: 'FAILED', error: err.message });
                }
            })();
            return true; // Keep message channel open
        } else {
            sendResponse({ status: 'FAILED', error: 'No element found at coordinates.' });
        }
    } else if (request.action === 'GET_PAGE_CONTEXT') {
        const title = document.title;
        const metaDesc = document.querySelector('meta[name="description"]')?.content || '';

        // ── SINGLE SOURCE OF TRUTH: The Element Scanner ──
        // Feed the AI ONLY the exact same clean, deduplicated element list
        // that users see in the manual scanner panel. Nothing more.
        // This prevents the AI from confusing heading text with interactive elements.
        let elementsSummary = "";
        let elementCount = 0;
        try {
            const elements = scanDOMElements();
            if (elements.length > 0) {
                // Deduplicate elements by label+type to match what the panel shows
                const uniqueElementsMap = new Map();
                elements.forEach(el => {
                    const key = `${el.type}::${el.label.trim().toLowerCase()}`;
                    if (!uniqueElementsMap.has(key)) {
                        uniqueElementsMap.set(key, el);
                    } else {
                        const existing = uniqueElementsMap.get(key);
                        existing.isAmbiguous = true; // Mark as ambiguous since there are multiple identical elements

                        // Keep the one with the higher dedup score (just in case) but retain the ambiguous flag
                        if (dedupScore(el) > dedupScore(existing)) {
                            el.isAmbiguous = true;
                            uniqueElementsMap.set(key, el);
                        }
                    }
                });

                const uniqueElements = Array.from(uniqueElementsMap.values());

                // Expose the absolute winners of the deduplication battle to the AI engine
                // (Removed window.nrResolvedTargets as it overrides types and causes action conflicts)
                uniqueElements.forEach(el => {
                    // We rely on labelRegistry for execution resolution instead
                });
                elementCount = uniqueElements.length;

                // Format exactly like the panel UI shows: Type badge + Label + Description
                elementsSummary = uniqueElements.map(el => {
                    let line = `- [${el.type}] "${el.label}"`;
                    if (el.isAmbiguous) {
                        line += ` [AMBIGUOUS: Use LIVE_SCANNER]`;
                    }
                    if (el.type === 'textField' && el.value) {
                        let displayValue = el.value.length > 50 ? el.value.substring(0, 47) + '...' : el.value;
                        displayValue = displayValue.replace(/"/g, '\\"').replace(/\n/g, ' ');
                        line += ` [filled_value="${displayValue}"]`;
                    }
                    if (el.description) {
                        line += ` — ${el.description}`;
                    }
                    if (el.ariaLabel && el.ariaLabel !== el.label) {
                        line += ` (aria: ${el.ariaLabel})`;
                    }
                    return line;
                }).join('\n');

            } else {
                elementsSummary = "No interactive elements found.";
            }
        } catch (e) {
            elementsSummary = `Failed to scan elements: ${e.message}`;
        }

        let textSummary = "";
        let textCount = 0;
        try {
            const texts = scanPageText();
            // Filter to actual text blocks and headings, ignore buttons/inputs which are covered by the interactive scanner
            const readableTexts = texts.filter(t => t.type === 'text' || t.type === 'heading');

            // Limit to prevent massive payload bloat, though LLMs can handle a lot
            const limitedTexts = readableTexts.slice(0, 250);
            textCount = readableTexts.length;

            if (limitedTexts.length > 0) {
                textSummary = limitedTexts.map(t => `- [${t.type}] ${t.text}`).join('\n');
                if (textCount > 250) {
                    textSummary += `\n... (and ${textCount - 250} more text elements not shown)`;
                }
            } else {
                textSummary = "No readable text found on page.";
            }
        } catch (e) {
            textSummary = `Failed to scan text: ${e.message}`;
        }

        let mediaSummary = "";
        let mediaItems = [];
        try {
            mediaItems = scanPageMedia();
            if (mediaItems.length > 0) {
                const limitedMedia = mediaItems.slice(0, 40);
                mediaSummary = limitedMedia.map(m => {
                    const dim = (m.width && m.height) ? ` ${m.width}x${m.height}` : '';
                    const lbl = m.alt || m.title || '';
                    return `- [${m.type}${m.isBlob ? ':blob' : ''}${dim}] ${m.url}${lbl ? ` (${lbl.slice(0, 60)})` : ''}`;
                }).join('\n');
                if (mediaItems.length > 40) {
                    mediaSummary += `\n... (and ${mediaItems.length - 40} more media items; use grab_page_media for full list)`;
                }
            } else {
                mediaSummary = "No media items detected in DOM.";
            }
        } catch (e) {
            mediaSummary = `Failed to scan media: ${e.message}`;
        }

        // Build a clean, structured summary with element scanner, text scanner, and page media data.
        const summary = `
[PAGE INFO]
${metaDesc ? `Description: ${metaDesc}` : 'No description available.'}

[INTERACTIVE DOM ELEMENTS — ${elementCount} unique elements found]
IMPORTANT: These are the ONLY elements you can interact with. Use these EXACT labels as your DOM_ACTION targets.
${elementsSummary}

[PAGE TEXT CONTENT (Visible Viewport)]
IMPORTANT: Read this to understand the page content (e.g. emails, articles, data). This is ONLY the text currently visible on the screen. Scroll down to read more.
${textSummary}

[PAGE MEDIA (Images / Videos / Media Links) — ${mediaItems.length} items found]
${mediaSummary}
`.trim();

        sendResponse({
            url: window.location.href,
            domain: window.location.hostname,
            title: title,
            summary: summary,
            media: mediaItems
        });
    } else if (request.action === 'SCAN_PAGE_TEXT') {
        try {
            console.log('[SamTools] Starting DOM text scan...');
            showPageGlow('scan', 0); // glow ON while text-scanning
            const texts = scanPageText();
            console.log('[SamTools] Text scan complete, found', texts.length, 'text items');
            hidePageGlow();
            sendResponse({ status: 'SUCCESS', texts: texts });
        } catch (error) {
            console.error('[SamTools] Text Scanner error:', error);
            hidePageGlow();
            sendResponse({ status: 'FAILED', error: error.message });
        }
        return true;
    } else if (request.action === 'HIGHLIGHT_TEXT_ELEMENT') {
        try {
            const result = highlightTextElementById(request.payload.elementId);
            sendResponse(result);
        } catch (error) {
            sendResponse({ status: 'FAILED', error: error.message });
        }
        return true;
    } else if (request.action === 'GET_VIEWPORT_SIZE') {
        sendResponse({
            width: window.innerWidth,
            height: window.innerHeight
        });
        return true;
    } else if (request.action === 'HIGHLIGHT_COORDINATE') {
        try {
            const { x, y } = request.payload;
            const targetElement = elementFromPointShadows(x, y);
            const target = elementFromPointShadows(x, y);
            if (target) {
                highlightElement(target, '#4f46e5');
                sendResponse({ status: 'SUCCESS' });
            } else {
                sendResponse({ status: 'FAILED', error: 'No element found at coordinate' });
            }
        } catch (error) {
            sendResponse({ status: 'FAILED', error: error.message });
        }
        return true;
    } else if (request.action === 'SIMULATE_KEY') {
        const key = request.payload?.key || 'Enter';
        const doc = document.activeElement?.contentDocument || document;
        const target = doc.activeElement || document.activeElement || document.body;
        showPageGlow('action', 900); // brief action glow flash
        const keyMap = {
            Enter: { code: 'Enter', keyCode: 13 },
            Tab: { code: 'Tab', keyCode: 9 },
            Escape: { code: 'Escape', keyCode: 27 },
            Backspace: { code: 'Backspace', keyCode: 8 },
            ArrowDown: { code: 'ArrowDown', keyCode: 40 },
            ArrowUp: { code: 'ArrowUp', keyCode: 38 },
            ' ': { code: 'Space', keyCode: 32 }
        };
        const mapped = keyMap[key] || { code: key.length === 1 ? `Key${key.toUpperCase()}` : key, keyCode: key.charCodeAt(0) };
        const eventProps = {
            key: key,
            code: mapped.code,
            keyCode: mapped.keyCode,
            which: mapped.keyCode,
            bubbles: true,
            cancelable: true,
            composed: true
        };
        target.dispatchEvent(new KeyboardEvent('keydown', eventProps));
        target.dispatchEvent(new KeyboardEvent('keypress', eventProps));
        target.dispatchEvent(new KeyboardEvent('keyup', eventProps));

        // Only click focused buttons/links/checkboxes/radios (never text inputs/contenteditable)
        const tag = target.tagName ? target.tagName.toLowerCase() : '';
        const role = target.getAttribute ? (target.getAttribute('role') || '').toLowerCase() : '';
        const isButtonLike = tag === 'button' || tag === 'a' || role === 'button' || role === 'link' ||
            (tag === 'input' && ['button', 'submit', 'reset', 'checkbox', 'radio'].includes(target.type));
        if ((key === 'Enter' || key === ' ') && isButtonLike && typeof target.click === 'function') {
            target.click();
        }

        sendResponse({ status: 'SUCCESS' });
        return true;
    } else if (actUpper === 'GETINSPECTELEMENT' || actUpper === 'INSPECTELEMENT') {
        showPageGlow('scan', 400);
        Promise.resolve(inspectPageElements(request.payload))
            .then(inspectedData => {
                hidePageGlow();
                sendResponse(inspectedData);
            })
            .catch(error => {
                hidePageGlow();
                sendResponse({ status: 'FAILED', error: error.message });
            });
        return true;
    } else if (actUpper === 'STARTBROWSERRECORDING' || actUpper === 'STARTRECORDING') {
        try {
            startBrowserRecording();
            sendResponse({ status: 'SUCCESS', remark: 'success' });
        } catch (error) {
            sendResponse({ status: 'FAILED', error: error.message });
        }
        return true;
    } else if (actUpper === 'STOPBROWSERRECORDING' || actUpper === 'STOPRECORDING') {
        try {
            const result = stopBrowserRecording();
            sendResponse({ status: 'SUCCESS', remark: 'success', ...result });
        } catch (error) {
            sendResponse({ status: 'FAILED', error: error.message });
        }
        return true;
    }
});

// ═══════════════════════════════════════════════════════════
//  SELF-CORRECTING DOM ACTION ENGINE
// ═══════════════════════════════════════════════════════════

async function executeDomAction(instructionInput) {
    try {
        if (!instructionInput) {
            return { status: 'FAILED', error: 'No instruction provided to executeDomAction' };
        }

        const instruction = typeof instructionInput === 'string' ? JSON.parse(instructionInput) : instructionInput;
        let targetName = instruction.target || instruction.targetName || instruction.element;
        const rawAction = (instruction.action || 'click').toLowerCase().trim();
        const actionType = rawAction === 'fill' ? 'type' : rawAction;
        const textValue = instruction.value !== undefined && instruction.value !== null
            ? String(instruction.value)
            : (instruction.text !== undefined && instruction.text !== null ? String(instruction.text) : '');

        // Strip "[Hover Reveal]" prefix if present
        if (targetName && targetName.toLowerCase().startsWith('[hover reveal]')) {
            targetName = targetName.substring('[hover reveal]'.length).trim();
        }

        if (actionType.toLowerCase() === 'wait_for') {
            console.log(`[SamTools] Waiting for element: "${targetName}"...`);
            const found = await new Promise(resolve => {
                let attempts = 0;
                const interval = setInterval(() => {
                    attempts++;
                    // Use text-based scanning to find the element
                    let el = findRobustElement(targetName);
                    if (el) {
                        clearInterval(interval);
                        resolve(true);
                    } else if (attempts >= 15) { // 15 seconds timeout
                        clearInterval(interval);
                        resolve(false);
                    }
                }, 1000);
            });
            if (found) {
                return { status: 'SUCCESS', result: `Element "${targetName}" is now visible.` };
            } else {
                return { status: 'FAILED', error: `Timeout: Element "${targetName}" did not appear after 15 seconds.` };
            }
        }

        // Save pre-action URL for self-correction
        preActionUrl = window.location.href;

        // ── Strategy A: Use LIVE element scanner mapping ──
        const domainMap = {};

        // Populate from live scan
        try {
            const liveElements = scanDOMElements();
            for (const el of liveElements) {
                if (el.label && el.selector) {
                    domainMap[el.label] = { selector: el.selector, type: el.type };
                }
            }
        } catch (e) {
            console.error('[SamTools] Live scan in executeDomAction failed:', e);
        }

        // ── Strategy A: Semantic resolution via live label registry (with visibility + action disambiguation) ──
        const isDomVisible = (el) => {
            if (!el) return false;
            try {
                const win = (el.ownerDocument && el.ownerDocument.defaultView) || window;
                const style = win.getComputedStyle(el);
                if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
                const rect = el.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0;
            } catch (e) {
                return false;
            }
        };
        const isWritableControl = (el) => {
            if (!el) return false;
            const tag = el.tagName.toLowerCase();
            if (tag === 'textarea' || tag === 'select') return !el.readOnly && !el.disabled;
            if (tag === 'input') {
                return !['hidden', 'button', 'submit', 'reset', 'image', 'checkbox', 'radio'].includes(el.type) && !el.readOnly && !el.disabled;
            }
            return el.isContentEditable || el.getAttribute('contenteditable') === 'true' || el.getAttribute('role') === 'textbox' || el.getAttribute('role') === 'searchbox';
        };

        let targetElement = null;
        let targetElements = labelRegistry.get(targetName.toLowerCase().trim());

        if (targetElements && targetElements.length > 0) {
            if (targetElements.length === 1) {
                targetElement = targetElements[0];
            } else {
                const action = actionType.toLowerCase();
                const isTypingAction = action === 'type' || action === 'clear';
                if (isTypingAction) {
                    targetElement =
                        targetElements.find(el => isDomVisible(el) && isWritableControl(el)) ||
                        targetElements.find(el => isWritableControl(el)) ||
                        targetElements.find(el => isDomVisible(el)) ||
                        targetElements[0];
                } else {
                    targetElement =
                        targetElements.find(el => isDomVisible(el) && !isWritableControl(el)) ||
                        targetElements.find(el => isDomVisible(el)) ||
                        targetElements[0];
                }
                console.log(`[SamTools] Disambiguated "${targetName}" for action "${action}". Selected tag: ${targetElement.tagName}`);
            }
        }

        // Try exact match first, then case-insensitive search
        let registryEntry = domainMap[targetName];
        if (!registryEntry) {
            // Case-insensitive fallback lookup across all keys
            const lowerTarget = targetName.toLowerCase().trim();
            for (const [key, val] of Object.entries(domainMap)) {
                if (key.toLowerCase().trim() === lowerTarget) {
                    registryEntry = val;
                    break;
                }
            }
        }

        if (!targetElement && registryEntry?.selector) {
            const candidateElement = querySelectorShadows(registryEntry.selector);
            if (candidateElement) {
                const rect = candidateElement.getBoundingClientRect();
                // Only validate that the element is present on the page (visible or near-visible)
                if (rect.width > 0 || rect.height > 0 || candidateElement.offsetParent !== null) {
                    targetElement = candidateElement;
                    console.log(`[SamTools] Strategy A: Found "${targetName}" via registry selector: ${registryEntry.selector}`);
                } else {
                    console.log(`[SamTools] Strategy A: Selector found but element is hidden: ${registryEntry.selector}`);
                }
            }
        }

        // ── Strategy A.5: Direct CSS / XPath / Shadow-piercing / Playwright prefix resolution ──
        if (!targetElement && targetName) {
            targetElement = resolveTargetSelector(targetName, actionType);
        }

        // ── Strategy B: Semantic text fallback (leaf-node + action priority) ──
        if (!targetElement) {
            targetElement = findRobustElement(targetName, actionType);
        }

        // ── Strategy C: Vision AI Fallback ──
        if (!targetElement) {
            return {
                status: 'VISION_FALLBACK_REQUIRED',
                error: `Element "${targetName}" not found on page.`,
                target: targetName,
                action: actionType,
                value: textValue
            };
        }

        // ── Execute the action ──
        await ensureElementHoverVisible(targetElement);
        highlightTargetElement(targetElement);

        if (actionType.toLowerCase() === 'type') {
            const typeResult = await simulateTyping(targetElement, textValue);
            if (typeResult && typeResult.status === 'FAILED') {
                return typeResult;
            }
        } else if (actionType.toLowerCase() === 'clear') {
            await simulateClear(targetElement);
        } else if (actionType.toLowerCase() === 'hover') {
            const hoverWin = (targetElement.ownerDocument && targetElement.ownerDocument.defaultView) || window;
            const rect = targetElement.getBoundingClientRect();
            const opts = { view: hoverWin, bubbles: true, cancelable: true, composed: true, clientX: rect.left + rect.width / 2, clientY: rect.top + rect.height / 2 };
            ['pointerover', 'mouseover', 'mouseenter', 'pointermove', 'mousemove'].forEach(ev => {
                targetElement.dispatchEvent(ev.startsWith('pointer') ? new PointerEvent(ev, opts) : new MouseEvent(ev, opts));
            });
        } else if (actionType.toLowerCase() === 'press_key') {
            const key = textValue;
            targetElement.focus();
            const eventProps = {
                key: key,
                code: key === ' ' ? 'Space' : key,
                bubbles: true,
                cancelable: true,
                composed: true
            };
            targetElement.dispatchEvent(new KeyboardEvent('keydown', eventProps));
            targetElement.dispatchEvent(new KeyboardEvent('keypress', eventProps));
            targetElement.dispatchEvent(new KeyboardEvent('keyup', eventProps));

            if ((key === 'Enter' || key === ' ') && typeof targetElement.click === 'function') {
                targetElement.click();
            }
        } else {
            if (!instruction.useSyntheticOnly) {
                targetElement.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
                await new Promise(r => setTimeout(r, 60));
                const rect = targetElement.getBoundingClientRect();
                if (rect.width > 0 && rect.height > 0) {
                    const cx = rect.left + rect.width / 2;
                    const cy = rect.top + rect.height / 2;
                    if (cx >= 0 && cy >= 0 && cx <= window.innerWidth && cy <= window.innerHeight) {
                        return { status: 'NEEDS_TRUSTED_CLICK', x: cx, y: cy, tagName: targetElement.tagName };
                    }
                }
            }
            await simulateClick(targetElement);
        }

        // ── Self-Correction Check (after a brief delay for page reactions) ──
        setTimeout(() => {
            verifySelfCorrection(targetName);
        }, 1500);

        return { status: 'SUCCESS' };

    } catch (error) {
        console.error("SamTools Execution Error:", error);
        return { status: 'FAILED', error: error.message };
    }
}

// ─── Self-Correction: Detect wrong-page navigations ───
function verifySelfCorrection(elementLabel) {
    const currentUrl = window.location.href;

    // If the URL changed to a completely different domain, we probably clicked wrong
    try {
        const preDomain = new URL(preActionUrl).hostname;
        const curDomain = new URL(currentUrl).hostname;

        if (preDomain !== curDomain) {
            // Navigate back immediately
            window.history.back();

            // Report back to background for memory invalidation
            chrome.runtime.sendMessage({
                action: 'DOM_ACTION_RESULT',
                payload: {
                    status: 'WRONG_NAVIGATION',
                    domain: preDomain,
                    elementLabel: elementLabel,
                    wrongUrl: currentUrl
                }
            });
        }
    } catch (e) { /* ignore parse errors */ }
}

// ═══════════════════════════════════════════════════════════
//  REACT-SAFE INTERACTION HELPERS
// ═══════════════════════════════════════════════════════════

function normalizeTypingInput(raw) {
    if (raw === undefined || raw === null) return '';
    let str = String(raw);
    // Convert literal \r\n, \r, and \n into actual Enter/newlines
    str = str.replace(/\\r\\n|\\r|\\n/g, '\n');
    // Convert literal \t into spaces (4 spaces per tab)
    str = str.replace(/\\t/g, '    ');
    // Convert actual tabs into spaces
    str = str.replace(/\t/g, '    ');
    // Normalize any carriage returns
    str = str.replace(/\r\n|\r/g, '\n');
    return str;
}

async function simulateTyping(element, text) {
    text = normalizeTypingInput(text);
    element.scrollIntoView({ behavior: 'smooth', block: 'center' });

    // Check if the initial element is a custom dropdown trigger (and strictly NOT a text editor)
    const isDropdownTrigger = element.matches('select, [role="combobox"], [role="listbox"], [aria-haspopup="listbox"], [aria-haspopup="menu"], .dropdown, [aria-expanded], .ember-power-select-trigger, .ember-basic-dropdown-trigger, [class*="power-select-trigger"], [data-ebd-id]') && !element.isContentEditable && element.getAttribute('role') !== 'textbox';

    // 1. Click to activate (only if it's not a custom dropdown, which will be opened at the exact right moment inside the dropdown block below)
    if (!isDropdownTrigger) {
        try {
            await simulateClick(element);
        } catch (e) { }

    }
    element.focus();
    element.dispatchEvent(new FocusEvent('focus', { bubbles: true }));
    element.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));

    // Wait a short duration (50ms) to allow dynamic client-side SPA swaps (e.g. click-to-edit fields)
    await new Promise(resolve => setTimeout(resolve, 50));

    // If the active element changed to another text input/textarea during the click, target that instead
    let target = element;
    const initDoc = element.ownerDocument || document;
    const initWin = initDoc.defaultView || window;
    const activeEl = initDoc.activeElement;
    if (activeEl &&
        activeEl !== initDoc.body &&
        activeEl !== initDoc.documentElement &&
        (activeEl.tagName === 'INPUT' ||
            activeEl.tagName === 'TEXTAREA' ||
            (activeEl.isContentEditable && activeEl.getAttribute('contenteditable') !== 'false') ||
            initWin.getComputedStyle(activeEl).cursor === 'text')) {
        target = activeEl;
    }

    // If target is a non-writable wrapper container (e.g. <div> or <label>), check for a nested writable input
    if (target.tagName !== 'INPUT' && target.tagName !== 'TEXTAREA' && target.tagName !== 'SELECT' && !target.isContentEditable) {
        const innerWritable = target.querySelector('input:not([type="hidden"]):not([type="button"]):not([type="submit"]), textarea, [contenteditable]:not([contenteditable="false"]), [role="textbox"]');
        if (innerWritable) {
            target = innerWritable;
            try { target.focus(); } catch (e) { }
        }
    }

    const doc = target.ownerDocument || document;
    const win = doc.defaultView || window;

    // Custom non-select dropdowns (like Ember Power Select, role="combobox", etc.)
    // Only treat it as a dropdown if it's NOT a standard writable input/textarea
    const isStandardInput = (target.tagName === 'INPUT' && !target.readOnly) || target.tagName === 'TEXTAREA';
    const isCustomDropdown = target.matches('select, [role="combobox"], [role="listbox"], [aria-haspopup="listbox"], [aria-haspopup="menu"], .dropdown, [aria-expanded], .ember-power-select-trigger, .ember-basic-dropdown-trigger, [class*="power-select-trigger"], [data-ebd-id]') && !target.isContentEditable && target.getAttribute('role') !== 'textbox' && !isStandardInput;
    if (isCustomDropdown && target.tagName !== 'SELECT') {
        // Only aria-expanded="true" is a reliable indicator that the dropdown panel is actually open.
        // Class names like "ember-power-select-trigger--active" contain "active" but just mean focused, NOT expanded.
        const isAlreadyExpanded = target.getAttribute('aria-expanded') === 'true';

        // Click the trigger to open the dropdown panel
        if (!isAlreadyExpanded) {
            try {
                await simulateClick(target);
            } catch (e) { }

            // Wait for the dynamic portal/dropdown menu to render in the DOM
            await new Promise(resolve => setTimeout(resolve, 200));
        }

        // Resolve the portal container for this specific trigger using aria-owns / data-ebd-id
        let portalContainer = null;
        const ariaOwns = target.getAttribute('aria-owns') || element.getAttribute('aria-owns');
        if (ariaOwns) {
            portalContainer = document.getElementById(ariaOwns);
        }
        if (!portalContainer) {
            const ebdId = target.getAttribute('data-ebd-id') || element.getAttribute('data-ebd-id');
            if (ebdId) {
                const contentId = ebdId.replace('-trigger', '');
                portalContainer = document.getElementById('ember-basic-dropdown-content-' + contentId);
            }
        }
        // Fallback: find any visible dropdown content container
        if (!portalContainer) {
            const portals = Array.from(document.querySelectorAll('.ember-basic-dropdown-content, .dropdown-menu, [role="listbox"], .ember-power-select-dropdown'));
            portalContainer = portals.find(p => isElementVisible(p)) || null;
        }

        // Search for option elements inside the portal container and the entire document
        const optionSelectors = [
            '.ember-power-select-option',
            '[role="option"]',
            '.dropdown-item',
            '.select-option',
            '[class*="option"]',
            'li'
        ];

        // Search in portal first, then globally
        const searchRoots = portalContainer ? [portalContainer, document.body] : [document.body];
        let foundOption = null;
        for (const root of searchRoots) {
            if (foundOption) break;
            const allElements = getAllElements(root);
            for (const selector of optionSelectors) {
                const options = allElements.filter(el => {
                    try {
                        return el.matches(selector);
                    } catch (e) {
                        return false;
                    }
                });
                foundOption = options.find(opt => {
                    const acc = getAccessibleProperties(opt);
                    const accName = (acc && acc.name ? acc.name : '').trim().toLowerCase();
                    const optText = (opt.textContent || opt.innerText || '').trim().toLowerCase();
                    const optVal = (opt.value || opt.getAttribute('value') || '').trim().toLowerCase();
                    const targetText = text.toLowerCase();

                    return accName.includes(targetText) || optText.includes(targetText) || optVal === targetText;
                });
                if (foundOption) break;
            }
        }

        if (foundOption) {
            try {
                await simulateClick(foundOption);
            } catch (e) { }

            return;
        }

        // Locate search input: check trigger, then portal, then globally
        let searchInput = null;
        if (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.hasAttribute('contenteditable')) {
            searchInput = target;
        } else {
            // A. Check for search input inside the trigger element itself
            const innerInputs = Array.from(target.querySelectorAll('input, [role="searchbox"], [role="textbox"]')).filter(isElementVisible);
            if (innerInputs.length > 0) {
                searchInput = innerInputs[0];
            }

            // B. Check inside the resolved portal container
            if (!searchInput && portalContainer) {
                const portalInputs = Array.from(portalContainer.querySelectorAll('input, [role="searchbox"], [role="textbox"], .ember-power-select-search-input')).filter(isElementVisible);
                if (portalInputs.length > 0) {
                    searchInput = portalInputs[0];
                }
            }

            // C. Find input inside any visible dropdown container
            if (!searchInput) {
                const activePortals = Array.from(document.querySelectorAll('.ember-basic-dropdown-content, .dropdown-menu, [role="listbox"], .ember-power-select-options, .ember-power-select-dropdown'));
                for (const portal of activePortals) {
                    if (isElementVisible(portal)) {
                        const inputs = Array.from(portal.querySelectorAll('input, [role="searchbox"], [role="textbox"], .ember-power-select-search-input')).filter(isElementVisible);
                        if (inputs.length > 0) {
                            searchInput = inputs[0];
                            break;
                        }
                    }
                }
            }

            // D. Search globally using specific selectors
            if (!searchInput) {
                const searchInputSelectors = [
                    '.ember-power-select-search-input',
                    '.ember-power-select-search input',
                    'input[type="search"]',
                    '.dropdown-menu input'
                ];
                for (const selector of searchInputSelectors) {
                    const inputs = Array.from(document.querySelectorAll(selector)).filter(isElementVisible);
                    if (inputs.length > 0) {
                        searchInput = inputs[0];
                        break;
                    }
                }
            }

            // E. If activeElement changed to an input after the click, use it
            if (!searchInput && document.activeElement &&
                (document.activeElement.tagName === 'INPUT' || document.activeElement.tagName === 'TEXTAREA') &&
                document.activeElement !== document.body) {
                searchInput = document.activeElement;
            }
        }

        if (searchInput) {
            searchInput.focus();
            searchInput.dispatchEvent(new FocusEvent('focus', { bubbles: true }));
            searchInput.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));

            // Clear existing value
            const nativeInputSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
            const nativeTextAreaSetter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value")?.set;

            if (searchInput.tagName === 'TEXTAREA') {
                if (nativeTextAreaSetter) nativeTextAreaSetter.call(searchInput, '');
                else searchInput.value = '';
            } else if (searchInput.tagName === 'INPUT') {
                if (nativeInputSetter) nativeInputSetter.call(searchInput, '');
                else searchInput.value = '';
            } else {
                searchInput.value = '';
            }
            searchInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));

            // Type the text character by character (human-like)
            for (let char of text) {
                let keyCode = 'Key' + char.toUpperCase();
                if (char === ' ') keyCode = 'Space';
                else if (char >= '0' && char <= '9') keyCode = 'Digit' + char;
                else if (!/^[A-Z]$/i.test(char)) keyCode = '';

                const keyOpts = { key: char, code: keyCode, keyCode: char.charCodeAt(0), which: char.charCodeAt(0), bubbles: true, composed: true, cancelable: true };
                searchInput.dispatchEvent(new KeyboardEvent('keydown', keyOpts));
                searchInput.dispatchEvent(new KeyboardEvent('keypress', keyOpts));

                let oldVal = searchInput.value || '';
                if (searchInput.isContentEditable) {
                    try {
                        searchInput.focus();
                        const ok = document.execCommand('insertText', false, char);
                        if (!ok) {
                            searchInput.innerText = (searchInput.innerText || '') + char;
                        }
                    } catch (e) {
                        searchInput.innerText = (searchInput.innerText || '') + char;
                    }
                } else if (searchInput.tagName === 'TEXTAREA' && nativeTextAreaSetter) {
                    nativeTextAreaSetter.call(searchInput, oldVal + char);
                } else if (searchInput.tagName === 'INPUT' && nativeInputSetter) {
                    nativeInputSetter.call(searchInput, oldVal + char);
                } else {
                    searchInput.value = oldVal + char;
                }
                try { const tracker = searchInput._valueTracker; if (tracker) tracker.setValue(oldVal); } catch (e) { }


                try {
                    searchInput.dispatchEvent(new InputEvent('input', {
                        inputType: 'insertText',
                        data: char,
                        bubbles: true,
                        composed: true,
                        cancelable: false
                    }));
                } catch (e) {
                    searchInput.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
                }
                searchInput.dispatchEvent(new KeyboardEvent('keyup', keyOpts));

                // Human-like random delay between keystrokes (30-80ms)
                const humanDelay = 30 + Math.floor(Math.random() * 50);
                await new Promise(resolve => setTimeout(resolve, humanDelay));
            }

            // After typing, wait a moment for the dropdown results to filter, then press Enter to select the best match instantly.
            await new Promise(resolve => setTimeout(resolve, 200));
            const enterOpts = { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, composed: true, cancelable: true };
            searchInput.dispatchEvent(new KeyboardEvent('keydown', enterOpts));
            searchInput.dispatchEvent(new KeyboardEvent('keypress', enterOpts));
            searchInput.dispatchEvent(new KeyboardEvent('keyup', enterOpts));

            return;
        }

        // Final fallback: fail cleanly instead of mutating innerText and pretending SUCCESS
        return {
            status: 'FAILED',
            error: `Custom dropdown "${target.tagName.toLowerCase()}" had no matching option or search input for "${text}".`
        };
    }

    // Dropdown handling (standard SELECT tags)
    if (target.tagName === 'SELECT') {
        let found = false;
        for (let i = 0; i < target.options.length; i++) {
            if (target.options[i].text.toLowerCase().includes(text.toLowerCase()) ||
                target.options[i].value.toLowerCase().includes(text.toLowerCase())) {
                target.selectedIndex = i;
                found = true;
                break;
            }
        }
        if (!found && target.options.length > 0) {
            target.value = text;
        }
        target.dispatchEvent(new Event('change', { bubbles: true, composed: true }));
        target.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        return { status: 'SUCCESS' };
    }

    // Read-only / non-editable guard
    if (target.readOnly || target.getAttribute('contenteditable') === 'false') {
        return {
            status: 'FAILED',
            error: `Target element <${target.tagName.toLowerCase()}> is read-only or has contenteditable="false".`
        };
    }

    const isWritableTarget =
        target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.isContentEditable ||
        typeof target.value === 'string';

    if (!isWritableTarget) {
        return {
            status: 'FAILED',
            error: `Resolved element <${target.tagName.toLowerCase()}> is not a writable text field.`
        };
    }

    // React/Ember robust setters (use target's window prototypes for same-origin iframe support)
    const nativeInputSetter = Object.getOwnPropertyDescriptor(win.HTMLInputElement.prototype, "value")?.set;
    const nativeTextAreaSetter = Object.getOwnPropertyDescriptor(win.HTMLTextAreaElement.prototype, "value")?.set;

    // Clear value
    if (target.tagName === 'TEXTAREA') {
        if (nativeTextAreaSetter) nativeTextAreaSetter.call(target, '');
        else target.value = '';
    } else if (target.tagName === 'INPUT') {
        if (nativeInputSetter) nativeInputSetter.call(target, '');
        else target.value = '';
    } else if (target.isContentEditable) {
        // Do NOT clear innerHTML for content editable fields.
        // These are often tokenized inputs (like email 'To' fields).
        // Clearing innerHTML deletes the pre-existing chips.
    } else if (typeof target.value === 'string') {
        target.value = '';
    } else {
        // Leave innerText alone for similar reasons
    }

    // Character-by-character simulated typing (human-like cadence)
    for (let char of text) {
        // Correctly calculate standard KeyboardEvent.code property
        let keyCode = 'Key' + char.toUpperCase();
        if (char === ' ') {
            keyCode = 'Space';
        } else if (char >= '0' && char <= '9') {
            keyCode = 'Digit' + char;
        } else if (char === '\n' || char === '\r') {
            keyCode = 'Enter';
        } else if (char === '.') {
            keyCode = 'Period';
        } else if (char === ',') {
            keyCode = 'Comma';
        } else if (char === '!') {
            keyCode = 'Digit1';
        } else if (char === '?') {
            keyCode = 'Slash';
        } else if (char === '-') {
            keyCode = 'Minus';
        } else if (char === '_') {
            keyCode = 'Minus';
        } else if (char === '@') {
            keyCode = 'Digit2';
        } else if (char === ';') {
            keyCode = 'Semicolon';
        } else if (char === ':') {
            keyCode = 'Semicolon';
        } else if (char === '/') {
            keyCode = 'Slash';
        } else if (!/^[A-Z]$/i.test(char)) {
            keyCode = '';
        }

        const keyEventOpts = {
            key: char,
            code: keyCode,
            keyCode: char.charCodeAt(0),
            which: char.charCodeAt(0),
            bubbles: true,
            composed: true,
            cancelable: true
        };

        // Dispatch keydown
        target.dispatchEvent(new KeyboardEvent('keydown', keyEventOpts));

        // Dispatch keypress
        target.dispatchEvent(new KeyboardEvent('keypress', keyEventOpts));

        // Insert the character using the method that best matches the element type
        let oldValue = target.value || '';
        if (target.isContentEditable) {
            // For contenteditable elements (Gmail Body/To, Freshdesk fields, rich editors):
            // Use target's ownerDocument/defaultView so same-origin iframes also work
            try {
                target.focus();

                const sel = win.getSelection();
                if (sel && (sel.rangeCount === 0 || !target.contains(sel.anchorNode))) {
                    const range = doc.createRange();
                    range.selectNodeContents(target);
                    range.collapse(false); // Move cursor to the end
                    sel.removeAllRanges();
                    sel.addRange(range);
                }

                let inserted = false;
                if (char === '\n') {
                    inserted = doc.execCommand('insertLineBreak', false, null) || doc.execCommand('insertText', false, '\n');
                } else {
                    inserted = doc.execCommand('insertText', false, char);
                }
                if (!inserted) {
                    const textNode = doc.createTextNode(char);
                    if (sel && sel.rangeCount > 0) {
                        const range = sel.getRangeAt(0);
                        range.deleteContents();
                        range.insertNode(textNode);
                        range.setStartAfter(textNode);
                        range.setEndAfter(textNode);
                        sel.removeAllRanges();
                        sel.addRange(range);
                    } else {
                        target.appendChild(textNode);
                    }
                    target.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
                }
            } catch (execErr) {
                target.innerText = (target.innerText || '') + char;
            }
        } else if (target.tagName === 'TEXTAREA' && nativeTextAreaSetter) {
            nativeTextAreaSetter.call(target, oldValue + char);
        } else if (target.tagName === 'INPUT' && nativeInputSetter) {
            nativeInputSetter.call(target, oldValue + char);
        } else if (typeof target.value === 'string') {
            target.value = oldValue + char;
        } else {
            return {
                status: 'FAILED',
                error: `Element <${target.tagName.toLowerCase()}> does not support text insertion.`
            };
        }

        // Notify React's internal value tracker so it detects the change
        try {
            const tracker = target._valueTracker;
            if (tracker) {
                tracker.setValue(oldValue);
            }
        } catch (e) { }


        // Dispatch InputEvent with insertText type (critical for modern frameworks)
        try {
            target.dispatchEvent(new InputEvent('input', {
                inputType: 'insertText',
                data: char,
                bubbles: true,
                composed: true,
                cancelable: false
            }));
        } catch (e) {
            // Fallback for older browsers
            target.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        }

        // Dispatch keyup
        target.dispatchEvent(new KeyboardEvent('keyup', keyEventOpts));

        // Adaptive cadence: human-like for short inputs, fast for long emails so we never hit bridge timeouts
        let humanDelay = 0;
        if (text.length <= 60) {
            humanDelay = 20 + Math.floor(Math.random() * 25);
        } else if (text.length <= 200) {
            humanDelay = 6 + Math.floor(Math.random() * 8);
        } else {
            humanDelay = 1;
        }
        if (humanDelay > 0) {
            await new Promise(resolve => setTimeout(resolve, humanDelay));
        }
    }

    // Dispatch change event
    target.dispatchEvent(new Event('change', { bubbles: true, composed: true }));

    // Determine if this field is a search/autocomplete/dropdown input.
    // For such fields, we must NOT blur — doing so closes the dropdown before results can be selected.
    const isSearchOrAutocomplete = (
        target.getAttribute('role') === 'combobox' ||
        target.getAttribute('role') === 'searchbox' ||
        target.getAttribute('aria-autocomplete') ||
        target.getAttribute('aria-haspopup') ||
        target.getAttribute('aria-expanded') === 'true' ||
        target.hasAttribute('list') ||
        target.type === 'search' ||
        target.isContentEditable ||
        (target.className || '').toString().toLowerCase().match(/search|autocomplete|combobox|typeahead|token|tag|chip|recipient/) ||
        (target.parentElement && (target.parentElement.className || '').toString().toLowerCase().match(/search|autocomplete|combobox|typeahead|token|tag|chip|recipient/))
    );

    if (!isSearchOrAutocomplete) {
        // Blur / commit without pressing Enter (pressing Enter prematurely submits multi-field forms)
        target.blur();
        target.dispatchEvent(new FocusEvent('blur', { bubbles: true }));
        target.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
    }

    // Post-typing verification so we never falsely report SUCCESS when nothing was written
    if (text.trim().length > 0) {
        const finalText = (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA')
            ? (target.value || '')
            : (target.innerText || target.textContent || '');
        if (!finalText || finalText.trim().length === 0) {
            return {
                status: 'FAILED',
                error: `Typed into <${target.tagName.toLowerCase()}> but field value remained empty.`
            };
        }
    }
    return { status: 'SUCCESS' };
}

async function simulateClear(element) {
    element.scrollIntoView({ behavior: 'smooth', block: 'center' });
    element.focus();
    element.dispatchEvent(new FocusEvent('focus', { bubbles: true }));
    element.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));

    await new Promise(resolve => setTimeout(resolve, 50));

    let target = element;
    if (document.activeElement &&
        document.activeElement !== document.body &&
        document.activeElement !== document.documentElement &&
        (document.activeElement.tagName === 'INPUT' ||
            document.activeElement.tagName === 'TEXTAREA' ||
            document.activeElement.hasAttribute('contenteditable') ||
            window.getComputedStyle(document.activeElement).cursor === 'text')) {
        target = document.activeElement;
    }

    if (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA') {
        const nativeInputValueSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set ||
            Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
        if (nativeInputValueSetter) {
            nativeInputValueSetter.call(target, '');
        } else {
            target.value = '';
        }
    } else {
        target.innerText = '';
    }

    target.dispatchEvent(new Event('input', { bubbles: true }));
    target.dispatchEvent(new Event('change', { bubbles: true }));

    // Simulate backspace keys just to trigger listeners in React/Vue
    target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Backspace', code: 'Backspace', bubbles: true }));
    target.dispatchEvent(new KeyboardEvent('keyup', { key: 'Backspace', code: 'Backspace', bubbles: true }));
}

async function simulateClick(element) {
    element.scrollIntoView({ behavior: 'smooth', block: 'center' });
    element.focus();

    // Resolve the best target descendant (e.g. custom dropdowns), but keep native buttons/links/inputs intact
    // and never target decorative Material ripple/focus spans.
    let target = element;
    const isNativeClickable = ['BUTTON', 'A', 'INPUT', 'LABEL'].includes(element.tagName);
    const isOption = element.getAttribute('role') === 'option' || element.classList.contains('ember-power-select-option');
    if (!isOption && !isNativeClickable) {
        try {
            const childTarget = element.querySelector('.ember-power-select-selected-item, .ember-power-select-placeholder, [class*="selected-item"], [class*="status-icon"], .dropdown-toggle, .btn, label');
            if (childTarget && isElementVisible(childTarget) && !childTarget.matches('.mat-mdc-button-persistent-ripple, .mat-focus-indicator, .mat-mdc-button-touch-target, [aria-hidden="true"]')) {
                target = childTarget;
            }
        } catch (e) { }
    }

    const rect = target.getBoundingClientRect();
    const clientX = rect.left + rect.width / 2;
    const clientY = rect.top + rect.height / 2;
    const screenX = window.screenX + clientX;
    const screenY = window.screenY + clientY;

    const dispatchEventSequence = async (eventTypes) => {
        for (const type of eventTypes) {
            const eventOptions = {
                view: window,
                bubbles: true,
                cancelable: true,
                composed: true,
                buttons: type.includes('down') ? 1 : 0,
                button: 0,
                clientX: clientX,
                clientY: clientY,
                screenX: screenX,
                screenY: screenY,
                pointerId: 1,
                isPrimary: true
            };
            let event = type.startsWith('pointer') ? new PointerEvent(type, eventOptions) : new MouseEvent(type, eventOptions);
            target.dispatchEvent(event);
        }
    };

    // 1. Hover phase
    await dispatchEventSequence(['pointerover', 'mouseover', 'mouseenter', 'pointermove', 'mousemove']);
    await new Promise(r => setTimeout(r, 20));

    // 2. Mousedown phase
    await dispatchEventSequence(['pointerdown', 'mousedown']);
    await new Promise(r => setTimeout(r, 20));

    // 3. Mouseup / Click phase
    await dispatchEventSequence(['pointerup', 'mouseup']);
    await new Promise(r => setTimeout(r, 10));

    // 4. Final Click Dispatch
    // Synthetic clicks don't trigger native default actions (like link navigation or form submission).
    // So for native interactive tags, we use their .click() method.
    // For custom elements (divs/spans), we dispatch a synthetic click with full coordinates.
    const nativeClickTags = ['A', 'INPUT', 'BUTTON', 'LABEL'];
    if (nativeClickTags.includes(target.tagName) && typeof target.click === 'function') {
        target.click();
    } else if (target !== element && nativeClickTags.includes(element.tagName) && typeof element.click === 'function') {
        element.click();
    } else {
        // Dispatch synthetic click for custom elements (prevents double-firing on generic divs)
        await dispatchEventSequence(['click']);
    }
}

// ═══════════════════════════════════════════════════════════
//  SEMANTIC TEXT ELEMENT FINDER (Leaf-Node Priority)
// ═══════════════════════════════════════════════════════════

function getAllElements(root) {
    const elements = [];
    if (!root) return elements;

    // In case root is document, documentElement or body, or shadow root
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT, null, false);
    let node;
    while (node = walker.nextNode()) {
        elements.push(node);

        let shadowRoot = null;
        try {
            if (typeof chrome !== 'undefined' && chrome.dom && chrome.dom.openOrClosedShadowRoot) {
                shadowRoot = chrome.dom.openOrClosedShadowRoot(node);
            } else {
                shadowRoot = node.shadowRoot;
            }
        } catch (e) {
            shadowRoot = node.shadowRoot;
        }

        if (shadowRoot) {
            elements.push(...getAllElements(shadowRoot));
        }
        if (node.tagName === 'IFRAME') {
            try {
                if (node.contentDocument && node.contentDocument.body) {
                    elements.push(...getAllElements(node.contentDocument.body));
                }
            } catch (e) {
                // Ignore security / cross-origin iframe errors
            }
        }
    }
    return elements;
}

function getAccessibleProperties(el) {
    let name = '';
    let role = el.getAttribute('role') || '';

    // Determine native roles if not explicitly set via role attribute
    const tagName = el.tagName.toLowerCase();
    if (!role) {
        if (tagName === 'button' || (tagName === 'input' && ['button', 'submit', 'reset'].includes(el.type))) {
            role = 'button';
        } else if (tagName === 'a' && el.hasAttribute('href')) {
            role = 'link';
        } else if (tagName === 'textarea' || (tagName === 'input' && ['text', 'email', 'search', 'tel', 'url'].includes(el.type))) {
            role = 'textbox';
        } else if (tagName === 'input' && el.type === 'checkbox') {
            role = 'checkbox';
        } else if (tagName === 'input' && el.type === 'radio') {
            role = 'radio';
        } else if (tagName === 'select') {
            role = 'combobox';
        }
    }

    // 1. Check aria-label
    name = el.getAttribute('aria-label') || '';

    // 2. Check aria-labelledby
    if (!name && el.getAttribute('aria-labelledby')) {
        const ids = el.getAttribute('aria-labelledby').split(/\s+/);
        const labelTexts = [];
        for (const id of ids) {
            const labelEl = document.getElementById(id);
            if (labelEl) {
                labelTexts.push(labelEl.innerText || labelEl.textContent);
            }
        }
        if (labelTexts.length > 0) {
            name = labelTexts.join(' ');
        }
    }

    // 3. Form control labels
    if (!name && ['input', 'textarea', 'select'].includes(tagName)) {
        // Associated label element (for="id")
        if (el.id) {
            const labels = document.querySelectorAll(`label[for="${el.id}"]`);
            if (labels.length > 0) {
                name = Array.from(labels).map(l => l.innerText || l.textContent).join(' ');
            }
        }
        // Nested label element
        if (!name) {
            const parentLabel = el.closest('label');
            if (parentLabel) {
                name = parentLabel.innerText || parentLabel.textContent;
            }
        }
        // Placeholder
        if (!name) {
            name = el.getAttribute('placeholder') || '';
        }
    }

    // 4. Inner text / content for semantic elements
    if (!name) {
        if (['button', 'a', 'span', 'div', 'li', 'option', 'label', 'p'].includes(tagName)) {
            const inner = (el.innerText || '').trim();
            const text = (el.textContent || '').trim();
            name = inner || text || '';
        } else if (tagName === 'input' && ['button', 'submit'].includes(el.type)) {
            name = el.value || '';
        }
    }

    // 5. Alt text
    if (!name && tagName === 'img') {
        name = el.getAttribute('alt') || '';
    }

    // 6. Icon harvesting fallback (NEW)
    if (!name || name.trim().length === 0) {
        name = harvestIconLabel(el);
    }

    // Clean up name
    name = name.replace(/\s+/g, ' ').trim();

    return { name, role };
}

function findRobustElement(targetName, actionType = 'click') {
    let lowerSearch = targetName.toLowerCase().trim();
    // Strip common role suffixes that AI might append from SOP text (e.g. "view details button")
    lowerSearch = lowerSearch.replace(/\s+(button|link|field|input|checkbox|radio|dropdown|menu|icon)$/i, '').trim();
    const isTypingAction = ['type', 'fill', 'clear'].includes((actionType || 'click').toLowerCase());
    const searchTokens = lowerSearch.split(/\s+/).filter(t => t.length >= 2);

    const allElements = getAllElements(document.body);

    let bestMatch = null;
    let highestScore = -1;

    for (const el of allElements) {
        // Skip invisible elements or elements that can't be interacted with
        const rect = el.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0) continue;
        try {
            const win = (el.ownerDocument && el.ownerDocument.defaultView) || window;
            const cs = win.getComputedStyle(el);
            if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') continue;
        } catch (e) { }

        const props = getAccessibleProperties(el);
        const accName = props.name.toLowerCase();
        const accRole = props.role.toLowerCase();

        let score = 0;

        // Calculate text match score
        if (accName === lowerSearch) {
            score += 100; // Exact match
        } else if (accName.startsWith(lowerSearch)) {
            score += 50;  // Prefix match
        } else if (accName.includes(lowerSearch)) {
            score += 25;  // Substring match
        } else if (accName.length > 3 && lowerSearch.includes(accName)) {
            score += 20;  // Reverse substring match (e.g. AI gives very long string)
        } else {
            // Also check standard attributes if accName didn't yield anything
            const id = (el.id || '').toLowerCase();
            const nameAttr = (el.name || '').toLowerCase();
            const value = (el.value || '').toLowerCase();
            if (id === lowerSearch || nameAttr === lowerSearch) {
                score += 30;
            } else if (id.includes(lowerSearch) || nameAttr.includes(lowerSearch) || value.includes(lowerSearch)) {
                score += 15;
            } else if (searchTokens.length >= 2 && accName) {
                // Token overlap fallback (e.g. "mail body" vs "message body")
                const accTokens = accName.split(/\s+/);
                const overlap = searchTokens.filter(t => accTokens.includes(t)).length;
                if (overlap > 0 && overlap >= Math.ceil(searchTokens.length / 2)) {
                    score += overlap * 15;
                }
            }
        }

        if (score === 0) continue;

        const tagLower = el.tagName.toLowerCase();
        const isWritable = ['input', 'textarea', 'select'].includes(tagLower) ||
            el.isContentEditable ||
            el.getAttribute('contenteditable') === 'true' ||
            accRole === 'textbox' ||
            accRole === 'searchbox';

        // Apply role-based boosts
        if (isTypingAction) {
            if (isWritable) {
                score += 80;
            } else if (el.matches('[role="combobox"], [role="listbox"], .ember-power-select-trigger, [class*="select-trigger"], [class*="dropdown-trigger"], .dropdown-toggle')) {
                score += 40;
            } else if (['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'label', 'legend', 'caption', 'figcaption', 'header', 'button', 'a'].includes(tagLower)) {
                score -= 200;
            } else {
                score -= 120;
            }
        } else {
            if (['button', 'link', 'checkbox', 'radio', 'combobox'].includes(accRole)) {
                score += 20; // High interactive priority
            } else if (accRole === 'textbox' || el.isContentEditable || el.getAttribute('contenteditable') === 'true') {
                score += 20; // Text input priority
            } else if (['div', 'span', 'p'].includes(tagLower)) {
                if (el.onclick || el.getAttribute('onclick')) {
                    score += 15;
                } else {
                    score -= 10; // Penalty for pure structural tags without handlers
                }
            }
            if (['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'label', 'legend', 'caption', 'figcaption', 'header'].includes(tagLower)) {
                score -= 80;
            }
            if (['input', 'textarea', 'select'].includes(tagLower)) {
                score += 40;
            }
            if (el.matches('[role="combobox"], [role="listbox"], [role="searchbox"], .ember-power-select-trigger, [class*="select-trigger"], [class*="dropdown-trigger"], .dropdown-toggle')) {
                score += 40;
            }
        }

        // Keep the leaf-node priority & add size/DOM-recency tie-breakers
        if (score > highestScore) {
            highestScore = score;
            bestMatch = el;
        } else if (score === highestScore && bestMatch) {
            const bestRect = bestMatch.getBoundingClientRect();
            const bestArea = bestRect.width * bestRect.height;
            const elArea = rect.width * rect.height;

            // Tie-breaker order of preference:
            // 1. Prefer elements that are nested inside (more specific leaf node)
            if (bestMatch.contains(el)) {
                bestMatch = el;
            }
            // 2. Prefer elements that are visually larger (e.g. primary action button vs tiny text link)
            else if (elArea > bestArea * 1.5) {
                bestMatch = el;
            }
            // 3. If areas are comparable, prefer the one later in DOM order (towards bottom/newer content in threads)
            else if (Math.abs(elArea - bestArea) < bestArea * 0.5) {
                bestMatch = el;
            }
        }
    }

    if (bestMatch) return bestMatch;

    // Fallback: QuerySelector fuzzy match (if targetName looks like a valid CSS selector)
    try {
        const el = querySelectorShadows(targetName);
        if (el) return el;
    } catch (e) { }


    return null;
}

// ═══════════════════════════════════════════════════════════
//  INTERACTIVE HIGHLIGHT SCANNER
// ═══════════════════════════════════════════════════════════

function startScanner() {
    if (isScanning) return;
    isScanning = true;

    highlightOverlay = document.createElement('div');
    highlightOverlay.style.cssText = `
        position: fixed; pointer-events: none; z-index: 999999;
        border: 2px dashed #9D00FF;
        background-color: rgba(255, 182, 193, 0.3);
        transition: all 0.05s linear;
        border-radius: 4px;
    `;
    document.body.appendChild(highlightOverlay);

    document.addEventListener('mousemove', handleMouseMove, true);
    document.addEventListener('click', handleClick, true);
    document.addEventListener('keydown', handleKeyDown, true);
}

function stopScanner() {
    if (!isScanning) return;
    isScanning = false;
    if (highlightOverlay) { highlightOverlay.remove(); highlightOverlay = null; }
    document.removeEventListener('mousemove', handleMouseMove, true);
    document.removeEventListener('click', handleClick, true);
    document.removeEventListener('keydown', handleKeyDown, true);
}

function handleMouseMove(e) {
    if (!isScanning || !highlightOverlay) return;
    const rect = e.target.getBoundingClientRect();
    highlightOverlay.style.top = `${rect.top}px`;
    highlightOverlay.style.left = `${rect.left}px`;
    highlightOverlay.style.width = `${rect.width}px`;
    highlightOverlay.style.height = `${rect.height}px`;
}

function handleClick(e) {
    if (!isScanning) return;
    e.preventDefault();
    e.stopPropagation();

    const target = e.target;
    const selector = generateSelector(target);
    const label = target.innerText || target.value || target.getAttribute('aria-label') || 'Element';

    stopScanner();
    console.log(`[SamTools] Element selected:`, { selector, label, domain: window.location.hostname });
    alert(`SamTools captured element:\n${label}\nSelector: ${selector}`);
}

function handleKeyDown(e) {
    if (e.key === 'Escape') stopScanner();
}

// ─── Robust CSS Selector Generator ───
function generateSelector(element) {
    if (!element) return '';

    // Bulletproof Registry Selector
    if (element.hasAttribute('data-nick-id')) {
        return `[data-nick-id="${element.getAttribute('data-nick-id')}"]`;
    }

    // Only return early if the element is directly in the main document (not inside a shadow DOM)
    if (element.id && element.getRootNode() === document) {
        return `#${element.id}`;
    }

    let segments = [];
    let current = element;

    while (current) {
        let path = [];
        let el = current;
        while (el && el.nodeType === Node.ELEMENT_NODE) {
            let selector = el.tagName.toLowerCase();
            if (el.id) {
                selector = `#${el.id}`;
                path.unshift(selector);
                break;
            } else {
                let sibling = el;
                let nth = 1;
                while (sibling = sibling.previousElementSibling) {
                    if (sibling.tagName.toLowerCase() === selector) nth++;
                }
                if (nth !== 1) selector += `:nth-of-type(${nth})`;
            }
            path.unshift(selector);

            // Move up
            let parent = el.parentElement;
            if (!parent) {
                const root = el.getRootNode();
                if (root && root.host) {
                    parent = root.host;
                    break;
                }
            }
            el = parent;
        }

        segments.unshift(path.join(' > '));

        let root = current.getRootNode();
        if (root && root.host) {
            current = root.host;
        } else {
            current = null;
        }
    }

    return segments.join(' >>> ');
}

// ═══════════════════════════════════════════════════════════
//  SHADOW DOM & IFRAME UTILITIES
// ═══════════════════════════════════════════════════════════

function querySelectorShadows(selector, root = document) {
    if (!selector) return null;

    // Fast path: if selector uses shadow-aware >>> syntax
    if (selector.includes(' >>> ')) {
        const parts = selector.split(' >>> ');
        let currentRoot = root;
        let currentElement = null;

        for (let i = 0; i < parts.length; i++) {
            const part = parts[i].trim();
            if (!part) continue;

            // In a shadow root, querySelector works
            if (currentRoot && typeof currentRoot.querySelector === 'function') {
                currentElement = currentRoot.querySelector(part);
            } else {
                currentElement = null;
            }

            if (!currentElement) {
                currentElement = null;
                break;
            }

            if (i < parts.length - 1) {
                let shadowRoot = null;
                try {
                    if (typeof chrome !== 'undefined' && chrome.dom && chrome.dom.openOrClosedShadowRoot) {
                        shadowRoot = chrome.dom.openOrClosedShadowRoot(currentElement);
                    } else {
                        shadowRoot = currentElement.shadowRoot;
                    }
                } catch (e) {
                    shadowRoot = currentElement.shadowRoot;
                }

                if (!shadowRoot) {
                    currentElement = null;
                    break;
                }
                currentRoot = shadowRoot;
            }
        }
        if (currentElement) return currentElement;
    }

    // Fallback path: search all elements in the shadow DOM tree
    const lastSelector = selector.split(' >>> ').pop().trim();
    const elements = getAllElements(root);
    for (const el of elements) {
        try {
            if (el.matches(selector) || el.matches(lastSelector)) {
                return el;
            }
        } catch (e) { }

    }
    return null;
}

function elementFromPointShadows(x, y, root = document) {
    let el = root.elementFromPoint(x, y);
    while (el && el.shadowRoot) {
        const shadowEl = el.shadowRoot.elementFromPoint(x, y);
        if (!shadowEl || shadowEl === el) break;
        el = shadowEl;
    }
    if (el && el.tagName === 'IFRAME') {
        try {
            if (el.contentDocument) {
                const rect = el.getBoundingClientRect();
                const iframeEl = elementFromPointShadows(x - rect.left, y - rect.top, el.contentDocument);
                if (iframeEl) el = iframeEl;
            }
        } catch (e) { }

    }
    return el;
}

function querySelectorAllShadows(selector, root = document) {
    if (!selector) return [];
    const results = [];
    const seen = new Set();
    const addMatch = (el) => {
        if (el && !seen.has(el)) {
            seen.add(el);
            results.push(el);
        }
    };

    if (selector.includes(' >>> ')) {
        const first = querySelectorShadows(selector, root);
        if (first) addMatch(first);
        return results;
    }

    try {
        root.querySelectorAll(selector).forEach(addMatch);
    } catch (e) { }

    const all = getAllElements(root === document ? (document.body || document.documentElement) : root);
    for (const el of all) {
        try {
            if (el.matches(selector)) addMatch(el);
        } catch (e) { }
    }
    return results;
}

function _countSelectorMatches(sel) {
    if (!sel) return 0;
    try {
        return querySelectorAllShadows(sel, document).length;
    } catch (e) {
        return 0;
    }
}

function buildExactSelectors(el) {
    if (!el || !(el instanceof Element)) {
        return { css: '', pierce: '', xpath: '', playwright: '', puppeteer: '', match_count: 0 };
    }
    const tag = el.tagName.toLowerCase();
    const escAttr = (v) => String(v || '').replace(/\\/g, '\\\\').replace(/"/g, '\\"');
    const candidates = [];

    const testIdAttr = ['data-testid', 'data-test-id', 'data-qa', 'data-cy'].find(a => el.getAttribute(a));
    if (testIdAttr) {
        const val = el.getAttribute(testIdAttr);
        candidates.push(`[${testIdAttr}="${escAttr(val)}"]`);
    }
    if (el.id && !/^[0-9]/.test(el.id) && !el.id.includes(':')) {
        candidates.push(`#${CSS.escape(el.id)}`);
    }
    const nameAttr = el.getAttribute('name');
    if (nameAttr) {
        candidates.push(`${tag}[name="${escAttr(nameAttr)}"]`);
    }
    const ariaLabel = el.getAttribute('aria-label');
    if (ariaLabel && ariaLabel.length <= 80) {
        candidates.push(`${tag}[aria-label="${escAttr(ariaLabel)}"]`);
    }
    const placeholder = el.getAttribute('placeholder');
    if (placeholder && placeholder.length <= 80) {
        candidates.push(`${tag}[placeholder="${escAttr(placeholder)}"]`);
    }
    if (el.className && typeof el.className === 'string') {
        const stableClasses = el.className
            .trim()
            .split(/\s+/)
            .filter(c => c && !c.includes(':') && !c.includes('/') && !c.includes('[') && !/^\d+$/.test(c))
            .slice(0, 3);
        if (stableClasses.length > 0) {
            candidates.push(`${tag}.${stableClasses.map(c => CSS.escape(c)).join('.')}`);
        }
    }

    let bestCss = '';
    let matchCount = 0;
    for (const c of candidates) {
        const cnt = _countSelectorMatches(c);
        if (cnt === 1) {
            bestCss = c;
            matchCount = 1;
            break;
        }
    }

    const structuralPath = generateSelector(el);
    if (!bestCss) {
        bestCss = structuralPath || candidates[0] || tag;
        matchCount = _countSelectorMatches(bestCss);
    }

    const xpath = generateXPath(el);
    const pierce = structuralPath && structuralPath.includes(' >>> ') ? structuralPath : bestCss;
    const accName = (typeof getAriaAccessibleName === 'function' ? getAriaAccessibleName(el) : '') || ariaLabel || (el.innerText || el.textContent || '').trim().slice(0, 60);

    let playwrightLoc = `page.locator(${JSON.stringify(bestCss)})`;
    if (testIdAttr === 'data-testid') {
        playwrightLoc = `page.getByTestId(${JSON.stringify(el.getAttribute('data-testid'))})`;
    } else if (accName && ['button', 'a', 'input', 'textarea', 'select'].includes(tag)) {
        const roleGuess = el.getAttribute('role') || (tag === 'a' ? 'link' : (tag === 'button' ? 'button' : 'textbox'));
        playwrightLoc = `page.getByRole(${JSON.stringify(roleGuess)}, { name: ${JSON.stringify(accName)} })`;
    }

    const puppeteerLoc = accName
        ? `targetPage.locator('::-p-aria(${accName.replace(/'/g, "\\'")})')`
        : `targetPage.locator(${JSON.stringify(bestCss)})`;

    return {
        css: bestCss,
        pierce,
        xpath,
        playwright: playwrightLoc,
        puppeteer: puppeteerLoc,
        match_count: matchCount,
    };
}

function resolveTargetSelector(rawTarget, actionType = 'click') {
    const target = String(rawTarget || '').trim();
    if (!target) return null;

    if (target.startsWith('xpath/')) {
        const xp = target.slice(6).trim();
        try {
            const res = document.evaluate(xp, document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null);
            return res.singleNodeValue || null;
        } catch (e) {
            return null;
        }
    }
    if (target.startsWith('//') || target.startsWith('/html')) {
        try {
            const res = document.evaluate(target, document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null);
            return res.singleNodeValue || null;
        } catch (e) {
            return null;
        }
    }
    if (target.startsWith('pierce/')) {
        return querySelectorShadows(target.slice(7).trim(), document);
    }
    if (target.startsWith('aria/') || target.startsWith('text/')) {
        const clean = target.slice(target.indexOf('/') + 1).trim();
        return findRobustElement(clean, actionType);
    }

    const looksCss = /^[#.[]|[>\[:]|\s>>>\s/.test(target) || /^[a-z]+\[/.test(target);
    if (looksCss) {
        const el = querySelectorShadows(target, document);
        if (el) return el;
    }
    return null;
}

// ═══════════════════════════════════════════════════════════
//  ELEMENT & LINK SCANNER — Detect & Classify Interactive Elements
// ═══════════════════════════════════════════════════════════

/**
 * Scan the DOM for all interactive elements
 * Returns array of detected buttons, text fields, dropdowns
 */
function scanDOMElements() {
    const detected = [];
    const seenElements = new Set(); // Track elements we've already added
    const pendingOptions = []; // Hold option elements for the second pass
    elementRegistry.clear();
    labelRegistry.clear();
    let elementId = 0;

    // Fetch all elements recursively, including those in shadow DOMs and iframes
    const allElements = getAllElements(document.body);

    // Group selector matchers
    const dropdownSelector = 'select, [role="combobox"], [role="listbox"], [aria-haspopup="listbox"], [aria-haspopup="menu"], .dropdown, [aria-expanded], .ember-power-select-trigger, .ember-basic-dropdown-trigger, [class*="power-select-trigger"], [data-ebd-id]';
    const textFieldSelector = 'input:not([type="hidden"]):not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"]):not([type="reset"]):not([type="file"]):not([type="image"]), textarea, [contenteditable]:not([contenteditable="false"]), [role="textbox"], [role="searchbox"]';
    const buttonSelector = 'button, a[role="button"], [role="button"], input[type="button"], input[type="submit"], input[type="reset"], input[type="image"], a[href], summary, [onclick], [tabindex="0"], [tabindex]:not([tabindex="-1"])';
    const otherSelector = 'input[type="checkbox"], input[type="radio"], [role="checkbox"], [role="radio"], [role="switch"]';

    // Helper function to add element if not already seen
    const addElement = (el, type) => {
        if (seenElements.has(el)) return; // Skip if already added

        let isVisible = isElementVisible(el);
        let isHoverReveal = false;

        if (!isVisible) {
            // Try parent hover test
            isHoverReveal = checkHoverVisibility(el);
            if (!isHoverReveal) {
                // Try fallback check
                isHoverReveal = isPotentialHoverRevealElement(el);
            }
        }

        const isOption = isOptionElement(el);

        if (isOption) {
            pendingOptions.push({ el, elementId });
            elementId++;
            return;
        }

        const isFileInput = el.tagName && el.tagName.toLowerCase() === 'input' && el.type === 'file';
        if (!isVisible && !isHoverReveal && !isFileInput) return; // Skip hidden elements except <input type="file"> upload controls

        // Skip if any of its ancestors are already in seenElements (to avoid double-adding children of custom widgets)
        // Exception: DO NOT skip if the current element is a native input control, text field, dropdown, or custom form widget
        const isInputControl = ['input', 'textarea', 'select', 'option'].includes(el.tagName.toLowerCase()) ||
            el.hasAttribute('contenteditable') ||
            ['textbox', 'searchbox', 'combobox', 'listbox', 'checkbox', 'radio', 'switch', 'option'].includes(el.getAttribute('role')) ||
            el.matches(dropdownSelector);

        if (!isInputControl) {
            let parent = el.parentElement;
            while (parent) {
                if (seenElements.has(parent)) {
                    return;
                }
                parent = parent.parentElement;
            }
        }

        // Deduplicate elements of the same interactive class occupying the exact same physical space on the screen
        try {
            const rect = el.getBoundingClientRect();
            if (rect.width > 0 && rect.height > 0) {
                for (const seen of seenElements) {
                    const seenTagName = seen.tagName.toLowerCase();
                    const elTagName = el.tagName.toLowerCase();
                    if (['input', 'textarea', 'select', 'div', 'span'].includes(seenTagName) &&
                        ['input', 'textarea', 'select', 'div', 'span'].includes(elTagName)) {

                        // Only deduplicate if they represent the same interaction type
                        const seenInfo = detected.find(d => elementRegistry.get(d.id) === seen);
                        const seenType = seenInfo ? seenInfo.type : '';
                        if (seenType && seenType !== type) {
                            continue;
                        }

                        const seenRect = seen.getBoundingClientRect();
                        const dx = Math.abs(rect.left - seenRect.left);
                        const dy = Math.abs(rect.top - seenRect.top);
                        const dw = Math.abs(rect.width - seenRect.width);
                        const dh = Math.abs(rect.height - seenRect.height);

                        if (dx < 5 && dy < 5 && dw < 10 && dh < 10) {
                            return; // Skip duplicate visual field
                        }
                    }
                }
            }
        } catch (e) { }


        const info = captureElementInfo(el, type, elementId);
        if (info) {
            if (isHoverReveal) {
                info.isHoverReveal = true;
                info.label = `[Hover Reveal] ${info.label}`;
            }
            detected.push(info);
            elementRegistry.set(info.id, el);
            if (info.label) {
                const labelKey = info.label.toLowerCase().trim();
                if (!labelRegistry.has(labelKey)) labelRegistry.set(labelKey, []);
                labelRegistry.get(labelKey).push(el);
            }
            seenElements.add(el);
            elementId++;
        }
    };

    allElements.forEach(el => {
        try {
            // Priority 0: Option element
            if (isOptionElement(el)) {
                addElement(el, 'button');
            }
            // Priority 0.5: File Upload Input (kept even if visually hidden behind custom Upload button)
            else if (el.matches('input[type="file"]')) {
                addElement(el, 'fileInput');
            }
            // Priority 1: Text Field (Explicitly editable areas always take precedence over dropdown ARIA roles)
            else if (el.matches(textFieldSelector)) {
                addElement(el, 'textField');
            }
            // Priority 2: Dropdown or Searchable Dropdown Input
            else if (el.matches(dropdownSelector) || isSearchableDropdownInput(el)) {
                addElement(el, 'dropdown');
            }
            // Priority 3: Button / Link / Standalone Icon Button / Custom Clickable Element
            else if (el.matches(buttonSelector) || isStandaloneIconButton(el) || isCustomClickableElement(el)) {
                addElement(el, 'button');
            }
            // Priority 4: Checkbox/Radio
            else if (el.matches(otherSelector)) {
                const isRadio = el.type === 'radio' || el.getAttribute('role') === 'radio';
                addElement(el, isRadio ? 'radio' : 'checkbox');
            }
        } catch (e) {
            // Ignore match errors
        }
    });

    // Priority 5: Extract and scan all resource links
    allElements.forEach(el => {
        try {
            const tagName = el.tagName.toLowerCase();
            if (['script', 'style', 'meta', 'link', 'head'].includes(tagName)) return;

            let url = '';
            if (el.hasAttribute('href')) {
                url = el.getAttribute('href');
            } else if (el.hasAttribute('src')) {
                url = el.getAttribute('src');
            } else {
                // Check custom attributes for URLs
                for (const attr of el.attributes) {
                    if (attr.value && attr.value.startsWith('http')) {
                        url = attr.value;
                        break;
                    }
                }
            }

            // Only process real absolute HTTP links
            if (url && url.startsWith('http')) {
                let context = getLinkContextText(el);
                if (!context) {
                    context = getElementLabel(el) || tagName;
                }

                context = context.replace(/\s+/g, ' ').trim();
                const finalLabel = context ? `${context} - ${url}` : url;

                // Add to detected list
                if (!seenElements.has(el) && !detected.some(d => d.label === finalLabel)) {
                    detected.push({
                        id: `elem_${elementId}`,
                        label: finalLabel,
                        type: 'link', // Use standard 'link' type so popup controls render standard click buttons
                        selector: generateSelector(el),
                        xpath: generateXPath(el),
                        tagName: el.tagName,
                        ariaLabel: url,
                        placeholder: '',
                        tested: false,
                        status: 'untested',
                        options: [],
                        role: el.getAttribute('role') || 'link',
                        disabled: el.disabled || el.getAttribute('aria-disabled') === 'true',
                        checked: false,
                        expanded: false,
                        readOnly: false
                    });
                    elementRegistry.set(`elem_${elementId}`, el);
                    seenElements.add(el);
                    elementId++;
                }
            }
        } catch (e) { }

    });

    // Second pass: Process pending options and group them under their parent dropdown triggers
    pendingOptions.forEach(({ el, elementId }) => {
        const parentTrigger = findParentDropdownTrigger(el);
        if (parentTrigger) {
            const parentInfo = detected.find(d => elementRegistry.get(d.id) === parentTrigger);
            if (parentInfo) {
                const optionLabel = getElementLabel(el);
                const optionSelector = generateSelector(el);
                const optionXpath = generateXPath(el);

                if (!parentInfo.options) {
                    parentInfo.options = [];
                }
                const alreadyExists = parentInfo.options.some(opt => opt.selector === optionSelector);
                if (!alreadyExists && optionLabel && optionLabel.trim()) {
                    parentInfo.options.push({
                        id: `elem_${elementId}`,
                        text: optionLabel.trim(),
                        selector: optionSelector,
                        xpath: optionXpath
                    });
                }
                seenElements.add(el);
                elementRegistry.set(`elem_${elementId}`, el);
                return;
            }
        }

        // Fallback: If no parent dropdown trigger was found (e.g. orphan option), add it as a standalone button/link if visible
        if (isElementVisible(el)) {
            const info = captureElementInfo(el, 'button', elementId);
            if (info) {
                detected.push(info);
                elementRegistry.set(info.id, el);
                seenElements.add(el);
            }
        }
    });

    return detected;
}


function findParentDropdownTrigger(el) {
    if (!el) return null;
    const tagName = el.tagName.toLowerCase();

    // 1. Native option -> parent select
    if (tagName === 'option') {
        return el.closest('select');
    }

    // 2. Walk up and look for ID-based aria relationship
    let parent = el.parentElement;
    let closestPortal = null;
    const allTriggers = Array.from(document.querySelectorAll('.ember-power-select-trigger, .ember-basic-dropdown-trigger, [aria-expanded], [role="combobox"]'));

    while (parent && parent !== document.body) {
        const id = parent.id;
        if (id) {
            const cleanId = id.replace('ember-basic-dropdown-content-', '');

            // Robust manual matching over all triggers
            for (const t of allTriggers) {
                const owns = t.getAttribute('aria-owns');
                const controls = t.getAttribute('aria-controls');
                const ebdId = t.getAttribute('data-ebd-id');

                if (owns && (owns === id || owns === cleanId)) return t;
                if (controls && (controls === id || controls === cleanId)) return t;
                if (ebdId && (ebdId === id || ebdId === cleanId || ebdId === `${cleanId}-trigger`)) return t;
            }

            try {
                // Find a trigger pointing to this container via aria-owns, aria-controls, or data-ebd-id
                const trigger = document.querySelector(
                    `[aria-owns="${id}"], [aria-controls="${id}"], [data-ebd-id="${cleanId}-trigger"], [data-ebd-id="${id}"]`
                );
                if (trigger) return trigger;
            } catch (e) { }

        }

        // Remember the closest portal container for proximity fallback
        if (!closestPortal && parent.matches('.ember-basic-dropdown-content, .dropdown-menu, [role="listbox"], .ember-power-select-options')) {
            closestPortal = parent;
        }

        parent = parent.parentElement;
    }

    // 3. Fallback: Proximity / Class match using the closest portal found
    if (closestPortal) {
        // A. Find the triggers that are expanded / active
        const expandedTriggers = allTriggers.filter(t => t.getAttribute('aria-expanded') === 'true');

        if (expandedTriggers.length === 1) {
            const trigger = expandedTriggers[0];
            // Only return blindly if there's evidence we're in a portal framework (Ember) or if it's a dedicated power-select
            if (closestPortal.className.includes('ember') || trigger.className.includes('ember') ||
                closestPortal.id.includes('ember') || trigger.id.includes('ember') ||
                trigger.className.includes('power-select')) {
                return trigger;
            }
        }

        // B. Match by closest ID numbers (e.g. parent is ember2350, trigger is ember2300)
        let parentToMatch = closestPortal;
        while (parentToMatch && parentToMatch !== document.body) {
            const parentIdNumMatch = parentToMatch.id ? parentToMatch.id.match(/\d+/) : null;
            if (parentIdNumMatch) {
                const parentNum = parseInt(parentIdNumMatch[0], 10);
                let closestTrigger = null;
                let minDiff = Infinity;

                const pool = expandedTriggers.length > 0 ? expandedTriggers : allTriggers;
                pool.forEach(t => {
                    const tIdNumMatch = t.id ? t.id.match(/\d+/) : null;
                    if (tIdNumMatch) {
                        const tNum = parseInt(tIdNumMatch[0], 10);
                        const diff = Math.abs(tNum - parentNum);
                        if (diff < minDiff) {
                            minDiff = diff;
                            closestTrigger = t;
                        }
                    }
                });

                // Return the trigger with the closest ID number
                if (closestTrigger) return closestTrigger;
            }
            parentToMatch = parentToMatch.parentElement;
        }

        // C. Fallback to the first trigger if only one exists on page
        if (allTriggers.length === 1) return allTriggers[0];

        // D. Fallback to the first expanded trigger
        if (expandedTriggers.length > 0) return expandedTriggers[0];
    }
    return null;
}

/**
 * Capture metadata about an element
 */
function captureElementInfo(element, type, id) {
    try {
        // Human-Perspective Filter: If scanner flags as textField but it's clearly a clickable element
        if (type === 'textField') {
            const tag = element.tagName.toLowerCase();
            const role = element.getAttribute('role');
            if (tag === 'button' || tag === 'a' || role === 'button' || role === 'menuitem' || role === 'tab') {
                type = 'button';
            }
        }

        // INJECT BEACON: The DOM Injection Pass
        const beaconId = `nick-elem-${id}`;
        element.setAttribute('data-nick-id', beaconId);

        // Get accessible label
        let label = getElementLabel(element);
        if (!label || label.length === 0) {
            // Premium fallback label for unlabeled elements
            const tag = element.tagName.toLowerCase();
            const identifier = element.id ? `#${element.id}` :
                element.name ? `[name="${element.name}"]` :
                    (element.className && typeof element.className === 'string' ? `.${element.className.trim().split(/\s+/)[0]}` : '');
            const typeStr = type.charAt(0).toUpperCase() + type.slice(1);
            label = `Unlabeled ${typeStr} (${tag}${identifier ? ' ' + identifier : ''})`;
        }

        // Get selector and xpath
        const selector = generateSelector(element);
        const xpath = generateXPath(element);

        // Capture options if it's a dropdown/select tag
        let options = [];
        if (element.tagName === 'SELECT') {
            options = Array.from(element.options).map(opt => ({
                text: opt.text.trim(),
                value: opt.value.trim()
            }));
        }

        // Capture AOM/accessibility properties
        const ariaRole = element.getAttribute('role') || '';
        const isElementDisabled = element.disabled || element.getAttribute('aria-disabled') === 'true' || (element.classList && element.classList.contains('disabled'));
        const isElementChecked = element.checked || element.getAttribute('aria-checked') === 'true';
        const isElementExpanded = element.getAttribute('aria-expanded') === 'true';
        const isElementReadOnly = element.readOnly || element.getAttribute('aria-readonly') === 'true';

        // Generate a small description for the element
        let description = '';
        if (type === 'button') {
            if (element.tagName === 'A') description = 'Link acting as a button';
            else if (element.type === 'submit') description = 'Form submission button';
            else description = 'Clickable button element';
        } else if (type === 'textField') {
            if (element.tagName === 'TEXTAREA') description = 'Multi-line text area';
            else if (element.type === 'password') description = 'Password input field';
            else if (element.type === 'search') description = 'Search input field';
            else if (element.type === 'email') description = 'Email input field';
            else description = 'Standard text input field';
        } else if (type === 'dropdown') {
            if (element.tagName === 'SELECT') description = 'Native dropdown menu';
            else description = 'Custom dropdown or combo box';
        } else if (type === 'link') {
            description = 'Navigational link';
        } else if (type === 'checkbox') {
            description = 'Toggleable checkbox';
        } else if (type === 'radio') {
            description = 'Radio button option';
        } else {
            description = 'Interactive element';
        }

        if (isElementDisabled) description += ' (Disabled)';
        if (isElementReadOnly) description += ' (Read-only)';

        // Capture filled text value if it's a text field
        let filledValue = '';
        if (type === 'textField') {
            if (element.tagName === 'INPUT' || element.tagName === 'TEXTAREA') {
                filledValue = element.value || '';
            } else if (element.isContentEditable || element.hasAttribute('contenteditable')) {
                filledValue = element.innerText || '';
            }
        }

        return {
            id: `elem_${id}`,
            label: label,
            description: description,
            type: type,
            selector: selector,
            xpath: xpath,
            tagName: element.tagName,
            ariaLabel: element.getAttribute('aria-label') || '',
            placeholder: element.placeholder || '',
            value: filledValue,
            tested: false,
            status: 'untested',
            options: options,
            role: ariaRole,
            disabled: isElementDisabled,
            checked: isElementChecked,
            expanded: isElementExpanded,
            readOnly: isElementReadOnly
        };
    } catch (error) {
        console.error("Error capturing element info:", error);
        return null;
    }
}

/**
 * Get accessible label for an element
 */
function getElementLabel(element) {
    const tagName = element.tagName.toLowerCase();
    const elRole = element.getAttribute('role') || '';
    const elClass = (element.className || '').toString().toLowerCase();
    const isOption = tagName === 'option' || elRole === 'option' || elClass.includes('option');
    const isDropdownTrigger = element.matches('.ember-power-select-trigger, .ember-basic-dropdown-trigger, [class*="power-select-trigger"], [role="combobox"], [role="listbox"], .dropdown-toggle');
    const isInputControl = ['input', 'textarea', 'select'].includes(tagName) || isDropdownTrigger || element.matches('[role="searchbox"], [role="textbox"], .dropdown');

    // Helper to validate if a string is a real label and not just punctuation like "-" or "--"
    const isValidLabel = (str) => {
        if (!str) return false;
        const cleaned = str.replace(/[\s\-\–\—\•\:\.\\|]/g, '');
        return cleaned.length >= 2;
    };

    // 0. Check optionTextCache first
    try {
        if (element.id && optionTextCache.has(element.id)) {
            return optionTextCache.get(element.id);
        }
        const selector = generateSelector(element);
        if (selector && optionTextCache.has(selector)) {
            return optionTextCache.get(selector);
        }
    } catch (e) { }


    // 0.5. For search inputs inside detached dropdown portals, inherit the name of the original dropdown trigger
    if (tagName === 'input' && typeof findParentDropdownTrigger === 'function') {
        const ownLabel = element.getAttribute('title') || element.getAttribute('placeholder') || element.getAttribute('aria-label') || '';
        const isGeneric = !ownLabel.trim() || /^(search|filter|find|type|select|choose)/i.test(ownLabel.trim());

        if (isGeneric) {
            try {
                const portalParent = element.closest('.ember-basic-dropdown-content, .dropdown-menu, .ember-power-select-options, [role="listbox"]');
                if (portalParent) {
                    const parentTrigger = findParentDropdownTrigger(element);
                    if (parentTrigger && parentTrigger !== element) {
                        const triggerLabel = getElementLabel(parentTrigger);
                        if (triggerLabel) return triggerLabel;
                    }
                }
            } catch (e) { }

        }
    }

    // PRIORITY FOR OPTION ELEMENTS: Extract clean textContent directly.
    // Option elements (like <li role="option">) have the label in their text.
    // Must get this BEFORE falling through to ID-based fallbacks that produce "option119".
    if (isOption) {
        let directText = (element.textContent || element.innerText || '').trim();
        // Replace multiple newlines and spaces with a single space
        directText = directText.replace(/\s+/g, ' ').trim();
        if (directText && directText.length > 0) {
            return directText.substring(0, 100);
        }
        const ariaLabel = element.getAttribute('aria-label');
        if (ariaLabel && ariaLabel.trim()) return ariaLabel.trim().substring(0, 50);
        const val = element.value || element.getAttribute('value') || element.getAttribute('data-value');
        if (val && val.trim()) return val.trim().substring(0, 50);
    }

    // 1. For dropdown triggers: look for placeholder/label inside the trigger itself
    if (isDropdownTrigger) {
        try {
            const placeholder = element.querySelector('.ember-power-select-placeholder, .label-field, [class*="placeholder"]');
            if (placeholder) {
                const phText = (placeholder.textContent || placeholder.getAttribute('title') || '').trim();
                if (isValidLabel(phText)) return phText.substring(0, 50);
            }
        } catch (e) { }

    }

    // 2. Parent/sibling label harvesting (up to 8 levels)
    try {
        let current = element;
        for (let i = 0; i < 8; i++) {
            if (!current || current === document.body || current === document.documentElement) break;

            // 1. Check for explicit accessibility labels first (aria-label, title)
            const wrapperTitle = current.getAttribute('title') || current.getAttribute('placeholder') || current.getAttribute('aria-label');
            if (wrapperTitle && wrapperTitle.trim() && wrapperTitle.trim() !== element.textContent?.trim() && isValidLabel(wrapperTitle)) {
                let cleanTitle = wrapperTitle.trim();
                // Strip out screen reader generic suffixes
                cleanTitle = cleanTitle.replace(/\s+(combo box|dropdown|menu|listbox|button|input|field)$/i, '').trim();
                return cleanTitle.substring(0, 50);
            }

            // 2. Check for automation IDs as fallback
            const testId = current.getAttribute('data-test-id') || current.getAttribute('data-label') || current.getAttribute('data-field-name') || current.getAttribute('data-field');
            if (testId && testId.trim() && !testId.match(/^(trigger|btn|button|input|select|dropdown)/i)) {
                let cleanTestId = testId.trim();
                // Clean up prefixes like "tkt-properties-cf_case_attended_by" -> "Case Attended By"
                const prefixMatch = cleanTestId.match(/^(?:tkt-properties-)?(?:cf_)?(.+)$/i);
                if (prefixMatch && prefixMatch[1]) {
                    const candidate = prefixMatch[1].replace(/[-_]/g, ' ').trim();
                    if (/[a-zA-Z]/.test(candidate) && candidate.length > 1) {
                        cleanTestId = candidate.replace(/\b\w/g, l => l.toUpperCase());
                    }
                }
                if (isValidLabel(cleanTestId)) return cleanTestId.substring(0, 50);
            }

            if (current.parentElement) {
                // 1. Strict match: look for siblings with explicit label classes
                const labelSibling = Array.from(current.parentElement.children).find(sib => {
                    if (sib === current) return false;
                    const sibClass = (sib.className || '').toString().toLowerCase();
                    return sibClass.includes('label') || sibClass.includes('placeholder') || sibClass.includes('title') || sib.tagName === 'LABEL';
                });
                if (labelSibling) {
                    const sibText = (labelSibling.textContent || labelSibling.getAttribute('title') || labelSibling.getAttribute('aria-label') || '').trim();
                    if (isValidLabel(sibText)) {
                        return sibText.substring(0, 50);
                    }
                }
            }

            // 2. Spatial match: just check the direct previous sibling at this level (ONLY for inputs/dropdowns)
            if (isInputControl && !isOption && current.previousElementSibling) {
                const prevText = (current.previousElementSibling.textContent || '').replace(/^[\s\-\–\—\•\:\.\\|]+/, '').trim();
                if (isValidLabel(prevText) && prevText.length < 60) {
                    return prevText.substring(0, 50);
                }
            }

            current = current.parentElement;
        }
    } catch (err) { }

    // 3. Accessible name
    try {
        const acc = getAccessibleProperties(element);
        if (acc && acc.name && acc.name.trim()) {
            return acc.name.trim().substring(0, 50);
        }
    } catch (e) { }


    // 4. aria-label
    let label = element.getAttribute('aria-label');
    if (isValidLabel(label)) return label.trim().substring(0, 50);

    // 5. title
    label = element.getAttribute('title');
    if (isValidLabel(label)) return label.trim().substring(0, 50);

    // 6. SPATIAL GEOMETRY PASS (Decoupled mapping for unlabeled inputs)
    // Run this BEFORE textContent/value for inputs, otherwise we extract the filled value ("John Doe") instead of the label ("Name")
    if (isInputControl && !isOption) {
        try {
            let prev = element.previousElementSibling;
            while (prev) {
                if (isValidLabel(prev.innerText)) {
                    return prev.innerText.trim().substring(0, 50);
                }
                prev = prev.previousElementSibling;
            }
            if (element.parentElement && element.parentElement.previousElementSibling) {
                let pPrev = element.parentElement.previousElementSibling;
                if (isValidLabel(pPrev.innerText)) {
                    return pPrev.innerText.trim().substring(0, 50);
                }
            }
        } catch (e) { }

    }

    // 7. text content (strip options for dropdowns)
    if (!isInputControl || element.tagName === 'SELECT') {
        const isDropdown = element.matches('select, [role="combobox"], [role="listbox"], [aria-haspopup="listbox"], .dropdown, .ember-power-select-trigger, [class*="power-select-trigger"]');
        if (isDropdown) {
            try {
                const clone = element.cloneNode(true);
                clone.querySelectorAll('ul, ol, option, [role="listbox"], [role="option"], .dropdown-menu, [class*="option"], [class*="dropdown-content"]').forEach(n => n.remove());
                label = clone.textContent;
            } catch (e) {
                label = element.textContent;
            }
        } else {
            label = element.textContent;
        }
        if (label && label.trim()) {
            const cleaned = label.replace(/^[\s\-\–\—\•\:\.\\|]+/, '').trim();
            if (cleaned.length > 0) {
                return cleaned.substring(0, 50);
            }
        }
    }

    // 8. placeholder
    label = element.placeholder;
    if (label) return `[${label}]`;

    // 9. name attribute
    label = element.name;
    if (label && !label.match(/^(ember\d+|power_text_fillup|form-control)/i)) return label.trim();

    // 10. SPATIAL GEOMETRY PASS (Fallback for non-inputs)
    if (!isInputControl && !isOption) {
        try {
            let prev = element.previousElementSibling;
            while (prev) {
                if (isValidLabel(prev.innerText)) {
                    return prev.innerText.trim().substring(0, 50);
                }
                prev = prev.previousElementSibling;
            }
            if (element.parentElement && element.parentElement.previousElementSibling) {
                let pPrev = element.parentElement.previousElementSibling;
                if (isValidLabel(pPrev.innerText)) {
                    return pPrev.innerText.trim().substring(0, 50);
                }
            }
        } catch (e) { }

    }

    // 11. value (Fallback only if nothing else works)
    if (!isInputControl || element.type === 'submit' || element.type === 'button' || element.type === 'reset') {
        label = element.value;
        if (isValidLabel(label)) return label.trim().substring(0, 50);
    }

    // 12. id (Fallback, but filter out garbage IDs)
    if (!isOption) {
        label = element.id;
        if (label && !label.match(/^(ember\d+|power_text_fillup|form-control)/i)) return label.trim();
    }

    // 13. icon harvesting
    const iconLabel = harvestIconLabel(element);
    if (iconLabel) return iconLabel;

    return null;
}

/**
 * Extract Surrounding parent/sibling text context for a resource link
 */
function getLinkContextText(el) {
    try {
        let current = el;
        for (let depth = 0; depth < 4; depth++) {
            if (!current || current === document.body || current === document.documentElement) break;

            // Get all text content from the parent/siblings
            let rawText = (current.innerText || current.textContent || '').trim();

            // Clean up: strip the URL itself from the text content if it's there
            rawText = rawText.replace(/https?:\/\/[^\s]+/gi, '');
            // Strip close buttons, view action, and select/tick symbols
            rawText = rawText.replace(/[✔✕✕✕○]/g, '');
            rawText = rawText.replace(/\bview\b/gi, '');
            // Collapse whitespaces
            rawText = rawText.replace(/\s+/g, ' ').trim();

            // If we found a good concise label, return it!
            if (rawText.length >= 3 && rawText.length < 200) {
                return rawText;
            }

            current = current.parentElement;
        }
    } catch (e) { }

    return '';
}


/**
 * Generate XPath for an element
 */
function generateXPath(element) {
    if (element.id !== '') {
        return `//*[@id="${element.id}"]`;
    }

    if (element === document.body) {
        return "/html/body";
    }

    const paths = [];
    while (element.parentElement) {
        let index = 0;
        let sibling = element;
        while (sibling = sibling.previousElementSibling) {
            if (sibling.tagName === element.tagName) {
                index++;
            }
        }
        const tagName = element.tagName.toLowerCase();
        const pathIndex = index ? `[${index + 1}]` : "[1]";
        paths.splice(0, 0, tagName + pathIndex);

        element = element.parentElement;
    }
    return "/" + paths.join("/");
}

/**
 * Check if element is visible
 */
function isElementVisible(element) {
    try {
        const tagName = element.tagName.toLowerCase();
        const win = (element.ownerDocument && element.ownerDocument.defaultView) || window;
        // Skip actual hidden inputs
        if (tagName === 'input' && element.type === 'hidden') {
            return false;
        }
        // Only exempt custom-skinned select/checkbox/radio/file controls from strict display/size checks
        if (tagName === 'select' || (tagName === 'input' && ['checkbox', 'radio', 'file'].includes(element.type))) {
            return true;
        }

        const style = win.getComputedStyle(element);
        if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;

        // Skip if element has no dimensions (allow position:fixed)
        if (element.offsetHeight === 0 || element.offsetWidth === 0) {
            if (style.position !== 'fixed') return false;
        }

        return true;
    } catch (error) {
        return false;
    }
}

/**
 * Test an element by ID (with CSS selector / label fallback)
 */
async function testElementById(elementId, actionType = 'highlight', testValue = '', selector = '', target = '') {
    try {
        let element = elementId ? elementRegistry.get(elementId) : null;
        if (!element && selector) {
            element = querySelectorShadows(selector);
        }
        if (!element && target) {
            element = findRobustElement(target, actionType || 'click');
        }
        if (!element) {
            return { status: 'FAILED', error: 'Element not found in registry' };
        }

        // Highlight the element
        highlightElement(element);

        const act = (actionType || 'highlight').toLowerCase().trim();
        if (act === 'click') {
            if (isOptionElement(element)) {
                const parentTrigger = findParentDropdownTrigger(element);
                if (parentTrigger) {
                    const isAlreadyExpanded = parentTrigger.getAttribute('aria-expanded') === 'true';
                    if (!isAlreadyExpanded) {
                        await simulateClick(parentTrigger);
                        await new Promise(resolve => setTimeout(resolve, 150));
                    }
                }
            }
            await simulateClick(element);
        } else if (act === 'type' || act === 'fill') {
            const typeRes = await simulateTyping(element, testValue !== undefined && testValue !== null ? String(testValue) : 'test');
            if (typeRes && typeRes.status === 'FAILED') {
                return typeRes;
            }
        } else if (act === 'clear') {
            await simulateClear(element);
        }

        // Remove highlight after 1 second
        setTimeout(() => {
            element.style.outline = '';
            element.style.backgroundColor = '';
        }, 1000);

        return { status: 'SUCCESS', tested: true };
    } catch (error) {
        return { status: 'FAILED', error: error.message };
    }
}

/**
 * Highlight an element
 */
function highlightElement(element) {
    element.style.outline = '3px solid #5df5ff';
    element.style.outlineOffset = '2px';
    element.style.backgroundColor = 'rgba(93, 245, 255, 0.15)';
}

// ═══════════════════════════════════════════════════════════
//  ICON BUTTON SCANNING & HARVESTING HELPERS (NEW)
// ═══════════════════════════════════════════════════════════

function isStandaloneIconButton(el) {
    if (!el) return false;
    const tagName = el.tagName.toLowerCase();

    // We only care about elements that are typically used as icons: svg, i, img, span, or small divs
    if (!['svg', 'i', 'img', 'span', 'div'].includes(tagName)) {
        return false;
    }

    // Check clickability indicators:
    const hasClickIndicator =
        el.getAttribute('onclick') ||
        el.getAttribute('ng-click') ||
        el.getAttribute('@click') ||
        el.getAttribute('v-on:click') ||
        el.getAttribute('hx-get') ||
        el.getAttribute('role') === 'button' ||
        el.getAttribute('tabindex') !== null;

    if (hasClickIndicator) {
        return true;
    }

    // Check if it has a pointer cursor styled
    try {
        const style = window.getComputedStyle(el);
        if (style.cursor === 'pointer') {
            // Make sure it's relatively small to avoid matching large content divs
            const rect = el.getBoundingClientRect();
            if (rect.width > 0 && rect.width < 120 && rect.height > 0 && rect.height < 120) {
                // If it's a div or span, make sure it has icon classes or contains an icon
                if (['div', 'span'].includes(tagName)) {
                    const hasIconClass = Array.from(el.classList || []).some(cls => {
                        const c = cls.toLowerCase();
                        return c.includes('icon') || c.includes('btn') || c.includes('fa-') || c.includes('bi-') || c.includes('material-icons');
                    });
                    return hasIconClass;
                }
                return true;
            }
        }
    } catch (e) { }


    return false;
}

/**
 * Check if a div, span, label, or p element functions as a custom clickable control
 */
function isCustomClickableElement(el) {
    if (!el) return false;
    const tagName = el.tagName.toLowerCase();

    // We only care about elements that are typically used as custom clickable controls
    if (!['span', 'div', 'label', 'p', 'img', 'li', 'a'].includes(tagName)) {
        return false;
    }

    // Exclude display-only elements that mistakenly match action keywords (e.g. "select-placeholder")
    const classStrStatic = (el.className || '').toString().toLowerCase();
    if (classStrStatic.includes('placeholder') || classStrStatic.includes('badge') ||
        classStrStatic.includes('tooltip') || classStrStatic.includes('label-field') ||
        (classStrStatic.includes('label') && tagName !== 'label')) {

        // Only allow them if they have explicit click bindings
        if (!el.getAttribute('onclick') && !el.getAttribute('ng-click') &&
            !el.getAttribute('@click') && !el.getAttribute('v-on:click') &&
            el.getAttribute('role') !== 'button' && el.getAttribute('tabindex') !== "0") {
            return false;
        }
    }

    // Skip if it contains any child that functions as an interactive form control or explicit button.
    // This avoids treating parent wrapper containers (e.g. form fields, dropdown wrappers) as custom clickable elements.
    try {
        const hasInteractiveChild = el.querySelector(
            'input, textarea, select, option, button, a[href], [role="button"], [role="combobox"], [role="listbox"], [role="textbox"], [role="checkbox"], [role="radio"], [role="option"], [tabindex="0"], .ember-power-select-trigger, .ember-basic-dropdown-trigger, [class*="power-select-trigger"]'
        );
        if (hasInteractiveChild) {
            return false;
        }
    } catch (e) { }


    // Check direct clickability indicators
    const hasClickIndicator =
        el.getAttribute('onclick') ||
        el.getAttribute('ng-click') ||
        el.getAttribute('@click') ||
        el.getAttribute('v-on:click') ||
        el.getAttribute('hx-get') ||
        el.getAttribute('role') === 'button' ||
        el.getAttribute('role') === 'checkbox' ||
        el.getAttribute('role') === 'radio' ||
        el.getAttribute('role') === 'tab' ||
        el.getAttribute('role') === 'option' ||
        el.getAttribute('tabindex') !== null ||
        el.hasAttribute('value') ||
        el.hasAttribute('data-value') ||
        el.hasAttribute('aria-selected');

    if (hasClickIndicator) {
        // Ensure it's not a huge container (e.g. max width 800, max height 600)
        try {
            const rect = el.getBoundingClientRect();
            const isOption = el.tagName.toLowerCase() === 'option' ||
                el.getAttribute('role') === 'option' ||
                (el.className && typeof el.className === 'string' && el.className.toLowerCase().includes('option'));
            if (isOption || (rect.width > 0 && rect.width < 800 && rect.height > 0 && rect.height < 600)) {
                return true;
            }
        } catch (e) { }

    }

    // Check computed style for pointer cursor or class/attribute-based selectable cards
    try {
        const style = window.getComputedStyle(el);
        const hasPointer = style.cursor === 'pointer';

        const classStr = (el.className || '').toString().toLowerCase();
        const idStr = (el.id || '').toString().toLowerCase();

        // Also check if class has selectable keywords
        const hasSelectableClass = [
            'select', 'active', 'option', 'choice', 'card', 'tile', 'thumb', 'item', 'box',
            'clickable', 'btn', 'button', 'trigger', 'action', 'check', 'radio'
        ].some(keyword => classStr.includes(keyword) || idStr.includes(keyword));

        if (hasPointer || hasSelectableClass) {
            const rect = el.getBoundingClientRect();
            const isOption = el.tagName.toLowerCase() === 'option' ||
                el.getAttribute('role') === 'option' ||
                (el.className && typeof el.className === 'string' && el.className.toLowerCase().includes('option'));
            if (isOption || (rect.width > 0 && rect.width < 800 && rect.height > 0 && rect.height < 600)) {
                // If it has button-like classes, it's clickable
                const hasActionKeyword = [
                    'btn', 'button', 'click', 'action', 'trigger', 'submit', 'cancel',
                    'close', 'open', 'delete', 'edit', 'save', 'view', 'upload', 'download',
                    'add', 'remove', 'update', 'select', 'menu', 'popup', 'modal', 'thumb',
                    'card', 'tile', 'choice', 'option', 'item', 'box', 'tab'
                ].some(keyword => classStr.includes(keyword) || idStr.includes(keyword));

                if (hasActionKeyword) return true;

                // Or if it contains very short, action-oriented text content (e.g. "View", "Bike", "Car")
                const text = (el.innerText || el.textContent || '').trim();
                if (text.length > 0 && text.length < 30) {
                    const hasActionText = [
                        'view', 'close', 'open', 'delete', 'edit', 'save', 'submit',
                        'cancel', 'add', 'remove', 'update', 'upload', 'download', '✔', 'x',
                        'select', 'choice', 'bike', 'car', 'health', 'life', 'insurance',
                        'sign in', 'login', 'logout', 'register', 'agree', 'accept', 'decline'
                    ].some(word => text.toLowerCase().includes(word));

                    if (hasActionText) return true;
                }
            }
        }
    } catch (e) { }


    return false;
}

function harvestIconLabel(el) {
    if (!el) return '';

    // 1. Check if el itself is an SVG/image/icon element with a title, alt, or descriptive class/ID
    const selfLabel = getSingleIconLabel(el);
    if (selfLabel) return selfLabel;

    // 2. If it's a container element, look inside for SVGs, images, or elements with icon classes
    // We want to find the first meaningful icon child
    const iconChildren = el.querySelectorAll('svg, img, i, [class*="icon"], [class*="fa-"], [class*="material-icons"]');
    for (const child of iconChildren) {
        const childLabel = getSingleIconLabel(child);
        if (childLabel) {
            return childLabel;
        }
    }

    // 3. Check the class/ID of the element itself
    const elClassLabel = parseClassesAndIdForLabels(el);
    if (elClassLabel) return elClassLabel;

    return '';
}

function getSingleIconLabel(el) {
    if (!el) return '';
    const tagName = el.tagName.toLowerCase();

    // Check aria-label and title
    const ariaLabel = el.getAttribute('aria-label');
    if (ariaLabel && ariaLabel.trim()) return ariaLabel.trim();

    const titleAttr = el.getAttribute('title');
    if (titleAttr && titleAttr.trim()) return titleAttr.trim();

    // If SVG, check for nested <title>
    if (tagName === 'svg') {
        const titleEl = el.querySelector('title');
        if (titleEl && titleEl.textContent && titleEl.textContent.trim()) {
            return titleEl.textContent.trim();
        }
    }

    // If IMG, check alt
    if (tagName === 'img') {
        const alt = el.getAttribute('alt');
        if (alt && alt.trim()) return alt.trim();
    }

    // Check class names / ID for common icons
    const classLabel = parseClassesAndIdForLabels(el);
    if (classLabel) return classLabel;

    return '';
}

function parseClassesAndIdForLabels(el) {
    if (!el) return '';
    const classes = Array.from(el.classList || []);
    const id = el.id || '';
    const nameAttr = el.getAttribute('name') || '';

    // Collect all class/id/name strings
    const stringsToTest = [...classes, id, nameAttr].filter(Boolean);

    // Let's first search for standard icon pattern matches in classes
    for (const str of stringsToTest) {
        const lower = str.toLowerCase();

        // Skip common layout/generic classes to avoid noise
        if (['icon', 'btn', 'button', 'btn-icon', 'clickable', 'active', 'disabled', 'fa', 'fas', 'far', 'fal', 'fad', 'bi', 'material-icons'].includes(lower)) {
            continue;
        }

        // Try mapping known icons
        const mapped = mapIconKeywords(lower);
        if (mapped) return mapped;
    }

    // If no direct mapped keyword is found, let's extract the cleanest class name
    // especially if it starts with standard icon prefixes (fa-, bi-, icon-, etc.)
    for (const str of classes) {
        const lower = str.toLowerCase();

        // Check for common prefixes
        const prefixes = ['fa-', 'bi-', 'icon-', 'octicon-', 'feather-', 'lucide-', 'nav-', 'btn-'];
        for (const pref of prefixes) {
            if (lower.startsWith(pref) && lower.length > pref.length) {
                const parts = lower.substring(pref.length).split('-');
                const cleanParts = parts.filter(p => !['solid', 'regular', 'light', 'thin', 'duotone', 'alt', 'icon', 'btn', 'lg', 'xs', 'sm', '2x', '3x'].includes(p));
                if (cleanParts.length > 0) {
                    return cleanParts.map(capitalizeWord).join(' ');
                }
            }
        }
    }

    // If we have an ID or name containing words like "delete", "edit" etc., parse them
    if (id || nameAttr) {
        const text = (id || nameAttr).toLowerCase();
        const words = text.split(/[-_]/);
        const cleanWords = words.filter(w => !['btn', 'button', 'icon', 'id', 'class'].includes(w));
        const mapped = mapIconKeywords(cleanWords.join(' '));
        if (mapped) return mapped;

        if (cleanWords.length > 0) {
            return cleanWords.map(capitalizeWord).join(' ');
        }
    }

    return '';
}

function mapIconKeywords(str) {
    const lower = str.toLowerCase();

    // Check specific terms
    if (lower.includes('trash') || lower.includes('delete') || lower.includes('remove') || lower.includes('bin')) {
        return 'Delete';
    }
    if (lower.includes('pencil') || lower.includes('edit') || lower.includes('write') || lower.includes('modify')) {
        return 'Edit';
    }
    if (lower.includes('cog') || lower.includes('gear') || lower.includes('setting') || lower.includes('setup')) {
        return 'Settings';
    }
    if (lower.includes('search') || lower.includes('magnify') || lower.includes('find') || lower.includes('zoom')) {
        return 'Search';
    }
    if (lower.includes('close') || lower.includes('times') || lower.includes('cancel') || lower.includes('cross') || lower.includes('clear')) {
        return 'Close';
    }
    if (lower.includes('plus') || lower.includes('add') || lower.includes('create') || lower.includes('new')) {
        return 'Add';
    }
    if (lower.includes('minus') || lower.includes('subtract') || lower.includes('remove-circle')) {
        return 'Subtract';
    }
    if (lower.includes('play') || lower.includes('start') || lower.includes('run')) {
        return 'Play';
    }
    if (lower.includes('pause') || lower.includes('hold')) {
        return 'Pause';
    }
    if (lower.includes('stop') || lower.includes('terminate')) {
        return 'Stop';
    }
    if (lower.includes('reply') || lower.includes('respond')) {
        return 'Reply';
    }
    if (lower.includes('forward')) {
        return 'Forward';
    }
    if (lower.includes('next') || lower.includes('chevron-right') || lower.includes('arrow-right')) {
        return 'Next';
    }
    if (lower.includes('back') || lower.includes('prev') || lower.includes('chevron-left') || lower.includes('arrow-left')) {
        return 'Back';
    }
    if (lower.includes('download') || lower.includes('save-to')) {
        return 'Download';
    }
    if (lower.includes('upload') || lower.includes('export')) {
        return 'Upload';
    }
    if (lower.includes('share') || lower.includes('recommend')) {
        return 'Share';
    }
    if (lower.includes('home') || lower.includes('house')) {
        return 'Home';
    }
    if (lower.includes('user') || lower.includes('profile') || lower.includes('avatar') || lower.includes('account')) {
        return 'Profile';
    }
    if (lower.includes('bell') || lower.includes('notify') || lower.includes('alert')) {
        return 'Notifications';
    }
    if (lower.includes('info') || lower.includes('help') || lower.includes('question') || lower.includes('support')) {
        return 'Help';
    }
    if (lower.includes('check') || lower.includes('confirm') || lower.includes('done') || lower.includes('ok') || lower.includes('approve') || lower.includes('check-circle')) {
        return 'Confirm';
    }
    if (lower.includes('calendar') || lower.includes('date') || lower.includes('schedule')) {
        return 'Calendar';
    }
    if (lower.includes('mail') || lower.includes('envelope') || lower.includes('message') || lower.includes('inbox') || lower.includes('chat')) {
        return 'Message';
    }
    if (lower.includes('phone') || lower.includes('call') || lower.includes('telephone')) {
        return 'Call';
    }
    if (lower.includes('lock') || lower.includes('secure')) {
        return 'Lock';
    }
    if (lower.includes('unlock') || lower.includes('open-lock')) {
        return 'Unlock';
    }
    if (lower.includes('star') || lower.includes('favorite') || lower.includes('bookmark')) {
        return 'Favorite';
    }
    if (lower.includes('heart') || lower.includes('like')) {
        return 'Like';
    }
    if (lower.includes('menu') || lower.includes('hamburger') || lower.includes('bars') || lower.includes('nav-icon')) {
        return 'Menu';
    }
    if (lower.includes('refresh') || lower.includes('sync') || lower.includes('reload') || lower.includes('cycle')) {
        return 'Refresh';
    }
    if (lower.includes('undo') || lower.includes('rollback')) {
        return 'Undo';
    }
    if (lower.includes('folder') || lower.includes('directory')) {
        return 'Folder';
    }
    if (lower.includes('file') || lower.includes('document') || lower.includes('paper')) {
        return 'Document';
    }
    if (lower.includes('eye-slash') || lower.includes('hide') || lower.includes('invisible')) {
        return 'Hide';
    }
    if (lower.includes('eye') || lower.includes('view') || lower.includes('show') || lower.includes('visible')) {
        return 'View';
    }
    if (lower.includes('cart') || lower.includes('basket') || lower.includes('shopping')) {
        return 'Cart';
    }
    if (lower.includes('filter') || lower.includes('funnel')) {
        return 'Filter';
    }
    if (lower.includes('sort') || lower.includes('order')) {
        return 'Sort';
    }
    if (lower.includes('copy') || lower.includes('clone') || lower.includes('duplicate')) {
        return 'Copy';
    }
    if (lower.includes('paste') || lower.includes('clipboard')) {
        return 'Paste';
    }
    if (lower.includes('cloud') || lower.includes('backup')) {
        return 'Cloud';
    }
    if (lower.includes('map') || lower.includes('pin') || lower.includes('location') || lower.includes('marker')) {
        return 'Location';
    }
    if (lower.includes('camera') || lower.includes('photo') || lower.includes('image')) {
        return 'Camera';
    }
    if (lower.includes('microphone') || lower.includes('mic') || lower.includes('audio')) {
        return 'Microphone';
    }
    if (lower.includes('volume') || lower.includes('speaker') || lower.includes('mute') || lower.includes('sound')) {
        return 'Volume';
    }
    if (lower.includes('sun') || lower.includes('brightness') || lower.includes('light-mode')) {
        return 'Light Mode';
    }
    if (lower.includes('moon') || lower.includes('dark-mode')) {
        return 'Dark Mode';
    }
    if (lower.includes('key')) {
        return 'Key';
    }
    if (lower.includes('print')) {
        return 'Print';
    }
    if (lower.includes('history') || lower.includes('clock') || lower.includes('recent')) {
        return 'History';
    }
    if (lower.includes('attach') || lower.includes('paperclip')) {
        return 'Attachment';
    }
    if (lower.includes('link') || lower.includes('chain')) {
        return 'Link';
    }
    if (lower.includes('chevron-down') || lower.includes('arrow-down') || lower.includes('expand-more')) {
        return 'Expand';
    }
    if (lower.includes('chevron-up') || lower.includes('arrow-up') || lower.includes('expand-less')) {
        return 'Collapse';
    }
    if (lower.includes('dot-circle') || lower.includes('radio-button')) {
        return 'Radio';
    }
    if (lower.includes('check-square') || lower.includes('checkbox')) {
        return 'Checkbox';
    }

    return null;
}

function capitalizeWord(word) {
    if (!word) return '';
    return word.charAt(0).toUpperCase() + word.slice(1);
}

/**
 * Checks if an element is within the current visible viewport
 */
function isElementInViewport(el) {
    if (!el || !el.getBoundingClientRect) return false;
    const rect = el.getBoundingClientRect();
    const windowHeight = window.innerHeight || document.documentElement.clientHeight;
    const windowWidth = window.innerWidth || document.documentElement.clientWidth;
    return (
        rect.top < windowHeight &&
        rect.bottom > 0 &&
        rect.left < windowWidth &&
        rect.right > 0
    );
}

/**
 * Pure DOM recursive text scanner.
 * Extracts raw texts, headings, button/link labels, inputs, alt-texts, and icons.
 */
function scanPageText() {
    const detected = [];
    const seenText = new Set();
    const allElements = getAllElements(document.body);
    textElementRegistry.clear();
    let textId = 0;

    allElements.forEach(el => {
        if (!isElementVisible(el)) return;
        if (!isElementInViewport(el)) return;

        const tagName = el.tagName.toLowerCase();
        let text = "";
        let type = "text";

        // 1. Inputs/Fields
        if (['input', 'textarea', 'select'].includes(tagName) || el.isContentEditable) {
            type = "input";
            if (tagName === 'input' && (el.type === 'checkbox' || el.type === 'radio')) {
                const labelProps = getAccessibleProperties(el);
                text = labelProps.name || el.value || "";
            } else if (tagName === 'select') {
                const selectedOpt = el.options[el.selectedIndex];
                text = selectedOpt ? selectedOpt.text.trim() : (el.placeholder || "");
            } else {
                text = el.value || el.placeholder || el.innerText || "";
            }
        }
        // 2. Headings
        else if (/^h[1-6]$/.test(tagName)) {
            type = "heading";
            text = el.innerText || el.textContent || "";
        }
        // 3. Buttons & Links
        else if (tagName === 'button' || tagName === 'a' || el.getAttribute('role') === 'button') {
            type = "button";
            text = el.innerText || el.textContent || getElementLabel(el) || "";
        }
        // 4. Images/Icons
        else if (tagName === 'img' || tagName === 'svg' || tagName === 'i' || isStandaloneIconButton(el)) {
            type = "image";
            text = getElementLabel(el) || "";
            if (text.startsWith("Unlabeled")) {
                text = ""; // ignore generic unlabeled elements
            }
        }
        // 5. Standard Text Elements
        else {
            if (['p', 'span', 'li', 'td', 'th', 'label', 'code', 'div'].includes(tagName)) {
                let directText = "";
                for (const node of el.childNodes) {
                    if (node.nodeType === Node.TEXT_NODE) {
                        directText += node.nodeValue;
                    }
                }
                directText = directText.replace(/\s+/g, ' ').trim();

                if (directText.length > 0) {
                    text = directText;
                } else if (el.children.length === 0) {
                    text = (el.innerText || el.textContent || "").trim();
                }
            }
        }

        // Clean up text
        text = text.replace(/\s+/g, ' ').trim();

        // Length limit to avoid spamming
        if (text && text.length > 0 && text.length < 2000) {
            let rect = { top: 0, left: 0, width: 0, height: 0 };
            try {
                const r = el.getBoundingClientRect();
                rect = { top: r.top, left: r.left, width: r.width, height: r.height };
            } catch (e) { }


            const dedupeKey = `${type}:${text}`;
            if (!seenText.has(dedupeKey)) {
                detected.push({
                    id: `text_${textId}`,
                    text: text,
                    type: type,
                    tagName: tagName,
                    className: el.className || "",
                    rect: rect
                });
                textElementRegistry.set(`text_${textId}`, el);
                seenText.add(dedupeKey);
                textId++;
            }
        }
    });

    return detected;
}

/**
 * Highlight a specific scanned text element on the webpage
 */
function highlightTextElementById(elementId) {
    try {
        const element = textElementRegistry.get(elementId) || elementRegistry.get(elementId);
        if (!element) {
            return { status: 'FAILED', error: 'Element not found in registry' };
        }
        element.scrollIntoView({ behavior: 'smooth', block: 'center' });
        highlightElement(element);
        setTimeout(() => {
            element.style.outline = '';
            element.style.backgroundColor = '';
        }, 1500);
        return { status: 'SUCCESS' };
    } catch (error) {
        return { status: 'FAILED', error: error.message };
    }
}

// ═══════════════════════════════════════════════════════════
//  HOVER-TO-REVEAL ELEMENT SCANNER HELPERS
// ═══════════════════════════════════════════════════════════

/**
 * Fast check if there are CSS rules containing :hover selectors targeting this element
 */
function hasHoverCSSRule(el) {
    try {
        const classes = Array.from(el.classList || []);
        if (classes.length === 0 && !el.id && el.tagName.toLowerCase() !== 'a' && el.tagName.toLowerCase() !== 'button') {
            return false;
        }
        for (const sheet of document.styleSheets) {
            try {
                const rules = sheet.cssRules || sheet.rules;
                if (!rules) continue;
                for (const rule of rules) {
                    if (rule.selectorText && rule.selectorText.includes(':hover')) {
                        const lowerSel = rule.selectorText.toLowerCase();
                        if (el.id && lowerSel.includes(`#${el.id.toLowerCase()}`)) return true;
                        for (const cls of classes) {
                            if (lowerSel.includes(`.${cls.toLowerCase()}`)) return true;
                        }
                        if (lowerSel.includes(el.tagName.toLowerCase())) return true;
                    }
                }
            } catch (e) { }

        }
    } catch (e) { }

    return false;
}

/**
 * Try simulating hover on the element's parent hierarchy to see if it becomes visible
 */
function checkHoverVisibility(el) {
    try {
        // We only want to test hover on interactive elements (buttons, links, inputs, dropdowns)
        const tagName = el.tagName.toLowerCase();
        const dropdownSelector = 'select, [role="combobox"], [role="listbox"], [aria-haspopup="listbox"], [aria-haspopup="menu"], .dropdown, [aria-expanded], .ember-power-select-trigger, .ember-basic-dropdown-trigger, [class*="power-select-trigger"], [data-ebd-id]';
        const textFieldSelector = 'input:not([type="hidden"]):not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"]):not([type="reset"]):not([type="file"]):not([type="image"]), textarea, [contenteditable]:not([contenteditable="false"]), [role="textbox"], [role="searchbox"]';
        const buttonSelector = 'button, a[role="button"], [role="button"], input[type="button"], input[type="submit"], input[type="reset"], input[type="image"], a[href]';
        const otherSelector = 'input[type="checkbox"], input[type="radio"]';

        let matchesInteractive = el.matches(dropdownSelector) || el.matches(textFieldSelector) || el.matches(buttonSelector) || el.matches(otherSelector) || isStandaloneIconButton(el) || isCustomClickableElement(el);
        if (!matchesInteractive) return false;

        // Parent must be visible to receive hover interaction
        if (!el.parentElement || !isElementVisible(el.parentElement)) return false;

        let currentParent = el;
        for (let depth = 0; depth < 5; depth++) {
            if (!currentParent || currentParent === document.body) break;

            // Dispatch hover events
            const events = ['pointerover', 'mouseover', 'pointerenter', 'mouseenter'];
            events.forEach(type => {
                currentParent.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, composed: true }));
                currentParent.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, composed: true }));
            });

            // Check if the element is visible now
            if (isElementVisible(el)) {
                // Restore state of parent afterwards by triggering mouseout/mouseleave
                const leaveEvents = ['pointerout', 'mouseout', 'pointerleave', 'mouseleave'];
                leaveEvents.forEach(type => {
                    currentParent.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, composed: true }));
                    currentParent.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, composed: true }));
                });
                console.log(`[SamTools] Detected hover-hidden element via parent hover:`, el);
                return true;
            }

            // Restore parent hover state if it didn't make the element visible
            const leaveEvents = ['pointerout', 'mouseout', 'pointerleave', 'mouseleave'];
            leaveEvents.forEach(type => {
                currentParent.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, composed: true }));
                currentParent.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, composed: true }));
            });

            currentParent = currentParent.parentElement;
        }
    } catch (e) {
        console.error("Error in checkHoverVisibility:", e);
    }
    return false;
}

/**
 * Check if an invisible element is a potential hover-reveal element
 */
function isPotentialHoverRevealElement(el) {
    try {
        const tagName = el.tagName.toLowerCase();
        if (['script', 'style', 'meta', 'link', 'head', 'html', 'body'].includes(tagName)) return false;

        const dropdownSelector = 'select, [role="combobox"], [role="listbox"], [aria-haspopup="listbox"], [aria-haspopup="menu"], .dropdown, [aria-expanded], .ember-power-select-trigger, .ember-basic-dropdown-trigger, [class*="power-select-trigger"], [data-ebd-id]';
        const textFieldSelector = 'input:not([type="hidden"]):not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"]):not([type="reset"]):not([type="file"]):not([type="image"]), textarea, [contenteditable]:not([contenteditable="false"]), [role="textbox"], [role="searchbox"]';
        const buttonSelector = 'button, a[role="button"], [role="button"], input[type="button"], input[type="submit"], input[type="reset"], input[type="image"], a[href]';
        const otherSelector = 'input[type="checkbox"], input[type="radio"]';

        let matchesInteractive = el.matches(dropdownSelector) || el.matches(textFieldSelector) || el.matches(buttonSelector) || el.matches(otherSelector) || isStandaloneIconButton(el) || isCustomClickableElement(el);
        if (!matchesInteractive) return false;

        // Strictly filter: Parent must be visible!
        if (!el.parentElement || !isElementVisible(el.parentElement)) return false;

        // Limit to CSS stylesheets hover rules or specific hover/reveal classes
        const classStr = (el.className || '').toString().toLowerCase();
        const hasHoverClass = ['hover', 'reveal', 'dropdown-menu', 'tooltip', 'popover', 'collapse', 'hide', 'show'].some(word => classStr.includes(word));

        if (hasHoverClass || hasHoverCSSRule(el)) {
            // Since it's invisible, verify it has a valid label/text so we don't scan empty spacer divs.
            const label = getElementLabel(el);
            if (!label || label.trim().length === 0 || label.toLowerCase().includes('unlabeled')) {
                const text = (el.innerText || el.textContent || '').trim();
                if (text.length === 0 && !el.getAttribute('aria-label') && !el.placeholder) {
                    return false;
                }
            }
            return true;
        }
    } catch (e) {
        return false;
    }
    return false;
}

/**
 * Ensure the element is visible on hover by simulating hover on its parent hierarchy
 * and forcing style overrides if necessary
 */
async function ensureElementHoverVisible(el) {
    if (!el) return;

    // NEVER force-reveal elements that are intentionally hidden by the website.
    // These are SSR fallback textareas, hidden accessibility elements, etc.
    // Forcing them visible corrupts the page state and breaks all future scans.
    const cls = typeof el.className === 'string' ? el.className.toLowerCase() : '';
    if (cls.includes('fallback') || cls.includes('sr-only') || cls.includes('visually-hidden')) {
        console.log(`[SamTools] Skipping force-reveal for intentionally hidden element: ${el.className}`);
        return;
    }

    // Check if it is currently invisible
    const isVisible = (element) => {
        try {
            if (element.offsetHeight === 0 || element.offsetWidth === 0) {
                const style = window.getComputedStyle(element);
                if (style.position !== 'fixed') return false;
            }
            const style = window.getComputedStyle(element);
            if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
            return true;
        } catch (e) {
            return false;
        }
    };

    if (isVisible(el)) return;

    console.log(`[SamTools] Element is invisible. Simulating hover on parents to reveal...`);

    let currentParent = el.parentElement;
    for (let depth = 0; depth < 5; depth++) {
        if (!currentParent || currentParent === document.body) break;

        const events = ['pointerover', 'mouseover', 'pointerenter', 'mouseenter'];
        events.forEach(type => {
            currentParent.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, composed: true }));
            currentParent.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, composed: true }));
        });

        currentParent = currentParent.parentElement;
    }

    await new Promise(resolve => setTimeout(resolve, 150));

    if (!isVisible(el)) {
        console.log(`[SamTools] Element still invisible. Forcing CSS visibility overrides.`);
        try {
            el.style.setProperty('display', 'inline-block', 'important');
            el.style.setProperty('opacity', '1', 'important');
            el.style.setProperty('visibility', 'visible', 'important');
            const rect = el.getBoundingClientRect();
            if (rect.width === 0 || rect.height === 0) {
                el.style.setProperty('min-width', '20px', 'important');
                el.style.setProperty('min-height', '20px', 'important');
            }
        } catch (e) {
            console.error("Error forcing element styles:", e);
        }
    }
}

/**
 * Detect text inputs that exhibit dropdown properties (e.g. searchable dropdowns, autocomplete comboboxes)
 */
function isSearchableDropdownInput(el) {
    if (!el) return false;
    const tagName = el.tagName.toLowerCase();
    if (tagName !== 'input' && tagName !== 'textarea' && !el.hasAttribute('contenteditable')) return false;

    const role = el.getAttribute('role') || '';
    const ariaHasPopup = el.getAttribute('aria-haspopup') || '';
    const ariaExpanded = el.getAttribute('aria-expanded') || '';
    const ariaAutocomplete = el.getAttribute('aria-autocomplete') || '';
    const className = (el.className || '').toString().toLowerCase();
    const id = (el.id || '').toString().toLowerCase();
    const dataTestId = (el.getAttribute('data-test-id') || '').toString().toLowerCase();

    // 1. Explicit ARIA Roles for combobox / searchable dropdowns
    if (role === 'combobox' || role === 'listbox' || ariaAutocomplete === 'list' || ariaAutocomplete === 'both') {
        return true;
    }

    // 2. Has aria-haspopup or aria-expanded (indicating it toggles a popover/list)
    if ((ariaHasPopup && ariaHasPopup !== 'false') || ariaExpanded !== '') {
        return true;
    }

    // 3. Class or ID/test-id contains select/dropdown/combobox/autocomplete indicators
    const hasDropdownKeyword = ['select', 'combobox', 'dropdown', 'autocomplete', 'power-select', 'search-select'].some(keyword =>
        className.includes(keyword) || id.includes(keyword) || dataTestId.includes(keyword)
    );
    if (hasDropdownKeyword) {
        return true;
    }

    // 4. Input with list attribute (datalist)
    if (el.hasAttribute('list')) {
        return true;
    }

    return false;
}

// ─── Option Text Caching & Mutation Observer ───
function isOptionElement(el) {
    if (!el || el.nodeType !== 1) return false;
    const tagName = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || '';
    const className = (el.className || '').toString().toLowerCase();
    const id = (el.id || '').toString().toLowerCase();

    // Exclude wrappers and containers explicitly
    if (tagName === 'ul' || tagName === 'ol' || tagName === 'select' || role === 'listbox' || role === 'menu' || role === 'group') {
        return false;
    }

    if (className.includes('options') || id.includes('options') ||
        className.includes('menu') || className.includes('list') ||
        className.includes('container') || className.includes('wrapper') ||
        className.includes('dropdown-content') || id.includes('dropdown-content')) {
        return false;
    }

    // Exclude if it contains other options (it's a container)
    try {
        if (el.children.length > 0 && el.querySelector('[role="option"], li[class*="option"], .dropdown-item, option')) {
            return false;
        }
    } catch (e) { }


    return tagName === 'option' || role === 'option' || className.includes('option') || id.includes('option') || className.includes('dropdown-item');
}

function cacheOptionTexts(root = document.body) {
    if (!root) return;
    try {
        const list = [];
        if (isOptionElement(root)) {
            list.push(root);
        }
        const desc = root.querySelectorAll('option, [role="option"], [class*="option"], [id*="option"]');
        list.push(...Array.from(desc));

        list.forEach(opt => {
            const text = (opt.innerText || opt.textContent || '').trim();
            if (text.length > 0) {
                // Generate a selector or ID to cache it by
                const id = opt.id;
                if (id) {
                    optionTextCache.set(id, text);
                }
                const selector = generateSelector(opt);
                if (selector) {
                    optionTextCache.set(selector, text);
                }
            }
        });
    } catch (e) { }

}

// Run initial caching if document is loaded
if (document.body) {
    cacheOptionTexts(document.body);
}

// Observe mutations to cache option texts dynamically as dropdowns are opened/closed
try {
    const observer = new MutationObserver((mutations) => {
        for (const mutation of mutations) {
            if (mutation.addedNodes && mutation.addedNodes.length > 0) {
                for (const node of mutation.addedNodes) {
                    if (node.nodeType === 1) { // Element node
                        cacheOptionTexts(node);
                    }
                }
            }
        }
    });
    observer.observe(document.documentElement, {
        childList: true,
        subtree: true
    });
} catch (e) { }


// ═══════════════════════════════════════════════════════════
//  INSPECT ELEMENT ENGINE (SamTools)
// ═══════════════════════════════════════════════════════════

async function _runElementPickMode() {
    return new Promise((resolve) => {
        const overlay = document.createElement('div');
        overlay.id = 'samtools-picker-overlay';
        overlay.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483647;border:2px solid #22d3ee;background:rgba(34,211,238,0.14);border-radius:4px;transition:all 60ms ease;display:none;';
        document.documentElement.appendChild(overlay);

        const cleanup = () => {
            document.removeEventListener('mousemove', onMove, true);
            document.removeEventListener('click', onPick, true);
            document.removeEventListener('keydown', onKey, true);
            overlay.remove();
        };
        const onMove = (e) => {
            const el = elementFromPointShadows(e.clientX, e.clientY);
            if (!el || el === overlay) return;
            const r = el.getBoundingClientRect();
            overlay.style.display = 'block';
            overlay.style.left = `${r.left}px`;
            overlay.style.top = `${r.top}px`;
            overlay.style.width = `${r.width}px`;
            overlay.style.height = `${r.height}px`;
        };
        const onPick = (e) => {
            e.preventDefault();
            e.stopPropagation();
            const picked = elementFromPointShadows(e.clientX, e.clientY);
            cleanup();
            resolve(picked || null);
        };
        const onKey = (e) => {
            if (e.key === 'Escape') {
                cleanup();
                resolve(null);
            }
        };

        document.addEventListener('mousemove', onMove, true);
        document.addEventListener('click', onPick, true);
        document.addEventListener('keydown', onKey, true);
    });
}

async function inspectPageElements(payload) {
    const selectorQuery = payload?.selector || payload?.query;
    const reqAction = payload?.action ? String(payload.action).toLowerCase().trim() : '';
    const reqValue = payload?.value !== undefined && payload?.value !== null ? String(payload.value) : '';
    const hasPoint = payload?.x !== undefined && payload?.y !== undefined && payload?.x !== null && payload?.y !== null;
    const isPick = Boolean(payload?.pick);

    const pageInfo = {
        title: document.title,
        url: window.location.href,
        domain: window.location.hostname,
        viewport: {
            width: window.innerWidth,
            height: window.innerHeight
        }
    };

    function inspectSingleElement(el) {
        if (!el || !(el instanceof Element)) return null;
        const rect = el.getBoundingClientRect();
        const computed = window.getComputedStyle(el);
        const attrs = {};
        if (el.attributes) {
            for (let i = 0; i < el.attributes.length; i++) {
                const attr = el.attributes[i];
                attrs[attr.name] = attr.value;
            }
        }

        const exactSelectors = buildExactSelectors(el);
        const isVisible = rect.width > 0 && rect.height > 0 && computed.display !== 'none' && computed.visibility !== 'hidden' && computed.opacity !== '0';
        const inViewport = rect.top < window.innerHeight && rect.bottom > 0 && rect.left < window.innerWidth && rect.right > 0;

        return {
            tag: el.tagName,
            id: el.id || null,
            name: el.getAttribute('name') || null,
            type: el.getAttribute('type') || null,
            selector: exactSelectors.css,
            xpath: exactSelectors.xpath,
            selectors: exactSelectors,
            matchCount: exactSelectors.match_count,
            text: (el.innerText || el.textContent || '').trim().substring(0, 200),
            value: el.value !== undefined ? String(el.value).substring(0, 200) : undefined,
            placeholder: el.getAttribute('placeholder') || null,
            attributes: attrs,
            classes: el.className && typeof el.className === 'string' ? el.className.trim().split(/\s+/).filter(Boolean) : [],
            rect: {
                x: Math.round(rect.x),
                y: Math.round(rect.y),
                centerX: Math.round(rect.x + rect.width / 2),
                centerY: Math.round(rect.y + rect.height / 2),
                width: Math.round(rect.width),
                height: Math.round(rect.height),
                top: Math.round(rect.top),
                left: Math.round(rect.left),
                bottom: Math.round(rect.bottom),
                right: Math.round(rect.right)
            },
            styles: {
                display: computed.display,
                visibility: computed.visibility,
                position: computed.position,
                zIndex: computed.zIndex,
                color: computed.color,
                backgroundColor: computed.backgroundColor,
                fontSize: computed.fontSize,
                cursor: computed.cursor,
                opacity: computed.opacity,
                pointerEvents: computed.pointerEvents
            },
            accessibility: {
                role: el.getAttribute('role') || computed.role || null,
                ariaLabel: el.getAttribute('aria-label') || null,
                ariaExpanded: el.getAttribute('aria-expanded') || null,
                ariaChecked: el.getAttribute('aria-checked') || null,
                disabled: el.hasAttribute('disabled')
            },
            isVisible: isVisible,
            isInViewport: inViewport
        };
    }

    async function maybeRunInspectAction(domEl) {
        if (!reqAction || !domEl) return null;
        await ensureElementHoverVisible(domEl);
        highlightTargetElement(domEl);
        if (reqAction === 'type' || reqAction === 'fill') {
            await simulateTyping(domEl, reqValue);
            return `Typed into inspected <${domEl.tagName.toLowerCase()}>`;
        }
        if (reqAction === 'clear') {
            await simulateClear(domEl);
            return `Cleared inspected <${domEl.tagName.toLowerCase()}>`;
        }
        if (reqAction === 'hover') {
            const hoverWin = (domEl.ownerDocument && domEl.ownerDocument.defaultView) || window;
            const r = domEl.getBoundingClientRect();
            domEl.dispatchEvent(new MouseEvent('mouseover', { view: hoverWin, bubbles: true, cancelable: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 }));
            return `Hovered inspected <${domEl.tagName.toLowerCase()}>`;
        }
        await simulateClick(domEl);
        return `Clicked inspected <${domEl.tagName.toLowerCase()}>`;
    }

    // 0a. Interactive pick mode
    if (isPick) {
        const picked = await _runElementPickMode();
        if (!picked) return { status: 'FAILED', error: 'Element picker cancelled.' };
        const actionResult = await maybeRunInspectAction(picked);
        const info = inspectSingleElement(picked);
        return {
            status: 'SUCCESS',
            page: pageInfo,
            totalFound: info ? 1 : 0,
            elements: info ? [info] : [],
            action_result: actionResult,
        };
    }

    // 0b. Point coordinate inspection
    if (hasPoint) {
        const ptEl = elementFromPointShadows(Number(payload.x), Number(payload.y));
        const actionResult = await maybeRunInspectAction(ptEl);
        const info = inspectSingleElement(ptEl);
        return {
            status: ptEl ? 'SUCCESS' : 'FAILED',
            page: pageInfo,
            totalFound: info ? 1 : 0,
            elements: info ? [info] : [],
            action_result: actionResult,
            ...(ptEl ? {} : { error: `No element at (${payload.x}, ${payload.y})` }),
        };
    }

    // 1. If a specific selector or label/XPath query was requested:
    if (selectorQuery) {
        let matching = [];
        const resolved = resolveTargetSelector(selectorQuery, reqAction || 'click');
        if (resolved) {
            matching = [resolved];
        } else {
            matching = querySelectorAllShadows(selectorQuery, document).slice(0, 50);
            if (matching.length === 0) {
                const robust = findRobustElement(selectorQuery, reqAction || 'click');
                if (robust) matching = [robust];
            }
        }
        const inspected = matching.map(inspectSingleElement).filter(Boolean);
        let actionResult = null;
        if (reqAction && matching.length > 0) {
            const actTarget = matching.find(m => inspectSingleElement(m)?.isVisible) || matching[0];
            actionResult = await maybeRunInspectAction(actTarget);
        }
        return {
            status: matching.length > 0 ? 'SUCCESS' : 'FAILED',
            page: pageInfo,
            query: selectorQuery,
            totalFound: matching.length,
            elements: inspected,
            action_result: actionResult,
            ...(matching.length === 0 ? { error: `No element matching '${selectorQuery}'` } : {}),
        };
    }

    // 2. Full structured inspection of notable elements (across Shadow DOM too):
    const activeEl = document.activeElement && document.activeElement !== document.body ? inspectSingleElement(document.activeElement) : null;
    const elementsToInspect = [];
    const seen = new Set();

    function addIfNew(el) {
        if (!el || seen.has(el)) return;
        seen.add(el);
        const info = inspectSingleElement(el);
        if (info) elementsToInspect.push(info);
    }

    querySelectorAllShadows('input, textarea, select, button, a[href], [role="button"], [role="link"], [role="searchbox"], [role="combobox"], [tabindex="0"], summary').forEach(addIfNew);
    querySelectorAllShadows('h1, h2, h3, header, nav, main, footer, dialog, [role="dialog"]').forEach(addIfNew);
    querySelectorAllShadows('form').forEach(addIfNew);

    const summaryLines = [
        `[INSPECTED WEBPAGE: ${pageInfo.title}] (${pageInfo.url})`,
        `Viewport: ${pageInfo.viewport.width}x${pageInfo.viewport.height}`,
        activeEl ? `Active Focus Element: <${activeEl.tag.toLowerCase()}${activeEl.id ? ` id="${activeEl.id}"` : ''}>` : `Active Focus Element: Body`,
        `\n[INSPECTED ELEMENTS: ${elementsToInspect.length} found]`
    ];

    elementsToInspect.slice(0, 100).forEach((el, idx) => {
        let desc = `${idx + 1}. <${el.tag.toLowerCase()}`;
        if (el.id) desc += ` id="${el.id}"`;
        if (el.name) desc += ` name="${el.name}"`;
        if (el.type) desc += ` type="${el.type}"`;
        desc += `> css="${el.selector}"`;
        if (el.text) desc += ` text="${el.text.substring(0, 40)}"`;
        if (el.value) desc += ` value="${el.value.substring(0, 40)}"`;
        desc += ` (${el.rect.width}x${el.rect.height} at ${el.rect.x},${el.rect.y})`;
        if (!el.isVisible) desc += ` [HIDDEN]`;
        if (!el.isInViewport) desc += ` [OFFSCREEN]`;
        summaryLines.push(desc);
    });

    return {
        status: 'SUCCESS',
        page: pageInfo,
        activeElement: activeEl,
        total: elementsToInspect.length,
        summary: summaryLines.join('\n'),
        elements: elementsToInspect
    };
}

// ═══════════════════════════════════════════════════════════
//  DEVTOOLS RECORDER ENGINE (SamTools)
// ═══════════════════════════════════════════════════════════

let isBrowserRecording = false;
let recorderBannerEl = null;
let currentRecordedSteps = [];
let lastInputTimer = null;
let lastInputStep = null;

function computeRecorderSelectors(element) {
    if (!element || !(element instanceof Element)) return [];
    const selectors = [];
    const exact = buildExactSelectors(element);

    // 1. ARIA Selector: aria/<name>
    const ariaName = getAriaAccessibleName(element);
    if (ariaName) {
        selectors.push([`aria/${ariaName}`]);
    }

    // 1b. Verified unique CSS selector from shared engine
    if (exact.css) {
        selectors.push([exact.css]);
    }

    // 2. Pierce / Shadow DOM Selector: pierce/<selector>
    const pierceSel = getPierceSelector(element);
    if (pierceSel) {
        selectors.push([`pierce/${pierceSel}`]);
    }

    // 3. ID selector
    if (element.id && !element.id.match(/^[0-9]/) && !element.id.includes(':')) {
        selectors.push([`#${CSS.escape(element.id)}`]);
    }

    // 4. Data attributes (e.g. data-testid, data-qa)
    const testId = element.getAttribute('data-testid') || element.getAttribute('data-test-id') || element.getAttribute('data-qa');
    if (testId) {
        selectors.push([`[data-testid="${testId}"]`]);
    }

    // 5. Name attribute (for form inputs)
    if (element.getAttribute('name')) {
        selectors.push([`${element.tagName.toLowerCase()}[name="${element.getAttribute('name')}"]`]);
    }

    // 6. Distinct CSS classes selector
    if (element.className && typeof element.className === 'string') {
        const classes = element.className.trim().split(/\s+/).filter(c => c && !c.includes(':') && !c.includes('/'));
        if (classes.length > 0) {
            selectors.push([`${element.tagName.toLowerCase()}.${classes.slice(0, 2).map(c => CSS.escape(c)).join('.')}`]);
        }
    }

    // 7. Text selector (for buttons, links, tabs)
    const text = (element.innerText || element.textContent || '').trim();
    if (text && text.length > 0 && text.length <= 40 && ['button', 'a', 'span', 'label', 'li'].includes(element.tagName.toLowerCase())) {
        selectors.push([`text/${text}`]);
    }

    // 8. XPath selector
    const xpath = getXPathForElement(element);
    if (xpath) {
        selectors.push([`xpath/${xpath}`]);
    }

    // Fallback if none found
    if (selectors.length === 0) {
        selectors.push([element.tagName.toLowerCase()]);
    }

    return selectors;
}

function getAriaAccessibleName(el) {
    if (!el) return '';
    // 1. aria-label
    if (el.getAttribute('aria-label')) {
        return el.getAttribute('aria-label').trim();
    }
    // 2. aria-labelledby
    const labelledby = el.getAttribute('aria-labelledby');
    if (labelledby) {
        const labelEl = document.getElementById(labelledby);
        if (labelEl) return (labelEl.innerText || labelEl.textContent || '').trim();
    }
    // 3. placeholder
    if (el.getAttribute('placeholder')) {
        return el.getAttribute('placeholder').trim();
    }
    // 4. Associated <label>
    if (el.id) {
        const labelEl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
        if (labelEl) return (labelEl.innerText || labelEl.textContent || '').trim();
    }
    const parentLabel = el.closest('label');
    if (parentLabel) {
        return (parentLabel.innerText || parentLabel.textContent || '').trim();
    }
    // 5. title attribute
    if (el.getAttribute('title')) {
        return el.getAttribute('title').trim();
    }
    // 6. Button / link innerText
    const tag = el.tagName.toLowerCase();
    if (['button', 'a', 'summary'].includes(tag) || el.getAttribute('role') === 'button') {
        const txt = (el.innerText || el.textContent || '').trim();
        if (txt && txt.length < 80) return txt;
    }
    return '';
}

function getPierceSelector(el) {
    let path = [];
    let curr = el;
    while (curr && curr !== document.body && curr !== document.documentElement) {
        let seg = curr.tagName.toLowerCase();
        if (curr.id && !curr.id.match(/^[0-9]/)) {
            seg += `#${CSS.escape(curr.id)}`;
            path.unshift(seg);
            break;
        } else if (curr.className && typeof curr.className === 'string') {
            const cls = curr.className.trim().split(/\s+/).filter(c => c && !c.includes(':') && !c.includes('/'))[0];
            if (cls) seg += `.${CSS.escape(cls)}`;
        }
        path.unshift(seg);
        if (path.length >= 3) break;
        curr = curr.parentElement;
    }
    return path.join(' ');
}

function getXPathForElement(el) {
    if (el.id && !el.id.match(/^[0-9]/)) return `//*[@id="${el.id}"]`;
    if (el === document.body) return '/html/body';
    let ix = 0;
    const siblings = el.parentNode ? el.parentNode.childNodes : [];
    for (let i = 0; i < siblings.length; i++) {
        const sibling = siblings[i];
        if (sibling === el) {
            return (el.parentNode ? getXPathForElement(el.parentNode) : '') + '/' + el.tagName.toLowerCase() + '[' + (ix + 1) + ']';
        }
        if (sibling.nodeType === 1 && sibling.tagName === el.tagName) {
            ix++;
        }
    }
    return '';
}

function onRecorderClick(e) {
    if (!isBrowserRecording) return;
    if (e.target && (e.target.closest('#samtools-recorder-banner') || e.target.closest('#samtools-glow-overlay') || e.target.closest('#nick-robin-glow-overlay'))) {
        return;
    }

    const rect = e.target.getBoundingClientRect();
    const offsetX = Math.round((e.clientX - rect.left) * 100) / 100;
    const offsetY = Math.round((e.clientY - rect.top) * 100) / 100;

    const step = {
        type: 'click',
        target: 'main',
        selectors: computeRecorderSelectors(e.target),
        offsetX: isNaN(offsetX) ? 0 : offsetX,
        offsetY: isNaN(offsetY) ? 0 : offsetY,
        button: e.button === 2 ? 'secondary' : (e.button === 1 ? 'auxiliary' : 'primary')
    };

    currentRecordedSteps.push(step);
    chrome.runtime.sendMessage({ action: 'RECORD_STEP', payload: step }).catch(() => {});
}

function onRecorderInput(e) {
    if (!isBrowserRecording) return;
    const el = e.target;
    if (!el || (!['input', 'textarea', 'select'].includes(el.tagName?.toLowerCase()) && !el.isContentEditable)) {
        return;
    }

    const val = el.isContentEditable ? el.innerText : el.value;
    const selectors = computeRecorderSelectors(el);

    if (lastInputTimer) clearTimeout(lastInputTimer);
    lastInputStep = {
        type: 'change',
        target: 'main',
        value: val,
        selectors: selectors
    };

    lastInputTimer = setTimeout(() => {
        if (lastInputStep) {
            currentRecordedSteps.push(lastInputStep);
            chrome.runtime.sendMessage({ action: 'RECORD_STEP', payload: lastInputStep }).catch(() => {});
            lastInputStep = null;
        }
    }, 400);
}

function onRecorderChange(e) {
    if (!isBrowserRecording) return;
    const el = e.target;
    if (!el) return;

    if (lastInputTimer) {
        clearTimeout(lastInputTimer);
        lastInputTimer = null;
    }

    const val = el.type === 'checkbox' ? el.checked : (el.isContentEditable ? el.innerText : el.value);
    const step = {
        type: 'change',
        target: 'main',
        value: val,
        selectors: computeRecorderSelectors(el)
    };

    currentRecordedSteps.push(step);
    chrome.runtime.sendMessage({ action: 'RECORD_STEP', payload: step }).catch(() => {});
    lastInputStep = null;
}

function onRecorderKeyDown(e) {
    if (!isBrowserRecording) return;
    const specialKeys = ['Enter', 'Tab', 'Escape', 'ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight', 'Backspace', 'Delete'];
    if (specialKeys.includes(e.key)) {
        if (lastInputStep) {
            currentRecordedSteps.push(lastInputStep);
            chrome.runtime.sendMessage({ action: 'RECORD_STEP', payload: lastInputStep }).catch(() => {});
            lastInputStep = null;
        }

        const step = {
            type: 'keyDown',
            target: 'main',
            key: e.key
        };
        currentRecordedSteps.push(step);
        chrome.runtime.sendMessage({ action: 'RECORD_STEP', payload: step }).catch(() => {});
    }
}

function onRecorderKeyUp(e) {
    if (!isBrowserRecording) return;
    const specialKeys = ['Enter', 'Tab', 'Escape', 'ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight'];
    if (specialKeys.includes(e.key)) {
        const step = {
            type: 'keyUp',
            target: 'main',
            key: e.key
        };
        currentRecordedSteps.push(step);
        chrome.runtime.sendMessage({ action: 'RECORD_STEP', payload: step }).catch(() => {});
    }
}

let recorderScrollTimeout = null;
function onRecorderScroll() {
    if (!isBrowserRecording) return;
    if (recorderScrollTimeout) clearTimeout(recorderScrollTimeout);
    recorderScrollTimeout = setTimeout(() => {
        const step = {
            type: 'scroll',
            target: 'main',
            x: Math.round(window.scrollX),
            y: Math.round(window.scrollY)
        };
        currentRecordedSteps.push(step);
        chrome.runtime.sendMessage({ action: 'RECORD_STEP', payload: step }).catch(() => {});
    }, 300);
}

function showRecordingBanner() {
    if (document.getElementById('samtools-recorder-banner')) return;
    const banner = document.createElement('div');
    banner.id = 'samtools-recorder-banner';
    banner.innerHTML = `
        <div style="display:flex; align-items:center; gap:8px;">
            <span style="display:inline-block; width:10px; height:10px; border-radius:50%; background:#ef4444; box-shadow:0 0 10px #ef4444; animation:nr-recorder-pulse 1.2s infinite;"></span>
            <span style="font-weight:600; font-size:12px; letter-spacing:0.5px; color:#ffffff;">DevTools Recorder Active</span>
            <span style="font-size:11px; opacity:0.8; color:#cbd5e1;">(SamTools)</span>
        </div>
    `;
    banner.style.cssText = `
        position: fixed;
        top: 14px;
        right: 18px;
        z-index: 2147483647;
        background: rgba(15, 23, 42, 0.92);
        backdrop-filter: blur(8px);
        color: white;
        padding: 8px 14px;
        border-radius: 9999px;
        border: 1px solid rgba(239, 68, 68, 0.4);
        box-shadow: 0 4px 20px rgba(0, 0, 0, 0.4), 0 0 15px rgba(239, 68, 68, 0.25);
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        pointer-events: none;
        user-select: none;
        transition: all 0.3s ease;
    `;

    if (!document.getElementById('samtools-recorder-pulse-style')) {
        const style = document.createElement('style');
        style.id = 'samtools-recorder-pulse-style';
        style.textContent = `
            @keyframes nr-recorder-pulse {
                0% { transform: scale(0.95); opacity: 0.8; }
                50% { transform: scale(1.3); opacity: 1; }
                100% { transform: scale(0.95); opacity: 0.8; }
            }
        `;
        (document.head || document.documentElement).appendChild(style);
    }

    (document.body || document.documentElement).appendChild(banner);
    recorderBannerEl = banner;
}

function hideRecordingBanner() {
    const banner = document.getElementById('samtools-recorder-banner');
    if (banner) {
        banner.style.opacity = '0';
        banner.style.transform = 'translateY(-10px)';
        setTimeout(() => banner.remove(), 300);
    }
    recorderBannerEl = null;
}

function startBrowserRecording() {
    isBrowserRecording = true;
    currentRecordedSteps = [];

    // Initial viewport & navigate steps
    const viewportStep = {
        type: 'setViewport',
        width: window.innerWidth,
        height: window.innerHeight,
        deviceScaleFactor: window.devicePixelRatio || 1,
        isMobile: false,
        hasTouch: false,
        isLandscape: window.innerWidth > window.innerHeight
    };
    currentRecordedSteps.push(viewportStep);
    chrome.runtime.sendMessage({ action: 'RECORD_STEP', payload: viewportStep }).catch(() => {});

    const navStep = {
        type: 'navigate',
        url: window.location.href,
        assertedEvents: [
            {
                type: 'navigation',
                url: window.location.href,
                title: document.title
            }
        ]
    };
    currentRecordedSteps.push(navStep);
    chrome.runtime.sendMessage({ action: 'RECORD_STEP', payload: navStep }).catch(() => {});

    // Listeners in capture phase
    window.addEventListener('click', onRecorderClick, true);
    window.addEventListener('input', onRecorderInput, true);
    window.addEventListener('change', onRecorderChange, true);
    window.addEventListener('keydown', onRecorderKeyDown, true);
    window.addEventListener('keyup', onRecorderKeyUp, true);
    window.addEventListener('scroll', onRecorderScroll, true);

    showRecordingBanner();
    console.log('[SamTools] Browser recording started.');
}

function stopBrowserRecording() {
    isBrowserRecording = false;

    if (lastInputTimer) {
        clearTimeout(lastInputTimer);
        lastInputTimer = null;
    }
    if (lastInputStep) {
        currentRecordedSteps.push(lastInputStep);
        lastInputStep = null;
    }

    window.removeEventListener('click', onRecorderClick, true);
    window.removeEventListener('input', onRecorderInput, true);
    window.removeEventListener('change', onRecorderChange, true);
    window.removeEventListener('keydown', onRecorderKeyDown, true);
    window.removeEventListener('keyup', onRecorderKeyUp, true);
    window.removeEventListener('scroll', onRecorderScroll, true);

    hideRecordingBanner();
    console.log('[SamTools] Browser recording stopped. Steps recorded:', currentRecordedSteps.length);

    return {
        steps: currentRecordedSteps
    };
}
