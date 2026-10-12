"""FastAPI router for deal patterns. Mounted by ara/api.py (one include line).

  GET  /signals/patterns                       context/signals/patterns.json: ranked combinations with examples
  POST /signals/patterns/screen                {pattern_id, universe, limit, domains?, max_credits, window_days?, rep?} -> {id, status}
  GET  /signals/patterns/screen/{id}           status, progress, credits, matched companies with their dated events
  GET  /signals/patterns/screens?rep=&limit=   recent screens, newest first
  POST /signals/patterns/match                 {events:[{feature|signal, date, title?, url?}], window_days?, end?} -> patterns the events satisfy
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ara.signals import pattern_screen as S
from ara.signals import patterns as P

__all__ = ["router", "match_events"]

router = APIRouter(tags=["signals"])


class ScreenRequest(BaseModel):
    pattern_id: str
    universe: Literal["watchlist", "fortune1000", "domains"] = "watchlist"
    limit: int = Field(default=25, ge=1, le=500)
    domains: list[str] = Field(default_factory=list)
    max_credits: float = Field(default=S.DEFAULT_MAX_CREDITS, ge=0, le=2000)
    window_days: int | None = Field(default=None, ge=7, le=365)
    rep: str | None = None


class EventIn(BaseModel):
    feature: str | None = None
    signal: str | None = None
    date: str | None = None
    title: str | None = None
    url: str | None = None


class MatchRequest(BaseModel):
    events: list[EventIn]
    window_days: int = Field(default=P.WINDOW_DAYS, ge=7, le=365)
    end: str | None = None


# the tracker's five signal keys name the same things as pattern features; hiring_freeze_or_cut is the backtest's name
FEATURE_ALIAS = {"hiring_freeze_or_cut": "headcount_cut", "efficiency_pressure": "efficiency_pressure"}


def match_events(events: list[dict[str, Any]], window_days: int = P.WINDOW_DAYS, end: str | None = None,
                 doc: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Patterns (from patterns.json) that a company's dated events satisfy. Pure rule, shared by the API and tests."""
    doc = doc or P.load_patterns()
    end_d = date.fromisoformat(end[:10]) if end else date.today()
    start = end_d - timedelta(days=window_days)
    by: dict[str, list[P.Ev]] = {}
    for e in events:
        f = FEATURE_ALIAS.get(str(e.get("feature") or e.get("signal") or ""), str(e.get("feature") or e.get("signal") or ""))
        d = str(e.get("date") or "")[:10]
        if f not in P.FEATURES or not d:
            continue
        try:
            dd = date.fromisoformat(d)
        except ValueError:
            continue
        if not (start <= dd <= end_d):
            continue
        by.setdefault(f, []).append(P.Ev(feature=f, date=d, title=str(e.get("title") or ""), url=e.get("url"), source="feed", cls=f,
                                          days_before=(end_d - dd).days))
    for rows in by.values():
        rows.sort(key=lambda x: x.date)
    out = []
    for p in doc.get("patterns") or []:
        m = P.match_pattern(by, p["features"], bool(p.get("ordered")), int(p.get("gap_days") or P.GAP_DAYS))
        if m:
            out.append({"id": p["id"], "name": p["name"], "label": p["label"], "precision": p["precision"], "customers_with": p["customers_with"],
                        "controls_with": p["controls_with"], "matched_on": max(e.date for e in m),
                        "events": [{"feature": e.feature, "label": P.FEATURES[e.feature][0], "date": e.date, "title": e.title, "url": e.url} for e in m]})
    out.sort(key=lambda r: (-r["precision"], -r["customers_with"]))
    return out


@router.get("/signals/patterns")
def signals_patterns() -> dict[str, Any]:
    return P.load_patterns()


@router.post("/signals/patterns/match")
def signals_patterns_match(req: MatchRequest) -> dict[str, Any]:
    return {"matches": match_events([e.model_dump() for e in req.events], req.window_days, req.end)}


@router.post("/signals/patterns/screen")
def signals_patterns_screen(req: ScreenRequest) -> dict[str, Any]:
    try:
        params = S.ScreenParams(**req.model_dump()).validate()
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return S.start_screen(params)


@router.get("/signals/patterns/screens")
def signals_patterns_screens(rep: str | None = Query(None), limit: int = Query(20, ge=1, le=200)) -> list[dict[str, Any]]:
    return S.list_screens(limit=limit, rep=rep)


@router.get("/signals/patterns/screen/{job_id}")
def signals_patterns_screen_get(job_id: str) -> dict[str, Any]:
    try:
        doc = S.get_screen(job_id)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if doc is None:
        raise HTTPException(404, f"no pattern screen {job_id}")
    keys = ("id", "status", "params", "pattern_name", "pattern", "progress", "window_start", "window_end", "companies", "credits_used",
            "started_at", "finished_at", "error", "notes", "results")
    return {k: doc.get(k) for k in keys}
