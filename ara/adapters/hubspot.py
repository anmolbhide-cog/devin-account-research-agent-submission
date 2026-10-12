"""HubSpot CRM adapter (implements ara.adapters.crm.CRMAdapter). Reads contacts, companies, deals, lists, owners and
sequence state; writes only Tasks and Notes (never a property on the record).

Verified against HubSpot's docs on 2026-10-08:
- Search:        https://developers.hubspot.com/docs/api-reference/latest/crm/search-the-crm.md and
                 https://developers.hubspot.com/docs/api-reference/legacy/crm/objects/contacts/search/search-contacts.md
                 (POST /crm/v3/objects/{object}/search; body filterGroups[{filters[{propertyName, operator, value}]}],
                 properties, sorts, limit<=200, after; response total/results/paging.next.after; 5 req/s;
                 associations via the pseudo property `associations.{objectType}`; HubSpot now also documents the
                 same body on /crm/objects/2026-09/{object}/search).
- Owners:        https://developers.hubspot.com/docs/guides/api/crm/owners (GET /crm/v3/owners/{ownerId}; id, email,
                 firstName, lastName, userId, archived; scope crm.objects.owners.read).
- Notes:         https://developers.hubspot.com/docs/reference/api/crm/engagements/notes (POST /crm/v3/objects/notes,
                 hs_timestamp required, hs_note_body, associations[{to{id}, types[{associationCategory,
                 associationTypeId}]}]).
- Tasks:         https://developers.hubspot.com/docs/reference/api/crm/engagements/tasks (POST /crm/v3/objects/tasks,
                 hs_timestamp, hs_task_subject, hs_task_body, hs_task_status, hs_task_priority, hs_task_type).
- Association ids: https://developers.hubspot.com/docs/guides/api/crm/associations/associations-v4
                 (note->contact 202, note->company 190, task->contact 204, task->company 192).
- Object type ids: https://developers.hubspot.com/docs/guides/api/crm/understanding-the-crm (contacts 0-1,
                 companies 0-2, deals 0-3, notes 0-46, tasks 0-27).
- Lists:         https://developers.hubspot.com/docs/reference/api/crm/lists
                 (GET /crm/v3/lists/records/{objectTypeId}/{recordId}/memberships -> results[].listId;
                 GET /crm/v3/lists/{listId}; scope crm.lists.read).
- Sequences:     https://developers.hubspot.com/docs/guides/api/automation/sequences
                 (GET /automation/sequences/2026-09/enrollments/contact/{contactId}; scope automation.sequences.read;
                 user-level access only, so it degrades to the hs_sequences_* contact properties).
- Properties:    https://developers.hubspot.com/docs/guides/api/crm/properties (GET /crm/v3/properties/{objectType});
                 the default contact/deal property internal names are discovered per portal from that endpoint and
                 only the ones that exist are requested, because the knowledge-base pages list labels only.
- Rate limits:   https://developers.hubspot.com/docs/api/usage-details (private apps 100/10s Free-Starter, 190/10s
                 Pro-Enterprise; 429 with policyName; headers X-HubSpot-RateLimit-*; search 5/s).
- Engagements (read-only, for ara.breakin prior touches), verified 2026-10-10:
                 https://developers.hubspot.com/docs/guides/api/crm/associations/associations-v4
                 (GET /crm/v4/objects/contacts/{id}/associations/{emails|calls|meetings|notes} -> results[].toObjectId,
                 paging.next.after; HubSpot also documents it as /crm/objects/2026-09/... which is the fallback),
                 https://developers.hubspot.com/docs/guides/api/crm/engagements/email (POST /crm/v3/objects/emails/batch/read;
                 hs_timestamp, hs_email_direction EMAIL|INCOMING_EMAIL|FORWARDED_EMAIL, hs_email_subject, hs_email_text,
                 hs_email_status; scope sales-email-read for email content), .../engagements/calls (hs_call_title,
                 hs_call_body, hs_call_direction INBOUND|OUTBOUND, hs_call_status), .../engagements/meetings
                 (hs_meeting_title, hs_meeting_body, hs_internal_meeting_notes, hs_meeting_start_time, hs_meeting_outcome),
                 .../engagements/notes (hs_note_body); calls, meetings and notes read under crm.objects.contacts.read.
- Webhook signature (handled in ara/webhooks.py):
                 https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/request-validation.md

Costs: none beyond API quota. Inferred: nothing; every field is a HubSpot property. Writes are behind ARA_CRM_WRITE=1
(dry run otherwise) and are always additive Tasks/Notes titled "ARA ...".

Env: HUBSPOT_ACCESS_TOKEN (private app token, Bearer), ARA_HUBSPOT_SIGNAL_OBJECT (custom object name to mirror signals
into, optional), ARA_HUBSPOT_LINKEDIN_PROPERTY (default hs_linkedin_url), ARA_HUBSPOT_PRODUCT_USER_PROPERTY (boolean
contact property marking product users, optional; lifecyclestage=customer is used as well), ARA_CRM_WRITE.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from ara.adapters.crm import (
    AccountStatus,
    ContactStatus,
    Proposal,
    SequenceEnrollment,
    normalize_domain,
    normalize_linkedin,
)
from ara.adapters.crm_common import (
    DryRunProposal,
    HttpClient,
    HttpError,
    ProposalLedger,
    env,
    proposal_id,
    snapshot,
    write_allowed,
)
from ara.schemas import Signal, Touch, now_iso, stable_id

log = logging.getLogger(__name__)

__all__ = [
    "ASSOC",
    "COMPANY_PROPERTIES",
    "CONTACT_PROPERTIES",
    "DEAL_PROPERTIES",
    "OBJECT_TYPE_IDS",
    "HubSpotCRM",
    "account_status_from_hubspot",
    "contact_status_from_hubspot",
    "deal_view",
    "engagement_touch",
    "ENGAGEMENT_PROPERTIES",
]

BASE_URL = "https://api.hubapi.com"
OBJECT_TYPE_IDS = {"contacts": "0-1", "companies": "0-2", "deals": "0-3", "tasks": "0-27", "notes": "0-46"}
ASSOC = {"note_to_contact": 202, "note_to_company": 190, "task_to_contact": 204, "task_to_company": 192}

# Default property internal names (requested only when the portal's property list confirms they exist).
CONTACT_PROPERTIES = [
    "email", "firstname", "lastname", "jobtitle", "company", "hubspot_owner_id", "lifecyclestage", "hs_lead_status",
    "hs_email_optout", "hs_email_optout_reason", "notes_last_contacted", "notes_last_updated", "hs_last_sales_activity_timestamp",
    "hs_sales_email_last_replied", "hs_sales_email_last_opened", "hs_email_last_send_date", "hs_sequences_is_enrolled",
    "hs_sequences_enrolled_count", "hs_latest_sequence_enrolled", "hs_latest_sequence_enrolled_date", "hs_linkedin_url",
    "hs_linkedinid", "associatedcompanyid", "createdate", "lastmodifieddate",
]
COMPANY_PROPERTIES = ["name", "domain", "website", "hubspot_owner_id", "lifecyclestage", "hs_target_account",
                      "hs_ideal_customer_profile_tier", "num_associated_contacts", "hs_num_open_deals", "industry",
                      "numberofemployees", "hs_last_sales_activity_timestamp", "recent_deal_close_date"]
DEAL_PROPERTIES = ["dealname", "dealstage", "pipeline", "amount", "closedate", "createdate", "hubspot_owner_id",
                   "hs_is_closed", "hs_is_closed_won", "hs_is_closed_lost", "hs_closed_won_date", "closed_lost_reason",
                   "hs_next_step", "hs_deal_stage_probability"]

_SEQ_STATE_TRUE = {"true", "1", "yes"}

ENGAGEMENT_PROPERTIES: dict[str, list[str]] = {
    "emails": ["hs_timestamp", "hs_email_direction", "hs_email_subject", "hs_email_text", "hs_email_status", "hubspot_owner_id"],
    "calls": ["hs_timestamp", "hs_call_title", "hs_call_body", "hs_call_direction", "hs_call_status", "hs_call_duration", "hubspot_owner_id"],
    "meetings": ["hs_timestamp", "hs_meeting_title", "hs_meeting_body", "hs_internal_meeting_notes", "hs_meeting_start_time",
                 "hs_meeting_outcome", "hubspot_owner_id"],
    "notes": ["hs_timestamp", "hs_note_body", "hubspot_owner_id"],
}


def _ms(iso: str | None = None) -> str:
    if not iso:
        return str(int(time.time() * 1000))
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=UTC)
        return str(int(d.timestamp() * 1000))
    except ValueError:
        return str(int(time.time() * 1000))


def _truthy(v: Any) -> bool:
    return str(v).strip().lower() in _SEQ_STATE_TRUE


def _iso_from_hubspot(v: Any) -> str | None:
    """HubSpot returns ISO strings for datetime properties and ms epoch for some; normalise to ISO."""
    if v in (None, ""):
        return None
    s = str(v)
    if re.fullmatch(r"\d{12,14}", s):
        return datetime.fromtimestamp(int(s) / 1000, tz=UTC).replace(microsecond=0).isoformat()
    return s


# --------------------------------------------------------------------------- pure mapping functions

def deal_view(d: dict[str, Any], owners: dict[str, str] | None = None) -> dict[str, Any]:
    p = d.get("properties") or {}
    owners = owners or {}
    is_closed = _truthy(p.get("hs_is_closed")) or str(p.get("dealstage", "")).lower() in ("closedwon", "closedlost")
    is_won = _truthy(p.get("hs_is_closed_won")) or str(p.get("dealstage", "")).lower() == "closedwon"
    is_lost = _truthy(p.get("hs_is_closed_lost")) or str(p.get("dealstage", "")).lower() == "closedlost"
    return {
        "id": d.get("id"), "name": p.get("dealname"), "stage": p.get("dealstage"), "pipeline": p.get("pipeline"),
        "owner": owners.get(str(p.get("hubspot_owner_id"))) or p.get("hubspot_owner_id"),
        "amount": float(p["amount"]) if p.get("amount") not in (None, "") else None,
        "close_date": (_iso_from_hubspot(p.get("closedate")) or "")[:10] or None, "created_at": _iso_from_hubspot(p.get("createdate")),
        "next_step": p.get("hs_next_step"), "primary_contact_id": None, "loss_reason": p.get("closed_lost_reason"),
        "is_closed": bool(is_closed), "is_won": bool(is_won), "is_lost": bool(is_lost),
        "closed_won_at": _iso_from_hubspot(p.get("hs_closed_won_date")),
    }


def contact_status_from_hubspot(rec: dict[str, Any], *, owners: dict[str, str] | None = None,
                                lists: list[dict[str, Any]] | None = None, enrollments: list[dict[str, Any]] | None = None,
                                linkedin_property: str = "hs_linkedin_url") -> ContactStatus:
    """Map one HubSpot contact record (search/read shape) to ContactStatus. Pure; testable from fixtures."""
    p = rec.get("properties") or {}
    owners = owners or {}
    seqs: list[SequenceEnrollment] = []
    # enrollment detail endpoint (automation.sequences.read) when available
    for e in enrollments or []:
        seqs.append(SequenceEnrollment(
            provider="hubspot_sequences", sequence_id=str(e.get("sequenceId") or e.get("id")),
            sequence_name=e.get("sequenceName") or "(unnamed sequence)", state="active",
            owner_email=e.get("enrolledByEmail"), enrolled_at=_iso_from_hubspot(e.get("enrolledAt")),
            last_step_at=_iso_from_hubspot(e.get("updatedAt")), raw=e))
    # fall back to the contact properties
    if not seqs and _truthy(p.get("hs_sequences_is_enrolled")):
        seqs.append(SequenceEnrollment(
            provider="hubspot_sequences", sequence_id=str(p.get("hs_latest_sequence_enrolled") or "unknown"),
            sequence_name=str(p.get("hs_latest_sequence_enrolled") or "(sequence)"), state="active",
            owner_email=owners.get(str(p.get("hubspot_owner_id"))),
            enrolled_at=_iso_from_hubspot(p.get("hs_latest_sequence_enrolled_date")),
            last_step_at=_iso_from_hubspot(p.get("hs_last_sales_activity_timestamp")),
            raw={"hs_sequences_enrolled_count": p.get("hs_sequences_enrolled_count"), "source": "contact_properties"}))
    campaigns = [{"id": str(li.get("listId")), "name": li.get("name"), "type": "list", "theme": None,
                  "audience": None, "started_at": _iso_from_hubspot(li.get("firstAddedTimestamp")), "ends_at": None,
                  "creative_summary": None, "active": True, "owner": None, "member_status": li.get("processingType"),
                  "contact_id": rec.get("id")} for li in (lists or [])]
    dnc = _truthy(p.get("hs_email_optout"))
    last_sent = _iso_from_hubspot(p.get("hs_email_last_send_date"))
    last_reply = _iso_from_hubspot(p.get("hs_sales_email_last_replied"))
    touched = _iso_from_hubspot(p.get("notes_last_contacted")) or _iso_from_hubspot(p.get("hs_last_sales_activity_timestamp")) or last_sent
    name = " ".join(x for x in (p.get("firstname"), p.get("lastname")) if x).strip() or (p.get("email") or str(rec.get("id")))
    product_prop = env("ARA_HUBSPOT_PRODUCT_USER_PROPERTY")
    product_user = (_truthy(p.get(product_prop)) if product_prop else False) or str(p.get("lifecyclestage", "")).lower() in ("customer", "evangelist")
    return ContactStatus(
        id=str(rec.get("id")), name=name, email=p.get("email") or None, linkedin_url=p.get(linkedin_property) or p.get("hs_linkedin_url"),
        owner=owners.get(str(p.get("hubspot_owner_id"))) or (p.get("hubspot_owner_id") or None),
        do_not_contact=dnc, dnc_reason=(p.get("hs_email_optout_reason") or "hs_email_optout") if dnc else None,
        last_touched_at=touched, last_sent_at=last_sent, last_reply_at=last_reply,
        active_sequences=seqs, marketing_campaigns=campaigns, product_user=product_user,
        raw={**p, "hubspot_id": rec.get("id"), "all_sequences": [s.model_dump() for s in seqs]},
    )


def engagement_touch(obj: str, rec: dict[str, Any], *, owners: dict[str, str] | None = None,
                     url: str | None = None) -> dict[str, Any]:
    """Map one HubSpot engagement record (emails|calls|meetings|notes batch-read shape) to a break-in prior touch. Pure."""
    from ara.adapters.crm import prior_touch
    p = rec.get("properties") or {}
    owner = (owners or {}).get(str(p.get("hubspot_owner_id"))) or (p.get("hubspot_owner_id") or None)
    when = _iso_from_hubspot(p.get("hs_timestamp") or p.get("hs_meeting_start_time") or rec.get("createdAt"))
    if obj == "emails":
        d = str(p.get("hs_email_direction") or "").upper()
        direction = "in" if d == "INCOMING_EMAIL" else ("out" if d else None)
        status = p.get("hs_email_status")
        summary = (p.get("hs_email_text") or "") + (f" [{status}]" if status and status != "SENT" else "")
        return prior_touch(when, "email", direction, p.get("hs_email_subject"), summary, owner, "hubspot", url)
    if obj == "calls":
        d = str(p.get("hs_call_direction") or "").upper()
        direction = "in" if d == "INBOUND" else ("out" if d == "OUTBOUND" else None)
        status = str(p.get("hs_call_status") or "").replace("_", " ").lower()
        summary = " ".join(x for x in [f"({status})" if status else "", p.get("hs_call_body") or ""] if x)
        return prior_touch(when, "call", direction, p.get("hs_call_title") or "Call", summary, owner, "hubspot", url)
    if obj == "meetings":
        outcome = str(p.get("hs_meeting_outcome") or "").replace("_", " ").lower()
        body = p.get("hs_meeting_body") or p.get("hs_internal_meeting_notes") or ""
        summary = " ".join(x for x in [f"({outcome})" if outcome else "", body] if x)
        return prior_touch(when, "meeting", None, p.get("hs_meeting_title") or "Meeting", summary, owner, "hubspot", url)
    return prior_touch(when, "note", None, "Note", p.get("hs_note_body"), owner, "hubspot", url)


def account_status_from_hubspot(company: dict[str, Any], deals: list[dict[str, Any]], *, lists: list[dict[str, Any]] | None = None,
                                owners: dict[str, str] | None = None, product_users: list[str] | None = None,
                                closed_lost_days: int = 90, now: str | None = None) -> AccountStatus:
    p = company.get("properties") or {}
    owners = owners or {}
    dom = normalize_domain(p.get("domain") or p.get("website")) or ""
    views = [deal_view(d, owners) for d in deals]
    open_opps = [v for v in views if not v["is_closed"]]
    lost = [v for v in views if v["is_closed"] and v["is_lost"]]
    clock = datetime.fromisoformat(now.replace("Z", "+00:00")) if now else datetime.now(UTC)
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=UTC)

    def _recent(v: dict[str, Any]) -> bool:
        cd = v.get("close_date")
        if not cd:
            return False
        try:
            d = datetime.fromisoformat(cd[:10]).replace(tzinfo=UTC)
        except ValueError:
            return False
        return (clock - d).days <= closed_lost_days
    abm = [{"id": str(li.get("listId")), "name": li.get("name"), "type": "list", "theme": li.get("theme"), "audience": None,
            "started_at": _iso_from_hubspot(li.get("firstAddedTimestamp")), "ends_at": None, "creative_summary": None,
            "active": True, "owner": None} for li in (lists or [])]
    tier_raw = p.get("hs_ideal_customer_profile_tier")
    tier = None
    if tier_raw:
        m = re.search(r"\d", str(tier_raw))
        tier = int(m.group()) if m else None
    return AccountStatus(
        domain=dom, crm_id=str(company.get("id")), name=p.get("name"), owner=owners.get(str(p.get("hubspot_owner_id"))) or (p.get("hubspot_owner_id") or None),
        tier=tier, named_account=_truthy(p.get("hs_target_account")), open_opportunities=open_opps,
        closed_lost_recent=[v for v in lost if _recent(v)], closed_lost_all=lost, abm_campaigns=abm,
        product_users=len(product_users or []), product_user_ids=list(product_users or []), restrictions=[], raw={**p, "hubspot_id": company.get("id")},
    )


# --------------------------------------------------------------------------- client

class HubSpotCRM:
    """CRMAdapter over the HubSpot private-app API. Reads are cached (1h) and replay offline."""

    def __init__(self, token: str | None = None, *, base_url: str | None = None, closed_lost_days: int = 90,
                 now: str | None = None, transport: httpx.BaseTransport | None = None, cache: bool = True,
                 per_10s: int = 100):
        self.token = token or env("HUBSPOT_ACCESS_TOKEN")
        if not self.token:
            raise ValueError("HUBSPOT_ACCESS_TOKEN is not set")
        self.closed_lost_days = closed_lost_days
        self.now = now
        self.http = HttpClient("hubspot", base_url or BASE_URL, headers={"Authorization": f"Bearer {self.token}"},
                               rate=(per_10s, 10.0), transport=transport, cache=cache)
        self.http.add_path_limiter(r"/search$", 5, 1.0)
        self.ledger = ProposalLedger("hubspot")
        self.linkedin_property = env("ARA_HUBSPOT_LINKEDIN_PROPERTY", "hs_linkedin_url") or "hs_linkedin_url"
        self._props: dict[str, set[str]] = {}
        self._owners: dict[str, str] = {}
        self.signals_written: list[Signal] = []
        self.touches_written: list[Touch] = []

    # ---- low level ----
    def search(self, obj: str, filter_groups: list[dict[str, Any]], properties: list[str], *, limit: int = 50,
               sorts: list[dict[str, str]] | None = None, max_pages: int = 4, query: str | None = None) -> list[dict[str, Any]]:
        body: dict[str, Any] = {"filterGroups": filter_groups, "properties": properties, "limit": min(limit, 200)}
        if sorts:
            body["sorts"] = sorts
        if query:
            body["query"] = query
        out: list[dict[str, Any]] = []
        after: str | None = None
        for _ in range(max_pages):
            if after:
                body["after"] = after
            page = self.http.read("POST", f"/crm/v3/objects/{obj}/search", json_body=body, cache_ns="hubspot.search") or {}
            out.extend(page.get("results") or [])
            after = ((page.get("paging") or {}).get("next") or {}).get("after")
            if not after or len(out) >= limit:
                break
        return out[:limit]

    def properties_for(self, obj: str) -> set[str]:
        """Property names that exist in this portal (GET /crm/v3/properties/{obj}); empty set when the call fails."""
        if obj in self._props:
            return self._props[obj]
        try:
            res = self.http.get(f"/crm/v3/properties/{obj}", cache_ns="hubspot.properties", ttl_days=7) or {}
            names = {r.get("name") for r in res.get("results") or [] if r.get("name")}
        except Exception as e:  # noqa: BLE001
            log.warning("hubspot properties/%s failed (%s); requesting the default set", obj, e)
            names = set()
        self._props[obj] = names
        return names

    def _props_list(self, obj: str, wanted: list[str]) -> list[str]:
        have = self.properties_for(obj)
        extra = [self.linkedin_property, env("ARA_HUBSPOT_PRODUCT_USER_PROPERTY") or ""] if obj == "contacts" else []
        wanted = wanted + [x for x in extra if x and x not in wanted]
        return [w for w in wanted if w in have] if have else wanted

    def owner_email(self, owner_id: Any) -> str | None:
        if owner_id in (None, ""):
            return None
        oid = str(owner_id)
        if oid in self._owners:
            return self._owners[oid]
        try:
            o = self.http.get(f"/crm/v3/owners/{oid}", cache_ns="hubspot.owners", ttl_days=7) or {}
            email = o.get("email")
        except Exception as e:  # noqa: BLE001
            log.info("hubspot owner %s lookup failed: %s", oid, e)
            email = None
        self._owners[oid] = email
        return email

    def _owner_map(self, records: list[dict[str, Any]]) -> dict[str, str]:
        ids = {str((r.get("properties") or {}).get("hubspot_owner_id")) for r in records}
        return {i: e for i in ids if i not in ("None", "") for e in [self.owner_email(i)] if e}

    def list_memberships(self, object_type_id: str, record_id: str) -> list[dict[str, Any]]:
        try:
            res = self.http.get(f"/crm/v3/lists/records/{object_type_id}/{record_id}/memberships", cache_ns="hubspot.lists") or {}
        except Exception as e:  # noqa: BLE001
            log.info("hubspot list memberships unavailable for %s/%s: %s", object_type_id, record_id, e)
            return []
        out = []
        for m in res.get("results") or []:
            lid = m.get("listId")
            name, ptype = None, None
            try:
                li = self.http.get(f"/crm/v3/lists/{lid}", cache_ns="hubspot.lists", ttl_days=7) or {}
                li = li.get("list") or li
                name, ptype = li.get("name"), li.get("processingType")
            except Exception:  # noqa: BLE001
                pass
            out.append({**m, "name": name, "processingType": ptype})
        return out

    def enrollments(self, contact_id: str) -> list[dict[str, Any]]:
        """Sequence enrollment detail; needs automation.sequences.read and a user-level token. Empty on 403/404."""
        for path in (f"/automation/sequences/2026-09/enrollments/contact/{contact_id}",
                     f"/automation/v4/sequences/enrollments/contact/{contact_id}"):
            try:
                res = self.http.get(path, cache_ns="hubspot.sequences")
            except HttpError as e:
                if e.status in (401, 403, 404, 400):
                    continue
                raise
            except Exception as e:  # noqa: BLE001
                log.info("hubspot enrollments unavailable: %s", e)
                return []
            if not res:
                return []
            if isinstance(res, dict) and "results" in res:
                return list(res["results"])
            return [res] if isinstance(res, dict) else list(res)
        return []

    # ---- CRMAdapter: reads ----
    def _contact_status(self, rec: dict[str, Any]) -> ContactStatus:
        cid = str(rec.get("id"))
        owners = self._owner_map([rec])
        lists = self.list_memberships(OBJECT_TYPE_IDS["contacts"], cid)
        enr = self.enrollments(cid)
        return contact_status_from_hubspot(rec, owners=owners, lists=lists, enrollments=enr, linkedin_property=self.linkedin_property)

    def get_contact(self, linkedin_url: str | None = None, email: str | None = None,
                    name: str | None = None) -> ContactStatus | None:
        props = self._props_list("contacts", CONTACT_PROPERTIES)
        li = normalize_linkedin(linkedin_url)
        if li:
            slug = li.rstrip("/").rsplit("/", 1)[-1]
            groups = [{"filters": [{"propertyName": self.linkedin_property, "operator": "CONTAINS_TOKEN", "value": slug}]}]
            if self.linkedin_property != "hs_linkedin_url" and "hs_linkedin_url" in (self.properties_for("contacts") or {"hs_linkedin_url"}):
                groups.append({"filters": [{"propertyName": "hs_linkedin_url", "operator": "CONTAINS_TOKEN", "value": slug}]})
            try:
                for r in self.search("contacts", groups, props, limit=10):
                    p = r.get("properties") or {}
                    if normalize_linkedin(p.get(self.linkedin_property) or p.get("hs_linkedin_url")) == li:
                        return self._contact_status(r)
            except HttpError as e:
                log.info("hubspot linkedin search failed (%s); trying email/name", e)
        em = (email or "").strip().lower()
        if em:
            rows = self.search("contacts", [{"filters": [{"propertyName": "email", "operator": "EQ", "value": em}]}], props, limit=5)
            if rows:
                return self._contact_status(rows[0])
        nm = re.sub(r"\s+", " ", (name or "").strip())
        if nm and " " in nm:
            first, last = nm.split(" ", 1)
            rows = self.search("contacts", [{"filters": [{"propertyName": "firstname", "operator": "EQ", "value": first},
                                                         {"propertyName": "lastname", "operator": "EQ", "value": last}]}], props, limit=5)
            if len(rows) == 1:
                return self._contact_status(rows[0])
            if len(rows) > 1:
                log.info("hubspot ambiguous name match for %r (%d rows); returning none", name, len(rows))
        return None

    def company_by_domain(self, domain: str) -> dict[str, Any] | None:
        d = normalize_domain(domain) or domain
        props = self._props_list("companies", COMPANY_PROPERTIES)
        rows = self.search("companies", [{"filters": [{"propertyName": "domain", "operator": "EQ", "value": d}]}], props, limit=5)
        if not rows:
            rows = [r for r in self.search("companies", [{"filters": [{"propertyName": "website", "operator": "CONTAINS_TOKEN", "value": d}]}], props, limit=10)
                    if normalize_domain((r.get("properties") or {}).get("website")) == d]
        return rows[0] if rows else None

    def deals_for_company(self, company_id: str) -> list[dict[str, Any]]:
        props = self._props_list("deals", DEAL_PROPERTIES)
        return self.search("deals", [{"filters": [{"propertyName": "associations.company", "operator": "EQ", "value": str(company_id)}]}],
                           props, limit=100, sorts=[{"propertyName": "closedate", "direction": "DESCENDING"}])

    def product_users_for_company(self, company_id: str) -> list[str]:
        prop = env("ARA_HUBSPOT_PRODUCT_USER_PROPERTY")
        groups: list[dict[str, Any]] = [{"filters": [{"propertyName": "associations.company", "operator": "EQ", "value": str(company_id)},
                                                     {"propertyName": "lifecyclestage", "operator": "IN", "values": ["customer", "evangelist"]}]}]
        if prop:
            groups.append({"filters": [{"propertyName": "associations.company", "operator": "EQ", "value": str(company_id)},
                                       {"propertyName": prop, "operator": "EQ", "value": "true"}]})
        try:
            return [str(r.get("id")) for r in self.search("contacts", groups, ["email", "lifecyclestage"], limit=200)]
        except HttpError as e:
            log.info("hubspot product-user search failed: %s", e)
            return []

    def account_status(self, domain: str) -> AccountStatus:
        d = normalize_domain(domain) or domain
        company = self.company_by_domain(d)
        if not company:
            log.info("hubspot no company for %s", d)
            return AccountStatus(domain=d, found=False)
        cid = str(company.get("id"))
        deals = self.deals_for_company(cid)
        owners = self._owner_map([company, *deals])
        lists = self.list_memberships(OBJECT_TYPE_IDS["companies"], cid)
        users = self.product_users_for_company(cid)
        st = account_status_from_hubspot(company, deals, lists=lists, owners=owners, product_users=users,
                                         closed_lost_days=self.closed_lost_days, now=self.now)
        st.domain = d
        return st

    def closed_won_deals(self, since: str) -> list[dict[str, Any]]:
        """Deals closed won since the ISO date, each with the associated company domain (for the customer graph)."""
        props = self._props_list("deals", DEAL_PROPERTIES)
        groups = [{"filters": [{"propertyName": "hs_is_closed_won", "operator": "EQ", "value": "true"},
                               {"propertyName": "closedate", "operator": "GTE", "value": _ms(since)}]},
                  {"filters": [{"propertyName": "dealstage", "operator": "EQ", "value": "closedwon"},
                               {"propertyName": "closedate", "operator": "GTE", "value": _ms(since)}]}]
        deals = self.search("deals", groups, props, limit=200, sorts=[{"propertyName": "closedate", "direction": "DESCENDING"}])
        owners = self._owner_map(deals)
        out = []
        for d in deals:
            v = deal_view(d, owners)
            v["company"] = self.deal_company(str(d.get("id")))
            v["domain"] = (v["company"] or {}).get("domain")
            out.append(v)
        return out

    def deal_company(self, deal_id: str) -> dict[str, Any] | None:
        try:
            res = self.http.get(f"/crm/v3/objects/deals/{deal_id}", params={"associations": "companies", "properties": "dealname"},
                                cache_ns="hubspot.read") or {}
            ids = [r.get("id") for r in ((res.get("associations") or {}).get("companies") or {}).get("results") or []]
            if not ids:
                return None
            co = self.http.get(f"/crm/v3/objects/companies/{ids[0]}", params={"properties": "name,domain,website"}, cache_ns="hubspot.read") or {}
            p = co.get("properties") or {}
            return {"id": co.get("id"), "name": p.get("name"), "domain": normalize_domain(p.get("domain") or p.get("website"))}
        except Exception as e:  # noqa: BLE001
            log.info("hubspot deal %s company lookup failed: %s", deal_id, e)
            return None

    def contact_company_domain(self, contact_id: str) -> str | None:
        try:
            res = self.http.get(f"/crm/v3/objects/contacts/{contact_id}", params={"associations": "companies", "properties": "email"},
                                cache_ns="hubspot.read", ttl_days=0.01) or {}
            ids = [r.get("id") for r in ((res.get("associations") or {}).get("companies") or {}).get("results") or []]
            if ids:
                co = self.http.get(f"/crm/v3/objects/companies/{ids[0]}", params={"properties": "domain,website"}, cache_ns="hubspot.read") or {}
                p = co.get("properties") or {}
                return normalize_domain(p.get("domain") or p.get("website"))
            email = (res.get("properties") or {}).get("email")
            return normalize_domain(email.rsplit("@", 1)[1]) if email and "@" in email else None
        except Exception as e:  # noqa: BLE001
            log.info("hubspot contact %s company lookup failed: %s", contact_id, e)
            return None

    def company_domain(self, company_id: str) -> str | None:
        try:
            co = self.http.get(f"/crm/v3/objects/companies/{company_id}", params={"properties": "domain,website"}, cache_ns="hubspot.read", ttl_days=0.01) or {}
            p = co.get("properties") or {}
            return normalize_domain(p.get("domain") or p.get("website"))
        except Exception as e:  # noqa: BLE001
            log.info("hubspot company %s lookup failed: %s", company_id, e)
            return None

    # ---- prior touches (read-only; used by ara.breakin) ----
    def find_contact_record(self, email: str | None = None, linkedin_url: str | None = None, name: str | None = None,
                            company: str | None = None) -> tuple[dict[str, Any] | None, str | None]:
        """(contact record, matched_by): email, then the LinkedIn URL property, then first+last name narrowed by company."""
        props = self._props_list("contacts", CONTACT_PROPERTIES)
        em = (email or "").strip().lower()
        if em:
            rows = self.search("contacts", [{"filters": [{"propertyName": "email", "operator": "EQ", "value": em}]}], props, limit=5)
            if rows:
                return rows[0], "email"
        li = normalize_linkedin(linkedin_url)
        if li:
            slug = li.rstrip("/").rsplit("/", 1)[-1]
            groups = [{"filters": [{"propertyName": self.linkedin_property, "operator": "CONTAINS_TOKEN", "value": slug}]}]
            if self.linkedin_property != "hs_linkedin_url" and "hs_linkedin_url" in (self.properties_for("contacts") or {"hs_linkedin_url"}):
                groups.append({"filters": [{"propertyName": "hs_linkedin_url", "operator": "CONTAINS_TOKEN", "value": slug}]})
            try:
                for r in self.search("contacts", groups, props, limit=10):
                    p = r.get("properties") or {}
                    if normalize_linkedin(p.get(self.linkedin_property) or p.get("hs_linkedin_url")) == li:
                        return r, "linkedin"
            except HttpError as e:
                log.info("hubspot linkedin search failed (%s); trying name", e)
        nm = re.sub(r"\s+", " ", (name or "").strip())
        if nm and " " in nm:
            first, last = nm.split(" ", 1)
            rows = self.search("contacts", [{"filters": [{"propertyName": "firstname", "operator": "EQ", "value": first},
                                                         {"propertyName": "lastname", "operator": "EQ", "value": last}]}], props, limit=10)
            if company and rows:
                ck = re.sub(r"[^a-z0-9]", "", company.lower().split(" ")[0])

                def _at(r: dict[str, Any]) -> bool:
                    p = r.get("properties") or {}
                    co = re.sub(r"[^a-z0-9]", "", str(p.get("company") or "").lower())
                    dom = str(p.get("email") or "").rsplit("@", 1)[-1].lower()
                    return bool(ck) and (ck in co or dom.startswith(ck))
                rows = [r for r in rows if _at(r)]
            if len(rows) == 1:
                return rows[0], "name_company"
            if len(rows) > 1:
                log.info("hubspot ambiguous name+company match for %r (%d rows)", name, len(rows))
        return None, None

    def associated_ids(self, contact_id: str, to_obj: str, limit: int = 100) -> list[str]:
        """Ids of `to_obj` records associated with the contact (associations v4; the date-versioned path as fallback)."""
        for path in (f"/crm/v4/objects/contacts/{contact_id}/associations/{to_obj}",
                     f"/crm/objects/2026-09/contacts/{contact_id}/associations/{to_obj}"):
            ids: list[str] = []
            after: str | None = None
            try:
                for _ in range(5):
                    params: dict[str, Any] = {"limit": 500}
                    if after:
                        params["after"] = after
                    res = self.http.get(path, params=params, cache_ns="hubspot.assoc") or {}
                    ids += [str(r.get("toObjectId") or r.get("id")) for r in res.get("results") or []]
                    after = ((res.get("paging") or {}).get("next") or {}).get("after")
                    if not after or len(ids) >= limit:
                        break
                return ids[:limit]
            except HttpError as e:
                if e.status in (400, 404):
                    continue
                raise
        return []

    def read_engagements(self, obj: str, ids: list[str]) -> list[dict[str, Any]]:
        """POST /crm/v3/objects/{obj}/batch/read, 100 ids per call."""
        out: list[dict[str, Any]] = []
        for i in range(0, len(ids), 100):
            body = {"properties": ENGAGEMENT_PROPERTIES[obj], "inputs": [{"id": x} for x in ids[i:i + 100]]}
            res = self.http.read("POST", f"/crm/v3/objects/{obj}/batch/read", json_body=body, cache_ns="hubspot.engagements") or {}
            out += res.get("results") or []
        return out

    def portal_id(self) -> str | None:
        pid = env("HUBSPOT_PORTAL_ID")
        if pid:
            return pid
        try:
            res = self.http.get("/account-info/v3/details", cache_ns="hubspot.account", ttl_days=30) or {}
            return str(res.get("portalId")) if res.get("portalId") else None
        except Exception as e:  # noqa: BLE001
            log.info("hubspot portal id unavailable: %s", e)
            return None

    def contact_touches(self, email: str | None = None, linkedin_url: str | None = None, name: str | None = None,
                        company: str | None = None) -> tuple[ContactStatus | None, list[dict[str, Any]]]:
        """(status, prior touches newest first) for one person: emails, calls, meetings, notes and sequence enrollments.
        Read-only; a 403 on one engagement type (missing scope) is logged and that type is skipped."""
        from ara.adapters.crm import prior_touch
        rec, how = self.find_contact_record(email, linkedin_url, name, company)
        if rec is None:
            return None, []
        status = self._contact_status(rec)
        status.raw["matched_by"] = how
        cid = str(rec.get("id"))
        pid = self.portal_id()
        url = f"https://app.hubspot.com/contacts/{pid}/record/0-1/{cid}" if pid else None
        records: dict[str, list[dict[str, Any]]] = {}
        for obj in ("emails", "calls", "meetings", "notes"):
            try:
                ids = self.associated_ids(cid, obj)
                records[obj] = self.read_engagements(obj, ids) if ids else []
            except HttpError as e:
                log.info("hubspot %s for contact %s unavailable (%s); skipped", obj, cid, e.status)
                records[obj] = []
        owners = self._owner_map([r for rs in records.values() for r in rs])
        touches: list[dict[str, Any]] = []
        for obj, rs in records.items():
            touches += [engagement_touch(obj, r, owners=owners, url=url) for r in rs]
        for s in status.active_sequences:
            touches.append(prior_touch(s.enrolled_at, "sequence", "out", s.sequence_name, f"Enrolled in sequence; {s.state}",
                                       s.owner_email, "hubspot", url, _state=s.state))
        touches.sort(key=lambda t: t["date"] or "", reverse=True)
        return status, touches

    # ---- writes (Tasks and Notes only) ----
    def _resolve_target(self, entity: str, entity_id: str) -> tuple[str, str] | None:
        """(object, hubspot id) for an entity reference; a domain or Task/Account entity resolves to the company."""
        e = (entity or "").lower()
        if e in ("contact", "contacts") and entity_id and not "@" in entity_id:
            return ("contacts", str(entity_id))
        if e in ("contact", "contacts") and "@" in entity_id:
            cs = self.get_contact(email=entity_id)
            return ("contacts", cs.id) if cs else None
        if e in ("company", "companies", "account") and entity_id and "." not in entity_id:
            return ("companies", str(entity_id))
        if e in ("deal", "deals", "opportunity") and entity_id:
            return ("deals", str(entity_id))
        co = self.company_by_domain(entity_id) if entity_id else None
        return ("companies", str(co.get("id"))) if co else None

    def _create_engagement(self, kind: str, properties: dict[str, Any], target: tuple[str, str] | None) -> dict[str, Any]:
        assoc = []
        if target:
            obj, tid = target
            type_id = ASSOC.get(f"{kind[:-1]}_to_{'contact' if obj == 'contacts' else 'company'}") if obj in ("contacts", "companies") else None
            if type_id:
                assoc.append({"to": {"id": tid}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": type_id}]})
        body = {"properties": properties, "associations": assoc}
        return self.http.write("POST", f"/crm/v3/objects/{kind}", json_body=body) or {}

    def propose_update(self, entity: str, entity_id: str, field: str, current: Any, proposed: Any, quote: str,
                       source_url: str | None, at: str) -> Proposal:
        pid = proposal_id(entity, entity_id, field, proposed)
        target = self._resolve_target(entity, entity_id)
        domain = entity_id if "." in str(entity_id) and "@" not in str(entity_id) else None
        subject = f"ARA proposal: {entity}.{field}"
        body = (f"ARA proposes {entity}.{field}: {current!r} -> {proposed!r}\n\nEvidence ({at}):\n\"{quote}\"\n{source_url or ''}\n\n"
                f"Proposal id {pid}. Accept by editing the field; this task never changes the record.")
        props = {"hs_timestamp": _ms(), "hs_task_subject": subject[:255], "hs_task_body": body, "hs_task_status": "NOT_STARTED",
                 "hs_task_priority": "MEDIUM", "hs_task_type": "TODO"}
        if target:
            try:
                rec = self.http.read("GET", f"/crm/v3/objects/{target[0]}/{target[1]}", cache_ns="hubspot.snapshot", ttl_days=0.001) or {}
                snapshot("hubspot", target[0], target[1], rec)
                owner = (rec.get("properties") or {}).get("hubspot_owner_id")
                if owner:
                    props["hubspot_owner_id"] = owner
            except Exception as e:  # noqa: BLE001
                log.info("hubspot snapshot before proposal skipped: %s", e)
        if not write_allowed():
            p = DryRunProposal(id=pid, entity=entity, entity_id=entity_id, field=field, current=current, proposed=proposed, quote=quote,
                               source_url=source_url, at=at, would_create={"object": "tasks", "properties": props, "target": target})
            self.ledger.add(p, domain, {"dry_run": True})
            log.info("hubspot DRY RUN task %s (set ARA_CRM_WRITE=1 to create)", subject)
            return p
        created = self._create_engagement("tasks", props, target)
        p = Proposal(id=pid, entity=entity, entity_id=entity_id, field=field, current=current, proposed=proposed, quote=quote,
                     source_url=source_url, at=at)
        self.ledger.add(p, domain, {"hubspot_task_id": created.get("id"), "target": target})
        log.info("hubspot task %s created for %s.%s", created.get("id"), entity, field)
        return p

    def list_proposals(self, domain: str) -> list[Proposal]:
        return self.ledger.list(domain)

    def _note(self, body: str, target: tuple[str, str] | None, tag: str) -> str:
        if not write_allowed():
            log.info("hubspot DRY RUN note (%s) on %s", tag, target)
            return f"{tag}:dry_run:{stable_id(body)}"
        created = self._create_engagement("notes", {"hs_timestamp": _ms(), "hs_note_body": body}, target)
        return f"{tag}:{created.get('id')}"

    def write_signal(self, signal: Signal) -> str:
        self.signals_written.append(signal)
        target = self._resolve_target("company", signal.account_domain)
        body = (f"ARA signal [{signal.cls}] strength {signal.strength}/5, confidence {signal.confidence:.2f}\n{signal.claim}\n"
                f"\"{signal.quote}\"\n{signal.url}\nobserved {signal.published_at or ''}; signal id {signal.id}")
        ref = self._note(body, target, "signal")
        obj = env("ARA_HUBSPOT_SIGNAL_OBJECT")
        if obj and write_allowed():
            try:
                self.http.write("POST", f"/crm/v3/objects/{obj}", json_body={"properties": {
                    "name": signal.claim[:200], "signal_class": signal.cls, "quote": signal.quote, "url": signal.url,
                    "strength": signal.strength, "confidence": signal.confidence, "account_domain": signal.account_domain}})
            except Exception as e:  # noqa: BLE001
                log.warning("hubspot custom signal object %s write failed: %s", obj, e)
        return ref

    def write_touch(self, touch: Touch) -> str:
        self.touches_written.append(touch)
        target = None
        if touch.contact_id:
            cs = self.get_contact(linkedin_url=touch.detail.get("linkedin_url"), email=touch.detail.get("email"), name=touch.detail.get("name"))
            target = ("contacts", cs.id) if cs else None
        if target is None:
            target = self._resolve_target("company", touch.account_domain)
        body = f"ARA touch check: {touch.kind} -> {touch.status}\n{touch.reason}\nrule {touch.detail.get('rule_id')}; checked {touch.detail.get('checked_at') or now_iso()}"
        return self._note(body, target, "touch")

    # ---- status ----
    def status(self) -> dict[str, Any]:
        try:
            res = self.http.get("/crm/v3/owners", params={"limit": 1}, cache_ns=None)
            return {"ok": True, "detail": f"{len(res.get('results') or [])} owner(s) visible"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "detail": str(e)[:200]}
