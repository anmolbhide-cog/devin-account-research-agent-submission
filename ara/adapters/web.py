"""Unified web search + fetch with provider fallback.

Providers, in order: Parallel (PARALLEL_API_KEY; Search API + Extract API) -> Exa (EXA_API_KEY; /search and
/contents) -> Crustdata web_search / web_fetch (always available; 1 credit per query, 1 credit per page).
Any HTTP error or malformed response on a provider logs a warning and falls through to the next one.

Cost: Parallel/Exa are billed by their own keys; Crustdata is 1 credit per search and 1 per fetched page.
Caching: Parallel and Exa calls are cached under namespaces "web.parallel" / "web.exa"; Crustdata caches itself.
What is inferred: nothing. Results are returned as the provider gave them, with a post-filter on `domains`
because Crustdata's `site` parameter is a hint, not a hard filter.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from ara.adapters.cache import CacheMiss, get_cache
from ara.config import settings
from ara.schemas import now_iso

log = logging.getLogger(__name__)

__all__ = ["WebPage", "WebResult", "domain_of", "fetch", "html_to_text", "search"]


@dataclass
class WebResult:
    url: str
    title: str
    snippet: str
    published_at: str | None
    source: str  # provider name: parallel | exa | crustdata


@dataclass
class WebPage:
    url: str
    title: str
    text: str
    fetched_at: str


_TIMEOUT = 60.0


def domain_of(url: str) -> str:
    try:
        host = urlparse(url if "://" in url else "https://" + url).netloc.lower()
    except ValueError:
        return ""
    return host.removeprefix("www.")


def html_to_text(raw: str) -> str:
    """Rough HTML -> text. Good enough for quote verification and LLM input."""
    if "<" not in raw:
        return re.sub(r"\s+", " ", raw).strip()
    import html as _html
    t = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", raw)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h[1-6]>|</tr>", "\n", t)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    t = _html.unescape(t)
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n", t)
    return t.strip()


def _in_domains(url: str, domains: list[str] | None) -> bool:
    if not domains:
        return True
    d = domain_of(url)
    return any(d == x.lower() or d.endswith("." + x.lower()) for x in domains)


def _epoch(day: str) -> int:
    return int(datetime.combine(date.fromisoformat(day[:10]), datetime.min.time(), tzinfo=UTC).timestamp())


def _cached_post(ns: str, url: str, headers: dict[str, str], body: dict[str, Any], ttl_days: int) -> Any:
    def go() -> Any:
        log.info("%s POST %s", ns, url)
        r = httpx.post(url, json=body, headers=headers, timeout=_TIMEOUT)
        if r.status_code >= 400:
            raise RuntimeError(f"{ns} {r.status_code}: {r.text[:300]}")
        return r.json()
    return get_cache().through(ns, {"url": url, "body": body}, go, ttl_days=ttl_days)


# ------------------------------------------------------------------ Parallel
def _parallel_search(query: str, after: str | None, domains: list[str] | None, news: bool, limit: int) -> list[WebResult]:
    objective = f"Recent news articles about: {query}" if news else query
    body: dict[str, Any] = {"objective": objective, "search_queries": [query], "max_results": limit}
    if domains:
        body["source_policy"] = {"include_domains": domains}
    if after:
        body["after_date"] = after
    data = _cached_post("web.parallel", "https://api.parallel.ai/v1beta/search",
                        {"x-api-key": settings.parallel_api_key or "", "Content-Type": "application/json"}, body, 7)
    out = []
    for r in data.get("results") or []:
        excerpts = r.get("excerpts") or []
        snippet = " ".join(excerpts)[:600] if isinstance(excerpts, list) else str(excerpts)[:600]
        out.append(WebResult(url=r.get("url", ""), title=r.get("title") or "", snippet=snippet,
                             published_at=r.get("publish_date") or r.get("published_at"), source="parallel"))
    return out


def _parallel_fetch(urls: list[str]) -> list[WebPage]:
    body = {"urls": urls, "excerpts": False, "full_content": True}
    data = _cached_post("web.parallel", "https://api.parallel.ai/v1beta/extract",
                        {"x-api-key": settings.parallel_api_key or "", "Content-Type": "application/json"}, body, 14)
    out = []
    for r in data.get("results") or []:
        text = r.get("full_content") or " ".join(r.get("excerpts") or [])
        if text:
            out.append(WebPage(url=r.get("url", ""), title=r.get("title") or "", text=html_to_text(text), fetched_at=now_iso()))
    return out


# ------------------------------------------------------------------ Exa
def _exa_search(query: str, after: str | None, domains: list[str] | None, news: bool, limit: int) -> list[WebResult]:
    body: dict[str, Any] = {"query": query, "numResults": limit, "type": "auto", "contents": {"text": {"maxCharacters": 800}}}
    if after:
        body["startPublishedDate"] = f"{after[:10]}T00:00:00.000Z"
    if domains:
        body["includeDomains"] = domains
    if news:
        body["category"] = "news"
    data = _cached_post("web.exa", "https://api.exa.ai/search",
                        {"x-api-key": settings.exa_api_key or "", "Content-Type": "application/json"}, body, 7)
    out = []
    for r in data.get("results") or []:
        out.append(WebResult(url=r.get("url", ""), title=r.get("title") or "", snippet=(r.get("text") or "")[:600],
                             published_at=(r.get("publishedDate") or None), source="exa"))
    return out


def _exa_fetch(urls: list[str]) -> list[WebPage]:
    data = _cached_post("web.exa", "https://api.exa.ai/contents",
                        {"x-api-key": settings.exa_api_key or "", "Content-Type": "application/json"},
                        {"urls": urls, "text": True}, 14)
    out = []
    for r in data.get("results") or []:
        if r.get("text"):
            out.append(WebPage(url=r.get("url", ""), title=r.get("title") or "", text=html_to_text(r["text"]), fetched_at=now_iso()))
    return out


# ------------------------------------------------------------------ Crustdata
def _crustdata_search(query: str, after: str | None, domains: list[str] | None, news: bool, limit: int) -> list[WebResult]:
    from ara.adapters.crustdata import get_crustdata
    cd = get_crustdata()
    site = domains[0] if domains and len(domains) == 1 else None
    start = _epoch(after) if after else None
    data = cd.web_search(query, sources=["news"] if news else ["web"], start_date=start, site=site)  # type: ignore[arg-type]
    out = []
    for r in (data or {}).get("results") or []:
        out.append(WebResult(url=r.get("url", ""), title=r.get("title") or "", snippet=(r.get("snippet") or "")[:600],
                             published_at=None, source="crustdata"))
    return out


def _crustdata_fetch(urls: list[str]) -> list[WebPage]:
    from ara.adapters.crustdata import get_crustdata
    pages = get_crustdata().web_fetch(urls)
    out = []
    for p in pages or []:
        if not p.get("success", True) or not p.get("content"):
            continue
        out.append(WebPage(url=p.get("url", ""), title=p.get("title") or "", text=html_to_text(p["content"]), fetched_at=now_iso()))
    return out


# ------------------------------------------------------------------ public API
def _providers() -> list[tuple[str, Any, Any]]:
    chain: list[tuple[str, Any, Any]] = []
    if settings.parallel_api_key:
        chain.append(("parallel", _parallel_search, _parallel_fetch))
    if settings.exa_api_key:
        chain.append(("exa", _exa_search, _exa_fetch))
    chain.append(("crustdata", _crustdata_search, _crustdata_fetch))
    return chain


def search(query: str, *, after: str | None = None, domains: list[str] | None = None, news: bool = False,
           limit: int = 8) -> list[WebResult]:
    """Web search with provider fallback. `after` is an ISO date; `domains` post-filters results."""
    for name, do_search, _ in _providers():
        try:
            results = do_search(query, after, domains, news, limit)
        except CacheMiss:
            log.warning("web.search offline miss on %s for %r", name, query)
            continue
        except Exception as e:  # noqa: BLE001
            log.warning("web.search provider %s failed for %r: %s", name, query, str(e)[:200])
            continue
        # providers treat `after` and `domains` as hints; enforce them here (unknown dates are kept)
        results = [r for r in results if r.url and _in_domains(r.url, domains)
                   and not (after and r.published_at and r.published_at[:10] < after[:10])]
        seen: set[str] = set()
        uniq = []
        for r in results:
            if r.url in seen:
                continue
            seen.add(r.url)
            uniq.append(r)
        log.info("web.search[%s] %r -> %d results", name, query, len(uniq))
        return uniq[:limit]
    return []


def fetch(urls: list[str]) -> list[WebPage]:
    """Fetch page text for up to 10 URLs with provider fallback. Pages that fail on every provider are omitted."""
    urls = [u for u in urls if u][:10]
    if not urls:
        return []
    for name, _, do_fetch in _providers():
        try:
            pages = do_fetch(urls)
        except CacheMiss:
            log.warning("web.fetch offline miss on %s", name)
            continue
        except Exception as e:  # noqa: BLE001
            log.warning("web.fetch provider %s failed: %s", name, str(e)[:200])
            continue
        if pages:
            log.info("web.fetch[%s] %d/%d pages", name, len(pages), len(urls))
            return pages
    return []
