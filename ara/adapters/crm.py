"""CRM adapter: the one place ARA reads sales/marketing state and the one place it proposes writes.

Sources: a CRM (Salesforce/HubSpot shaped). Costs: none (FakeSalesforce reads local JSON).
Inferred: nothing. Every status is a field the CRM already holds.

Writes are proposals (Proposal rows, write-through to fixtures/crm/proposals.json for the fake). Nothing here
changes a CRM record; a human accepts a Proposal in the CRM UI. Signals and touches written back are inert
log rows (`write_signal`, `write_touch`) so the rep's CRM timeline shows what the agent found.

Field names in the fixtures mirror Salesforce internals (Owner, LastActivityDate, HasOptedOutOfEmail,
StageName/IsClosed, ActionCadenceTracker-like rows for sequences, CampaignMember-like rows for marketing).
"""
from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from ara.config import settings
from ara.schemas import Signal, Touch, now_iso, stable_id

log = logging.getLogger(__name__)

__all__ = [
    "SequenceEnrollment", "ContactStatus", "AccountStatus", "Proposal", "CRMAdapter", "FakeSalesforce",
    "get_crm", "crm_name", "normalize_linkedin", "normalize_domain", "prior_touch", "TOUCH_CHANNELS",
]

SequenceState = Literal["active", "paused", "finished", "failed", "unknown"]


class SequenceEnrollment(BaseModel):
    provider: str = Field(description="salesforce_cadence | outreach | salesloft | hubspot_sequences | ...")
    sequence_id: str
    sequence_name: str
    state: SequenceState = "unknown"
    owner_email: str | None = None
    enrolled_at: str | None = None
    last_step_at: str | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class ContactStatus(BaseModel):
    id: str
    name: str
    email: str | None = None
    linkedin_url: str | None = None
    owner: str | None = Field(default=None, description="owner email")
    do_not_contact: bool = False
    dnc_reason: str | None = None
    last_touched_at: str | None = None
    last_sent_at: str | None = None
    last_reply_at: str | None = None
    active_sequences: list[SequenceEnrollment] = Field(default_factory=list)
    marketing_campaigns: list[dict[str, Any]] = Field(default_factory=list)
    product_user: bool = False
    raw: dict[str, Any] = Field(default_factory=dict)


class AccountStatus(BaseModel):
    domain: str
    crm_id: str | None = None
    name: str | None = None
    owner: str | None = Field(default=None, description="account owner email")
    tier: int | None = None
    named_account: bool = False
    open_opportunities: list[dict[str, Any]] = Field(default_factory=list)
    closed_lost_recent: list[dict[str, Any]] = Field(default_factory=list, description="closed lost within policy window")
    closed_lost_all: list[dict[str, Any]] = Field(default_factory=list)
    abm_campaigns: list[dict[str, Any]] = Field(default_factory=list, description="name, theme, audience, started_at, creative_summary")
    product_users: int = 0
    product_user_ids: list[str] = Field(default_factory=list)
    support_tickets_open: int = 0
    restrictions: list[str] = Field(default_factory=list)
    found: bool = True
    raw: dict[str, Any] = Field(default_factory=dict)


class Proposal(BaseModel):
    id: str
    entity: str = Field(description="Account | Contact | Opportunity | Task | Lead")
    entity_id: str
    field: str
    current: Any = None
    proposed: Any = None
    quote: str = Field(default="", description="verbatim evidence the proposal rests on")
    source_url: str | None = None
    at: str = Field(description="when the evidence was observed")
    status: Literal["proposed", "accepted", "rejected"] = "proposed"
    proposed_by: str = "ara"
    created_at: str = Field(default_factory=now_iso)


