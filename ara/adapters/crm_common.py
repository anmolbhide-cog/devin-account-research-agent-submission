"""Shared plumbing for the enterprise adapters (HubSpot, Salesforce, Gong, Outreach, Salesloft, Slack, Fathom).

Sources: none of its own. Costs: none. Inferred: nothing.

What lives here:
- `env(name)`: one place that reads the integration env vars (listed in .env.example and context/INTEGRATIONS.md).
- `HttpClient`: httpx wrapper with a sliding-window rate limiter, retry on 429 (honours Retry-After) and 5xx, and
  read-through caching via `ara.adapters.cache.get_cache()` so `ARA_OFFLINE=1` replays recorded responses.
  Writes never touch the cache and raise when offline.
- `write_allowed()`: every CRM write is a dry run unless `ARA_CRM_WRITE=1`.
- `DryRunProposal`: a Proposal that carries `dry_run=True` without changing the shared schema.
- `snapshot(provider, entity, entity_id, record)`: stores the current record JSON under out/crm_snapshots/<ts>_<id>.json
  before any write, so a human can see exactly what the record looked like when ARA proposed something.
- `ProposalLedger`: local JSON ledger (out/crm_proposals/<provider>.json) so `list_proposals(domain)` works for
  providers whose task/note objects are awkward to query back.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from pydantic import Field

from ara.adapters.cache import CacheMiss, get_cache
from ara.adapters.crm import Proposal, normalize_domain
from ara.config import settings
from ara.schemas import now_iso, stable_id

log = logging.getLogger(__name__)

__all__ = [
    "CacheMiss",
    "DryRunProposal",
    "HttpClient",
    "HttpError",
    "ProposalLedger",
    "email_domain",
    "env",
    "snapshot",
    "write_allowed",
]


def env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def write_allowed() -> bool:
    return env("ARA_CRM_WRITE", "0") == "1"


def email_domain(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    return normalize_domain(email.rsplit("@", 1)[1])


class HttpError(Exception):
    def __init__(self, status: int, body: Any, url: str = ""):
        self.status = status
        self.body = body
        self.url = url
        super().__init__(f"HTTP {status} {url}: {str(body)[:300]}")


class DryRunProposal(Proposal):
    """Returned instead of a real write when ARA_CRM_WRITE is not 1. Nothing was sent to the CRM."""
    dry_run: bool = True
    would_create: dict[str, Any] = Field(default_factory=dict)


class _RateLimiter:
    """Sliding window: at most `n` requests per `seconds`."""

    def __init__(self, n: int, seconds: float, sleep: Callable[[float], None] = time.sleep):
        self.n, self.seconds, self._sleep = n, seconds, sleep
        self._ts: deque[float] = deque()
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            while self._ts and now - self._ts[0] > self.seconds:
                self._ts.popleft()
            if len(self._ts) >= self.n:
                delay = self.seconds - (now - self._ts[0]) + 0.01
                log.info("rate limit: sleeping %.2fs", delay)
                self._sleep(delay)
            self._ts.append(time.monotonic())


class HttpClient:
    """JSON over HTTP with rate limiting, retries and a read-through cache.

    `rate=(n, seconds)` caps outgoing requests. `limiters` lets a caller add stricter per-path buckets, e.g.
    HubSpot search at 5/s. `transport` injects an httpx transport (tests use httpx.MockTransport). `cache=False`
    disables the response cache (tests), otherwise reads with a `cache_ns` go through ara.adapters.cache.
    """

    def __init__(self, name: str, base_url: str, *, headers: dict[str, str] | None = None,
                 auth: tuple[str, str] | None = None, rate: tuple[int, float] | None = None,
                 transport: httpx.BaseTransport | None = None, cache: bool = True, timeout: float = 30.0,
                 max_retries: int = 4, sleep: Callable[[float], None] = time.sleep):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(base_url=self.base_url, headers=headers or {}, auth=auth, timeout=timeout,
                                    transport=transport)
        self._limiter = _RateLimiter(*rate, sleep=sleep) if rate else None
        self._path_limiters: list[tuple[re.Pattern[str], _RateLimiter]] = []
        self._cache = get_cache() if cache else None
        self.max_retries = max_retries
        self._sleep = sleep
        self.calls = 0

    def add_path_limiter(self, pattern: str, n: int, seconds: float) -> None:
        self._path_limiters.append((re.compile(pattern), _RateLimiter(n, seconds, sleep=self._sleep)))

    # ---- core ----
    def _send(self, method: str, path: str, params: dict[str, Any] | None, json_body: Any,
              headers: dict[str, str] | None, content: bytes | None = None) -> Any:
        if self._limiter:
            self._limiter.wait()
        for pat, lim in self._path_limiters:
            if pat.search(path):
                lim.wait()
        attempt = 0
        while True:
            self.calls += 1
            log.info("%s %s %s", self.name, method, path)
            try:
                r = self._client.request(method, path, params=params, json=json_body, headers=headers, content=content)
            except httpx.TransportError:
                if attempt >= self.max_retries:
                    raise
                attempt += 1
                self._sleep(min(0.5 * 2 ** attempt, 8))
                continue
            if r.status_code == 429 and attempt < self.max_retries:
                ra = r.headers.get("Retry-After")
                try:
                    delay = float(ra) if ra else None
                except ValueError:
                    delay = None
                if delay is None:
                    ms = r.headers.get("X-HubSpot-RateLimit-Interval-Milliseconds")
                    delay = float(ms) / 1000 if ms else 2.0
                attempt += 1
                log.warning("%s 429 on %s; retry %d after %.1fs", self.name, path, attempt, delay)
                self._sleep(min(delay, 30))
                continue
            if r.status_code >= 500 and attempt < self.max_retries:
                attempt += 1
                self._sleep(min(0.5 * 2 ** attempt, 8))
                continue
            if r.status_code >= 400:
                try:
                    body = r.json()
                except ValueError:
                    body = r.text
                raise HttpError(r.status_code, body, f"{self.base_url}{path}")
            if r.status_code == 204 or not r.content:
                return None
            ctype = r.headers.get("content-type", "")
            if "json" in ctype:
                return r.json()
            try:
                return r.json()
            except ValueError:
                return r.text

    def get(self, path: str, *, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None,
            cache_ns: str | None = None, ttl_days: float | None = 1 / 24) -> Any:
        return self.read("GET", path, params=params, headers=headers, cache_ns=cache_ns, ttl_days=ttl_days)

    def read(self, method: str, path: str, *, params: dict[str, Any] | None = None, json_body: Any = None,
             headers: dict[str, str] | None = None, cache_ns: str | None = None, ttl_days: float | None = 1 / 24) -> Any:
        """A read (GET, or POST-as-search). Cached when cache_ns is given; replays offline."""
        if self._cache is None or cache_ns is None:
            if settings.offline:
                raise CacheMiss(f"offline: {self.name} {method} {path} (cache disabled or no namespace)")
            return self._send(method, path, params, json_body, headers)
        req = {"method": method, "url": f"{self.base_url}{path}", "params": params or {}, "json": json_body}
        return self._cache.through(cache_ns, req, lambda: self._send(method, path, params, json_body, headers), ttl_days=ttl_days)

    def write(self, method: str, path: str, *, json_body: Any = None, params: dict[str, Any] | None = None,
              headers: dict[str, str] | None = None, content: bytes | None = None) -> Any:
        if settings.offline:
            raise RuntimeError(f"ARA_OFFLINE=1: refusing {self.name} {method} {path}")
        return self._send(method, path, params, json_body, headers, content=content)

    def close(self) -> None:
        self._client.close()


# ---- write guardrails ----

def snapshot(provider: str, entity: str, entity_id: str, record: Any, out_dir: Path | None = None) -> Path:
    """Store the record as it is right now, before ARA proposes anything about it."""
    d = Path(out_dir or settings.out_dir / "crm_snapshots")
    d.mkdir(parents=True, exist_ok=True)
    ts = now_iso().replace(":", "").replace("-", "")
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(entity_id))[:80]
    p = d / f"{ts}_{safe}.json"
    p.write_text(json.dumps({"provider": provider, "entity": entity, "entity_id": entity_id, "snapshot_at": now_iso(),
                             "record": record}, indent=2, default=str))
    log.info("%s snapshot %s/%s -> %s", provider, entity, entity_id, p.name)
    return p


class ProposalLedger:
    """out/crm_proposals/<provider>.json: every Proposal ARA created (or dry-ran), keyed by id, tagged with domain."""

    def __init__(self, provider: str, path: Path | None = None):
        self.provider = provider
        self.path = Path(path or settings.out_dir / "crm_proposals" / f"{provider}.json")
        self._lock = threading.Lock()

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            return json.loads(self.path.read_text())
        except json.JSONDecodeError:
            return []

    def add(self, p: Proposal, domain: str | None, extra: dict[str, Any] | None = None) -> None:
        with self._lock:
            rows = self._load()
            row = {**p.model_dump(), "domain": normalize_domain(domain) if domain else None, **(extra or {})}
            rows = [r for r in rows if r.get("id") != p.id] + [row]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(rows, indent=2, default=str))

    def list(self, domain: str) -> list[Proposal]:
        d = normalize_domain(domain)
        out: list[Proposal] = []
        for r in self._load():
            if r.get("domain") == d or r.get("entity_id") == d:
                try:
                    out.append((DryRunProposal if r.get("dry_run") else Proposal).model_validate(r))
                except Exception:  # noqa: BLE001
                    continue
        return out


def proposal_id(entity: str, entity_id: str, field: str, proposed: Any) -> str:
    return stable_id("proposal", entity, entity_id, field, proposed)
