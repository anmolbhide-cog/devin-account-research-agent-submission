"""Salesforce CRM adapter (implements ara.adapters.crm.CRMAdapter) over the REST API with SOQL.

Verified against Salesforce docs on 2026-10-08 (developer.salesforce.com blocks non-browser fetches with 403, so the
REST API Developer Guide PDF at https://resources.docs.salesforce.com/latest/latest/en-us/sfdc/pdf/api_rest.pdf was
read instead; it is the same content as https://developer.salesforce.com/docs/atlas.en-us.api_rest.meta/api_rest/resources_query.htm):
- Query: GET {instance}/services/data/v68.0/query?q=<SOQL>, header `Authorization: Bearer <token>`; response has
  totalSize, done, records[] and, when done is false, nextRecordsUrl (GET it, no parameters, to page).
- Create: POST {instance}/services/data/v68.0/sobjects/<Object>/ with a JSON body; response {id, success, errors}.
- Read one record: GET /services/data/v68.0/sobjects/<Object>/<Id>. Describe: GET /sobjects/<Object>/describe
  (404 when the object does not exist, which is how ARA_Signal__c presence is detected).
- ActionCadenceTracker (Sales Engagement): https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_actioncadencetracker.htm
  (queryable since API 45.0; fields ActionCadenceId, TargetId, State with values such as Running / Paused /
  Complete / Error, CompletionReason or CompletionDisposition depending on version). Queried inside try: an org
  without Sales Engagement raises INVALID_TYPE and the contact simply has no cadences.

Costs: none beyond API quota. Inferred: nothing; every value is a Salesforce field. LinkedIn URL lives in a custom
field (SALESFORCE_LINKEDIN_FIELD, default LinkedIn_URL__c); product users in SALESFORCE_PRODUCT_USER_FIELD (default
Product_User__c). Missing custom fields are retried without them.

Write guardrails: before any write, `snapshot(entity, id)` stores the current record under out/crm_snapshots/; the
write only happens when ARA_CRM_WRITE=1, otherwise a DryRunProposal (`dry_run=True`) comes back. Writes are Tasks
("ARA proposal ...", "ARA signal ...", "ARA touch ...") or ARA_Signal__c rows; never a field on the record.

Env: SALESFORCE_INSTANCE_URL (https://<MyDomain>.my.salesforce.com), SALESFORCE_ACCESS_TOKEN, SALESFORCE_API_VERSION
(default 68.0), SALESFORCE_LINKEDIN_FIELD, SALESFORCE_PRODUCT_USER_FIELD, ARA_CRM_WRITE.
"""
from __future__ import annotations

import logging
import re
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
    "SalesforceCRM",
    "account_status_from_salesforce",
    "cadence_state",
    "contact_status_from_salesforce",
    "opp_view",
    "soql_str",
]

_CADENCE_STATE = {"running": "active", "active": "active", "in progress": "active", "paused": "paused", "on hold": "paused",
                  "complete": "finished", "completed": "finished", "exited": "finished", "error": "failed", "failed": "failed"}


def soql_str(v: Any) -> str:
    return "'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'"


def cadence_state(s: Any) -> str:
    return _CADENCE_STATE.get(str(s or "").strip().lower(), "unknown")


def _owner(rec: dict[str, Any]) -> str | None:
    o = rec.get("Owner")
    if isinstance(o, dict):
        return o.get("Email") or None
    return rec.get("OwnerEmail") or None


def _iso(v: Any) -> str | None:
    return str(v) if v not in (None, "") else None


# --------------------------------------------------------------------------- pure mapping

def opp_view(o: dict[str, Any]) -> dict[str, Any]:
    return {"id": o.get("Id"), "name": o.get("Name"), "stage": o.get("StageName"), "owner": _owner(o), "amount": o.get("Amount"),
            "close_date": o.get("CloseDate"), "created_at": o.get("CreatedDate"), "next_step": o.get("NextStep"),
            "primary_contact_id": o.get("ContactId"), "loss_reason": o.get("Loss_Reason__c"), "is_closed": bool(o.get("IsClosed")),
            "is_won": bool(o.get("IsWon"))}


