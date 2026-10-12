"""FastAPI routes for the outreach loop. Mounted by ara/api.py (one appended include_router line).

  POST /accounts/{domain}/outreach   {rep, contact_ids?, channel, campaign_id?, dry_run?, research?} -> the status doc
  GET  /outreach?rep=&domain=        loops, newest first (summaries)
  GET  /outreach/config              what the HeyReach guard would do right now (the UI's DRY RUN / LIVE banner)
  POST /outreach/sync                poll HeyReach conversations for replies (same as `ara outreach sync`)
  GET  /outreach/{id}                one loop
  GET  /outreach/{id}/report         sent, replied, classified replies, what to change, one grounded paragraph
  POST /outreach/{id}/contacts/{cid}/meeting   {rep?, note?}   the rep marks a reply as a booked meeting
  POST /outreach/{id}/contacts/{cid}/reply     {text, rep?}    the rep pastes a reply by hand (trial without webhook)
  POST /webhooks/heyreach            HeyReach webhook (MESSAGE_REPLY_RECEIVED ...). Secret: HEYREACH_WEBHOOK_SECRET as
                                     header X-HeyReach-Secret / X-ARA-Token or ?secret= / ?token=; ARA_WEBHOOK_TOKEN works too.

Costs: a run spends what ara.outreach.loop says; nothing else. The API-key middleware leaves /webhooks/ open, so the
webhook route checks its own secret (and accepts unsigned calls only when neither variable is set, like the others).
"""
from __future__ import annotations

import hmac
import logging
import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ara.adapters.crm_common import env

log = logging.getLogger(__name__)

__all__ = ["OutreachRequest", "router", "summary"]

router = APIRouter(tags=["outreach"])
_REP = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")
_DOMAIN = re.compile(r"^[a-z0-9.-]{3,253}$")


class OutreachRequest(BaseModel):
    rep: str
    contact_ids: list[str] | None = None
    channel: Literal["linkedin", "email"] = "linkedin"
    campaign_id: str | int | None = None
    dry_run: bool | None = Field(default=None, description="true forces a dry run; null follows the guard (live only when it passes)")
    research: bool = Field(default=False, description="start a new research run when none exists (Crustdata spend)")


class MeetingRequest(BaseModel):
    rep: str | None = None
    note: str | None = None


class ManualReply(BaseModel):
    text: str
    rep: str | None = None


def summary(doc: dict[str, Any]) -> dict[str, Any]:
    keep = ("outreach_id", "domain", "account", "rep", "channel", "mode", "created_at", "updated_at", "counts", "plan_generated_at")
    out = {k: doc.get(k) for k in keep}
    out["contacts"] = [{k: c.get(k) for k in ("contact_id", "name", "title", "role", "status", "reason", "replied_at", "meeting_at", "photo")}
                       | {"route": (c.get("route") or {}).get("type"), "label": (c.get("reply") or {}).get("label")} for c in doc.get("contacts") or []]
    out["todos"] = len(doc.get("todos") or [])
    return out


def _check(domain: str, rep: str) -> tuple[str, str]:
    d = domain.strip().lower()
    if not _DOMAIN.match(d):
        raise HTTPException(400, "invalid domain")
    if not _REP.match(rep or ""):
        raise HTTPException(400, "invalid rep id")
    return d, rep