@runtime_checkable
class CRMAdapter(Protocol):
    def get_contact(self, linkedin_url: str | None = None, email: str | None = None,
                    name: str | None = None) -> ContactStatus | None: ...

    def account_status(self, domain: str) -> AccountStatus: ...

    def propose_update(self, entity: str, entity_id: str, field: str, current: Any, proposed: Any, quote: str,
                       source_url: str | None, at: str) -> Proposal: ...

    def write_signal(self, signal: Signal) -> str: ...

    def write_touch(self, touch: Touch) -> str: ...

    def list_proposals(self, domain: str) -> list[Proposal]: ...


# ---- normalisation helpers ----

def normalize_linkedin(url: str | None) -> str | None:
    if not url:
        return None
    u = url.strip().lower()
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^(www\.|[a-z]{2}\.)", "", u)
    u = u.split("?")[0].rstrip("/")
    return u or None


def normalize_domain(domain_or_url: str | None) -> str | None:
    if not domain_or_url:
        return None
    d = domain_or_url.strip().lower()
    d = re.sub(r"^https?://", "", d)
    d = d.split("/")[0]
    d = re.sub(r"^www\.", "", d)
    return d or None


def _email_domain(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    return email.rsplit("@", 1)[1].lower()


def _owner_email(rec: dict[str, Any] | None) -> str | None:
    if not rec:
        return None
    o = rec.get("Owner")
    if isinstance(o, dict):
        return (o.get("Email") or None)
    if isinstance(o, str):
        return o
    return rec.get("OwnerEmail") or rec.get("hubspot_owner_email")


_SEQ_STATE = {
    "running": "active", "active": "active", "in progress": "active",
    "paused": "paused", "on hold": "paused",
    "complete": "finished", "completed": "finished", "finished": "finished", "exited": "finished",
    "error": "failed", "failed": "failed", "bounced": "failed",
}


class FakeSalesforce:
    """Reads Salesforce-shaped JSON fixtures. Proposals are write-through to proposals.json.

    Thread-safe for writes (single lock). Reads reload lazily; call `reload()` to pick up edits.
    """

    FILES = ("accounts", "contacts", "sequence_memberships", "campaign_memberships", "opportunities", "proposals", "engagements")

    def __init__(self, fixtures_dir: Path | str | None = None, closed_lost_days: int = 90, now: str | None = None):
        self.dir = Path(fixtures_dir or (settings.fixtures_dir / "crm"))
        self.closed_lost_days = closed_lost_days
        self.now = now
        self._lock = threading.Lock()
        self._data: dict[str, list[dict[str, Any]]] = {}
        self.signals_written: list[Signal] = []
        self.touches_written: list[Touch] = []
        self.reload()

    # ---- loading ----
    def reload(self) -> None:
        for name in self.FILES:
            p = self.dir / f"{name}.json"
            self._data[name] = json.loads(p.read_text()) if p.exists() else []
        log.info("crm.fake loaded %s", {k: len(v) for k, v in self._data.items()})

    def _accounts(self) -> list[dict[str, Any]]:
        return self._data["accounts"]

    def _account_by_domain(self, domain: str) -> dict[str, Any] | None:
        d = normalize_domain(domain)
        for a in self._accounts():
            if normalize_domain(a.get("Domain__c") or a.get("Website") or a.get("domain")) == d:
                return a
        return None

    def _account_by_id(self, acc_id: str | None) -> dict[str, Any] | None:
        return next((a for a in self._accounts() if a.get("Id") == acc_id), None)

    # ---- contacts ----
    def _contact_status(self, c: dict[str, Any]) -> ContactStatus:
        seqs: list[SequenceEnrollment] = []
        for m in self._data["sequence_memberships"]:
            if m.get("TargetId") != c.get("Id") and m.get("ContactId") != c.get("Id"):
                continue
            state = _SEQ_STATE.get(str(m.get("State", "")).lower(), "unknown")
            seqs.append(SequenceEnrollment(
                provider=m.get("Provider", "salesforce_cadence"),
                sequence_id=str(m.get("ActionCadenceId") or m.get("SequenceId") or m.get("Id")),
                sequence_name=m.get("ActionCadenceName") or m.get("SequenceName") or "(unnamed sequence)",
                state=state,  # type: ignore[arg-type]
                owner_email=_owner_email(m),
                enrolled_at=m.get("CreatedDate") or m.get("EnrolledAt"),
                last_step_at=m.get("LastStepCompletedDate") or m.get("LastStepAt"),
                raw=m,
            ))
        campaigns = [
            self._campaign_view(cm) for cm in self._data["campaign_memberships"] if cm.get("ContactId") == c.get("Id")
        ]
        dnc = bool(c.get("Do_Not_Contact__c") or c.get("HasOptedOutOfEmail") or c.get("hs_email_optout"))
        last_sent = c.get("Last_Email_Sent__c") or c.get("hs_email_last_send_date")
        last_reply = c.get("Last_Reply_At__c") or c.get("hs_email_last_reply_date")
        touched = c.get("LastActivityDate") or last_sent
        return ContactStatus(
            id=str(c.get("Id")),
            name=c.get("Name") or f"{c.get('FirstName', '')} {c.get('LastName', '')}".strip(),
            email=(c.get("Email") or None),
            linkedin_url=c.get("LinkedIn_URL__c") or c.get("linkedin_url"),
            owner=_owner_email(c),
            do_not_contact=dnc,
            dnc_reason=c.get("Opt_Out_Reason__c") or ("HasOptedOutOfEmail" if c.get("HasOptedOutOfEmail") else None) if dnc else None,
            last_touched_at=touched,
            last_sent_at=last_sent,
            last_reply_at=last_reply,
            active_sequences=[s for s in seqs if s.state in ("active", "paused")],
            marketing_campaigns=campaigns,
            product_user=bool(c.get("Product_User__c")),
            raw={**c, "all_sequences": [s.model_dump() for s in seqs]},
        )

    def get_contact(self, linkedin_url: str | None = None, email: str | None = None,
                    name: str | None = None) -> ContactStatus | None:
        li = normalize_linkedin(linkedin_url)
        em = (email or "").strip().lower() or None
        nm = re.sub(r"\s+", " ", (name or "").strip().lower()) or None
        contacts = self._data["contacts"]
        if li:
            for c in contacts:
                if normalize_linkedin(c.get("LinkedIn_URL__c") or c.get("linkedin_url")) == li:
                    return self._contact_status(c)
        if em:
            for c in contacts:
                if (c.get("Email") or "").lower() == em:
                    return self._contact_status(c)
        if nm:
            hits = [c for c in contacts if re.sub(r"\s+", " ", (c.get("Name") or "").lower()) == nm]
            if len(hits) == 1:
                return self._contact_status(hits[0])
            if len(hits) > 1:
                log.info("crm.fake ambiguous name match for %r (%d rows); returning none", name, len(hits))
        return None

    # ---- accounts ----
    @staticmethod
    def _campaign_view(cm: dict[str, Any]) -> dict[str, Any]:
        camp = cm.get("Campaign") or {}
        return {
            "id": camp.get("Id") or cm.get("CampaignId"),
            "name": camp.get("Name"),
            "type": camp.get("Type"),
            "theme": camp.get("Theme__c") or camp.get("theme"),
            "audience": camp.get("Audience__c") or camp.get("audience"),
            "started_at": camp.get("StartDate"),
            "ends_at": camp.get("EndDate"),
            "creative_summary": camp.get("Creative_Summary__c") or camp.get("creative_summary"),
            "active": bool(camp.get("IsActive", True)) and str(camp.get("Status", "")).lower() not in ("completed", "aborted"),
            "owner": _owner_email(camp),
            "member_status": cm.get("Status"),
            "contact_id": cm.get("ContactId"),
        }

    def _days_between(self, iso_then: str | None) -> float | None:
        from datetime import datetime, timezone
        if not iso_then:
            return None
        try:
            then = datetime.fromisoformat(str(iso_then).replace("Z", "+00:00"))
            if then.tzinfo is None:
                then = then.replace(tzinfo=timezone.utc)
            now = datetime.fromisoformat(self.now.replace("Z", "+00:00")) if self.now else datetime.now(timezone.utc)
            if now.tzinfo is None:
                now = now.replace(tzinfo=timezone.utc)
            return (now - then).total_seconds() / 86400
        except ValueError:
            return None

    def account_status(self, domain: str) -> AccountStatus:
        d = normalize_domain(domain) or domain
        a = self._account_by_domain(d)
        if not a:
            log.info("crm.fake no account for %s", d)
            return AccountStatus(domain=d, found=False)
        acc_id = a.get("Id")
        opps = [o for o in self._data["opportunities"] if o.get("AccountId") == acc_id]
        open_opps = [self._opp_view(o) for o in opps if not o.get("IsClosed")]
        lost = [self._opp_view(o) for o in opps if o.get("IsClosed") and not o.get("IsWon")]
        lost_recent = [o for o in lost if (self._days_between(o.get("close_date")) or 1e9) <= self.closed_lost_days]
        seen: set[str] = set()
        abm: list[dict[str, Any]] = []
        for cm in self._data["campaign_memberships"]:
            if cm.get("AccountId") != acc_id:
                continue
            v = self._campaign_view(cm)
            if v["id"] in seen:
                continue
            seen.add(v["id"])
            abm.append({k: v[k] for k in ("id", "name", "type", "theme", "audience", "started_at", "ends_at",
                                           "creative_summary", "active", "owner")})
        users = [c for c in self._data["contacts"] if c.get("AccountId") == acc_id and c.get("Product_User__c")]
        restrictions = list(a.get("Restrictions__c") or [])
        return AccountStatus(
            domain=d, crm_id=acc_id, name=a.get("Name"), owner=_owner_email(a), tier=a.get("Tier__c"),
            named_account=bool(a.get("Named_Account__c")), open_opportunities=open_opps,
            closed_lost_recent=lost_recent, closed_lost_all=lost, abm_campaigns=abm,
            product_users=len(users), product_user_ids=[str(u.get("Id")) for u in users],
            support_tickets_open=int(a.get("Open_Support_Tickets__c") or 0), restrictions=restrictions, raw=a,
        )

    @staticmethod
    def _opp_view(o: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": o.get("Id"), "name": o.get("Name"), "stage": o.get("StageName"), "owner": _owner_email(o),
            "amount": o.get("Amount"), "close_date": o.get("CloseDate"), "created_at": o.get("CreatedDate"),
            "next_step": o.get("NextStep"), "primary_contact_id": o.get("Primary_Contact__c"),
            "loss_reason": o.get("Loss_Reason__c"), "is_closed": bool(o.get("IsClosed")), "is_won": bool(o.get("IsWon")),
        }

    # ---- writes (proposals only) ----
    def propose_update(self, entity: str, entity_id: str, field: str, current: Any, proposed: Any, quote: str,
                       source_url: str | None, at: str) -> Proposal:
        p = Proposal(id=stable_id("proposal", entity, entity_id, field, proposed), entity=entity, entity_id=entity_id,
                     field=field, current=current, proposed=proposed, quote=quote, source_url=source_url, at=at)
        with self._lock:
            rows = self._data["proposals"]
            rows[:] = [r for r in rows if r.get("id") != p.id] + [p.model_dump()]
            (self.dir / "proposals.json").write_text(json.dumps(rows, indent=2, default=str))
        log.info("crm.fake proposal %s %s.%s -> %r", p.id, entity, field, proposed)
        return p

    def list_proposals(self, domain: str) -> list[Proposal]:
        d = normalize_domain(domain)
        a = self._account_by_domain(d or "")
        ids = {d}
        if a:
            ids.add(a.get("Id"))
            ids |= {c.get("Id") for c in self._data["contacts"] if c.get("AccountId") == a.get("Id")}
            ids |= {o.get("Id") for o in self._data["opportunities"] if o.get("AccountId") == a.get("Id")}
        out = []
        for r in self._data["proposals"]:
            if r.get("entity_id") in ids or r.get("domain") == d:
                try:
                    out.append(Proposal.model_validate(r))
                except Exception:  # noqa: BLE001
                    continue
        return out

    def write_signal(self, signal: Signal) -> str:
        self.signals_written.append(signal)
        log.info("crm.fake signal logged %s %s", signal.id, signal.cls)
        return f"signal:{signal.id}"

    def write_touch(self, touch: Touch) -> str:
        self.touches_written.append(touch)
        tid = stable_id("touch", touch.account_domain, touch.contact_id, touch.kind, touch.at)
        log.info("crm.fake touch logged %s %s/%s", tid, touch.kind, touch.status)
        return f"touch:{tid}"


    # ---- prior touches (read-only; used by ara.breakin) ----
    def find_contact_record(self, email: str | None = None, linkedin_url: str | None = None, name: str | None = None,
                            company: str | None = None) -> tuple[dict[str, Any] | None, str | None]:
        """(fixture row, matched_by) trying email, then LinkedIn URL, then name + company (unique match only)."""
        contacts = self._data["contacts"]
        em = (email or "").strip().lower()
        if em:
            for c in contacts:
                if (c.get("Email") or "").lower() == em:
                    return c, "email"
        li = normalize_linkedin(linkedin_url)
        if li:
            for c in contacts:
                if normalize_linkedin(c.get("LinkedIn_URL__c") or c.get("linkedin_url")) == li:
                    return c, "linkedin"
        nm = re.sub(r"\s+", " ", (name or "").strip().lower())
        if nm:
            hits = [c for c in contacts if re.sub(r"\s+", " ", (c.get("Name") or "").lower()) == nm]
            if company and len(hits) > 1:
                ck = _company_key(company)
                hits = [c for c in hits if ck and ck in _company_key((self._account_by_id(c.get("AccountId")) or {}).get("Name"))]
            elif company and hits:
                ck = _company_key(company)
                hits = [c for c in hits if not c.get("AccountId") or not ck
                        or ck in _company_key((self._account_by_id(c.get("AccountId")) or {}).get("Name"))
                        or ck in _company_key((self._account_by_id(c.get("AccountId")) or {}).get("Domain__c"))]
            if len(hits) == 1:
                return hits[0], "name_company"
        return None, None

    def contact_touches(self, email: str | None = None, linkedin_url: str | None = None, name: str | None = None,
                        company: str | None = None) -> tuple[ContactStatus | None, list[dict[str, Any]]]:
        """(status, prior touches newest first): logged emails, calls, meetings and notes (fixtures/crm/engagements.json)
        plus sequence enrollments. Read-only."""
        rec, how = self.find_contact_record(email, linkedin_url, name, company)
        if rec is None:
            return None, []
        status = self._contact_status(rec)
        status.raw["matched_by"] = how
        cid = rec.get("Id")
        out: list[dict[str, Any]] = []
        for e in self._data.get("engagements") or []:
            if e.get("ContactId") != cid:
                continue
            ch = str(e.get("Type") or "note").lower()
            out.append(prior_touch(e.get("ActivityDate"), ch if ch in TOUCH_CHANNELS else "note",
                                   e.get("Direction") if ch in ("email", "call") else None, e.get("Subject"),
                                   e.get("Description"), _owner_email(e), "fake", None))
        for m in self._data["sequence_memberships"]:
            if m.get("TargetId") != cid and m.get("ContactId") != cid:
                continue
            state = _SEQ_STATE.get(str(m.get("State", "")).lower(), "unknown")
            steps = f"step {m.get('CurrentStepNumber')}/{m.get('TotalSteps')}" if m.get("TotalSteps") else ""
            out.append(prior_touch(m.get("CreatedDate") or m.get("EnrolledAt"), "sequence", "out",
                                   m.get("ActionCadenceName") or m.get("SequenceName"),
                                   f"Enrolled in sequence; {state}{', ' + steps if steps else ''}"
                                   + (f", last step {str(m.get('LastStepCompletedDate'))[:10]}" if m.get("LastStepCompletedDate") else ""),
                                   _owner_email(m), "fake", None, _state=state))
        out.sort(key=lambda t: t["date"] or "", reverse=True)
        return status, out


TOUCH_CHANNELS = ("email", "call", "meeting", "note", "sequence")


def _company_key(s: str | None) -> str:
    s = re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())
    s = re.sub(r"\b(inc|llc|ltd|corp|corporation|company|co|the|motor|financial|com)\b", " ", s)
    return re.sub(r"\s+", "", s)


