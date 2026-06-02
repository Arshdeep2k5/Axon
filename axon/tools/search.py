"""
axon/tools/search.py
Web search and deep research tools.
DuckDuckGo — no API key required.
"""

from __future__ import annotations

import logging
import os
import re
import urllib.parse
from pathlib import Path

import requests

from axon.tools.base import BaseTool, ToolResult
from config import (
    DATA_DIR,
    SEARCH_FETCH_PAGES,
    SEARCH_MAX_RESULTS,
    SEARCH_PAGE_CHARS,
    USER_NAME,
)

log = logging.getLogger("axon.tools.search")


# ── Low-level search helpers ─────────────────────────────────────────────────

def _ddg_api(query: str, max_results: int) -> list[dict]:
    try:
        params  = {"q": query, "format": "json", "no_html": "1", "skip_disambig": "1"}
        headers = {"User-Agent": "Mozilla/5.0"}
        data    = requests.get(
            "https://api.duckduckgo.com/", params=params, headers=headers, timeout=15
        ).json()
        results = []
        if data.get("AbstractText"):
            results.append({
                "title":   data.get("Heading", query),
                "url":     data.get("AbstractURL", ""),
                "snippet": data["AbstractText"],
            })
        for topic in data.get("RelatedTopics", []):
            if len(results) >= max_results:
                break
            if isinstance(topic, dict) and topic.get("Text"):
                results.append({
                    "title":   topic.get("Text", "")[:80],
                    "url":     topic.get("FirstURL", ""),
                    "snippet": topic.get("Text", ""),
                })
        return results
    except Exception as e:
        log.warning(f"DDG API error: {e}")
        return []


def _ddg_scrape(query: str, max_results: int) -> list[dict]:
    try:
        url     = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query)}"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        html    = requests.get(url, headers=headers, timeout=15).text
        results = []
        snippets = re.findall(r'<a class="result__snippet"[^>]*>(.*?)</a>', html, re.DOTALL)
        titles   = re.findall(r'<a class="result__a"[^>]*>(.*?)</a>',       html, re.DOTALL)
        urls     = re.findall(r'<a class="result__a" href="([^"]+)"',       html)
        for i in range(min(len(snippets), max_results)):
            snippet = re.sub(r"<[^>]+>", "", snippets[i]).strip()
            title   = re.sub(r"<[^>]+>", "", titles[i]).strip() if i < len(titles) else query
            url_    = urls[i] if i < len(urls) else ""
            if snippet:
                results.append({"title": title, "url": url_, "snippet": snippet})
        return results
    except Exception as e:
        log.warning(f"DDG scrape error: {e}")
        return []


def web_search(query: str, max_results: int = SEARCH_MAX_RESULTS) -> list[dict]:
    """Search DuckDuckGo. Tries instant API first, then HTML scrape."""
    results = _ddg_api(query, max_results)
    if not results:
        results = _ddg_scrape(query, max_results)
    return results[:max_results]


def fetch_page(url: str, max_chars: int = SEARCH_PAGE_CHARS) -> str:
    """Fetch a URL and return clean extracted text."""
    if not url or not url.startswith("http"):
        return ""
    try:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
            )
        }
        resp = requests.get(url, headers=headers, timeout=10, allow_redirects=True)
        if resp.status_code != 200:
            log.info(f"fetch_page: HTTP {resp.status_code} for {url}")
            return ""
        html = resp.text
        for tag in ["script", "style", "nav", "footer", "header"]:
            html = re.sub(rf"<{tag}[^>]*>.*?</{tag}>", " ", html, flags=re.DOTALL)
        html = re.sub(r"<!--.*?-->", " ", html, flags=re.DOTALL)

        blocks = []
        for block in (
            re.findall(r"<h[1-4][^>]*>(.*?)</h[1-4]>", html, re.DOTALL)
            + re.findall(r"<p[^>]*>(.*?)</p>", html, re.DOTALL)
            + re.findall(r"<li[^>]*>(.*?)</li>", html, re.DOTALL)
        ):
            text = re.sub(r"<[^>]+>", " ", block)
            for ent, rep in [("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"),
                              ("&gt;", ">"), (r"&#\d+;", " ")]:
                text = re.sub(ent, rep, text)
            text = re.sub(r"\s+", " ", text).strip()
            if len(text) > 40:
                blocks.append(text)

        result = "\n".join(blocks)
        if not result:
            log.info(f"fetch_page: no extractable text from {url}")
        return result[:max_chars]
    except Exception as e:
        log.warning(f"fetch_page error ({url}): {e}")
        return ""