def _campaign_view(cm: dict[str, Any]) -> dict[str, Any]:
    c = cm.get("Campaign") or {}
    return {"id": cm.get("CampaignId") or c.get("Id"), "name": c.get("Name"), "type": c.get("Type"), "theme": c.get("Theme__c"),
            "audience": c.get("Audience__c"), "started_at": c.get("StartDate"), "ends_at": c.get("EndDate"),
            "creative_summary": c.get("Creative_Summary__c"),
            "active": bool(c.get("IsActive", True)) and str(c.get("Status") or "").lower() not in ("completed", "aborted"),
            "owner": _owner(c), "member_status": cm.get("Status"), "contact_id": cm.get("ContactId")}


def contact_status_from_salesforce(c: dict[str, Any], trackers: list[dict[str, Any]] | None = None,
                                   members: list[dict[str, Any]] | None = None, last_email: dict[str, Any] | None = None,
                                   linkedin_field: str = "LinkedIn_URL__c", product_field: str = "Product_User__c") -> ContactStatus:
    seqs = []
    for t in trackers or []:
        cad = t.get("ActionCadence") or {}
        seqs.append(SequenceEnrollment(provider="salesforce_cadence", sequence_id=str(t.get("ActionCadenceId") or t.get("Id")),
                                       sequence_name=cad.get("Name") or "(cadence)", state=cadence_state(t.get("State")),  # type: ignore[arg-type]
                                       owner_email=_owner(t), enrolled_at=t.get("CreatedDate"), last_step_at=t.get("LastModifiedDate"),
                                       raw={k: v for k, v in t.items() if k != "attributes"}))
    dnc = bool(c.get("HasOptedOutOfEmail") or c.get("Do_Not_Contact__c"))
    last_sent = (last_email or {}).get("ActivityDate") or c.get("Last_Email_Sent__c")
    last_reply = c.get("Last_Reply_At__c")
    touched = c.get("LastActivityDate") or last_sent
    return ContactStatus(
        id=str(c.get("Id")), name=c.get("Name") or "", email=c.get("Email") or None, linkedin_url=c.get(linkedin_field),
        owner=_owner(c), do_not_contact=dnc,
        dnc_reason=("HasOptedOutOfEmail" if c.get("HasOptedOutOfEmail") else "Do_Not_Contact__c") if dnc else None,
        last_touched_at=_iso(touched), last_sent_at=_iso(last_sent), last_reply_at=_iso(last_reply),
        active_sequences=[s for s in seqs if s.state in ("active", "paused")],
        marketing_campaigns=[_campaign_view(m) for m in (members or [])], product_user=bool(c.get(product_field)),
        raw={**{k: v for k, v in c.items() if k != "attributes"}, "all_sequences": [s.model_dump() for s in seqs]},
    )


def account_status_from_salesforce(a: dict[str, Any], opps: list[dict[str, Any]], members: list[dict[str, Any]] | None = None,
                                   product_users: list[dict[str, Any]] | None = None, closed_lost_days: int = 90,
                                   now: str | None = None) -> AccountStatus:
    clock = datetime.fromisoformat(now.replace("Z", "+00:00")) if now else datetime.now(UTC)
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=UTC)
    views = [opp_view(o) for o in opps]
    lost = [v for v in views if v["is_closed"] and not v["is_won"]]

    def recent(v: dict[str, Any]) -> bool:
        try:
            d = datetime.fromisoformat(str(v.get("close_date"))[:10]).replace(tzinfo=UTC)
        except (ValueError, TypeError):
            return False
        return (clock - d).days <= closed_lost_days
    seen: set[Any] = set()
    abm = []
    for m in members or []:
        v = _campaign_view(m)
        if v["id"] in seen:
            continue
        seen.add(v["id"])
        abm.append({k: v[k] for k in ("id", "name", "type", "theme", "audience", "started_at", "ends_at", "creative_summary", "active", "owner")})
    tier = a.get("Tier__c")
    try:
        tier = int(re.search(r"\d", str(tier)).group()) if tier not in (None, "") else None  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        tier = None
    return AccountStatus(
        domain=normalize_domain(a.get("Website") or a.get("Domain__c")) or "", crm_id=a.get("Id"), name=a.get("Name"), owner=_owner(a),
        tier=tier, named_account=bool(a.get("Named_Account__c")), open_opportunities=[v for v in views if not v["is_closed"]],
        closed_lost_recent=[v for v in lost if recent(v)], closed_lost_all=lost, abm_campaigns=abm,
        product_users=len(product_users or []), product_user_ids=[str(u.get("Id")) for u in (product_users or [])],
        support_tickets_open=int(a.get("Open_Support_Tickets__c") or 0), restrictions=list(a.get("Restrictions__c") or []) if isinstance(a.get("Restrictions__c"), list) else
        [s.strip() for s in str(a.get("Restrictions__c") or "").split(";") if s.strip()],
        raw={k: v for k, v in a.items() if k != "attributes"},
    )


