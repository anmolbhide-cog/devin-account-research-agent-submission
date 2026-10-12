"""Gong adapter: calls, participants and transcripts -> Interaction + Utterances.

Verified on 2026-10-08 against Gong's OpenAPI document (served to the public API docs page
https://gong.app.gong.io/settings/api/documentation from https://gong.app.gong.io/ajax/settings/api/documentation/specs)
and https://help.gong.io/apidocs/retrieve-transcripts-of-calls-by-date-or-callids-v2callstranscript-2.md:
- Auth: HTTP Basic with the access key as user and the access key secret as password (the spec also documents
  Bearer for OAuth apps). Base URL https://api.gong.io (GONG_BASE_URL; EU/other tenants differ).
- Limits: 3 API calls per second and 10,000 per day; 429 with a Retry-After header (seconds).
- GET /v2/calls?fromDateTime&toDateTime&cursor -> {requestId, records{totalRecords, currentPageSize,
  currentPageNumber, cursor}, calls[{id, url, title, scheduled, started, duration, primaryUserId, direction, system,
  scope, media, language, workspaceId, ...}]}.
- POST /v2/calls/extensive {cursor, filter{fromDateTime, toDateTime, workspaceId, callIds[], primaryUserIds[]},
  contentSelector{context: None|Basic|Extended, exposedFields{parties: bool, content{brief, keyPoints, topics,
  trackers, outline, highlights, ...}, interaction{speakers, ...}, media: bool}}} -> {requestId, records,
  calls[{metaData, context[], parties[{id, emailAddress, name, title, userId, speakerId, affiliation:
  Internal|External|Unknown, phoneNumber, methods}], content{brief, keyPoints[{text}], topics[{name, duration}], ...}}]}.
- POST /v2/calls/transcript {cursor, filter{fromDateTime, toDateTime, workspaceId, callIds[]}} -> {requestId, records,
  callTranscripts[{callId, transcript[{speakerId, topic, sentences[{start, end, text}]}]}]} (start/end in ms;
  speakerId joins to parties[].speakerId from /v2/calls/extensive). Scope api:calls:read:transcript.
- Webhook (automation rule "Fire webhook"): https://help.gong.io/docs/payload-sent-to-webhooks.md -> {callData{metaData,
  context, parties, content, interaction, collaboration}, isTest}. Handled in ara/webhooks.py.

Costs: none (API quota only). Inferred: speaker_side from party affiliation (Internal -> rep, External -> prospect),
falling back to the email domain; the account a call belongs to is the external parties' email domain.
Every read goes through ara.adapters.cache (namespace gong.*), so ARA_OFFLINE=1 replays.

Env: GONG_ACCESS_KEY, GONG_ACCESS_KEY_SECRET, GONG_BASE_URL (default https://api.gong.io), ARA_CALLS=gong.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from ara.adapters.crm import normalize_domain
from ara.adapters.crm_common import HttpClient, email_domain, env
from ara.schemas import Account, Interaction, Utterance

log = logging.getLogger(__name__)

__all__ = ["DEFAULT_BASE_URL", "REP_DOMAINS", "GongClient", "call_domains", "gong_call_to_interaction"]

DEFAULT_BASE_URL = "https://api.gong.io"
REP_DOMAINS = {"cognition.com", "cognition.ai"}
EXPOSED = {"parties": True, "content": {"brief": True, "keyPoints": True, "topics": True, "trackers": False, "outline": False,
                                        "highlights": False, "structure": False, "trackerOccurrences": False, "pointsOfInterest": False,
                                        "callOutcome": True},
           "interaction": {"speakers": True, "video": False, "personInteractionStats": False, "questions": False},
           "collaboration": {"publicComments": False}, "media": False}


def _iso(dt: datetime | str | None) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, str):
        return dt
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.replace(microsecond=0).isoformat()


def call_domains(call: dict[str, Any], rep_domains: set[str] | None = None) -> set[str]:
    """External email domains among the call parties (the accounts this call is about)."""
    rep_domains = rep_domains or REP_DOMAINS
    out: set[str] = set()
    for p in call.get("parties") or []:
        d = email_domain(p.get("emailAddress"))
        if not d or d in rep_domains:
            continue
        if p.get("affiliation") == "Internal":
            continue
        out.add(d)
    return out


def gong_call_to_interaction(call: dict[str, Any], transcript: list[dict[str, Any]] | None, account: Account,
                             rep_domains: set[str] | None = None) -> tuple[Interaction, list[Utterance]]:
    """Map one /v2/calls/extensive CallData (+ its /v2/calls/transcript monologues) to Interaction + Utterances.

    One Utterance per monologue (a speaker turn); its text is the sentences joined, t_seconds the first sentence start.
    """
    rep_domains = rep_domains or REP_DOMAINS
    md = call.get("metaData") or call
    dom = normalize_domain(account.domain) or account.domain
    cid = str(md.get("id"))
    iid = f"gong:{cid}"
    parties = call.get("parties") or []
    by_speaker: dict[str, dict[str, Any]] = {str(p.get("speakerId")): p for p in parties if p.get("speakerId") is not None}
    rep_id = None
    for p in parties:
        if p.get("userId") and str(p.get("userId")) == str(md.get("primaryUserId")):
            rep_id = p.get("emailAddress") or p.get("name")

    def side(p: dict[str, Any] | None) -> str:
        if not p:
            return "unknown"
        aff = p.get("affiliation")
        if aff == "Internal":
            return "rep"
        if aff == "External":
            return "prospect"
        d = email_domain(p.get("emailAddress"))
        if d in rep_domains:
            return "rep"
        if d == dom:
            return "prospect"
        return "unknown"

    utts: list[Utterance] = []
    for idx, mono in enumerate(transcript or []):
        sentences = mono.get("sentences") or []
        text = " ".join((s.get("text") or "").strip() for s in sentences).strip()
        if not text:
            continue
        p = by_speaker.get(str(mono.get("speakerId")))
        start = sentences[0].get("start") if sentences else None
        utts.append(Utterance(id=f"{iid}#u{idx:03d}", interaction_id=iid, speaker=(p or {}).get("name") or f"Speaker {mono.get('speakerId')}",
                              speaker_side=side(p), t_seconds=(float(start) / 1000.0) if start is not None else None, text=text))  # type: ignore[arg-type]
    participants = [f"{p.get('name') or ''} <{p.get('emailAddress') or ''}>".strip() for p in parties]
    content = call.get("content") or {}
    extracted: dict[str, Any] = {}
    if content.get("brief") or content.get("keyPoints"):
        extracted["_gong"] = {"brief": content.get("brief"), "key_points": [k.get("text") for k in content.get("keyPoints") or []],
                              "topics": [t.get("name") for t in content.get("topics") or []]}
    it = Interaction(id=iid, account_domain=dom, kind="call", source="gong", at=md.get("started") or md.get("scheduled") or "",
                     rep_id=rep_id, participants=participants, title=md.get("title"), url=md.get("url"), extracted=extracted)
    return it, utts


class GongClient:
    def __init__(self, access_key: str | None = None, secret: str | None = None, base_url: str | None = None, *,
                 transport: httpx.BaseTransport | None = None, cache: bool = True):
        self.key = access_key or env("GONG_ACCESS_KEY")
        self.secret = secret or env("GONG_ACCESS_KEY_SECRET")
        if not self.key or not self.secret:
            raise ValueError("GONG_ACCESS_KEY and GONG_ACCESS_KEY_SECRET are required")
        self.http = HttpClient("gong", base_url or env("GONG_BASE_URL", DEFAULT_BASE_URL) or DEFAULT_BASE_URL,
                               auth=(self.key, self.secret), rate=(3, 1.0), transport=transport, cache=cache)

    def _paged(self, method: str, path: str, *, params: dict[str, Any] | None = None, body: dict[str, Any] | None = None,
               key: str, cache_ns: str, ttl_days: float = 1.0, max_pages: int = 20) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(max_pages):
            p = dict(params or {})
            b = dict(body or {}) if body is not None else None
            if cursor:
                if b is not None:
                    b["cursor"] = cursor
                else:
                    p["cursor"] = cursor
            res = self.http.read(method, path, params=p or None, json_body=b, cache_ns=cache_ns, ttl_days=ttl_days) or {}
            out.extend(res.get(key) or [])
            cursor = (res.get("records") or {}).get("cursor")
            if not cursor:
                break
        return out

    def list_calls(self, from_dt: datetime | str, to_dt: datetime | str | None = None) -> list[dict[str, Any]]:
        params = {"fromDateTime": _iso(from_dt)}
        if to_dt:
            params["toDateTime"] = _iso(to_dt)
        try:
            return self._paged("GET", "/v2/calls", params=params, key="calls", cache_ns="gong.calls", ttl_days=1 / 24)
        except Exception as e:
            if "404" in str(e):
                return []  # Gong returns 404 when no calls exist in the window
            raise

    def calls_extensive(self, ids: list[str], *, from_dt: datetime | str | None = None, to_dt: datetime | str | None = None) -> list[dict[str, Any]]:
        if not ids and not from_dt:
            return []
        filt: dict[str, Any] = {}
        if ids:
            filt["callIds"] = [str(i) for i in ids]
        if from_dt:
            filt["fromDateTime"] = _iso(from_dt)
        if to_dt:
            filt["toDateTime"] = _iso(to_dt)
        body = {"filter": filt, "contentSelector": {"context": "Extended", "exposedFields": EXPOSED}}
        try:
            return self._paged("POST", "/v2/calls/extensive", body=body, key="calls", cache_ns="gong.extensive", ttl_days=30)
        except Exception as e:
            if "404" in str(e):
                return []
            raise

    def transcript(self, call_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        """callId -> monologues."""
        if not call_ids:
            return {}
        rows = self._paged("POST", "/v2/calls/transcript", body={"filter": {"callIds": [str(i) for i in call_ids]}},
                           key="callTranscripts", cache_ns="gong.transcript", ttl_days=30)
        return {str(r.get("callId")): list(r.get("transcript") or []) for r in rows}

    def calls_for_account(self, domain: str, since: datetime | str | None = None, until: datetime | str | None = None) -> list[dict[str, Any]]:
        """Extensive call data for calls whose external parties include someone @domain."""
        d = normalize_domain(domain) or domain
        since = since or (datetime.now(UTC) - timedelta(days=90))
        basic = self.list_calls(since, until)
        if not basic:
            return []
        ids = [str(c.get("id")) for c in basic]
        out: list[dict[str, Any]] = []
        for i in range(0, len(ids), 100):
            for c in self.calls_extensive(ids[i:i + 100]):
                if d in call_domains(c):
                    out.append(c)
        log.info("gong: %d of %d call(s) since %s involve %s", len(out), len(basic), _iso(since), d)
        return out

    def interactions_for_account(self, account: Account, since: datetime | str | None = None) -> list[tuple[Interaction, list[Utterance]]]:
        calls = self.calls_for_account(account.domain, since)
        trans = self.transcript([str((c.get("metaData") or {}).get("id")) for c in calls]) if calls else {}
        return [gong_call_to_interaction(c, trans.get(str((c.get("metaData") or {}).get("id"))), account) for c in calls]

    def interaction_for_call(self, call_id: str, account: Account | None = None) -> tuple[Interaction, list[Utterance]] | None:
        calls = self.calls_extensive([call_id])
        if not calls:
            return None
        c = calls[0]
        if account is None:
            doms = sorted(call_domains(c))
            if not doms:
                return None
            account = Account(domain=doms[0])
        trans = self.transcript([call_id])
        return gong_call_to_interaction(c, trans.get(str(call_id)), account)

    def status(self) -> dict[str, Any]:
        try:
            res = self.http.read("GET", "/v2/users", cache_ns=None)
            n = (res or {}).get("records", {}).get("totalRecords")
            return {"ok": True, "detail": f"{n} user(s)"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "detail": str(e)[:200]}
