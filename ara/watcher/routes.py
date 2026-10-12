"""FastAPI router for the efficiency pressure watchlist. Mounted by ara/api.py (one include line).

  GET  /watchlist?limit=50&tier=hot|warm|watch   context/watchlist/latest.json, sorted by score
  POST /watchlist/refresh {limit?, dry_run?}      dry_run: planned calls + estimated credits (spends nothing);
                                                  otherwise starts the refresh on a background thread
  GET  /watchlist/status                          state of the last refresh started by this process
"""
from __future__ import annotations

import logging
import threading
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ara.schemas import now_iso
from ara.watcher.store import watchlist_payload

log = logging.getLogger(__name__)

__all__ = ["refresh_state", "router"]

router = APIRouter(tags=["watchlist"])

_lock = threading.Lock()
refresh_state: dict[str, Any] = {"status": "idle"}


class RefreshRequest(BaseModel):
    limit: int | None = Field(default=None, ge=1, le=2000, description="only the top N of the Fortune list")
    dry_run: bool = False


@router.get("/watchlist")
def get_watchlist(limit: int = Query(50, ge=0, le=2000),
                  tier: str | None = None) -> dict[str, Any]:
    t = (tier or "").strip().lower() or None  # the console sends tier= (empty) for "All"
    if t is not None and t not in ("hot", "warm", "watch"):
        raise HTTPException(422, "tier must be hot, warm or watch")
    return watchlist_payload(limit=limit, tier=t)


@router.get("/watchlist/status")
def watchlist_status() -> dict[str, Any]:
    return dict(refresh_state)


def _run(limit: int | None) -> None:
    from ara.watcher.pipeline import refresh
    try:
        doc = refresh(limit=limit, progress=lambda m: refresh_state.__setitem__("message", m))
        refresh_state.update(status="done", finished_at=now_iso(), credits_used=doc.get("credits_used"),
                             count=doc.get("count"), refreshed_at=doc.get("refreshed_at"))
    except Exception as e:
        log.exception("watchlist refresh failed")
        refresh_state.update(status="failed", finished_at=now_iso(), error=str(e)[:500])


@router.post("/watchlist/refresh")
def post_refresh(req: RefreshRequest | None = None) -> dict[str, Any]:
    req = req or RefreshRequest()
    from ara.watcher.pipeline import plan_refresh
    if req.dry_run:
        return {"status": "dry_run", "plan": plan_refresh(limit=req.limit)}
    with _lock:
        if refresh_state.get("status") == "running":
            return {**refresh_state}
        refresh_state.clear()
        refresh_state.update(status="running", started_at=now_iso(), limit=req.limit, message="starting")
        started = {**refresh_state}
        threading.Thread(target=_run, args=(req.limit,), daemon=True, name="watchlist-refresh").start()
        return started
