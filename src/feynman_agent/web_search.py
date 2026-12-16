"""Lightweight, zero-server web & academic search for Standalone mode only.

In MCP mode, FeynmanAgentCore disables this client and delegates external web search
to the host Harness (Cursor, Claude Desktop, Coding Agent, etc.).
"""

from __future__ import annotations

import logging
import re
import urllib.parse
import xml.etree.ElementTree as ET
from html import unescape
from typing import List, Optional, Protocol

import httpx

from feynman_agent.config import Settings, get_settings
from feynman_agent.profiles import DocumentType
from feynman_agent.schemas import WebSearchResult

logger = logging.getLogger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_DDG_LINK_RE = re.compile(
    r'<a[^>]*class="result__a"[^>]*href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_DDG_SNIPPET_RE = re.compile(
    r'class="result__snippet"[^>]*>(?P<snippet>.*?)</(?:a|div|span)>',
    re.IGNORECASE | re.DOTALL,
)


def _strip_html(text: str) -> str:
    cleaned = _TAG_RE.sub(" ", unescape(text))
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def _unwrap_ddg_url(href: str) -> str:
    if "uddg=" in href:
        parsed = urllib.parse.urlparse(href)
        qs = urllib.parse.parse_qs(parsed.query)
        if "uddg" in qs and qs["uddg"]:
            return qs["uddg"][0]
    if href.startswith("//"):
        return f"https:{href}"
    return href


class WebSearcher(Protocol):
    """Protocol for pluggable web search clients."""

    def search(
        self,
        query: str,
        *,
        max_results: int = 4,
        doc_type: DocumentType = "paper",
    ) -> List[WebSearchResult]: ...


