"""Offline tests for the enterprise integrations: HubSpot, Salesforce, Gong, Fathom webhook, Outreach, Salesloft, Slack,
the webhook router and the call-source / CRM selection. Every HTTP call goes through httpx.MockTransport fed by
recorded-shape payloads under fixtures/integrations/. No network, no model calls."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import ara.facts.store as store_mod
from ara.adapters.crm import FakeSalesforce, SequenceEnrollment
from ara.adapters.crm_common import DryRunProposal, HttpClient, HttpError, ProposalLedger
from ara.config import settings
from ara.schemas import Account, Contact, Evidence, Signal, Touch

FIX = settings.fixtures_dir / "integrations"
NOW = "2026-10-08T12:00:00Z"


def fx(name: str) -> Any:
    return json.loads((FIX / name).read_text())


class Recorder:
    """httpx.MockTransport handler: route by (method, path regex); records every request."""

    def __init__(self) -> None:
        self.routes: list[tuple[str, re.Pattern[str], Callable[[httpx.Request], httpx.Response]]] = []
        self.requests: list[httpx.Request] = []

    def add(self, method: str, pattern: str, resp: Any, status: int = 200) -> None:
        def fn(req: httpx.Request) -> httpx.Response:
            body = resp(req) if callable(resp) else resp
            if isinstance(body, httpx.Response):
                return body
            return httpx.Response(status, json=body) if not isinstance(body, str) else httpx.Response(status, text=body)
        self.routes.append((method.upper(), re.compile(pattern), fn))

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        for m, pat, fn in self.routes:
            if req.method == m and pat.search(req.url.path):
                return fn(req)
        return httpx.Response(404, json={"error": f"no mock route for {req.method} {req.url.path}"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    def sent(self, method: str, pattern: str) -> list[dict[str, Any]]:
        return [json.loads(r.content or b"{}") for r in self.requests if r.method == method.upper() and re.search(pattern, r.url.path)]


@pytest.fixture()
def tmp_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> store_mod.Store:
    s = store_mod.Store(tmp_path / "t.sqlite")
    monkeypatch.setattr(store_mod, "_store", s)
    return s


@pytest.fixture()
def no_write(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARA_CRM_WRITE", raising=False)


# ============================================================================ HTTP plumbing

def test_http_client_retries_429_and_caches_nothing_when_disabled() -> None:
    rec = Recorder()
    calls = {"n": 0}

    def flaky(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "3"}, json={"errorType": "RATE_LIMIT"})
        return httpx.Response(200, json={"ok": True})
    rec.add("GET", r"/x", flaky)
    slept: list[float] = []
    c = HttpClient("t", "https://example.test", transport=rec.transport(), cache=False, sleep=slept.append)
    assert c.get("/x", cache_ns=None) == {"ok": True}
    assert slept == [3.0] and calls["n"] == 2
    rec.add("GET", r"/boom", httpx.Response(400, json={"message": "bad"}))
    with pytest.raises(HttpError) as ei:
        c.get("/boom", cache_ns=None)
    assert ei.value.status == 400


# ============================================================================ HubSpot

def _hubspot(rec: Recorder, **kw: Any):
    from ara.adapters.hubspot import HubSpotCRM
    hs = HubSpotCRM(token="pat-test", transport=rec.transport(), cache=False, now=NOW, **kw)
    return hs


def _hubspot_routes(rec: Recorder) -> None:
    owners = fx("hubspot_owners.json")
    rec.add("GET", r"/crm/v3/properties/contacts", fx("hubspot_properties_contacts.json"))
    rec.add("GET", r"/crm/v3/properties/(companies|deals)", {"results": []})
    rec.add("GET", r"/crm/v3/owners/(\d+)$", lambda r: owners.get(r.url.path.rsplit("/", 1)[-1], {"id": "?"}))
    rec.add("GET", r"/crm/v3/owners$", {"results": [owners["101"]]})

    def contact_search(req: httpx.Request) -> Any:
        body = json.loads(req.content)
        flt = json.dumps(body["filterGroups"])
        if "cgumbs" in flt or "cynthiagumbs" in flt:
            return fx("hubspot_contact_search_gumbs.json")
        if "associations.company" in flt:
            return {"total": 2, "results": [{"id": "601", "properties": {}}, {"id": "602", "properties": {}}]}
        if "plimaye" in flt or "parshuramlimaye" in flt or '"Parshuram"' in flt:
            return fx("hubspot_contact_search.json")
        return {"total": 0, "results": []}
    rec.add("POST", r"/crm/v3/objects/contacts/search", contact_search)
    rec.add("POST", r"/crm/v3/objects/companies/search", lambda r: fx("hubspot_company_search.json") if "ford.com" in r.content.decode() else {"total": 0, "results": []})

    def deal_search(req: httpx.Request) -> Any:
        if "hs_is_closed_won" in json.dumps(json.loads(req.content)["filterGroups"]):
            return fx("hubspot_closed_won_search.json")
        return fx("hubspot_deals_search.json")
    rec.add("POST", r"/crm/v3/objects/deals/search", deal_search)
    rec.add("GET", r"/crm/v3/lists/records/0-2/2001/memberships", fx("hubspot_list_memberships.json"))
    rec.add("GET", r"/crm/v3/lists/records/0-1/\d+/memberships", {"results": []})
    rec.add("GET", r"/crm/v3/lists/7$", fx("hubspot_list_7.json"))
    rec.add("GET", r"/automation/sequences/2026-09/enrollments/contact/", httpx.Response(403, json={"message": "scope"}))
    rec.add("GET", r"/automation/v4/sequences/enrollments/contact/", httpx.Response(404, json={}))
    rec.add("GET", r"/crm/v3/objects/companies/2001$", fx("hubspot_company_search.json")["results"][0])
    rec.add("GET", r"/crm/v3/objects/companies/2002$", fx("hubspot_company_2002.json"))
    rec.add("GET", r"/crm/v3/objects/deals/3003$", fx("hubspot_deal_3003.json"))
    rec.add("GET", r"/crm/v3/objects/contacts/501$", fx("hubspot_contact_search.json")["results"][0])
    rec.add("POST", r"/crm/v3/objects/tasks$", fx("hubspot_task_created.json"), 201)
    rec.add("POST", r"/crm/v3/objects/notes$", fx("hubspot_note_created.json"), 201)


def test_hubspot_contact_mapping_pure() -> None:
    from ara.adapters.hubspot import contact_status_from_hubspot
    rec = fx("hubspot_contact_search.json")["results"][0]
    cs = contact_status_from_hubspot(rec, owners={"101": "sam.patel@cognition.com"}, lists=[{"listId": 7, "name": "ABM Q4"}])
    assert cs.id == "501" and cs.name == "Parshuram Limaye" and cs.owner == "sam.patel@cognition.com"
    assert cs.do_not_contact is False and cs.last_touched_at == "2026-10-02T09:00:00Z" and cs.last_reply_at is None
    assert [s.sequence_name for s in cs.active_sequences] == ["Q4 DevEx Leaders"]
    assert cs.active_sequences[0].provider == "hubspot_sequences" and cs.active_sequences[0].enrolled_at == "2026-10-02T09:00:00Z"
    assert cs.marketing_campaigns[0]["name"] == "ABM Q4" and cs.linkedin_url.endswith("/in/parshuramlimaye")
    enr = [{"id": "e1", "sequenceId": "77", "sequenceName": "Exec outreach", "enrolledAt": 1790000000000, "enrolledByEmail": "mia@cognition.com"}]
    cs2 = contact_status_from_hubspot(rec, enrollments=enr)
    assert cs2.active_sequences[0].sequence_name == "Exec outreach" and cs2.active_sequences[0].owner_email == "mia@cognition.com"
    assert cs2.active_sequences[0].enrolled_at.startswith("2026-09-")
    gumbs = contact_status_from_hubspot(fx("hubspot_contact_search_gumbs.json")["results"][0])
    assert gumbs.do_not_contact is True and gumbs.dnc_reason == "UNSUBSCRIBED" and gumbs.active_sequences == []


def test_hubspot_account_mapping_pure() -> None:
    from ara.adapters.hubspot import account_status_from_hubspot, deal_view
    co = fx("hubspot_company_search.json")["results"][0]
    deals = fx("hubspot_deals_search.json")["results"]
    st = account_status_from_hubspot(co, deals, lists=[{"listId": 7, "name": "ABM Q4 legacy migration"}], owners={"102": "jordan.lee@cognition.com"},
                                     product_users=["601"], now=NOW)
    assert st.domain == "ford.com" and st.owner == "jordan.lee@cognition.com" and st.tier == 1 and st.named_account
    assert [o["name"] for o in st.open_opportunities] == ["Ford Platform Eng pilot"] and st.open_opportunities[0]["amount"] == 250000.0
    assert len(st.closed_lost_all) == 1 and st.closed_lost_recent == []  # lost 2025-11-30 is older than 90d at NOW
    assert st.abm_campaigns[0]["name"] == "ABM Q4 legacy migration" and st.product_users == 1
    v = deal_view(deals[1])
    assert v["is_closed"] and v["is_lost"] and v["loss_reason"] == "budget" and v["close_date"] == "2025-11-30"


def test_hubspot_client_reads(no_write: None) -> None:
    rec = Recorder()
    _hubspot_routes(rec)
    hs = _hubspot(rec)
    cs = hs.get_contact(email="plimaye@ford.com")
    assert cs and cs.owner == "sam.patel@cognition.com" and cs.active_sequences[0].sequence_name == "Q4 DevEx Leaders"
    body = rec.sent("POST", "/contacts/search")[0]
    assert body["filterGroups"][0]["filters"][0] == {"propertyName": "email", "operator": "EQ", "value": "plimaye@ford.com"}
    assert "hs_sequences_is_enrolled" in body["properties"] and "hs_email_optout" in body["properties"]
    assert hs.get_contact(linkedin_url="https://linkedin.com/in/CynthiaGumbs/").do_not_contact is True
    assert hs.get_contact(name="Nobody Here") is None
    st = hs.account_status("https://www.ford.com/")
    assert st.found and st.crm_id == "2001" and st.owner == "jordan.lee@cognition.com" and st.tier == 1
    assert [o["name"] for o in st.open_opportunities] == ["Ford Platform Eng pilot"] and st.open_opportunities[0]["owner"] == "jordan.lee@cognition.com"
    assert st.abm_campaigns[0]["name"] == "ABM Q4 legacy migration" and st.product_users == 2
    deal_body = rec.sent("POST", "/deals/search")[0]
    assert deal_body["filterGroups"][0]["filters"][0]["propertyName"] == "associations.company"
    assert hs.account_status("nope.example").found is False
    won = hs.closed_won_deals("2026-10-01")
    assert won and won[0]["domain"] == "acme-sample.com" and won[0]["is_won"]


def test_hubspot_writes_dry_run_then_live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder()
    _hubspot_routes(rec)
    hs = _hubspot(rec)
    hs.ledger = ProposalLedger("hubspot", tmp_path / "ledger.json")
    monkeypatch.setattr("ara.adapters.hubspot.snapshot", lambda *a, **k: tmp_path / "snap.json")
    monkeypatch.delenv("ARA_CRM_WRITE", raising=False)
    p = hs.propose_update("Task", "ford.com", "NextStep", None, "Deliver the scoped estimate", "Can you send a scoped estimate", "https://app.gong.io/call?id=1", NOW)
    assert isinstance(p, DryRunProposal) and p.dry_run and p.would_create["object"] == "tasks"
    assert p.would_create["properties"]["hs_task_subject"] == "ARA proposal: Task.NextStep" and p.would_create["target"] == ("companies", "2001")
    assert rec.sent("POST", "/objects/tasks") == []
    assert [x.id for x in hs.list_proposals("ford.com")] == [p.id]
    monkeypatch.setenv("ARA_CRM_WRITE", "1")
    p2 = hs.propose_update("Task", "ford.com", "NextStep", None, "Deliver the scoped estimate", "q", None, NOW)
    assert not isinstance(p2, DryRunProposal) and p2.status == "proposed"
    task = rec.sent("POST", "/objects/tasks")[0]
    assert task["associations"][0] == {"to": {"id": "2001"}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 192}]}
    assert task["properties"]["hs_task_status"] == "NOT_STARTED" and task["properties"]["hubspot_owner_id"] == "102"
    sig = Signal(id="s1", account_domain="ford.com", cls="modernization_program", claim="Java 8 to 17 upgrade", quote="moving from Java 8 to 17",
                 url="https://x", strength=4, confidence=0.8, evidence=[Evidence(source="web", tier=1)], quote_verified=True)
    assert hs.write_signal(sig) == "signal:9002"
    note = rec.sent("POST", "/objects/notes")[0]
    assert note["associations"][0]["types"][0]["associationTypeId"] == 190 and "modernization_program" in note["properties"]["hs_note_body"]
    t = Touch(contact_id="501", account_domain="ford.com", source="crm", kind="dnc", status="blocked", reason="opted out", detail={"email": "plimaye@ford.com", "rule_id": "dnc"})
    assert hs.write_touch(t).startswith("touch:")
    assert rec.sent("POST", "/objects/notes")[1]["associations"][0]["types"][0]["associationTypeId"] == 202


def test_hubspot_search_rate_limit_bucket() -> None:
    rec = Recorder()
    _hubspot_routes(rec)
    slept: list[float] = []
    hs = _hubspot(rec)
    hs.http._sleep = slept.append
    for _, lim in hs.http._path_limiters:
        lim._sleep = slept.append
    for _ in range(7):
        hs.search("contacts", [{"filters": [{"propertyName": "email", "operator": "EQ", "value": "x@y.z"}]}], ["email"], limit=1)
    assert slept and all(0 < s <= 1.02 for s in slept)  # the 5/s search bucket kicked in


# ============================================================================ Salesforce

def _sf_routes(rec: Recorder) -> None:
    def query(req: httpx.Request) -> Any:
        q = req.url.params.get("q", "")
        if "FROM ActionCadenceTracker" in q:
            return fx("salesforce_cadence_query.json")
        if "FROM CampaignMember" in q:
            return fx("salesforce_campaign_members_query.json")
        if "FROM Contact" in q and "Product_User__c = true" in q:
            return fx("salesforce_product_users_query.json")
        if "FROM Contact" in q:
            if "Nobody" in q or "nobody" in q:
                return {"totalSize": 0, "done": True, "records": []}
            return fx("salesforce_contact_query.json")
        if "FROM Account" in q:
            return fx("salesforce_account_query.json") if "ford.com" in q else {"totalSize": 0, "done": True, "records": []}
        if "FROM Opportunity" in q and "IsWon = true" in q:
            return fx("salesforce_closed_won_query.json")
        if "FROM Opportunity" in q:
            return fx("salesforce_opps_query.json")
        if "FROM Task" in q:
            return {"totalSize": 0, "done": True, "records": []}
        return {"totalSize": 0, "done": True, "records": []}
    rec.add("GET", r"/services/data/v68\.0/query$", query)
    rec.add("GET", r"/services/data/v68\.0/query/01gD", fx("salesforce_query_page2.json"))
    rec.add("GET", r"/sobjects/ARA_Signal__c/describe", httpx.Response(404, json=[{"errorCode": "NOT_FOUND"}]))
    rec.add("GET", r"/sobjects/Account/001Hs00000Ford01$", fx("salesforce_account_record.json"))
    rec.add("POST", r"/sobjects/Task/$", fx("salesforce_task_created.json"), 201)
    rec.add("GET", r"/limits$", {"DailyApiRequests": {"Max": 100000, "Remaining": 99990}})


def _sf(rec: Recorder):
    from ara.adapters.salesforce import SalesforceCRM
    return SalesforceCRM("https://cognition.my.salesforce.com", "00D-token", transport=rec.transport(), cache=False, now=NOW)


def test_salesforce_mapping_pure() -> None:
    from ara.adapters.salesforce import (
        account_status_from_salesforce,
        cadence_state,
        contact_status_from_salesforce,
        soql_str,
    )
    c = fx("salesforce_contact_query.json")["records"][0]
    cs = contact_status_from_salesforce(c, fx("salesforce_cadence_query.json")["records"], fx("salesforce_campaign_members_query.json")["records"])
    assert cs.owner == "sam.patel@cognition.com" and cs.linkedin_url.endswith("parshuramlimaye") and cs.last_touched_at == "2026-10-02"
    assert cs.active_sequences[0].provider == "salesforce_cadence" and cs.active_sequences[0].state == "active"
    assert cs.active_sequences[0].sequence_name == "Q4 DevEx Leaders" and cs.marketing_campaigns[0]["theme"] is None
    assert cadence_state("Running") == "active" and cadence_state("Paused") == "paused" and cadence_state("Complete") == "finished"
    assert soql_str("O'Brien") == "'O\\'Brien'"
    st = account_status_from_salesforce(fx("salesforce_account_query.json")["records"][0], fx("salesforce_opps_query.json")["records"],
                                        fx("salesforce_campaign_members_query.json")["records"], fx("salesforce_product_users_query.json")["records"], now=NOW)
    assert st.domain == "ford.com" and st.tier == 1 and st.named_account and st.owner == "jordan.lee@cognition.com"
    assert [o["name"] for o in st.open_opportunities] == ["Ford Platform Eng pilot"] and st.closed_lost_all[0]["loss_reason"] == "budget"
    assert st.abm_campaigns[0]["name"] == "ABM Q4 legacy migration" and st.product_users == 2


def test_salesforce_client_reads_and_paging(no_write: None) -> None:
    rec = Recorder()
    _sf_routes(rec)
    sf = _sf(rec)
    cs = sf.get_contact(email="PLimaye@ford.com")
    assert cs and cs.id == "003Hs00000Limaye1" and cs.active_sequences[0].sequence_name == "Q4 DevEx Leaders"
    q = rec.requests[0].url.params["q"]
    assert q.startswith("SELECT Id, Name") and "FROM Contact WHERE Email = 'plimaye@ford.com'" in q
    assert rec.requests[0].headers["authorization"] == "Bearer 00D-token"
    assert sf.get_contact(linkedin_url="https://www.linkedin.com/in/parshuramlimaye").name == "Parshuram Limaye"
    assert sf.get_contact(name="Nobody Here") is None
    st = sf.account_status("ford.com")
    assert st.found and st.crm_id == "001Hs00000Ford01" and st.product_users == 2 and st.abm_campaigns[0]["type"] == "ABM"
    assert sf.account_status("nope.example").found is False
    # nextRecordsUrl paging
    rec.add("GET", r"/services/data/v68\.0/query$", fx("salesforce_query_page1.json"))
    rec.routes.insert(0, rec.routes.pop())
    rows = sf.query("SELECT Id FROM Task")
    assert [r["Id"] for r in rows] == ["00T1", "00T2"]
    rec.routes.pop(0)
    won = sf.closed_won_deals("2026-10-01")
    assert won and won[0]["domain"] == "acme-sample.com"


def test_salesforce_invalid_field_is_dropped_and_retried() -> None:
    rec = Recorder()
    seen: list[str] = []

    def query(req: httpx.Request) -> Any:
        q = req.url.params.get("q", "")
        seen.append(q)
        if "LinkedIn_URL__c" in q:
            return httpx.Response(400, json=[{"message": "\nSELECT ... LinkedIn_URL__c ...\nERROR at Row:1:Column:50\nNo such column 'LinkedIn_URL__c' on entity 'Contact'.", "errorCode": "INVALID_FIELD"}])
        if "FROM Contact" in q:
            return fx("salesforce_contact_query.json")
        return {"totalSize": 0, "done": True, "records": []}
    rec.add("GET", r"/query$", query)
    sf = _sf(rec)
    cs = sf.get_contact(email="plimaye@ford.com")
    assert cs is not None and "LinkedIn_URL__c" in sf._bad_fields
    assert any("LinkedIn_URL__c" in q for q in seen) and "LinkedIn_URL__c" not in seen[-1]


def test_salesforce_write_guardrails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder()
    _sf_routes(rec)
    sf = _sf(rec)
    sf.ledger = ProposalLedger("salesforce", tmp_path / "ledger.json")
    snaps: list[tuple[str, str]] = []
    monkeypatch.setattr("ara.adapters.salesforce.snapshot", lambda provider, entity, eid, rec_, out_dir=None: snaps.append((entity, eid)) or tmp_path / "s.json")
    monkeypatch.delenv("ARA_CRM_WRITE", raising=False)
    p = sf.propose_update("Task", "ford.com", "NextStep", None, "Deliver the scoped estimate", "quote", "https://f/1", NOW)
    assert isinstance(p, DryRunProposal) and p.dry_run and p.would_create["body"]["WhatId"] == "001Hs00000Ford01"
    assert snaps == [("Account", "001Hs00000Ford01")] and rec.sent("POST", "/sobjects/Task/") == []
    assert sf.list_proposals("ford.com")[0].id == p.id
    monkeypatch.setenv("ARA_CRM_WRITE", "1")
    p2 = sf.propose_update("Contact", "003Hs00000Limaye1", "Title", "SVP", "SVP Cloud Transformation", "q", None, NOW)
    assert not isinstance(p2, DryRunProposal)
    task = rec.sent("POST", "/sobjects/Task/")[0]
    assert task["WhoId"] == "003Hs00000Limaye1" and task["Subject"] == "ARA proposal: Contact.Title" and task["Status"] == "Not Started"
    sig = Signal(id="s1", account_domain="ford.com", cls="modernization_program", claim="Java upgrade", quote="q", url="https://x", strength=4,
                 confidence=0.8, evidence=[Evidence(source="web", tier=1)], quote_verified=True)
    ref = sf.write_signal(sig)
    assert ref.startswith("signal:Task:") and sf.has_object("ARA_Signal__c") is False
    assert rec.sent("POST", "/sobjects/Task/")[1]["WhatId"] == "001Hs00000Ford01"
    assert sf.status()["ok"]


# ============================================================================ Gong

def _gong_routes(rec: Recorder, paged: bool = False) -> None:
    if paged:
        rec.add("GET", r"/v2/calls$", lambda r: fx("gong_calls_page2.json") if r.url.params.get("cursor") else fx("gong_calls_page1.json"))
    else:
        rec.add("GET", r"/v2/calls$", fx("gong_calls.json"))
    rec.add("POST", r"/v2/calls/extensive$", fx("gong_calls_extensive.json"))
    rec.add("POST", r"/v2/calls/transcript$", fx("gong_transcript.json"))
    rec.add("GET", r"/v2/users$", {"requestId": "u", "records": {"totalRecords": 12, "currentPageSize": 12, "currentPageNumber": 0}, "users": []})


def test_gong_mapping_pure() -> None:
    from ara.adapters.gong import call_domains, gong_call_to_interaction
    call = fx("gong_calls_extensive.json")["calls"][0]
    assert call_domains(call) == {"ford.com"}
    it, utts = gong_call_to_interaction(call, fx("gong_transcript.json")["callTranscripts"][0]["transcript"], Account(domain="ford.com"))
    assert it.id == "gong:7782342274025937895" and it.source == "gong" and it.kind == "call" and it.url.startswith("https://app.gong.io/call")
    assert it.rep_id == "jordan.lee@cognition.com" and it.at == "2026-10-02T16:01:40Z" and len(it.participants) == 3
    assert [u.speaker_side for u in utts] == ["rep", "prospect", "prospect", "prospect"]
    assert utts[1].speaker == "Kishore Sayee" and utts[1].t_seconds == 50.0 and "Java 8 to 17" in utts[1].text
    assert utts[0].id == "gong:7782342274025937895#u000"
    assert it.extracted["_gong"]["brief"].startswith("Discovery call")


def test_gong_client_and_pagination() -> None:
    from ara.adapters.gong import GongClient
    rec = Recorder()
    _gong_routes(rec)
    g = GongClient("AK", "SECRET", transport=rec.transport(), cache=False)
    calls = g.list_calls("2026-10-01T00:00:00Z", "2026-10-08T00:00:00Z")
    assert len(calls) == 2
    r0 = rec.requests[0]
    assert r0.headers["authorization"].startswith("Basic ") and base64.b64decode(r0.headers["authorization"][6:]).decode() == "AK:SECRET"
    assert r0.url.params["fromDateTime"] == "2026-10-01T00:00:00Z"
    pairs = g.interactions_for_account(Account(domain="ford.com"), "2026-10-01T00:00:00Z")
    assert len(pairs) == 1 and len(pairs[0][1]) == 4
    ext = rec.sent("POST", "/v2/calls/extensive")[0]
    assert ext["filter"]["callIds"] == ["7782342274025937895", "7782342274025937896"] and ext["contentSelector"]["exposedFields"]["parties"] is True
    assert rec.sent("POST", "/v2/calls/transcript")[0] == {"filter": {"callIds": ["7782342274025937895"]}}
    assert g.calls_for_account("acme-sample.com", "2026-10-01T00:00:00Z") == []
    assert g.status()["ok"]
    rec2 = Recorder()
    _gong_routes(rec2, paged=True)
    g2 = GongClient("AK", "SECRET", transport=rec2.transport(), cache=False)
    assert [c["id"] for c in g2.list_calls("2026-10-01T00:00:00Z")] == ["1", "2"]
    assert rec2.requests[1].url.params["cursor"] == "eyJhbGciOiJIUzI1NiJ9"


def test_call_source_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    from ara.adapters import calls as calls_mod
    for k in ("ARA_CALLS", "ARA_CALLS_FIXTURES", "GONG_ACCESS_KEY", "GONG_ACCESS_KEY_SECRET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(calls_mod, "settings", SimpleNamespace(fathom_api_key=None))
    assert calls_mod.call_source_name() == "fixtures"
    monkeypatch.setattr(calls_mod, "settings", SimpleNamespace(fathom_api_key="fk"))
    assert calls_mod.call_source_name() == "fathom"
    monkeypatch.setenv("GONG_ACCESS_KEY", "a")
    monkeypatch.setenv("GONG_ACCESS_KEY_SECRET", "b")
    assert calls_mod.call_source_name() == "gong" and calls_mod.get_call_source().name == "gong"
    monkeypatch.setenv("ARA_CALLS", "fathom")
    assert calls_mod.call_source_name() == "fathom"
    assert calls_mod.call_source_name(prefer_fixtures=True) == "fixtures"
    monkeypatch.setenv("ARA_CALLS", "fixtures")
    assert calls_mod.get_call_source().name == "fixtures"


def test_ingest_through_source_keeps_fixture_behaviour(tmp_store: store_mod.Store) -> None:
    from ara.conversations.ingest import ingest_account_calls
    its = ingest_account_calls(Account(domain="ford.com", name="Ford Motor Company"), tmp_store, prefer_fixtures=True)
    assert len(its) == 1 and its[0].id == "fathom:918273645" and len(tmp_store.utterances(its[0].id)) >= 40


# ============================================================================ Outreach / Salesloft / touches

def test_outreach_mapping_and_client() -> None:
    from ara.adapters.outreach import OutreachSequencer, sequence_states_to_enrollments
    rows = sequence_states_to_enrollments(fx("outreach_sequence_states.json"))
    assert len(rows) == 1 and rows[0].provider == "outreach" and rows[0].sequence_name == "Q4 DevEx Leaders"
    assert rows[0].state == "active" and rows[0].owner_email == "sam.patel@cognition.com" and rows[0].enrolled_at == "2026-10-02T09:00:00.000Z"
    rec = Recorder()
    rec.add("GET", r"/api/v2/prospects$", fx("outreach_prospects.json"))
    rec.add("GET", r"/api/v2/sequenceStates$", fx("outreach_sequence_states.json"))
    o = OutreachSequencer("tok", transport=rec.transport(), cache=False)
    seqs = o.active_sequences("plimaye@ford.com")
    assert [s.sequence_id for s in seqs] == ["41"]
    assert rec.requests[0].url.params["filter[emails]"] == "plimaye@ford.com" and rec.requests[0].headers["authorization"] == "Bearer tok"
    assert rec.requests[1].url.params["filter[prospect][id]"] == "778" and rec.requests[1].url.params["include"] == "sequence,mailbox"
    assert o.active_sequences(None) == []


def test_salesloft_mapping_and_client() -> None:
    from ara.adapters.salesloft import SalesloftSequencer, memberships_to_enrollments
    rows = memberships_to_enrollments(fx("salesloft_cadence_memberships.json")["data"], {"320": {"name": "Q4 DevEx Leaders"}}, {"77": {"email": "sam.patel@cognition.com"}})
    assert len(rows) == 1 and rows[0].provider == "salesloft" and rows[0].state == "active" and rows[0].sequence_name == "Q4 DevEx Leaders"
    assert rows[0].owner_email == "sam.patel@cognition.com"
    rec = Recorder()
    rec.add("GET", r"/v2/people\.json$", fx("salesloft_people.json"))
    rec.add("GET", r"/v2/cadence_memberships\.json$", fx("salesloft_cadence_memberships.json"))
    rec.add("GET", r"/v2/cadences/320\.json$", fx("salesloft_cadence_320.json"))
    rec.add("GET", r"/v2/cadences/300\.json$", {"data": {"id": 300, "name": "Summer nurture"}})
    rec.add("GET", r"/v2/users/77\.json$", fx("salesloft_user_77.json"))
    rec.add("GET", r"/v2/me\.json$", fx("salesloft_me.json"))
    s = SalesloftSequencer("key", transport=rec.transport(), cache=False)
    seqs = s.active_sequences("plimaye@ford.com")
    assert [x.sequence_id for x in seqs] == ["320"] and seqs[0].owner_email == "sam.patel@cognition.com"
    assert rec.requests[0].url.params["email_addresses[]"] == "plimaye@ford.com" and rec.requests[1].url.params["person_id"] == "40001"
    assert s.status()["ok"]


class StubSequencer:
    provider = "outreach"

    def __init__(self, email: str) -> None:
        self.email = email
        self.calls: list[str] = []

    def active_sequences(self, email: str | None) -> list[SequenceEnrollment]:
        self.calls.append(email or "")
        if email == self.email:
            return [SequenceEnrollment(provider="outreach", sequence_id="41", sequence_name="Q4 DevEx Leaders", state="active",
                                       owner_email="sam.patel@cognition.com", enrolled_at="2026-10-02T09:00:00Z", last_step_at="2026-10-06T09:00:00Z")]
        return []


def test_touches_merge_sequencers(tmp_path: Path, tmp_store: store_mod.Store) -> None:
    from ara.researchers.touches import check_touches, touch_map
    crm = FakeSalesforce(settings.fixtures_dir / "crm", now=NOW)
    acme = Account(domain="acme-sample.com")
    pat = Contact(id="pat", account_domain="acme-sample.com", name="Pat Doe", email="pat@acme-sample.com")
    base = check_touches(acme, [pat], "r1", "jordan.lee", crm, store=tmp_store, now=NOW, persist=False, sequencers=[])
    assert touch_map(base)["pat"]["status"] == "clear"
    sq = StubSequencer("pat@acme-sample.com")
    rows = check_touches(acme, [pat], "r1", "jordan.lee", crm, store=tmp_store, now=NOW, persist=False, sequencers=[sq])
    m = touch_map(rows)
    assert m["pat"]["status"] == "suppressed" and "sam.patel@cognition.com" in m["pat"]["reason"] and "Q4 DevEx Leaders" in m["pat"]["reason"]
    assert sq.calls == ["pat@acme-sample.com"]
    row = next(t for t in rows if t.kind == "sequence_enrollment")
    assert row.detail["provider"] == "outreach"


# ============================================================================ Slack

def test_slack_post_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    from ara.adapters import slack
    for k in ("SLACK_BOT_TOKEN", "SLACK_CHANNEL_ID", "SLACK_WEBHOOK_URL"):
        monkeypatch.delenv(k, raising=False)
    res = slack.post("hello")
    assert res["ok"] is False and res["skipped"] == "slack not configured"
    rec = Recorder()
    rec.add("POST", r"/api/chat\.postMessage$", fx("slack_ok.json"))
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C0123456789")
    text, blocks = slack.next_step_blocks({"step": {"action": "Deliver the scoped estimate", "their_deadline": "2026-10-09"}, "evidence": [{"speaker": "Kishore", "quote": "send a scoped estimate"}]}, "ford.com")
    res = slack.post(text, blocks, transport=rec.transport())
    assert res["ok"] and res["ts"] == "1791500000.000100"
    sent = rec.sent("POST", "chat.postMessage")[0]
    assert sent["channel"] == "C0123456789" and sent["blocks"][0]["type"] == "section" and "scoped estimate" in sent["text"]
    assert rec.requests[0].headers["authorization"] == "Bearer xoxb-test"
    monkeypatch.delenv("SLACK_BOT_TOKEN")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T000/B000/XXXX")
    rec2 = Recorder()
    rec2.add("POST", r"/services/T000/B000/XXXX$", "ok")
    res = slack.post("hi", transport=rec2.transport())
    assert res["ok"] and res["via"] == "webhook" and json.loads(rec2.requests[0].content)["text"] == "hi"
    t, b = slack.digest_blocks("jordan.lee", [{"domain": "ford.com", "items": ["1 new call(s)"]}], NOW)
    assert "ford.com" in t and b[0]["type"] == "section"


def test_slack_post_uses_transport_for_bot_token(monkeypatch: pytest.MonkeyPatch) -> None:
    from ara.adapters import slack
    rec = Recorder()
    rec.add("POST", r"/api/chat\.postMessage$", {"ok": False, "error": "channel_not_found"})
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")
    monkeypatch.setenv("SLACK_CHANNEL_ID", "C0")
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    res = slack.post("x", transport=rec.transport())
    assert res == {"ok": False, "error": "channel_not_found"}


# ============================================================================ Webhooks

@pytest.fixture()
def wh_client(tmp_store: store_mod.Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    import ara.webhooks as wh
    monkeypatch.setenv("ARA_WEBHOOK_TOKEN", "secret-token")
    for k in ("HUBSPOT_ACCESS_TOKEN", "GONG_ACCESS_KEY", "GONG_ACCESS_KEY_SECRET", "SLACK_BOT_TOKEN", "SLACK_WEBHOOK_URL", "FATHOM_WEBHOOK_SECRET",
              "HUBSPOT_CLIENT_SECRET", "ARA_CRM", "OUTREACH_TOKEN", "SALESLOFT_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    ctx = tmp_path / "context"
    ctx.mkdir()
    (ctx / "customers.yaml").write_text("version: 1\ncustomers:\n  - slug: nubank\n    name: Nubank\n    domain: nubank.com.br\n")
    monkeypatch.setattr(wh, "settings", SimpleNamespace(context_dir=ctx, offline=True, fathom_api_key=None, crustdata_api_key=None, has=lambda k: False))
    monkeypatch.setattr(wh, "_spawn_build_customer", lambda cust: False)
    extracted = json.loads((settings.fixtures_dir / "calls" / "ford_discovery_2026-10-02.extracted.json").read_text())

    def fake_extract(it, utts, store, run_id):
        return extracted if it.id == "fathom:918273645" and utts else {}
    monkeypatch.setattr(wh, "extract_if_possible", fake_extract)
    from ara.api import app
    return TestClient(app)


def test_webhook_auth_and_health(wh_client: TestClient) -> None:
    assert wh_client.get("/webhooks/health").status_code == 401
    r = wh_client.get("/webhooks/health", headers={"X-ARA-Token": "secret-token"})
    assert r.status_code == 200 and r.json()["crm"] == "fake" and r.json()["webhook_token"] is True and r.json()["gong"] is False
    assert wh_client.post("/webhooks/fathom", json={}, headers={"X-ARA-Token": "wrong"}).status_code == 401


def test_webhook_fathom_runs_the_loop(wh_client: TestClient, tmp_store: store_mod.Store) -> None:
    H = {"X-ARA-Token": "secret-token"}
    r = wh_client.post("/webhooks/fathom", json=fx("fathom_webhook.json"), headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] and body["domain"] == "ford.com" and body["interaction_id"] == "fathom:918273645" and body["utterances"] >= 40
    assert body["extracted"] is True and body["next_step"]["rule"] == "deliver_artifact"
    assert body["crm_task"]["field"] == "NextStep" and body["crm_task"]["status"] == "proposed"
    assert body["slack"]["skipped"] == "slack not configured"
    its = tmp_store.interactions("ford.com")
    assert len(its) == 1 and its[0].extracted.get("asks")
    assert tmp_store.get_account("ford.com") is not None
    assert wh_client.post("/webhooks/fathom", json={"recording_id": 1, "calendar_invitees": [{"email": "a@cognition.com", "is_external": False}]}, headers=H).json()["skipped"]


def test_fathom_signature_roundtrip() -> None:
    from ara.webhooks import verify_fathom_signature
    raw = b"0123456789abcdef0123456789abcdef"
    secret = "whsec_" + base64.b64encode(raw).decode()
    body = b'{"recording_id": 1}'
    sig = base64.b64encode(hmac.new(raw, b"msg_1.1791500000." + body, hashlib.sha256).digest()).decode()
    assert verify_fathom_signature(secret, "msg_1", "1791500000", body, f"v1,{sig}", now=1791500010)
    assert not verify_fathom_signature(secret, "msg_1", "1791500000", body, f"v1,{sig}", now=1791509999)  # stale
    assert not verify_fathom_signature(secret, "msg_1", "1791500000", body + b" ", f"v1,{sig}", now=1791500010)


def test_webhook_fathom_rejects_bad_signature(wh_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FATHOM_WEBHOOK_SECRET", "whsec_" + base64.b64encode(b"k" * 32).decode())
    r = wh_client.post("/webhooks/fathom", json=fx("fathom_webhook.json"), headers={"X-ARA-Token": "secret-token", "webhook-id": "m", "webhook-timestamp": "1", "webhook-signature": "v1,AAAA"})
    assert r.status_code == 401


def test_webhook_gong_without_keys(wh_client: TestClient, tmp_store: store_mod.Store) -> None:
    H = {"X-ARA-Token": "secret-token"}
    payload = fx("gong_webhook.json")
    r = wh_client.post("/webhooks/gong", json=payload, headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] and body["domain"] == "ford.com" and body["interaction_id"] == "gong:7782342274025937895" and body["utterances"] == 0
    assert "no transcript" in body["note"] and body["next_step"] is None
    assert tmp_store.interactions("ford.com")[0].source == "gong"
    assert wh_client.post("/webhooks/gong", json={**payload, "isTest": True}, headers=H).json()["test"] is True
    assert wh_client.post("/webhooks/gong", json={"callData": {"metaData": {}}}, headers=H).status_code == 400


def test_webhook_hubspot_closed_won_and_touch_refresh(wh_client: TestClient, tmp_path: Path, tmp_store: store_mod.Store) -> None:
    import yaml
    H = {"X-ARA-Token": "secret-token"}
    r = wh_client.post("/webhooks/hubspot", json=fx("hubspot_webhook_events.json"), headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["processed"] == 3
    won, touch, other = body["results"]
    assert won["domain"] == "acme-sample.com" and won["customer"]["slug"] == "acmesample" and won["customer"]["existing"] is False
    assert won["customer_graph_started"] is False
    data = yaml.safe_load((tmp_path / "context" / "customers.yaml").read_text())
    assert [c["domain"] for c in data["customers"]] == ["nubank.com.br", "acme-sample.com"]
    assert data["customers"][1]["date_basis"].startswith("CRM closed-won") and data["customers"][1]["source_url"] == "hubspot://deal/3003"
    assert touch["domain"] == "ford.com" and touch["touches"] >= 1 and "__account__" in touch["map"]
    assert other["ignored"] is True
    again = wh_client.post("/webhooks/hubspot", json=[fx("hubspot_webhook_events.json")[0]], headers=H).json()
    assert again["results"][0]["customer"]["existing"] is True
    r = wh_client.post("/webhooks/crm/closed-won", json={"domain": "beta-sample.io", "name": "Beta Sample", "closed_at": "2026-10-07", "industry": "fintech"}, headers=H)
    assert r.status_code == 200 and r.json()["customer"]["industry"] == "fintech" and r.json()["customer"]["conversion_date_proxy"] == "2026-10-07"
    assert wh_client.post("/webhooks/crm/closed-won", json={"name": "x"}, headers=H).status_code == 400
    no_domain = wh_client.post("/webhooks/hubspot", json=[{"subscriptionType": "deal.propertyChange", "propertyName": "dealstage", "propertyValue": "closedwon", "objectId": 1}], headers=H).json()
    assert "skipped" in no_domain["results"][0]


def test_hubspot_v3_signature() -> None:
    from ara.webhooks import verify_hubspot_v3
    secret, body, ts = "client-secret", b'[{"objectId": 1}]', "1791500000000"
    uri = "https://ara.example.com/webhooks/hubspot?token=a%3Ab"
    expected = base64.b64encode(hmac.new(secret.encode(), b"POST" + b"https://ara.example.com/webhooks/hubspot?token=a:b" + body + ts.encode(), hashlib.sha256).digest()).decode()
    assert verify_hubspot_v3(secret, "post", uri, body, ts, expected, now_ms=1791500001000)
    assert not verify_hubspot_v3(secret, "POST", uri, body, ts, expected, now_ms=1791500001000 + 6 * 60 * 1000)
    assert not verify_hubspot_v3("other", "POST", uri, body, ts, expected, now_ms=1791500001000)


def test_webhook_hubspot_rejects_bad_signature(wh_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HUBSPOT_CLIENT_SECRET", "s")
    r = wh_client.post("/webhooks/hubspot", json=[], headers={"X-ARA-Token": "secret-token", "X-HubSpot-Signature-v3": "nope", "X-HubSpot-Request-Timestamp": "1"})
    assert r.status_code == 401


# ============================================================================ CRM selection and CLI

def test_crm_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    from ara.adapters import crm as crm_mod
    for k in ("ARA_CRM", "HUBSPOT_ACCESS_TOKEN", "SALESFORCE_INSTANCE_URL", "SALESFORCE_ACCESS_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    assert crm_mod.crm_name() == "fake"
    monkeypatch.setenv("ARA_CRM", "hubspot")
    assert crm_mod.crm_name() == "fake"  # no token -> fake with a warning
    monkeypatch.setenv("HUBSPOT_ACCESS_TOKEN", "pat")
    assert crm_mod.crm_name() == "hubspot"
    monkeypatch.setenv("ARA_CRM", "salesforce")
    assert crm_mod.crm_name() == "fake"
    monkeypatch.setenv("SALESFORCE_INSTANCE_URL", "https://x.my.salesforce.com")
    monkeypatch.setenv("SALESFORCE_ACCESS_TOKEN", "t")
    assert crm_mod.crm_name() == "salesforce"
    monkeypatch.setattr(crm_mod, "_crm", None)
    monkeypatch.setenv("ARA_CRM", "fake")
    assert isinstance(crm_mod.get_crm(), FakeSalesforce)
    monkeypatch.setattr(crm_mod, "_crm", None)


def test_cli_sync_status_and_digest(tmp_store: store_mod.Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from ara.cli_sync import digest_changes, sync_app
    for k in ("HUBSPOT_ACCESS_TOKEN", "SALESFORCE_INSTANCE_URL", "GONG_ACCESS_KEY", "OUTREACH_TOKEN", "SALESLOFT_API_KEY", "SLACK_BOT_TOKEN", "SLACK_WEBHOOK_URL", "ARA_WEBHOOK_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    import ara.cli_sync as cs
    monkeypatch.setattr(cs, "settings", SimpleNamespace(fathom_api_key=None, offline=False, out_dir=tmp_path))
    res = CliRunner().invoke(sync_app, ["status"])
    assert res.exit_code == 0, res.output
    assert "hubspot" in res.output and "webhook token: NOT set" in res.output
    from ara.schemas import Interaction, RunSummary, now_iso
    tmp_store.put_run(RunSummary(run_id="r9", account_domain="ford.com", mode="full", rep_id="jordan.lee", started_at=now_iso(), stage="done"))
    tmp_store.put_interaction(Interaction(id="gong:1", account_domain="ford.com", kind="call", source="gong", at=now_iso(), title="Ford sync"), [])
    changes, _since = digest_changes("jordan.lee", "2026-01-01T00:00:00+00:00", tmp_store)
    assert changes and changes[0]["domain"] == "ford.com" and any("new call" in i for i in changes[0]["items"])
    res = CliRunner().invoke(sync_app, ["digest", "--rep", "jordan.lee", "--since", "2026-01-01T00:00:00+00:00", "--no-slack"])
    assert res.exit_code == 0, res.output
    assert "ford.com" in res.output and (tmp_path / "digests" / "jordan.lee.json").exists()
