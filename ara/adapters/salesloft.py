"""Salesloft sequencer adapter (read-only): cadence memberships for a person, by email.

Verified on 2026-10-08 against https://developers.salesloft.com/docs/api/people-index/ (GET /v2/people) and
https://developers.salesloft.com/docs/api/cadence-memberships-index/ (GET /v2/cadence_memberships: "the association
between a person and their current and historical time on a cadence"; re-adding updates the single record). The
parameter and schema tables on those pages render client-side; the parameter names below (person_id, cadence_id,
currently_on_cadence, per_page) and the current_state values (processing, staged, active, scheduled, pending,
completed, removed, removed_no_action, reassigned, archived) were confirmed from a mirror of the same spec at
https://deepline.com/docs/providers/salesloft/salesloft-cadence-memberships-index.md. Base URL https://api.salesloft.com,
header `Authorization: Bearer <API key>`, people filtered with `email_addresses[]=`.

Costs: none. Inferred: nothing. Env: SALESLOFT_API_KEY.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from ara.adapters.crm import SequenceEnrollment
from ara.adapters.crm_common import HttpClient, env

log = logging.getLogger(__name__)

__all__ = ["SALESLOFT_STATE_MAP", "SalesloftSequencer", "memberships_to_enrollments"]

BASE_URL = "https://api.salesloft.com"
SALESLOFT_STATE_MAP = {"processing": "active", "staged": "active", "active": "active", "scheduled": "active", "pending": "active",
                       "completed": "finished", "removed": "finished", "removed_no_action": "finished", "reassigned": "finished",
                       "archived": "finished", "paused": "paused"}


def memberships_to_enrollments(memberships: list[dict[str, Any]], cadences: dict[str, dict[str, Any]] | None = None,
                               users: dict[str, dict[str, Any]] | None = None) -> list[SequenceEnrollment]:
    cadences = cadences or {}
    users = users or {}
    out: list[SequenceEnrollment] = []
    for m in memberships:
        if m.get("currently_on_cadence") is False and str(m.get("current_state") or "").lower() not in ("paused",):
            continue
        state = SALESLOFT_STATE_MAP.get(str(m.get("current_state") or "").lower(), "unknown")
        if state == "finished":
            continue
        cid = str((m.get("cadence") or {}).get("id"))
        uid = str((m.get("user") or {}).get("id"))
        out.append(SequenceEnrollment(
            provider="salesloft", sequence_id=cid, sequence_name=(cadences.get(cid) or {}).get("name") or f"Salesloft cadence {cid}",
            state=state,  # type: ignore[arg-type]
            owner_email=(users.get(uid) or {}).get("email"), enrolled_at=m.get("added_at") or m.get("created_at"),
            last_step_at=m.get("updated_at"), raw={k: v for k, v in m.items() if k not in ("cadence", "person", "user")} | {"cadence_id": cid, "user_id": uid}))
    return out


class SalesloftSequencer:
    provider = "salesloft"

    def __init__(self, api_key: str | None = None, *, base_url: str | None = None, transport: httpx.BaseTransport | None = None, cache: bool = True):
        self.key = api_key or env("SALESLOFT_API_KEY")
        if not self.key:
            raise ValueError("SALESLOFT_API_KEY is not set")
        self.http = HttpClient("salesloft", base_url or BASE_URL, headers={"Authorization": f"Bearer {self.key}"}, rate=(10, 1.0),
                               transport=transport, cache=cache)

    def people(self, email: str) -> list[dict[str, Any]]:
        res = self.http.get("/v2/people.json", params={"email_addresses[]": email.strip().lower(), "per_page": 5}, cache_ns="salesloft.people") or {}
        return list(res.get("data") or [])

    def memberships(self, person_id: str) -> list[dict[str, Any]]:
        res = self.http.get("/v2/cadence_memberships.json", params={"person_id": person_id, "per_page": 100}, cache_ns="salesloft.memberships") or {}
        return list(res.get("data") or [])

    def cadence(self, cadence_id: str) -> dict[str, Any]:
        try:
            return (self.http.get(f"/v2/cadences/{cadence_id}.json", cache_ns="salesloft.cadences", ttl_days=7) or {}).get("data") or {}
        except Exception:  # noqa: BLE001
            return {}

    def user(self, user_id: str) -> dict[str, Any]:
        try:
            return (self.http.get(f"/v2/users/{user_id}.json", cache_ns="salesloft.users", ttl_days=7) or {}).get("data") or {}
        except Exception:  # noqa: BLE001
            return {}

    def active_sequences(self, email: str | None) -> list[SequenceEnrollment]:
        if not email:
            return []
        try:
            out: list[SequenceEnrollment] = []
            for person in self.people(email):
                ms = self.memberships(str(person.get("id")))
                cads = {str((m.get("cadence") or {}).get("id")): self.cadence(str((m.get("cadence") or {}).get("id"))) for m in ms if m.get("cadence")}
                usrs = {str((m.get("user") or {}).get("id")): self.user(str((m.get("user") or {}).get("id"))) for m in ms if m.get("user")}
                out.extend(memberships_to_enrollments(ms, cads, usrs))
            return out
        except Exception as e:  # noqa: BLE001
            log.warning("salesloft lookup failed for %s: %s", email, str(e)[:200])
            return []

    def status(self) -> dict[str, Any]:
        try:
            me = (self.http.get("/v2/me.json", cache_ns=None) or {}).get("data") or {}
            return {"ok": True, "detail": f"authenticated as {me.get('email') or me.get('id')}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "detail": str(e)[:200]}
