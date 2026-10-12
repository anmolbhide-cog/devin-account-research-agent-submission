"""FastAPI router for the signal screener. Mounted by ara/api.py (one include line).

  GET  /screener/signals              the five signals as a rep reads them, hierarchy numbers, windows, cost per company
  POST /screener/estimate             {signals, window, universe, match, rep?, limit?} -> companies, credits, cached share
  POST /screener/runs                 {signals, window, universe, match, max_credits, rep, limit?} -> {run_id, status}
  GET  /screener/runs/{run_id}        status, progress, credits, ranked results
  GET  /screener/runs?rep=            recent runs (newest first)
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ara.screener import catalog
from ara.screener.runs import DEFAULT_MAX_CREDITS, RunParams, estimate, get_run, list_runs, refresh_flags, start_run

__all__ = ["router"]

router = APIRouter(tags=["screener"])

Window = Literal["7d", "30d", "90d", "180d", "365d"]
Universe = Literal["fortune1000", "tracked", "researched"]


class ScreenRequest(BaseModel):
    signals: list[str] = Field(default_factory=lambda: list(catalog.SIGNAL_KEYS))
    window: Window = "90d"
    universe: Universe = "fortune1000"
    match: Literal["any", "all"] = "any"
    rep: str | None = None
    limit: int | None = Field(default=None, ge=1, le=2000, description="only the first N companies (Fortune rank order)")


class RunRequest(ScreenRequest):
    max_credits: float = Field(default=DEFAULT_MAX_CREDITS, ge=0, le=5000)


# the deal-pattern pages name the efficiency signal by its backtest feature; the screener detector is efficiency_pressure
SIGNAL_ALIAS = {"hiring_freeze_or_cut": "efficiency_pressure", "headcount_cut": "efficiency_pressure"}


def _params(req: ScreenRequest, max_credits: float = DEFAULT_MAX_CREDITS) -> RunParams:
    try:
        return RunParams(signals=[SIGNAL_ALIAS.get(k, k) for k in req.signals], window=req.window, universe=req.universe, match=req.match,
                         max_credits=max_credits, rep=req.rep, limit=req.limit).validate()
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/screener/signals")
def screener_signals() -> list[dict[str, Any]]:
    return catalog.signals_payload()


@router.post("/screener/estimate")
async def screener_estimate(req: ScreenRequest) -> dict[str, Any]:
    p = _params(req)
    return await run_in_threadpool(estimate, p)


@router.post("/screener/runs")
def screener_start(req: RunRequest) -> dict[str, Any]:
    return start_run(_params(req, req.max_credits))


@router.get("/screener/runs")
def screener_runs(rep: str | None = Query(None), limit: int = Query(20, ge=1, le=200)) -> list[dict[str, Any]]:
    return list_runs(rep=rep, limit=limit)


@router.get("/screener/runs/{run_id}")
def screener_run(run_id: str) -> dict[str, Any]:
    try:
        doc = get_run(run_id)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if doc is None:
        raise HTTPException(404, f"no screener run {run_id}")
    keys = ("run_id", "status", "progress", "params", "credits_used", "started_at", "finished_at", "error", "results",
            "window_start", "window_end", "companies", "notes", "credits_by_signal")
    refresh_flags(doc)
    return {k: doc.get(k) for k in keys}
