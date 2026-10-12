"""Outreach sequencer adapter (read-only): is this person in an active sequence, whose, since when?

Verified on 2026-10-08 against https://developers.outreach.io/api/making-requests/ (base https://api.outreach.io/api/v2,
JSON:API with Content-Type application/vnd.api+json, filters `filter[attr]=value` and relationship filters
`filter[rel][id]=...`, `include=`, cursor paging `page[size]`) and https://developers.outreach.io/api/oauth/ (OAuth
token, token_type Bearer, https://api.outreach.io/oauth/token). The resource reference pages
(https://developers.outreach.io/api/reference/tag/Sequence-State/ and .../tag/Prospect/) render client-side and could
not be read statically; the sequence state names come from Outreach's own description at
https://support.outreach.io/hc/en-us/articles/211861917 (Pending, Active, Paused, Paused OOTO, Disabled, Failed,
Bounced, Finished (Replied), Finished (No Reply), Opted-Out; "active in a Sequence unless Finished or Opted-Out").

Request path: GET /api/v2/prospects?filter[emails]=<email> -> prospect id(s); then
GET /api/v2/sequenceStates?filter[prospect][id]=<id>&include=sequence,mailbox -> states, filtered client-side to
the states that still count as being worked (active, pending, paused, paused_ooto, disabled, failed, bounced map to
ARA active/paused/failed; finished/opted_out are dropped).

Costs: none. Inferred: nothing. Env: OUTREACH_TOKEN (OAuth access token; refresh is the operator's job).
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from ara.adapters.crm import SequenceEnrollment
from ara.adapters.crm_common import HttpClient, env

log = logging.getLogger(__name__)

__all__ = ["OUTREACH_STATE_MAP", "OutreachSequencer", "sequence_states_to_enrollments"]

BASE_URL = "https://api.outreach.io"
OUTREACH_STATE_MAP = {"active": "active", "pending": "active", "paused": "paused", "paused_ooto": "paused", "disabled": "paused",
                      "failed": "failed", "bounced": "failed", "finished": "finished", "finished_replied": "finished",
                      "finished_no_reply": "finished", "opted_out": "finished", "optedout": "finished"}


def sequence_states_to_enrollments(doc: dict[str, Any], *, owner_email: str | None = None) -> list[SequenceEnrollment]:
    """JSON:API document from /api/v2/sequenceStates (+ included sequences/mailboxes) -> SequenceEnrollment rows."""
    included = {(i.get("type"), str(i.get("id"))): i for i in doc.get("included") or []}
    out: list[SequenceEnrollment] = []
    for row in doc.get("data") or []:
        attrs = row.get("attributes") or {}
        rel = row.get("relationships") or {}
        seq = (rel.get("sequence") or {}).get("data") or {}
        mailbox = (rel.get("mailbox") or {}).get("data") or {}
        seq_inc = included.get(("sequence", str(seq.get("id"))), {})
        mb_inc = included.get(("mailbox", str(mailbox.get("id"))), {})
        raw_state = str(attrs.get("state") or "").lower().replace(" ", "_")
        state = OUTREACH_STATE_MAP.get(raw_state, "unknown")
        if state == "finished":
            continue
        out.append(SequenceEnrollment(
            provider="outreach", sequence_id=str(seq.get("id") or row.get("id")),
            sequence_name=(seq_inc.get("attributes") or {}).get("name") or f"Outreach sequence {seq.get('id')}",
            state=state,  # type: ignore[arg-type]
            owner_email=(mb_inc.get("attributes") or {}).get("email") or owner_email,
            enrolled_at=attrs.get("activeAt") or attrs.get("createdAt"), last_step_at=attrs.get("stateChangedAt") or attrs.get("updatedAt"),
            raw={"id": row.get("id"), **attrs, "sequence_id": seq.get("id"), "mailbox_id": mailbox.get("id")}))
    return out


class OutreachSequencer:
    provider = "outreach"

    def __init__(self, token: str | None = None, *, base_url: str | None = None, transport: httpx.BaseTransport | None = None, cache: bool = True):
        self.token = token or env("OUTREACH_TOKEN")
        if not self.token:
            raise ValueError("OUTREACH_TOKEN is not set")
        self.http = HttpClient("outreach", base_url or BASE_URL, headers={"Authorization": f"Bearer {self.token}",
                                                                           "Content-Type": "application/vnd.api+json"},
                               rate=(20, 1.0), transport=transport, cache=cache)

    def prospect_ids(self, email: str) -> list[str]:
        doc = self.http.get("/api/v2/prospects", params={"filter[emails]": email.strip().lower(), "page[size]": 5, "count": "false"},
                            cache_ns="outreach.prospects") or {}
        return [str(r.get("id")) for r in doc.get("data") or []]

    def active_sequences(self, email: str | None) -> list[SequenceEnrollment]:
        if not email:
            return []
        try:
            out: list[SequenceEnrollment] = []
            for pid in self.prospect_ids(email):
                doc = self.http.get("/api/v2/sequenceStates", params={"filter[prospect][id]": pid, "include": "sequence,mailbox",
                                                                      "page[size]": 50, "count": "false"}, cache_ns="outreach.sequenceStates") or {}
                out.extend(sequence_states_to_enrollments(doc))
            return out
        except Exception as e:  # noqa: BLE001
            log.warning("outreach lookup failed for %s: %s", email, str(e)[:200])
            return []

    def status(self) -> dict[str, Any]:
        try:
            doc = self.http.get("/api/v2/prospects", params={"page[size]": 1, "count": "false"}, cache_ns=None)
            return {"ok": True, "detail": f"{len(doc.get('data') or [])} prospect(s) readable"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "detail": str(e)[:200]}
