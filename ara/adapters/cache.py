"""Content-addressed response cache with TTL. Replays the demo accounts offline; makes runs deterministic.

Key = sha1(namespace + canonical JSON of the request). Files live in .cache/<namespace>/<key>.json.
fixtures/<account>/ can be copied into .cache to ship a replayable run.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable

from ara.config import settings


class CacheMiss(Exception):
    pass


def _key(namespace: str, request: Any) -> str:
    canon = json.dumps(request, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha1(f"{namespace}|{canon}".encode()).hexdigest()


class ResponseCache:
    def __init__(self, root: Path | None = None, ttl_days: int | None = None):
        self.root = Path(root or settings.cache_dir)
        self.ttl = (ttl_days if ttl_days is not None else settings.cache_ttl_days) * 86400
        self.hits = 0
        self.misses = 0

    def _path(self, namespace: str, request: Any) -> Path:
        p = self.root / namespace
        p.mkdir(parents=True, exist_ok=True)
        return p / f"{_key(namespace, request)}.json"

    def get(self, namespace: str, request: Any, ttl_days: int | None = None) -> Any | None:
        p = self._path(namespace, request)
        if not p.exists():
            return None
        try:
            blob = json.loads(p.read_text())
        except json.JSONDecodeError:
            return None
        ttl = (ttl_days * 86400) if ttl_days is not None else self.ttl
        if ttl > 0 and time.time() - blob.get("_cached_at", 0) > ttl and not settings.offline:
            return None
        self.hits += 1
        return blob["response"]

    def put(self, namespace: str, request: Any, response: Any) -> None:
        p = self._path(namespace, request)
        p.write_text(json.dumps({"_cached_at": time.time(), "request": request, "response": response}, default=str))

    def through(self, namespace: str, request: Any, fetch: Callable[[], Any], ttl_days: int | None = None) -> Any:
        hit = self.get(namespace, request, ttl_days)
        if hit is not None:
            return hit
        if settings.offline:
            raise CacheMiss(f"offline and no cached response for {namespace}")
        self.misses += 1
        resp = fetch()
        self.put(namespace, request, resp)
        return resp


_cache: ResponseCache | None = None


def get_cache() -> ResponseCache:
    global _cache
    if _cache is None:
        _cache = ResponseCache()
    return _cache
