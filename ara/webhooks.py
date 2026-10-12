"""Inbound webhooks: the iterative loop. A new call becomes a next step; a closed-won deal grows the customer graph;
a contact or company change refreshes the touch map. Mounted on the API as an APIRouter (see ara/api.py tail).

Sources: Gong automation-rule webhooks (https://help.gong.io/docs/payload-sent-to-webhooks.md: {callData{metaData,
parties, content, ...}, isTest}), Fathom "new meeting content ready" webhooks
(https://developers.fathom.ai/api-reference/webhook-payloads/new-meeting-content-ready.md and
https://developers.fathom.ai/webhooks.md: body is the Meeting object; headers webhook-id, webhook-timestamp,
webhook-signature = "v1,<base64 HMAC-SHA256(secret, f"{id}.{timestamp}.{body}")>", secret `whsec_<base64>`; reject
timestamps older than 5 minutes), HubSpot webhooks (https://developers.hubspot.com/docs/api-reference/legacy/webhooks/guide:
JSON array of events with objectId, propertyName, propertyValue, subscriptionType such as deal.propertyChange /
contact.propertyChange / company.propertyChange, portalId, occurredAt; signature v3 per
https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/request-validation.md:
X-HubSpot-Signature-v3 = base64 HMAC-SHA256(client secret, method + uri + body + X-HubSpot-Request-Timestamp)).

Auth: every route requires header `X-ARA-Token` equal to ARA_WEBHOOK_TOKEN when that variable is set (vendor
signatures are checked in addition when their secrets are set). Costs: a new call triggers one extraction call
(Claude) when ANTHROPIC_API_KEY is set; nothing else spends. Inferred: the account a call belongs to, from the
external participants' email domains (recorded on the Interaction).

Writes: the fact store (interactions, utterances, facts), context/customers.yaml (closed-won append), CRM proposals
(dry run unless ARA_CRM_WRITE=1), Slack posts when configured. Never a CRM field.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from ara.adapters.crm import crm_name, normalize_domain
from ara.adapters.crm_common import email_domain, env
from ara.config import settings
from ara.schemas import Account, Contact, Interaction, Utterance, now_iso

log = logging.getLogger(__name__)

__all__ = [
    "account_domain_for_meeting",
    "append_customer",
    "handle_call",
    "handle_closed_won",
    "integrations_status",
    "refresh_touches",
    "router",
    "verify_fathom_signature",
    "verify_hubspot_v3",
]

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
REP_DOMAINS = {"cognition.com", "cognition.ai"}
CLOSED_WON_STAGES = {"closedwon", "closed won", "closed_won"}


# --------------------------------------------------------------------------- auth

def _require_token(request: Request) -> None:
    want = env("ARA_WEBHOOK_TOKEN")
    if not want:
        return
    got = request.headers.get("x-ara-token") or request.query_params.get("token")
    if not got or not hmac.compare_digest(got, want):
        raise HTTPException(401, "bad or missing X-ARA-Token")


def verify_fathom_signature(secret: str, msg_id: str, timestamp: str, body: bytes, signature_header: str, *, now: float | None = None,
                            tolerance: int = 300) -> bool:
    """Fathom / Standard-Webhooks style: HMAC-SHA256 over "{id}.{timestamp}.{body}" with the base64-decoded whsec_ secret."""
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs((now if now is not None else time.time()) - ts) > tolerance:
        return False
    key = secret.removeprefix("whsec_")
    try:
        raw = base64.b64decode(key)
    except Exception:  # noqa: BLE001
        raw = key.encode()
    expected = base64.b64encode(hmac.new(raw, f"{msg_id}.{ts}.".encode() + body, hashlib.sha256).digest()).decode()
    for part in (signature_header or "").split():
        _, _, sig = part.partition(",")
        if sig and hmac.compare_digest(sig, expected):
            return True
    return False


_HS_DECODE = {"%3A": ":", "%2F": "/", "%3F": "?", "%40": "@", "%21": "!", "%24": "$", "%27": "'", "%28": "(", "%29": ")", "%2A": "*",
              "%2C": ",", "%3B": ";"}


def verify_hubspot_v3(secret: str, method: str, uri: str, body: bytes, timestamp: str, signature: str, *, now_ms: float | None = None) -> bool:
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs((now_ms if now_ms is not None else time.time() * 1000) - ts) > 5 * 60 * 1000:
        return False
    for k, v in _HS_DECODE.items():
        uri = uri.replace(k, v).replace(k.lower(), v)
    src = method.upper().encode() + uri.encode() + body + str(ts).encode()
    expected = base64.b64encode(hmac.new(secret.encode(), src, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(expected, signature or "")


# --------------------------------------------------------------------------- the loop pieces

def account_domain_for_meeting(meeting: dict[str, Any], rep_domains: set[str] | None = None) -> str | None:
    rep_domains = rep_domains or REP_DOMAINS
    for inv in meeting.get("calendar_invitees") or meeting.get("invitees") or []:
        d = normalize_domain(inv.get("email_domain")) or email_domain(inv.get("email"))
        if d and d not in rep_domains and (inv.get("is_external") is not False):
            return d
    return None


def _account(domain: str, store: Any) -> Account:
    acc = store.get_account(domain)
    if acc is None:
        acc = Account(domain=domain, name=domain, resolution_rationale="created from webhook; run `ara research` to resolve")
        store.put_account(acc)
    return acc


def _contacts(domain: str, store: Any) -> list[Contact]:
    rid = store.latest_run_id(domain)
    return store.contacts(rid) if rid else []


def _run_id(domain: str, store: Any, stage: str) -> str:
    from ara.schemas import RunSummary, stable_id
    rid = store.latest_run_id(domain)
    if rid:
        return rid
    rid = stable_id(domain, stage, now_iso())
    store.put_run(RunSummary(run_id=rid, account_domain=domain, mode="watch", started_at=now_iso(), stage=stage))
    return rid


def extract_if_possible(it: Interaction, utts: list[Utterance], store: Any, run_id: str) -> dict[str, Any]:
    if not utts or it.extracted.get("pains") is not None:
        return it.extracted
    if not settings.has("anthropic_api_key") or settings.offline:
        log.info("webhooks: extraction skipped for %s (no ANTHROPIC_API_KEY or offline)", it.id)
        return it.extracted
    try:
        from ara.conversations.extract import extract_call
        return extract_call(it, utts, store=store, run_id=run_id) or {}
    except Exception as e:  # noqa: BLE001
        log.warning("webhooks: extract_call failed for %s: %s", it.id, e)
        return it.extracted


def handle_call(it: Interaction, utts: list[Utterance], *, store: Any = None, slack: bool = True,
                crm: Any = None) -> dict[str, Any]:
    """Store the call, extract it, propose the next step (as a CRM proposal), post to Slack. Synchronous."""
    from ara.conversations.next_step import propose_next_step
    from ara.facts.store import get_store

    store = store if store is not None else get_store()
    domain = it.account_domain
    account = _account(domain, store)
    run_id = _run_id(domain, store, "calls")
    existing = {i.id: i for i in store.interactions(domain)}
    if it.id in existing and existing[it.id].extracted and not it.extracted:
        it.extracted = existing[it.id].extracted
    store.put_interaction(it, utts)
    store.event(run_id, "calls", "info", f"webhook ingested {it.id} ({len(utts)} utterances)")
    extracted = extract_if_possible(it, utts, store, run_id)
    if extracted is not it.extracted:
        it.extracted = extracted
        store.put_interaction(it, utts)  # extract_call persists itself; a substituted extractor may not
    step = None
    if it.extracted.get("pains") is not None:
        if crm is None and crm_name() != "fake":
            from ara.adapters.crm import get_crm
            crm = get_crm()
        try:
            step = propose_next_step(account, store.interactions(domain), _contacts(domain, store), run_id, store=store, crm=crm,
                                     write_rationale=bool(settings.has("anthropic_api_key")) and not settings.offline)
        except Exception as e:  # noqa: BLE001
            log.warning("webhooks: propose_next_step failed: %s", e)
    posted = None
    if slack and step and step.get("step"):
        from ara.adapters.slack import post_next_step
        posted = post_next_step(step, domain, it.model_dump())
    return {"interaction_id": it.id, "domain": domain, "run_id": run_id, "utterances": len(utts), "extracted": bool(it.extracted.get("pains") is not None),
            "next_step": (step or {}).get("step"), "crm_task": (step or {}).get("crm_task"), "slack": posted}


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())[:24] or "customer"


def append_customer(domain: str, name: str | None = None, closed_at: str | None = None, source_url: str | None = None,
                    industry: str | None = None, path: Path | None = None) -> dict[str, Any]:
    """Append a closed-won customer to context/customers.yaml (dedup by domain). Uses the customers CLI helper if present."""
    try:  # the customers sub-app (other agent) may expose a shared helper
        from ara.customers import add_customer  # type: ignore
        return add_customer(domain=domain, name=name, conversion_date_proxy=closed_at, source_url=source_url, industry=industry)  # type: ignore[no-any-return]
    except Exception:  # noqa: BLE001
        pass
    import yaml
    p = Path(path or settings.context_dir / "customers.yaml")
    data = yaml.safe_load(p.read_text()) if p.exists() else {"version": 1, "customers": []}
    custs = data.setdefault("customers", [])
    d = normalize_domain(domain) or domain
    for c in custs:
        if normalize_domain(c.get("domain")) == d:
            return {**c, "existing": True}
    slug = _slug(name or d.split(".")[0])
    if any(c.get("slug") == slug for c in custs):
        slug = f"{slug}-{d.split('.')[0]}"
    row = {"slug": slug, "name": name or d, "domain": d, "industry": industry or "unknown",
           "conversion_date_proxy": (closed_at or now_iso())[:10], "date_basis": "CRM closed-won date (webhook)",
           "source_url": source_url or f"crm://closed-won/{d}", "champions": []}
    custs.append(row)
    p.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    log.info("customers.yaml: appended %s (%s)", row["name"], d)
    return {**row, "existing": False}


def _spawn_build_customer(cust: dict[str, Any]) -> bool:
    """Build the customer signal graph in a daemon thread (Crustdata spend applies). Off when offline or no key."""
    if settings.offline or not settings.has("crustdata_api_key") or env("ARA_CUSTOMER_GRAPH_ON_CLOSED_WON", "1") == "0":
        return False

    def run() -> None:
        try:
            from ara.signals.customer_graph import aggregate, build_customer
            build_customer(cust, force=False)
            aggregate()
        except Exception as e:  # noqa: BLE001
            log.warning("customer graph build failed for %s: %s", cust.get("slug"), e)
    threading.Thread(target=run, name=f"ara-customer-{cust.get('slug')}", daemon=True).start()
    return True


def handle_closed_won(domain: str, name: str | None = None, closed_at: str | None = None, source_url: str | None = None,
                      industry: str | None = None) -> dict[str, Any]:
    row = append_customer(domain, name, closed_at, source_url, industry)
    started = False if row.get("existing") else _spawn_build_customer(row)
    return {"customer": row, "customer_graph_started": started}


def refresh_touches(domain: str, *, store: Any = None, crm: Any = None) -> dict[str, Any]:
    from ara.facts.store import get_store
    from ara.researchers.touches import check_touches, touch_map
    store = store if store is not None else get_store()
    account = _account(domain, store)
    contacts = _contacts(domain, store)
    rid = _run_id(domain, store, "touches")
    sigs = store.signals(rid)
    rows = check_touches(account, contacts, rid, None, crm, signals=sigs, store=store)
    m = touch_map(rows)
    return {"domain": domain, "run_id": rid, "touches": len(rows), "map": {k: v["status"] for k, v in m.items()}}


# --------------------------------------------------------------------------- status

def integrations_status() -> dict[str, Any]:
    gong = bool(env("GONG_ACCESS_KEY") and env("GONG_ACCESS_KEY_SECRET"))
    from ara.adapters.calls import call_source_name
    return {
        "crm": crm_name(),
        "hubspot": bool(env("HUBSPOT_ACCESS_TOKEN")),
        "salesforce": bool(env("SALESFORCE_INSTANCE_URL") and env("SALESFORCE_ACCESS_TOKEN")),
        "crm_write": env("ARA_CRM_WRITE", "0") == "1",
        "calls": call_source_name(),
        "gong": gong,
        "fathom": bool(settings.fathom_api_key),
        "fathom_webhook_secret": bool(env("FATHOM_WEBHOOK_SECRET")),
        "outreach": bool(env("OUTREACH_TOKEN")),
        "salesloft": bool(env("SALESLOFT_API_KEY")),
        "slack": bool(env("SLACK_WEBHOOK_URL") or (env("SLACK_BOT_TOKEN") and env("SLACK_CHANNEL_ID"))),
        "webhook_token": bool(env("ARA_WEBHOOK_TOKEN")),
        "hubspot_signature": bool(env("HUBSPOT_CLIENT_SECRET")),
        "heyreach": bool(env("HEYREACH_API_KEY")),
        "heyreach_send_live": env("ARA_SEND_LIVE", "0") == "1",
        "heyreach_webhook_secret": bool(env("HEYREACH_WEBHOOK_SECRET")),
        "offline": settings.offline,
        "time": now_iso(),
    }


# --------------------------------------------------------------------------- routes

@router.get("/health")
def webhooks_health(request: Request) -> dict[str, Any]:
    _require_token(request)
    return {"ok": True, **integrations_status()}


def process_gong(payload: dict[str, Any], domain_override: str | None = None) -> dict[str, Any]:
    """Sync body of POST /webhooks/gong: resolve the account, fetch transcript via the API when keys exist, run the loop."""
    call = payload.get("callData") or payload
    md = call.get("metaData") or {}
    call_id = str(md.get("id") or payload.get("callId") or "")
    if not call_id:
        raise HTTPException(400, "callData.metaData.id missing")
    if payload.get("isTest"):
        return {"ok": True, "test": True, "call_id": call_id}
    from ara.adapters.gong import call_domains, gong_call_to_interaction
    doms = sorted(call_domains(call))
    domain = domain_override or (doms[0] if doms else None)
    if not domain:
        return {"ok": False, "call_id": call_id, "skipped": "no external participant domain on the call"}
    account = Account(domain=domain)
    pair = None
    if env("GONG_ACCESS_KEY") and env("GONG_ACCESS_KEY_SECRET") and not settings.offline:
        try:
            from ara.adapters.gong import GongClient
            pair = GongClient().interaction_for_call(call_id, account)
        except Exception as e:  # noqa: BLE001
            log.warning("gong webhook: API fetch failed for %s: %s", call_id, e)
    if pair is None:
        pair = gong_call_to_interaction(call, call.get("transcript") or payload.get("transcript"), account)
    it, utts = pair
    result = handle_call(it, utts)
    if not utts:
        result["note"] = "no transcript: set GONG_ACCESS_KEY/GONG_ACCESS_KEY_SECRET so the webhook can fetch it"
    return {"ok": True, **result}


@router.post("/gong")
async def gong_webhook(request: Request) -> dict[str, Any]:
    _require_token(request)
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(400, "expected a JSON object")
    return await run_in_threadpool(process_gong, payload, request.query_params.get("domain"))


def fetch_fathom_transcript(recording_id: Any) -> list[dict[str, Any]]:
    """GET /external/v1/recordings/{id}/transcript (https://developers.fathom.ai/api-reference/recordings/get-transcript.md)."""
    import httpx

    from ara.conversations.ingest import FATHOM_URL
    base = FATHOM_URL.rsplit("/meetings", 1)[0]
    r = httpx.get(f"{base}/recordings/{recording_id}/transcript", headers={"X-Api-Key": settings.fathom_api_key or ""}, timeout=60)
    if r.status_code != 200:
        log.warning("fathom transcript for %s: HTTP %s", recording_id, r.status_code)
        return []
    return list((r.json() or {}).get("transcript") or [])


def process_fathom(meeting: dict[str, Any], domain_override: str | None = None) -> dict[str, Any]:
    """Sync body of POST /webhooks/fathom: the payload is a Meeting; fetch the transcript when it was not included."""
    if not isinstance(meeting, dict) or not (meeting.get("recording_id") or meeting.get("id")):
        raise HTTPException(400, "recording_id missing")
    domain = domain_override or account_domain_for_meeting(meeting)
    if not domain:
        return {"ok": False, "skipped": "no external invitee domain on the meeting", "recording_id": meeting.get("recording_id")}
    if not meeting.get("transcript") and settings.fathom_api_key and not settings.offline:
        try:
            meeting["transcript"] = fetch_fathom_transcript(meeting.get("recording_id"))
        except Exception as e:  # noqa: BLE001
            log.warning("fathom webhook: transcript fetch failed: %s", e)
    from ara.conversations.ingest import meeting_to_interaction
    it, utts = meeting_to_interaction(meeting, Account(domain=domain), source="fathom")
    result = handle_call(it, utts)
    if not utts:
        result["note"] = "no transcript in payload: enable include_transcript on the Fathom webhook or set FATHOM_API_KEY"
    return {"ok": True, **result}


@router.post("/fathom")
async def fathom_webhook(request: Request) -> dict[str, Any]:
    _require_token(request)
    body = await request.body()
    secret = env("FATHOM_WEBHOOK_SECRET")
    if secret and not verify_fathom_signature(secret, request.headers.get("webhook-id", ""), request.headers.get("webhook-timestamp", ""), body,
                                              request.headers.get("webhook-signature", "")):
        raise HTTPException(401, "bad Fathom webhook signature")
    try:
        meeting = json.loads(body or b"{}")
    except json.JSONDecodeError:
        raise HTTPException(400, "invalid JSON") from None
    return await run_in_threadpool(process_fathom, meeting, request.query_params.get("domain"))


def _hubspot_event_domain(ev: dict[str, Any], hs: Any) -> str | None:
    if ev.get("domain"):
        return normalize_domain(ev["domain"])
    if hs is None:
        return None
    st = str(ev.get("subscriptionType") or ev.get("eventType") or "")
    oid = str(ev.get("objectId") or "")
    if not oid:
        return None
    if st.startswith("deal."):
        co = hs.deal_company(oid)
        return (co or {}).get("domain")
    if st.startswith("contact."):
        return hs.contact_company_domain(oid)
    if st.startswith("company."):
        return hs.company_domain(oid)
    return None


def process_hubspot(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Sync body of POST /webhooks/hubspot: closed-won deals grow the customer graph; contact/company changes refresh touches."""
    hs = None
    if env("HUBSPOT_ACCESS_TOKEN") and not settings.offline:
        try:
            from ara.adapters.hubspot import HubSpotCRM
            hs = HubSpotCRM()
        except Exception as e:  # noqa: BLE001
            log.warning("hubspot webhook: client unavailable: %s", e)
    results = []
    touched: set[str] = set()
    for ev in events:
        if not isinstance(ev, dict):
            continue
        st = str(ev.get("subscriptionType") or ev.get("eventType") or "")
        prop = str(ev.get("propertyName") or "")
        val = str(ev.get("propertyValue") or "").lower()
        domain = _hubspot_event_domain(ev, hs)
        if st.startswith("deal.") and ((prop == "dealstage" and val in CLOSED_WON_STAGES) or (prop == "hs_is_closed_won" and val == "true")):
            if not domain:
                results.append({"event": st, "objectId": ev.get("objectId"), "skipped": "no company domain (set HUBSPOT_ACCESS_TOKEN)"})
                continue
            name = ev.get("companyName") or ev.get("name")
            res = handle_closed_won(domain, name, ev.get("closedAt") or now_iso(), source_url=f"hubspot://deal/{ev.get('objectId')}")
            results.append({"event": st, "objectId": ev.get("objectId"), "domain": domain, **res})
        elif st.startswith(("contact.", "company.")):
            if not domain:
                results.append({"event": st, "objectId": ev.get("objectId"), "skipped": "no company domain (set HUBSPOT_ACCESS_TOKEN)"})
                continue
            if domain in touched:
                continue
            touched.add(domain)
            try:
                results.append({"event": st, "objectId": ev.get("objectId"), **refresh_touches(domain, crm=hs)})
            except Exception as e:  # noqa: BLE001
                results.append({"event": st, "objectId": ev.get("objectId"), "domain": domain, "error": str(e)[:200]})
        else:
            results.append({"event": st or "unknown", "objectId": ev.get("objectId"), "ignored": True})
    return {"ok": True, "processed": len(results), "results": results}


@router.post("/hubspot")
async def hubspot_webhook(request: Request) -> dict[str, Any]:
    _require_token(request)
    body = await request.body()
    secret = env("HUBSPOT_CLIENT_SECRET")
    if secret:
        uri = str(request.url)
        if not verify_hubspot_v3(secret, request.method, uri, body, request.headers.get("x-hubspot-request-timestamp", ""),
                                 request.headers.get("x-hubspot-signature-v3", "")):
            raise HTTPException(401, "bad X-HubSpot-Signature-v3")
    try:
        events = json.loads(body or b"[]")
    except json.JSONDecodeError:
        raise HTTPException(400, "invalid JSON") from None
    if isinstance(events, dict):
        events = [events]
    return await run_in_threadpool(process_hubspot, events)


@router.post("/crm/closed-won")
async def crm_closed_won(request: Request) -> dict[str, Any]:
    _require_token(request)
    payload = await request.json()
    if not isinstance(payload, dict) or not payload.get("domain"):
        raise HTTPException(400, "domain is required")
    res = await run_in_threadpool(handle_closed_won, payload["domain"], payload.get("name"),
                                  payload.get("closed_at") or payload.get("closedAt"), payload.get("source_url"), payload.get("industry"))
    return {"ok": True, **res}