def prior_touch(date: Any, channel: str, direction: str | None, subject: str | None, summary: str | None, owner: str | None,
                source: str, url: str | None, **extra: Any) -> dict[str, Any]:
    """One prior touch in the break-in plan's shape. `date` is normalised to ISO; text is trimmed, never rewritten."""
    d = str(date) if date not in (None, "") else None
    if d and re.fullmatch(r"\d{12,14}", d):
        from datetime import datetime, timezone
        d = datetime.fromtimestamp(int(d) / 1000, tz=timezone.utc).replace(microsecond=0).isoformat()
    def _clip(t: str | None, n: int) -> str | None:
        if not t:
            return None
        t = re.sub(r"<[^>]+>", " ", str(t))
        t = re.sub(r"\s+", " ", t).strip()
        return t if len(t) <= n else t[: n - 1].rstrip() + "…"
    row = {"date": d, "channel": channel, "direction": direction if direction in ("in", "out") else None,
           "subject": _clip(subject, 160), "summary": _clip(summary, 300), "owner": owner, "source": source, "url": url}
    row.update({k: v for k, v in extra.items() if v is not None})
    return row


_crm: CRMAdapter | None = None


def crm_name() -> str:
    """hubspot | salesforce | fake, from ARA_CRM; a named CRM without its keys falls back to fake with a warning."""
    import os
    name = (os.environ.get("ARA_CRM") or "").strip().lower()
    if name == "hubspot":
        if os.environ.get("HUBSPOT_ACCESS_TOKEN"):
            return "hubspot"
        log.warning("ARA_CRM=hubspot but HUBSPOT_ACCESS_TOKEN is not set; using the fake CRM")
    elif name == "salesforce":
        if os.environ.get("SALESFORCE_INSTANCE_URL") and os.environ.get("SALESFORCE_ACCESS_TOKEN"):
            return "salesforce"
        log.warning("ARA_CRM=salesforce but SALESFORCE_INSTANCE_URL/ACCESS_TOKEN are not set; using the fake CRM")
    elif name and name != "fake":
        log.warning("ARA_CRM=%r is not hubspot|salesforce|fake; using the fake CRM", name)
    return "fake"


def get_crm() -> CRMAdapter:
    """The configured CRM: ara.adapters.hubspot.HubSpotCRM or ara.adapters.salesforce.SalesforceCRM when ARA_CRM
    names them and their keys are set; FakeSalesforce (fixtures/crm) otherwise. Cached per process."""
    global _crm
    if _crm is None:
        name = crm_name()
        if name == "hubspot":
            from ara.adapters.hubspot import HubSpotCRM
            _crm = HubSpotCRM()
        elif name == "salesforce":
            from ara.adapters.salesforce import SalesforceCRM
            _crm = SalesforceCRM()
        else:
            _crm = FakeSalesforce()
        log.info("crm: using %s", name)
    return _crm
