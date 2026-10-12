"""FastAPI router for tracked companies and their update feed. Mounted by ara/api.py (one include line).

  GET    /tracker/companies?rep=                          tracked companies with last check, new updates, top update
  POST   /tracker/companies?rep=  {domain, name?}         track any company (resolved by the free company_identify)
  DELETE /tracker/companies/{domain}?rep=                 stop tracking
  GET    /tracker/companies/{domain}/updates?rep=&window= the latest check for that window (runs one if none)
  POST   /tracker/companies/{domain}/check?rep=&window=   check now
  POST   /tracker/check-all?window=                       every rep's tracked companies, on a background thread
  GET    /tracker/check-all                               state of the last check-all started by this process
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ara.schemas import now_iso
from ara.tracker import store
from ara.tracker.updates import check_all, check_company, companies_payload, track_company, updates_payload

log = logging.getLogger(__name__)

__all__ = ["router"]

router = APIRouter(tags=["tracker"])
Window = Literal["7d", "30d", "90d", "180d", "365d"]
_lock = threading.Lock()
check_all_state: dict[str, Any] = {"status": "idle"}


class TrackRequest(BaseModel):
    domain: str
    name: str | None = None


def _rep(rep: str) -> str:
    try:
        return store.check_rep(rep)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


def _domain(domain: str) -> str:
    try:
        return store.clean_domain(domain)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/tracker/companies")
def tracker_companies(rep: str = Query(...)) -> list[dict[str, Any]]:
    return companies_payload(_rep(rep))


@router.post("/tracker/companies")
async def tracker_add(req: TrackRequest, rep: str = Query(...)) -> dict[str, Any]:
    r, d = _rep(rep), _domain(req.domain)
    row = await run_in_threadpool(track_company, r, d, req.name)
    return {"domain": row["domain"], "name": row.get("name"), "tracked_at": row.get("tracked_at"),
            "crustdata_company_id": row.get("crustdata_company_id"), "fortune_rank": row.get("fortune_rank")}


@router.delete("/tracker/companies/{domain}")
def tracker_remove(domain: str, rep: str = Query(...)) -> dict[str, Any]:
    if not store.remove_tracked(_rep(rep), _domain(domain)):
        raise HTTPException(404, f"{domain} is not tracked by {rep}")
    return {"domain": _domain(domain), "removed": True}


def _ensure_tracked(rep: str, domain: str) -> None:
    if store.get_tracked(rep, domain) is None:
        raise HTTPException(404, f"{domain} is not tracked by {rep}; POST /tracker/companies?rep={rep} first")


@router.get("/tracker/companies/{domain}/updates")
async def tracker_updates(domain: str, rep: str = Query(...), window: Window = "30d") -> dict[str, Any]:
    r, d = _rep(rep), _domain(domain)
    _ensure_tracked(r, d)
    doc = store.load_check(r, d)
    if not doc or doc.get("window") != window:
        doc = await run_in_threadpool(check_company, r, d, window)
    return updates_payload(doc)


@router.post("/tracker/companies/{domain}/check")
async def tracker_check(domain: str, rep: str = Query(...), window: Window = "30d") -> dict[str, Any]:
    r, d = _rep(rep), _domain(domain)
    _ensure_tracked(r, d)
    return updates_payload(await run_in_threadpool(check_company, r, d, window))


def _run_all(window: str) -> None:
    try:
        s = check_all(window=window, say=lambda m: check_all_state.__setitem__("message", m))
        check_all_state.update(status="done", finished_at=now_iso(), summary=s)
    except Exception as e:  # noqa: BLE001
        log.exception("tracker check-all failed")
        check_all_state.update(status="failed", finished_at=now_iso(), error=str(e)[:500])


@router.post("/tracker/check-all")
def tracker_check_all(window: Window = "30d") -> dict[str, Any]:
    with _lock:
        if check_all_state.get("status") == "running":
            return dict(check_all_state)
        check_all_state.clear()
        check_all_state.update(status="running", started_at=now_iso(), window=window,
                               companies=sum(len(store.list_tracked(r)) for r in store.list_reps()))
        threading.Thread(target=_run_all, args=(window,), daemon=True, name="tracker-check-all").start()
        return dict(check_all_state)


@router.get("/tracker/check-all")
def tracker_check_all_status() -> dict[str, Any]:
    return dict(check_all_state)