@router.post("/accounts/{domain}/outreach", status_code=201)
async def start_outreach(domain: str, req: OutreachRequest) -> dict[str, Any]:
    from ara.outreach.loop import run_outreach
    d, r = _check(domain, req.rep)
    try:
        return await run_in_threadpool(run_outreach, d, r, contact_ids=req.contact_ids, channel=req.channel, campaign_id=req.campaign_id,
                                       dry_run=req.dry_run, research=req.research)
    except LookupError as exc:
        raise HTTPException(409, str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("outreach failed for %s/%s", d, r)
        raise HTTPException(500, f"outreach failed: {type(exc).__name__}: {exc}") from exc


@router.get("/outreach")
def list_outreach(rep: str | None = None, domain: str | None = None) -> list[dict[str, Any]]:
    from ara.outreach.store import list_docs
    return [summary(d) for d in list_docs(rep=rep, domain=(domain or "").strip().lower() or None)]


@router.get("/outreach/config")
def outreach_config() -> dict[str, Any]:
    from ara.adapters.crm import crm_name
    from ara.adapters.heyreach import status
    return {"heyreach": status(), "crm": crm_name(), "crm_write": env("ARA_CRM_WRITE", "0") == "1"}


@router.post("/outreach/sync")
async def outreach_sync(rep: str | None = None, within_days: int = 30) -> dict[str, Any]:
    from ara.outreach.sync import sync_replies
    return await run_in_threadpool(sync_replies, rep=rep, within_days=within_days)


@router.get("/outreach/{outreach_id}")
def get_outreach(outreach_id: str) -> dict[str, Any]:
    from ara.outreach.store import load_doc
    doc = load_doc(outreach_id)
    if doc is None:
        raise HTTPException(404, f"outreach {outreach_id} not found")
    return doc


@router.get("/outreach/{outreach_id}/report")
async def outreach_report(outreach_id: str) -> dict[str, Any]:
    from ara.outreach.report import build_report
    from ara.outreach.store import load_doc
    doc = load_doc(outreach_id)
    if doc is None:
        raise HTTPException(404, f"outreach {outreach_id} not found")
    return await run_in_threadpool(build_report, doc)


@router.post("/outreach/{outreach_id}/contacts/{contact_id}/meeting")
def outreach_meeting(outreach_id: str, contact_id: str, req: MeetingRequest) -> dict[str, Any]:
    from ara.outreach.replies import mark_meeting
    doc = mark_meeting(outreach_id, contact_id, rep=req.rep, note=req.note)
    if doc is None:
        raise HTTPException(404, "outreach or contact not found")
    return doc


@router.post("/outreach/{outreach_id}/contacts/{contact_id}/reply")
async def outreach_manual_reply(outreach_id: str, contact_id: str, req: ManualReply) -> dict[str, Any]:
    from ara.outreach.replies import ReplyEvent, record_reply
    from ara.outreach.store import find_contact, load_doc
    doc = load_doc(outreach_id)
    c = find_contact(doc, contact_id) if doc else None
    if doc is None or c is None:
        raise HTTPException(404, "outreach or contact not found")
    ev = ReplyEvent(linkedin_url=c.get("linkedin"), text=req.text, source="rep_manual", external_id=f"manual:{outreach_id}:{contact_id}:{abs(hash(req.text))}")
    res = await run_in_threadpool(record_reply, ev, rep=req.rep or doc.get("rep"))
    return {**res, "doc": load_doc(outreach_id)}


# --------------------------------------------------------------------------- webhook
def _webhook_secret_ok(request: Request) -> bool:
    secret = env("HEYREACH_WEBHOOK_SECRET")
    token = env("ARA_WEBHOOK_TOKEN")
    if not secret and not token:
        log.warning("POST /webhooks/heyreach accepted without a secret: set HEYREACH_WEBHOOK_SECRET")
        return True
    got = (request.headers.get("x-heyreach-secret") or request.headers.get("x-ara-token") or request.query_params.get("secret")
           or request.query_params.get("token") or "")
    return any(want and hmac.compare_digest(got, want) for want in (secret, token))


@router.post("/webhooks/heyreach")
async def heyreach_webhook(request: Request) -> dict[str, Any]:
    from ara.outreach.replies import parse_reply_event, record_reply
    if not _webhook_secret_ok(request):
        raise HTTPException(401, "bad or missing HeyReach webhook secret")
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "invalid JSON") from None
    events = payload if isinstance(payload, list) else [payload]
    results = []
    for ev in events:
        parsed = parse_reply_event(ev) if isinstance(ev, dict) else None
        if parsed is None:
            results.append({"ignored": True, "event_type": (ev or {}).get("event_type") or (ev or {}).get("eventType") if isinstance(ev, dict) else None})
            continue
        results.append(await run_in_threadpool(record_reply, parsed))
    return {"ok": True, "processed": len(results), "results": results}
