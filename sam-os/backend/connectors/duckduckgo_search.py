from __future__ import annotations

import html
import json
import logging
import re
import urllib.parse
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)


def duckduckgo_search(query: str, max_results: int = 5, timeout: float = 10.0) -> dict[str, Any]:
    """Execute fast, free web search using DuckDuckGo without any external API keys or browsers.

    Multi-tier architecture:
    1. Primary: Official `ddgs` library with automated browser TLS impersonation.
    2. Fallback 1: Pure-Python HTTP request against DuckDuckGo HTML/Lite.
    3. Fallback 2: Direct urllib against DuckDuckGo Instant Answer API.
    """
    clean_q = query.strip()
    if not clean_q:
        return {"success": False, "query": query, "count": 0, "results": [], "error": "Empty query"}

    # ---- Tier 1: ddgs library across duckduckgo, auto, yahoo, and startpage backends ----
    try:
        from ddgs import DDGS
        ddgs = DDGS(timeout=int(timeout))
        for backend in ("duckduckgo", "auto", "yahoo", "startpage"):
            try:
                raw_items = list(ddgs.text(clean_q, backend=backend, max_results=max_results))
                if raw_items:
                    results = []
                    for item in raw_items[:max_results]:
                        results.append({
                            "title": str(item.get("title", "")).strip(),
                            "url": str(item.get("href", "")).strip(),
                            "snippet": str(item.get("body", "")).strip(),
                        })
                    return {
                        "success": True,
                        "query": clean_q,
                        "count": len(results),
                        "results": results,
                        "engine": f"ddgs_{backend}",
                    }
            except Exception as be_err:
                logger.debug(f"DDGS backend '{backend}' failed: {be_err}")
                continue
    except Exception as e:
        logger.debug(f"DDGS primary failed: {e}, falling back to HTTP HTML search")

    # ---- Tier 2: Pure-Python HTTP against DuckDuckGo HTML (no external curl/subprocess) ----
    try:
        import requests
        url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(clean_q)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        }
        resp = requests.get(url, headers=headers, timeout=timeout)
        content = resp.text or ""

        results = []
        # Pattern 1: Title in result__a, snippet in result__snippet
        blocks = re.findall(
            r"<h2 class=[\'\"]result__title[\'\"]>\s*<a[^>]*class=[\'\"]result__a[\'\"][^>]*href=[\'\"]([^\'\"]+)[\'\"][^>]*>(.*?)</a>\s*</h2>.*?<a[^>]*class=[\'\"]result__snippet[\'\"][^>]*>(.*?)</a>",
            content,
            re.DOTALL,
        )
        for raw_url, raw_title, raw_snippet in blocks[:max_results]:
            u = raw_url.strip()
            if "uddg=" in u:
                m = re.search(r"uddg=([^&]+)", u)
                if m:
                    u = urllib.parse.unquote(m.group(1))
            t = html.unescape(re.sub(r"<[^>]+>", "", raw_title).strip())
            s = html.unescape(re.sub(r"<[^>]+>", "", raw_snippet).strip())
            results.append({"title": t, "url": u, "snippet": s})

        if results:
            return {
                "success": True,
                "query": clean_q,
                "count": len(results),
                "results": results,
                "engine": "curl_html",
            }
    except Exception as e:
        logger.debug(f"curl HTML fallback failed: {e}")

    # ---- Tier 3: DuckDuckGo Instant Answer API ----
    try:
        api_url = f"https://api.duckduckgo.com/?q={urllib.parse.quote(clean_q)}&format=json&no_html=1&skip_disambig=1"
        req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))

        results = []
        if data.get("AbstractText"):
            results.append({
                "title": data.get("Heading") or clean_q,
                "url": data.get("AbstractURL") or "https://duckduckgo.com",
                "snippet": data.get("AbstractText"),
            })

        for topic in data.get("RelatedTopics", []):
            if isinstance(topic, dict) and topic.get("Text") and topic.get("FirstURL"):
                results.append({
                    "title": topic.get("Text", "").split(" - ")[0],
                    "url": topic.get("FirstURL", ""),
                    "snippet": topic.get("Text", ""),
                })
                if len(results) >= max_results:
                    break

        if results:
            return {
                "success": True,
                "query": clean_q,
                "count": len(results),
                "results": results,
                "engine": "ddg_api",
            }
    except Exception as e:
        logger.debug(f"DDG API fallback failed: {e}")

    # ---- Tier 4: Knowledge Base Fallback (Wikipedia Search API) ----
    try:
        wiki_url = f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={urllib.parse.quote(clean_q)}&srlimit={max_results}&format=json"
        req = urllib.request.Request(wiki_url, headers={"User-Agent": "SAM-OS/8.3 (KnowledgeEngine)"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            wdata = json.loads(resp.read().decode("utf-8", errors="ignore"))
        wresults = []
        for item in wdata.get("query", {}).get("search", []):
            w_title = item.get("title", "")
            w_snippet = html.unescape(re.sub(r"<[^>]+>", "", item.get("snippet", "")).strip())
            wresults.append({
                "title": w_title,
                "url": f"https://en.wikipedia.org/wiki/{urllib.parse.quote(w_title)}",
                "snippet": w_snippet,
            })
        if wresults:
            return {
                "success": True,
                "query": clean_q,
                "count": len(wresults),
                "results": wresults,
                "engine": "wikipedia_fallback",
            }
    except Exception as e:
        logger.debug(f"Knowledge API fallback failed: {e}")

    return {
        "success": False,
        "query": clean_q,
        "count": 0,
        "results": [],
        "error": "All search backends exhausted or rate-limited",
    }
