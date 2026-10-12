"""GitHub REST adapter. Company-level signals only (org repos, languages, PR titles, agent config files). Never people.

Source: https://api.github.com (Tier 1: the company's own public code). Optional GITHUB_TOKEN raises limits and
unlocks code search; without it REST is 60 req/hour and search is 10 req/min, and code search returns [].
Cost: zero credits. Every call is cached under namespace "github" so ARA_OFFLINE=1 replays.
What is inferred: "top languages" is the primary language of each repo, counted over up to 100 non-fork repos.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import Counter
from datetime import UTC
from typing import Any
from urllib.parse import quote

import httpx

from ara.adapters.cache import CacheMiss, get_cache
from ara.config import settings

log = logging.getLogger(__name__)

__all__ = ["CONFIG_FILENAMES", "config_files", "org_profile", "recent_pr_titles"]

_BASE = "https://api.github.com"
_NS = "github"
CONFIG_FILENAMES = ["CLAUDE.md", ".cursorrules", "copilot-instructions.md", "AGENTS.md"]


class _Limiter:
    def __init__(self, interval: float):
        self.interval = interval
        self.last = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            delta = self.last + self.interval - time.time()
            if delta > 0:
                time.sleep(delta)
            self.last = time.time()


_rest_limit = _Limiter(0.2)
_search_limit = _Limiter(2.1 if settings.github_token else 6.5)  # 30/min with token, 10/min without


def _headers() -> dict[str, str]:
    h = {"Accept": "application/vnd.github+json", "User-Agent": "ARA research agent", "X-GitHub-Api-Version": "2022-11-28"}
    if settings.github_token:
        h["Authorization"] = f"Bearer {settings.github_token}"
    return h


def _get(path: str, params: dict[str, Any] | None = None, *, search: bool = False, ttl_days: int = 7) -> Any:
    req = {"path": path, "params": params or {}}

    def fetch() -> Any:
        (_search_limit if search else _rest_limit).wait()
        log.info("github GET %s %s", path, params or "")
        r = httpx.get(_BASE + path, params=params, headers=_headers(), timeout=60.0)
        if r.status_code == 404:
            return None
        if r.status_code in (401, 403, 422, 429):
            # auth required, rate limited, or query rejected: degrade, do not cache
            raise PermissionError(f"github {r.status_code} on {path}: {r.text[:160]}")
        r.raise_for_status()
        return r.json()

    try:
        return get_cache().through(_NS, req, fetch, ttl_days=ttl_days)
    except CacheMiss:
        log.warning("github offline miss for %s", path)
        return None
    except PermissionError as e:
        log.warning("%s", e)
        return None
    except httpx.HTTPError as e:
        log.warning("github http error on %s: %s", path, str(e)[:160])
        return None


def org_profile(org: str) -> dict[str, Any] | None:
    """Org-level summary or None if the org does not exist.

    {login, name, html_url, blog, description, created_at, public_repos, repos_sampled, top_languages:[(lang, n)],
     languages: {lang: n}, last_pushed_at, pushed_90d, archived_share, fork_share, stars_total}
    """
    org = org.strip().strip("/")
    if not org:
        return None
    meta = _get(f"/orgs/{quote(org)}")
    if not meta:
        return None
    repos = _get(f"/orgs/{quote(org)}/repos", {"per_page": 100, "sort": "pushed", "type": "public"}) or []
    own = [r for r in repos if not r.get("fork")]
    langs = Counter(r["language"] for r in own if r.get("language"))
    pushed = sorted((r.get("pushed_at") or "" for r in repos), reverse=True)
    from datetime import datetime, timedelta
    cutoff = (datetime.now(UTC) - timedelta(days=90)).isoformat()
    return {
        "login": meta.get("login"), "name": meta.get("name"), "html_url": meta.get("html_url"),
        "blog": meta.get("blog"), "description": meta.get("description"), "created_at": meta.get("created_at"),
        "public_repos": meta.get("public_repos"), "repos_sampled": len(repos),
        "top_languages": langs.most_common(8), "languages": dict(langs),
        "last_pushed_at": pushed[0] if pushed and pushed[0] else None,
        "pushed_90d": sum(1 for p in pushed if p and p >= cutoff),
        "archived_share": round(sum(1 for r in repos if r.get("archived")) / len(repos), 3) if repos else 0.0,
        "fork_share": round((len(repos) - len(own)) / len(repos), 3) if repos else 0.0,
        "stars_total": sum(int(r.get("stargazers_count") or 0) for r in own),
    }


def recent_pr_titles(org: str, limit: int = 50) -> list[dict[str, Any]]:
    """Newest public PRs across the org: [{repo, title, url, created_at}]. One search call."""
    data = _get("/search/issues", {"q": f"is:pr org:{org}", "sort": "created", "order": "desc",
                                   "per_page": max(1, min(limit, 100))}, search=True, ttl_days=3)
    out = []
    for it in (data or {}).get("items") or []:
        repo_url = it.get("repository_url") or ""
        out.append({"repo": repo_url.rsplit("/repos/", 1)[-1], "title": it.get("title") or "",
                    "url": it.get("html_url"), "created_at": it.get("created_at")})
    return out[:limit]


def config_files(org: str) -> list[dict[str, str]]:
    """Agent/AI config files in the org's public repos: [{repo, path, filename, url}].
    Code search needs a token; without GITHUB_TOKEN this returns [] and logs why."""
    if not settings.github_token:
        log.info("github code search skipped for %s: no GITHUB_TOKEN", org)
        return []
    out: list[dict[str, str]] = []
    for fname in CONFIG_FILENAMES:
        data = _get("/search/code", {"q": f"org:{org} filename:{fname}", "per_page": 20}, search=True, ttl_days=7)
        for it in (data or {}).get("items") or []:
            out.append({"repo": ((it.get("repository") or {}).get("full_name") or ""), "path": it.get("path") or "",
                        "filename": fname, "url": it.get("html_url") or ""})
    return out