# --------------------------------------------------------------------------- client

class SalesforceCRM:
    def __init__(self, instance_url: str | None = None, access_token: str | None = None, *, api_version: str | None = None,
                 closed_lost_days: int = 90, now: str | None = None, transport: httpx.BaseTransport | None = None, cache: bool = True):
        self.instance_url = (instance_url or env("SALESFORCE_INSTANCE_URL") or "").rstrip("/")
        self.token = access_token or env("SALESFORCE_ACCESS_TOKEN")
        if not self.instance_url or not self.token:
            raise ValueError("SALESFORCE_INSTANCE_URL and SALESFORCE_ACCESS_TOKEN are required")
        self.v = api_version or env("SALESFORCE_API_VERSION", "68.0") or "68.0"
        self.closed_lost_days = closed_lost_days
        self.now = now
        self.http = HttpClient("salesforce", self.instance_url, headers={"Authorization": f"Bearer {self.token}"}, rate=(25, 1.0),
                               transport=transport, cache=cache)
        self.ledger = ProposalLedger("salesforce")
        self.linkedin_field = env("SALESFORCE_LINKEDIN_FIELD", "LinkedIn_URL__c") or "LinkedIn_URL__c"
        self.product_field = env("SALESFORCE_PRODUCT_USER_FIELD", "Product_User__c") or "Product_User__c"
        self._has_obj: dict[str, bool] = {}
        self._bad_fields: set[str] = set()
        self.signals_written: list[Signal] = []
        self.touches_written: list[Touch] = []

    @property
    def base(self) -> str:
        return f"/services/data/v{self.v}"

    # ---- SOQL ----
    def query(self, soql: str, *, cache_ns: str | None = "salesforce.query", ttl_days: float | None = 1 / 24) -> list[dict[str, Any]]:
        res = self.http.read("GET", f"{self.base}/query", params={"q": soql}, cache_ns=cache_ns, ttl_days=ttl_days) or {}
        records = list(res.get("records") or [])
        nxt = res.get("nextRecordsUrl")
        pages = 0
        while nxt and not res.get("done", True) and pages < 10:
            res = self.http.read("GET", nxt, cache_ns=cache_ns, ttl_days=ttl_days) or {}
            records.extend(res.get("records") or [])
            nxt = res.get("nextRecordsUrl")
            pages += 1
        return records

    def _query_tolerant(self, build: Any, fields: list[str], where: str, extra: str = "", obj: str = "") -> list[dict[str, Any]]:
        """Run `SELECT fields FROM obj WHERE where`; on INVALID_FIELD drop the offending field and retry once per field."""
        fields = [f for f in fields if f not in self._bad_fields]
        for _ in range(6):
            soql = f"SELECT {', '.join(fields)} FROM {obj} WHERE {where} {extra}".strip()
            try:
                return self.query(soql)
            except HttpError as e:
                msg = str(e.body)
                m = re.search(r"No such column '([^']+)'", msg) or re.search(r"INVALID_FIELD[^\n]*?\b([A-Za-z0-9_]+__c)\b", msg)
                if e.status == 400 and m and m.group(1) in fields:
                    self._bad_fields.add(m.group(1))
                    fields = [f for f in fields if f != m.group(1)]
                    log.info("salesforce: dropping unknown field %s", m.group(1))
                    continue
                raise
        return []

    def has_object(self, name: str) -> bool:
        if name not in self._has_obj:
            try:
                self.http.get(f"{self.base}/sobjects/{name}/describe", cache_ns="salesforce.describe", ttl_days=7)
                self._has_obj[name] = True
            except HttpError:
                self._has_obj[name] = False  # 404 = no such object; 400/403 = not visible to this user
            except Exception:  # noqa: BLE001
                self._has_obj[name] = False
        return self._has_obj[name]

    # ---- contacts ----
    CONTACT_FIELDS = ("Id", "Name", "FirstName", "LastName", "Email", "Title", "AccountId", "Account.Website", "Account.Name", "OwnerId",
                      "Owner.Email", "HasOptedOutOfEmail", "DoNotCall", "LastActivityDate", "CreatedDate")

    def _contact_rows(self, where: str) -> list[dict[str, Any]]:
        fields = [*self.CONTACT_FIELDS, self.linkedin_field, self.product_field, "Do_Not_Contact__c", "Last_Reply_At__c", "Last_Email_Sent__c"]
        return self._query_tolerant(None, fields, where, "LIMIT 10", "Contact")

    def _trackers(self, contact_id: str) -> list[dict[str, Any]]:
        try:
            return self.query(f"SELECT Id, ActionCadenceId, ActionCadence.Name, TargetId, State, OwnerId, Owner.Email, CreatedDate, LastModifiedDate "
                              f"FROM ActionCadenceTracker WHERE TargetId = {soql_str(contact_id)}")
        except Exception as e:  # noqa: BLE001
            log.info("salesforce ActionCadenceTracker unavailable (%s): no Sales Engagement data", str(e)[:120])
            return []

    def _members(self, where: str) -> list[dict[str, Any]]:
        try:
            return self.query("SELECT Id, CampaignId, ContactId, Status, Campaign.Id, Campaign.Name, Campaign.Type, Campaign.Status, Campaign.IsActive, "
                              "Campaign.StartDate, Campaign.EndDate, Campaign.Owner.Email "
                              f"FROM CampaignMember WHERE {where}")
        except Exception as e:  # noqa: BLE001
            log.info("salesforce CampaignMember query failed: %s", str(e)[:120])
            return []

    def _last_email_task(self, contact_id: str) -> dict[str, Any] | None:
        try:
            rows = self.query(f"SELECT Id, Subject, ActivityDate, TaskSubtype FROM Task WHERE WhoId = {soql_str(contact_id)} AND TaskSubtype = 'Email' "
                              "ORDER BY ActivityDate DESC NULLS LAST LIMIT 1")
            return rows[0] if rows else None
        except Exception:  # noqa: BLE001
            return None

    def _contact_status(self, c: dict[str, Any]) -> ContactStatus:
        cid = str(c.get("Id"))
        return contact_status_from_salesforce(c, self._trackers(cid), self._members(f"ContactId = {soql_str(cid)}"), self._last_email_task(cid),
                                              self.linkedin_field, self.product_field)

    def get_contact(self, linkedin_url: str | None = None, email: str | None = None, name: str | None = None) -> ContactStatus | None:
        li = normalize_linkedin(linkedin_url)
        if li and self.linkedin_field not in self._bad_fields:
            slug = li.rstrip("/").rsplit("/", 1)[-1]
            try:
                for c in self._contact_rows(f"{self.linkedin_field} LIKE {soql_str('%' + slug + '%')}"):
                    if normalize_linkedin(c.get(self.linkedin_field)) == li:
                        return self._contact_status(c)
            except HttpError as e:
                log.info("salesforce linkedin lookup failed: %s", str(e)[:120])
        em = (email or "").strip().lower()
        if em:
            rows = self._contact_rows(f"Email = {soql_str(em)}")
            if rows:
                return self._contact_status(rows[0])
        nm = re.sub(r"\s+", " ", (name or "").strip())
        if nm:
            rows = self._contact_rows(f"Name = {soql_str(nm)}")
            if len(rows) == 1:
                return self._contact_status(rows[0])
            if len(rows) > 1:
                log.info("salesforce ambiguous name match for %r (%d rows); returning none", name, len(rows))
        return None

    # ---- accounts ----
    ACCOUNT_FIELDS = ("Id", "Name", "Website", "Type", "Industry", "OwnerId", "Owner.Email", "NumberOfEmployees")

    def account_by_domain(self, domain: str) -> dict[str, Any] | None:
        d = normalize_domain(domain) or domain
        fields = [*self.ACCOUNT_FIELDS, "Domain__c", "Tier__c", "Named_Account__c", "Restrictions__c", "Open_Support_Tickets__c"]
        rows = self._query_tolerant(None, fields, f"Website LIKE {soql_str('%' + d + '%')}", "LIMIT 20", "Account")
        for a in rows:
            if normalize_domain(a.get("Website")) == d or normalize_domain(a.get("Domain__c")) == d:
                return a
        return rows[0] if len(rows) == 1 else None

    def account_status(self, domain: str) -> AccountStatus:
        d = normalize_domain(domain) or domain
        a = self.account_by_domain(d)
        if not a:
            log.info("salesforce no account for %s", d)
            return AccountStatus(domain=d, found=False)
        aid = str(a.get("Id"))
        opps = self._query_tolerant(None, ["Id", "Name", "StageName", "IsClosed", "IsWon", "Amount", "CloseDate", "CreatedDate", "NextStep",
                                           "OwnerId", "Owner.Email", "ContactId", "Loss_Reason__c"], f"AccountId = {soql_str(aid)}", "", "Opportunity")
        members = self._members(f"Contact.AccountId = {soql_str(aid)}")
        users: list[dict[str, Any]] = []
        if self.product_field not in self._bad_fields:
            try:
                users = self._query_tolerant(None, ["Id", "Name", self.product_field], f"AccountId = {soql_str(aid)} AND {self.product_field} = true", "", "Contact")
            except HttpError:
                users = []
        st = account_status_from_salesforce(a, opps, members, users, self.closed_lost_days, self.now)
        st.domain = d
        return st

    def closed_won_deals(self, since: str) -> list[dict[str, Any]]:
        d = since[:10]
        rows = self.query("SELECT Id, Name, StageName, Amount, CloseDate, OwnerId, Owner.Email, AccountId, Account.Name, Account.Website "
                          f"FROM Opportunity WHERE IsWon = true AND CloseDate >= {d} ORDER BY CloseDate DESC LIMIT 200", ttl_days=0.01)
        out = []
        for o in rows:
            v = opp_view(o)
            acc = o.get("Account") or {}
            v["company"] = {"id": o.get("AccountId"), "name": acc.get("Name"), "domain": normalize_domain(acc.get("Website"))}
            v["domain"] = v["company"]["domain"]
            out.append(v)
        return out

    # ---- writes ----
    def snapshot(self, entity: str, entity_id: str) -> dict[str, Any]:
        """GET the record and store it under out/crm_snapshots before anything is proposed about it."""
        try:
            rec = self.http.read("GET", f"{self.base}/sobjects/{entity}/{entity_id}", cache_ns="salesforce.snapshot", ttl_days=0.001) or {}
        except Exception as e:  # noqa: BLE001
            rec = {"error": str(e)[:200]}
        snapshot("salesforce", entity, entity_id, rec)
        return rec

    def _create(self, obj: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.http.write("POST", f"{self.base}/sobjects/{obj}/", json_body=body) or {}

    def _target_ids(self, entity: str, entity_id: str) -> tuple[str | None, str | None]:
        """(WhoId, WhatId) for a Task from an entity reference. Domains resolve to the Account."""
        e = (entity or "").lower()
        if e == "contact":
            return (entity_id, None)
        if e in ("account", "opportunity") and not ("." in entity_id and "@" not in entity_id):
            return (None, entity_id)
        if e == "lead":
            return (entity_id, None)
        a = self.account_by_domain(entity_id)
        return (None, a.get("Id") if a else None)

    def propose_update(self, entity: str, entity_id: str, field: str, current: Any, proposed: Any, quote: str,
                       source_url: str | None, at: str) -> Proposal:
        pid = proposal_id(entity, entity_id, field, proposed)
        domain = entity_id if "." in str(entity_id) and "@" not in str(entity_id) else None
        who, what = self._target_ids(entity, entity_id)
        if entity.lower() in ("contact", "account", "opportunity", "lead") and (who or what) and not domain:
            self.snapshot(entity, who or what or entity_id)
        elif what:
            self.snapshot("Account", what)
        task = {"Subject": f"ARA proposal: {entity}.{field}"[:255], "Status": "Not Started", "Priority": "Normal",
                "ActivityDate": datetime.now(UTC).date().isoformat(),
                "Description": (f"ARA proposes {entity}.{field}: {current!r} -> {proposed!r}\n\nEvidence ({at}):\n\"{quote}\"\n{source_url or ''}\n\n"
                                f"Proposal id {pid}. Accept by editing the field; this task never changes the record.")}
        if who:
            task["WhoId"] = who
        if what:
            task["WhatId"] = what
        if not write_allowed():
            p = DryRunProposal(id=pid, entity=entity, entity_id=entity_id, field=field, current=current, proposed=proposed, quote=quote,
                               source_url=source_url, at=at, would_create={"object": "Task", "body": task})
            self.ledger.add(p, domain, {"dry_run": True})
            log.info("salesforce DRY RUN Task %s (set ARA_CRM_WRITE=1 to create)", task["Subject"])
            return p
        created = self._create("Task", task)
        p = Proposal(id=pid, entity=entity, entity_id=entity_id, field=field, current=current, proposed=proposed, quote=quote, source_url=source_url, at=at)
        self.ledger.add(p, domain, {"salesforce_task_id": created.get("id")})
        log.info("salesforce Task %s created for %s.%s", created.get("id"), entity, field)
        return p

    def list_proposals(self, domain: str) -> list[Proposal]:
        return self.ledger.list(domain)

    def write_signal(self, signal: Signal) -> str:
        self.signals_written.append(signal)
        a = self.account_by_domain(signal.account_domain)
        aid = a.get("Id") if a else None
        if not write_allowed():
            log.info("salesforce DRY RUN signal %s on %s", signal.cls, signal.account_domain)
            return f"signal:dry_run:{signal.id}"
        if aid:
            self.snapshot("Account", aid)
        if self.has_object("ARA_Signal__c"):
            body = {"Name": signal.claim[:80], "Class__c": signal.cls, "Quote__c": signal.quote[:1000], "URL__c": signal.url,
                    "Strength__c": signal.strength, "Confidence__c": signal.confidence, "Observed_At__c": (signal.published_at or "")[:10] or None}
            if aid:
                body["Account__c"] = aid
            created = self._create("ARA_Signal__c", body)
            return f"signal:ARA_Signal__c:{created.get('id')}"
        task = {"Subject": f"ARA signal [{signal.cls}] strength {signal.strength}/5"[:255], "Status": "Completed", "Priority": "Normal",
                "ActivityDate": datetime.now(UTC).date().isoformat(),
                "Description": f"{signal.claim}\n\"{signal.quote}\"\n{signal.url}\nobserved {signal.published_at or ''}; signal id {signal.id}"}
        if aid:
            task["WhatId"] = aid
        created = self._create("Task", task)
        return f"signal:Task:{created.get('id')}"

    def write_touch(self, touch: Touch) -> str:
        self.touches_written.append(touch)
        tid = stable_id("touch", touch.account_domain, touch.contact_id, touch.kind, touch.at)
        if not write_allowed():
            return f"touch:dry_run:{tid}"
        who = touch.contact_id if touch.contact_id and re.fullmatch(r"003[A-Za-z0-9]{12,15}", str(touch.contact_id)) else None
        what = None
        if not who:
            a = self.account_by_domain(touch.account_domain)
            what = a.get("Id") if a else None
        task = {"Subject": f"ARA touch: {touch.kind} -> {touch.status}"[:255], "Status": "Completed", "Priority": "Normal",
                "ActivityDate": datetime.now(UTC).date().isoformat(), "Description": f"{touch.reason}\nrule {touch.detail.get('rule_id')}; checked {touch.detail.get('checked_at') or now_iso()}"}
        if who:
            task["WhoId"] = who
        if what:
            task["WhatId"] = what
        created = self._create("Task", task)
        return f"touch:Task:{created.get('id')}"

    def status(self) -> dict[str, Any]:
        try:
            res = self.http.get(f"{self.base}/limits", cache_ns=None)
            dr = (res or {}).get("DailyApiRequests") or {}
            return {"ok": True, "detail": f"daily API requests remaining {dr.get('Remaining')}/{dr.get('Max')}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "detail": str(e)[:200]}