def format_search_context(query: str, results: list[dict], pages: dict) -> str:
    lines = [f"Web research results for: '{query}'\n"]
    if results:
        lines.append("── Snippets ──")
        for i, r in enumerate(results, 1):
            lines.append(f"[{i}] {r['title']}")
            lines.append(f"    {r['snippet']}")
            if r.get("url"):
                lines.append(f"    {r['url']}")
            lines.append("")
    if pages:
        lines.append("── Full Pages ──")
        for url, data in pages.items():
            lines.append(f"\n[ {data['title']} ]")
            lines.append(f"Source: {url}")
            lines.append(data["content"])
            lines.append("")
    return "\n".join(lines) if (results or pages) else f"No results for: {query}"


def _trim_context(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    cut = text.rfind("\n", 0, max_chars)
    return text[: cut if cut != -1 else max_chars]


# ── Tools ────────────────────────────────────────────────────────────────────

class WebSearch(BaseTool):
    name        = "web_search"
    description = "Search the web and return a summary of results. Args: query (str)"

    def run(self, query: str = "") -> ToolResult:
        results = web_search(query, SEARCH_MAX_RESULTS)
        if not results:
            return self._fail(f"No results found for: {query}")
        summary_lines = [f"Search results for '{query}':"]
        for r in results[:5]:
            summary_lines.append(f"• {r['title']}: {r['snippet'][:200]}")
        return self._ok(
            f"Found {len(results)} results for '{query}'",
            data={"results": results, "summary": "\n".join(summary_lines)},
        )


class DeepResearch(BaseTool):
    name        = "deep_research"
    description = (
        "Search the web, read full pages, write a detailed research report, "
        "save it to the desktop, and open it. Args: topic (str)"
    )

    def run(self, topic: str = "") -> ToolResult:
        from axon.core.llm import chat_once
        from config import RESEARCH_CTX_CHARS

        # Step 1 — Search
        results = web_search(topic, SEARCH_MAX_RESULTS)
        pages: dict = {}
        for r in results[: SEARCH_FETCH_PAGES]:
            url = r.get("url", "")
            if url.startswith("http"):
                content = fetch_page(url)
                if content:
                    pages[url] = {"title": r.get("title", url), "content": content}

        ctx = format_search_context(topic, results, pages)
        ctx = _trim_context(ctx, RESEARCH_CTX_CHARS)

        if not results and not pages:
            return self._fail(f"Could not find any web content for: {topic}")

        # Step 2 — Write report
        prompt = (
            f"Using the web research below, write a detailed, well-structured report "
            f"on: {topic}\n\nInclude headings, key facts, explanations. "
            f"Do NOT invent information — only use what the results contain. "
            f"Output ONLY the report text.\n\n{ctx}"
        )
        report = chat_once(prompt)

        # Step 3 — Save and open
        safe = re.sub(r"[^\w\s-]", "", topic.lower()).strip().replace(" ", "_")[:40]
        desktop  = os.path.join(os.path.expanduser("~"), "Desktop")
        filepath = os.path.join(desktop, f"{safe}_research.txt")
        try:
            Path(DATA_DIR).mkdir(parents=True, exist_ok=True)
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(f"Axon Research Report: {topic.title()}\n")
                f.write("=" * 60 + "\n\n")
                f.write(report)
            os.startfile(filepath)
            return self._ok(
                f"Research complete. Report saved to {filepath} and opened.",
                data={"filepath": filepath, "topic": topic},
            )
        except Exception as e:
            return self._fail(f"Could not save report: {e}")
