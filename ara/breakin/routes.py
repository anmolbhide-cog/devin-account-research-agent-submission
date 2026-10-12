"""FastAPI routes for the break-in plan. Mounted by ara/api.py (one appended include_router line).

  GET  /accounts/{domain}/plan?rep=<rep_id>              cached plan (built on first request; see ara.breakin.plan)
  POST /accounts/{domain}/plan/regenerate?rep=<rep_id>   recompute: CRM touches, routes, one Claude call, voice rewrites

Costs: GET is free on a cache hit; a miss or regenerate spends one Claude call plus up to 3 voice rewrites per target
(Together, Haiku fallback). Never writes to the CRM and never starts research.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import APIRouter, HTTPException
from starlette.concurrency import run_in_threadpool

from ara.breakin.plan import get_plan

__all__ = ["router"]

log = logging.getLogger(__name__)
router = APIRouter(tags=["breakin"])
_REP = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")
_DOMAIN = re.compile(r"^[a-z0-9.-]{3,253}$")


def _check(domain: str, rep: str) -> tuple[str, str]:
    d = domain.strip().lower()
    if not _DOMAIN.match(d):
        raise HTTPException(400, "invalid domain")
    if not _REP.match(rep or ""):
        raise HTTPException(400, "invalid rep id")
    return d, rep


async def _plan(domain: str, rep: str, regenerate: bool) -> dict[str, Any]:
    d, r = _check(domain, rep)
    try:
        return await run_in_threadpool(get_plan, d, r, regenerate=regenerate)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        log.exception("break-in plan failed for %s/%s", d, r)
        raise HTTPException(500, f"plan failed: {type(exc).__name__}: {exc}") from exc


@router.get("/accounts/{domain}/plan")
async def account_plan(domain: str, rep: str) -> dict[str, Any]:
    return await _plan(domain, rep, regenerate=False)


@router.post("/accounts/{domain}/plan/regenerate")
async def account_plan_regenerate(domain: str, rep: str) -> dict[str, Any]:
    return await _plan(domain, rep, regenerate=True)