class WebSearchClient:
    """Zero-server HTTP web search supporting Tavily, Bocha, arXiv, Wikipedia, and DuckDuckGo."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    def _http_client(self) -> httpx.Client:
        kwargs = {
            "timeout": self.settings.web_search_timeout,
            "follow_redirects": True,
            "headers": {
                "User-Agent": "FeynmanAgent/0.2 (+https://github.com/feynman-agent)"
            },
        }
        if self.settings.web_search_proxy:
            kwargs["proxy"] = self.settings.web_search_proxy
        return httpx.Client(**kwargs)

    def _search_tavily(self, query: str, max_results: int) -> List[WebSearchResult]:
        if not self.settings.tavily_api_key:
            return []
        with self._http_client() as client:
            resp = client.post(
                "https://api.tavily.com/search",
                json={
                    "api_key": self.settings.tavily_api_key,
                    "query": query,
                    "max_results": max_results,
                    "search_depth": "basic",
                },
            )
            resp.raise_for_status()
            data = resp.json()
        results: List[WebSearchResult] = []
        for item in data.get("results", [])[:max_results]:
            results.append(
                WebSearchResult(
                    title=str(item.get("title", "")).strip() or "Web Result",
                    url=str(item.get("url", "")).strip(),
                    snippet=str(item.get("content", "")).strip()[:500],
                    source="tavily",
                )
            )
        return results

    def _search_bocha(self, query: str, max_results: int) -> List[WebSearchResult]:
        if not self.settings.bocha_api_key:
            return []
        with self._http_client() as client:
            resp = client.post(
                "https://api.bochaai.com/v1/web-search",
                headers={"Authorization": f"Bearer {self.settings.bocha_api_key}"},
                json={
                    "query": query,
                    "count": max_results,
                    "summary": True,
                },
            )
            resp.raise_for_status()
            data = resp.json()
        pages = ((data.get("data") or {}).get("webPages") or {}).get("value") or []
        results: List[WebSearchResult] = []
        for item in pages[:max_results]:
            snippet = item.get("summary") or item.get("snippet") or ""
            results.append(
                WebSearchResult(
                    title=str(item.get("name", "")).strip() or "Web Result",
                    url=str(item.get("url", "")).strip(),
                    snippet=str(snippet).strip()[:500],
                    source="bocha",
                )
            )
        return results

    def _search_arxiv(self, query: str, max_results: int) -> List[WebSearchResult]:
        # arXiv performs best with clean keyword terms (prefer ASCII/English terms if mixed)
        ascii_terms = " ".join(re.findall(r"[A-Za-z0-9_+-]+", query)).strip()
        effective_query = ascii_terms if len(ascii_terms) >= 4 else query.strip()
        if not effective_query:
            return []

        with self._http_client() as client:
            resp = client.get(
                "https://export.arxiv.org/api/query",
                params={
                    "search_query": f"all:{effective_query}",
                    "start": 0,
                    "max_results": max_results,
                },
            )
            resp.raise_for_status()
            xml_text = resp.text

        root = ET.fromstring(xml_text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        results: List[WebSearchResult] = []
        for entry in root.findall("atom:entry", ns)[:max_results]:
            title = _WHITESPACE_RE.sub(
                " ", (entry.findtext("atom:title", default="", namespaces=ns) or "")
            ).strip()
            summary = _WHITESPACE_RE.sub(
                " ", (entry.findtext("atom:summary", default="", namespaces=ns) or "")
            ).strip()
            url = (entry.findtext("atom:id", default="", namespaces=ns) or "").strip()
            if title and url:
                results.append(
                    WebSearchResult(
                        title=f"[arXiv] {title}",
                        url=url,
                        snippet=summary[:450],
                        source="arxiv",
                    )
                )
        return results

    def _search_wikipedia(self, query: str, max_results: int) -> List[WebSearchResult]:
        lang = "zh" if _CJK_RE.search(query) else "en"
        endpoint = f"https://{lang}.wikipedia.org/w/api.php"
        with self._http_client() as client:
            resp = client.get(
                endpoint,
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "srlimit": max_results,
                    "format": "json",
                },
            )
            resp.raise_for_status()
            data = resp.json()

        items = ((data.get("query") or {}).get("search")) or []
        results: List[WebSearchResult] = []
        for item in items[:max_results]:
            title = str(item.get("title", "")).strip()
            snippet = _strip_html(str(item.get("snippet", "")))
            if title:
                url = (
                    f"https://{lang}.wikipedia.org/wiki/"
                    f"{urllib.parse.quote(title.replace(' ', '_'))}"
                )
                results.append(
                    WebSearchResult(
                        title=f"[Wikipedia] {title}",
                        url=url,
                        snippet=snippet[:450],
                        source="wikipedia",
                    )
                )
        return results

    def _search_duckduckgo(self, query: str, max_results: int) -> List[WebSearchResult]:
        with self._http_client() as client:
            resp = client.post(
                "https://html.duckduckgo.com/html/",
                data={"q": query},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            resp.raise_for_status()
            html = resp.text

        links = list(_DDG_LINK_RE.finditer(html))
        snippets = list(_DDG_SNIPPET_RE.finditer(html))
        results: List[WebSearchResult] = []
        for idx, match in enumerate(links[:max_results]):
            title = _strip_html(match.group("title"))
            url = _unwrap_ddg_url(match.group("href"))
            snippet = (
                _strip_html(snippets[idx].group("snippet"))
                if idx < len(snippets)
                else ""
            )
            if title and url:
                results.append(
                    WebSearchResult(
                        title=title,
                        url=url,
                        snippet=snippet[:450],
                        source="duckduckgo",
                    )
                )
        return results

    def search(
        self,
        query: str,
        *,
        max_results: Optional[int] = None,
        doc_type: DocumentType = "paper",
    ) -> List[WebSearchResult]:
        """Run configured or auto-cascading web search; never raises on transient network failures."""
        if not query.strip():
            return []

        limit = max_results or self.settings.web_search_max_results
        provider = self.settings.web_search_provider

        if provider != "auto":
            dispatch = {
                "tavily": self._search_tavily,
                "bocha": self._search_bocha,
                "arxiv": self._search_arxiv,
                "wikipedia": self._search_wikipedia,
                "duckduckgo": self._search_duckduckgo,
            }
            try:
                return dispatch[provider](query, limit)
            except Exception as exc:
                logger.warning("Web search provider %s failed: %s", provider, exc)
                return []

        # Auto mode: prefer configured API key providers first, then zero-key open APIs
        if self.settings.tavily_api_key:
            try:
                res = self._search_tavily(query, limit)
                if res:
                    return res
            except Exception as exc:
                logger.warning("Tavily search failed, falling back: %s", exc)

        if self.settings.bocha_api_key:
            try:
                res = self._search_bocha(query, limit)
                if res:
                    return res
            except Exception as exc:
                logger.warning("Bocha search failed, falling back: %s", exc)

        combined: List[WebSearchResult] = []
        order = (
            [self._search_arxiv, self._search_duckduckgo, self._search_wikipedia]
            if doc_type == "paper"
            else [self._search_duckduckgo, self._search_wikipedia, self._search_arxiv]
        )
        seen_urls: set[str] = set()
        for fn in order:
            if len(combined) >= limit:
                break
            try:
                items = fn(query, max(1, limit - len(combined)))
                for item in items:
                    if item.url and item.url not in seen_urls:
                        seen_urls.add(item.url)
                        combined.append(item)
                        if len(combined) >= limit:
                            break
            except Exception as exc:
                logger.warning("Zero-key search source %s failed: %s", fn.__name__, exc)

        return combined[:limit]
