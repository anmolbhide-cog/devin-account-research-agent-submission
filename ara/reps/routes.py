"""FastAPI router for rep accounts and backgrounds. Mounted by ara/api.py (one appended include line).

  GET  /reps                        registry without secrets (+ has_background per rep)
  GET  /reps/{rep}/background       context/reps/<rep>/background.json
  POST /reps/{rep}/linkedin {url}   build the background from Crustdata (~11 credits) and seed the style card
"""
from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ara.config import settings
from ara.reps import accounts
from ara.reps.background import build_background, load_background, normalize_linkedin_url, seed_style_from_posts

log = logging.getLogger(__name__)

__all__ = ["router", "list_reps_payload"]

router = APIRouter(tags=["reps"])
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")


class LinkedInRequest(BaseModel):
    url: str = Field(description="https://www.linkedin.com/in/<slug>")
    seed_style: bool = True


def _check_id(rep_id: str) -> str:
    if not _ID_RE.match(rep_id or ""):
        raise HTTPException(400, "invalid rep id")
    return rep_id


def list_reps_payload() -> dict[str, Any]:
    rows = {r["id"]: {**r, "registered": True} for r in accounts.public_reps() if r.get("id")}
    reps_dir = settings.context_dir / "reps"
    if reps_dir.is_dir():
        for p in sorted(reps_dir.iterdir()):
            if p.is_dir() and (p / "background.json").exists() and p.name not in rows:
                rows[p.name] = {"id": p.name, "name": None, "email": None, "created_at": None, "registered": False}
    out = []
    for rid, row in rows.items():
        bg = load_background(rid)
        row["has_background"] = bg is not None and not bg.placeholder
        row["placeholder"] = bool(bg and bg.placeholder)
        if bg and not row.get("name"):
            row["name"] = bg.name
        out.append(row)
    return {"reps": sorted(out, key=lambda r: r["id"])}


@router.get("/reps")
def list_reps() -> dict[str, Any]:
    return list_reps_payload()


@router.get("/reps/{rep_id}/background")
def get_background(rep_id: str) -> dict[str, Any]:
    bg = load_background(_check_id(rep_id))
    if bg is None:
        raise HTTPException(404, f"no background for rep {rep_id}; POST /reps/{rep_id}/linkedin first")
    return bg.model_dump()


@router.post("/reps/{rep_id}/linkedin")
async def set_linkedin(rep_id: str, req: LinkedInRequest) -> dict[str, Any]:
    rep_id = _check_id(rep_id)
    try:
        url = normalize_linkedin_url(req.url)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if settings.offline:
        existing = load_background(rep_id)
        if existing is None:
            raise HTTPException(503, "ARA_OFFLINE=1 and no cached background")
    try:
        bg = await run_in_threadpool(build_background, rep_id, url)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except Exception as e:  # noqa: BLE001
        log.exception("build_background failed for %s", rep_id)
        raise HTTPException(502, f"background build failed: {e}") from e
    style = None
    if req.seed_style:
        try:
            prof = await run_in_threadpool(seed_style_from_posts, rep_id, bg)
            style = prof.voice_profile_id if prof is not None else None
        except Exception as e:  # noqa: BLE001
            log.warning("style seed failed for %s: %s", rep_id, e)
    return {"background": bg.model_dump(), "voice_profile_id": style, "credits_spent": bg.credits_spent}
