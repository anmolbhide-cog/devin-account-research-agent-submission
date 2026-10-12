"""Offline tests for the break-in plan (ara/breakin): prior touches from the fake CRM and from HubSpot (mocked HTTP,
read-only), the next-step and steps rule tables, route choice through the rep's network, the exact response shape,
the cache, the voice pass bookkeeping, and the API routes. No network, no model calls."""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

import ara.breakin.plan as bp
from ara.adapters.crm import FakeSalesforce
from ara.adapters.hubspot import HubSpotCRM, engagement_touch
from ara.network.connections import Connection, NetworkMap
from ara.schemas import Contact

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 10, 10)
NOW = datetime(2026, 10, 10, 12, tzinfo=timezone.utc)

TOP_KEYS = {"domain", "account", "rep", "generated_at", "summary", "why_now", "targets", "steps", "hubspot", "stack", "people", "mentions", "ins"}
TARGET_KEYS = {"contact_id", "name", "title", "role", "linkedin", "email", "photo", "evidence", "route", "prior_touches", "last_touch_days",
               "next_step", "drafts", "followers"}
ROUTE_KEYS = {"type", "via_name", "via_title", "via_company", "via_linkedin", "relationship", "strength", "ask", "through_rep"}
TOUCH_KEYS = {"date", "channel", "direction", "subject", "summary", "owner", "source", "url"}


# ---------------------------------------------------------------------------------------------------------------
# fake CRM touches
# ---------------------------------------------------------------------------------------------------------------
def test_fake_touches_lookup_order_and_shape() -> None:
    crm = FakeSalesforce(ROOT / "fixtures" / "crm")
    # the sample's email differs from the CRM's, so the LinkedIn URL is what matches
    st, touches = crm.contact_touches(email="plimaye1@ford.com", linkedin_url="https://www.linkedin.com/in/parshuramlimaye/", name="Parshuram Limaye")
    assert st is not None and st.raw["matched_by"] == "linkedin"
    assert [t["channel"] for t in touches] == ["email", "sequence", "meeting", "email", "email"]
    assert touches[0]["date"] >= touches[-1]["date"]
    assert all(TOUCH_KEYS <= set(t) for t in touches) and {t["source"] for t in touches} == {"fake"}
    assert touches[3]["direction"] == "in" and touches[2]["direction"] is None
    st2, t2 = crm.contact_touches(email="ksayee@ford.com")
    assert st2 is not None and st2.raw["matched_by"] == "email" and len(t2) == 4
    st3, _ = crm.contact_touches(name="Kishore Sayee", company="Ford Motor Company")
    assert st3 is not None and st3.raw["matched_by"] == "name_company"
    assert crm.contact_touches(email="nobody@example.com", name="No Body") == (None, [])


# ---------------------------------------------------------------------------------------------------------------
# HubSpot (mocked HTTP)
# ---------------------------------------------------------------------------------------------------------------
class Recorder:
    def __init__(self) -> None:
        self.routes: list[tuple[str, re.Pattern[str], Callable[[httpx.Request], Any]]] = []
        self.requests: list[httpx.Request] = []

    def add(self, method: str, pattern: str, resp: Any, status: int = 200) -> None:
        def fn(req: httpx.Request) -> httpx.Response:
            body = resp(req) if callable(resp) else resp
            return body if isinstance(body, httpx.Response) else httpx.Response(status, json=body)
        self.routes.append((method, re.compile(pattern), fn))

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        for m, pat, fn in self.routes:
            if req.method == m and pat.search(req.url.path):
                return fn(req)
        return httpx.Response(404, json={"message": "not found"})


CONTACT = {"id": "501", "properties": {"email": "dan@ford.com", "firstname": "Dan", "lastname": "Ito", "hubspot_owner_id": "11",
                                       "hs_linkedin_url": "https://www.linkedin.com/in/danito", "hs_sequences_is_enrolled": "true",
                                       "hs_latest_sequence_enrolled": "Q4 Platform", "hs_latest_sequence_enrolled_date": "2026-09-01T10:00:00Z"}}


def _search(req: httpx.Request) -> dict[str, Any]:
    body = json.loads(req.content)
    f = body["filterGroups"][0]["filters"][0]
    if f["propertyName"] == "email":
        return {"total": 0, "results": []}  # forces the LinkedIn fallback
    if f["propertyName"] == "hs_linkedin_url" and f["value"] == "danito":
        return {"total": 1, "results": [CONTACT]}
    return {"total": 0, "results": []}


def _batch(obj: str) -> Callable[[httpx.Request], dict[str, Any]]:
    rows = {
        "emails": [{"id": "e1", "properties": {"hs_timestamp": "2026-08-04T15:00:00Z", "hs_email_direction": "EMAIL",
                                               "hs_email_subject": "Migration backlog", "hs_email_text": "<p>Hi Dan, quick one</p>",
                                               "hs_email_status": "SENT", "hubspot_owner_id": "11"}},
                   {"id": "e2", "properties": {"hs_timestamp": "1755000000000", "hs_email_direction": "EMAIL",
                                               "hs_email_subject": "Re: Migration backlog", "hs_email_text": "bump", "hubspot_owner_id": "11"}}],
        "meetings": [{"id": "m1", "properties": {"hs_timestamp": "2026-03-01T15:00:00Z", "hs_meeting_title": "Intro",
                                                 "hs_meeting_outcome": "NO_SHOW", "hubspot_owner_id": "12"}}],
        "notes": [],
    }

    def fn(req: httpx.Request) -> dict[str, Any]:
        ids = [i["id"] for i in json.loads(req.content)["inputs"]]
        return {"results": [r for r in rows[obj] if r["id"] in ids]}
    return fn


@pytest.fixture()
def hubspot() -> tuple[HubSpotCRM, Recorder]:
    rec = Recorder()
    rec.add("POST", r"/crm/v3/objects/contacts/search$", _search)
    rec.add("GET", r"/crm/v4/objects/contacts/501/associations/emails$", {"results": [{"toObjectId": "e1"}, {"toObjectId": "e2"}]})
    rec.add("GET", r"/crm/v4/objects/contacts/501/associations/calls$", {"message": "missing scopes"}, status=403)
    rec.add("GET", r"/crm/v4/objects/contacts/501/associations/meetings$", {"results": [{"toObjectId": "m1"}]})
    rec.add("GET", r"/crm/v4/objects/contacts/501/associations/notes$", {"results": []})
    for obj in ("emails", "meetings", "notes"):
        rec.add("POST", rf"/crm/v3/objects/{obj}/batch/read$", _batch(obj))
    rec.add("GET", r"/crm/v3/owners/11$", {"id": "11", "email": "sam.patel@cognition.com"})
    rec.add("GET", r"/crm/v3/owners/12$", {"id": "12", "email": "jordan.lee@cognition.com"})
    rec.add("GET", r"/account-info/v3/details$", {"portalId": 4242})
    crm = HubSpotCRM(token="test", transport=httpx.MockTransport(rec), cache=False, per_10s=1000)
    crm.http._sleep = lambda s: None  # type: ignore[attr-defined]
    return crm, rec


def test_hubspot_touches_email_then_linkedin_read_only(hubspot: tuple[HubSpotCRM, Recorder]) -> None:
    crm, rec = hubspot
    st, touches = crm.contact_touches(email="dan.ito@ford.com", linkedin_url="https://linkedin.com/in/danito/", name="Dan Ito", company="Ford")
    assert st is not None and st.raw["matched_by"] == "linkedin"
    chans = [t["channel"] for t in touches]
    assert sorted(chans) == ["email", "email", "meeting", "sequence"]  # calls 403 -> skipped, not fatal
    assert touches == sorted(touches, key=lambda t: t["date"] or "", reverse=True)
    first = next(t for t in touches if t["subject"] == "Migration backlog")
    assert first["direction"] == "out" and first["owner"] == "sam.patel@cognition.com" and first["source"] == "hubspot"
    assert first["summary"] == "Hi Dan, quick one"  # html stripped
    assert first["url"] == "https://app.hubspot.com/contacts/4242/record/0-1/501"
    assert next(t for t in touches if t["subject"] == "Re: Migration backlog")["date"].startswith("2025-08-12")  # ms epoch
    meet = next(t for t in touches if t["channel"] == "meeting")
    assert meet["owner"] == "jordan.lee@cognition.com" and "no show" in meet["summary"]
    # read-only: every POST is a search or a batch read, nothing creates or updates a record
    for r in rec.requests:
        assert r.method == "GET" or r.url.path.endswith("/search") or r.url.path.endswith("/batch/read"), r.url.path
    # lookup order: email search first, then the LinkedIn property
    searches = [json.loads(r.content)["filterGroups"][0]["filters"][0]["propertyName"] for r in rec.requests if r.url.path.endswith("/search")]
    assert searches[:2] == ["email", "hs_linkedin_url"]


def test_hubspot_name_company_fallback(hubspot: tuple[HubSpotCRM, Recorder]) -> None:
    crm, rec = hubspot

    def search(req: httpx.Request) -> dict[str, Any]:
        f = json.loads(req.content)["filterGroups"][0]["filters"]
        if f[0]["propertyName"] == "firstname":
            other = {"id": "9", "properties": {"email": "dan@acme.com", "firstname": "Dan", "lastname": "Ito", "company": "Acme"}}
            return {"results": [CONTACT, other]}
        return {"results": []}
    rec.routes.insert(0, ("POST", re.compile(r"/contacts/search$"), lambda req: httpx.Response(200, json=search(req))))
    rec_, how = crm.find_contact_record(name="Dan Ito", company="Ford Motor Company")
    assert how == "name_company" and rec_["id"] == "501"


def test_engagement_touch_mapping() -> None:
    call = engagement_touch("calls", {"properties": {"hs_timestamp": "2026-08-25T14:30:00Z", "hs_call_direction": "INBOUND",
                                                     "hs_call_status": "NO_ANSWER", "hs_call_title": "Call"}})
    assert call["channel"] == "call" and call["direction"] == "in" and call["summary"] == "(no answer)"
    inbound = engagement_touch("emails", {"properties": {"hs_email_direction": "INCOMING_EMAIL", "hs_timestamp": "2026-01-01T00:00:00Z"}})
    assert inbound["direction"] == "in"
    note = engagement_touch("notes", {"properties": {"hs_note_body": "x" * 500, "hs_timestamp": "2026-01-01T00:00:00Z"}})
    assert note["channel"] == "note" and note["direction"] is None and len(note["summary"]) == 300


# ---------------------------------------------------------------------------------------------------------------
# rule tables
# ---------------------------------------------------------------------------------------------------------------
def _c(name: str = "Dan Ito", cid: str = "c1", role: str = "champion") -> Contact:
    return Contact(id=cid, account_domain="ford.com", name=name, title="VP Engineering", buying_role=role, rank_score=1.0, is_anchor=True)


def _t(d: str, ch: str, direction: str | None = "out", owner: str = "jordan.lee@cognition.com", **kw: Any) -> dict[str, Any]:
    return {"date": d, "channel": ch, "direction": direction, "subject": "s", "summary": None, "owner": owner, "source": "fake", "url": None, **kw}


WARM = {"type": "warm", "via_name": "Priya Raman", "strength": "strong", "_direct": False}
COLD = {"type": "cold", "via_name": None, "strength": "none", "_direct": False}


def test_next_step_rules() -> None:
    c = _c()
    two_cold = [_t("2026-08-29T00:00:00Z", "email"), _t("2026-08-20T00:00:00Z", "email")]
    ns = bp.next_step_for(c, WARM, two_cold, None, None, TODAY)
    assert ns.startswith("Emailed 2 times in Aug, no reply") and "Go through Priya" in ns and "—" not in ns
    assert "Switch channel" in bp.next_step_for(c, COLD, two_cold, None, None, TODAY)
    seq = [_t("2026-10-02T00:00:00Z", "sequence", owner="sam.patel@cognition.com", _state="active")]
    assert "Sam Patel's sequence" in bp.next_step_for(c, WARM, seq, None, "me@cognition.com", TODAY)
    assert "sequence" not in bp.next_step_for(c, WARM, seq, None, "sam.patel@cognition.com", TODAY)  # their own sequence
    replied = [_t("2026-09-29T00:00:00Z", "email", "in"), *two_cold]
    assert "replied" in bp.next_step_for(c, COLD, replied, None, None, TODAY)
    assert bp.next_step_for(c, WARM, [], None, None, TODAY).startswith("No outreach on record yet. Ask Priya")

    class DNC:
        do_not_contact = True
        dnc_reason = "opted out"
    assert bp.next_step_for(c, WARM, [], DNC(), None, TODAY) == "Do not contact: opted out."


def test_steps_follow_routes() -> None:
    from ara.schemas import Account
    acct = Account(domain="ford.com", name="Ford Motor Company")
    targets = [
        {"contact_id": "a", "name": "Dan Ito", "title": "VP", "role": "champion", "route": WARM, "next_step": "No outreach on record yet. Ask Priya"},
        {"contact_id": "b", "name": "Kim Lee", "title": "CTO", "role": "economic_buyer", "route": COLD, "next_step": "No outreach on record yet."},
        {"contact_id": "c", "name": "Sam Roe", "title": "Dir", "role": "technical_evaluator", "route": COLD,
         "next_step": "x", "_seq_owner": "sam.patel@cognition.com"},
    ]
    steps = bp.build_steps(targets, {"name": "Ann Bo", "title": "VP Eng", "company": "Ramp", "kind": "customer", "score": 0.3, "seniority": 1.0}, acct)
    assert [s["order"] for s in steps] == list(range(1, len(steps) + 1))
    assert steps[0]["when"] == "Day 1" and "intro request" in steps[0]["action"] and steps[0]["target_contact_id"] == "a"
    assert any("Ask Sam Patel about Sam" in s["action"] for s in steps)
    assert any(s["target_contact_id"] is None and "Devin customer" in s["action"] for s in steps)
    days = [int(s["when"].split()[1]) for s in steps]
    assert days == sorted(days)


# ---------------------------------------------------------------------------------------------------------------
# full plan offline (samples/ford.com, a fixture network, the fake CRM, template copy)
# ---------------------------------------------------------------------------------------------------------------
def _network() -> NetworkMap:
    return NetworkMap(rep_id="tester", owner="Test Rep", uploaded_at="2026-10-01T00:00:00+00:00", connections=[
        Connection(id="in/priya-r", name="Priya Raghunathan", first="Priya", last="Raghunathan", url="https://www.linkedin.com/in/priya-r",
                   company="Ford Motor Company", position="Director, Cloud Platform Engineering", connected_on="14 Mar 2025"),
        Connection(id="in/hadisaab", name="Hadi Saab", first="Hadi", last="Saab", url="https://www.linkedin.com/in/hadisaab",
                   company="Ford Motor Company", position="Sr. Director, Enterprise AI Transformation", connected_on="02 Feb 2024"),
        Connection(id="in/ann-bo", name="Ann Bo", first="Ann", last="Bo", url="https://www.linkedin.com/in/ann-bo",
                   company="Ramp", position="VP of Engineering", connected_on="01 Jun 2026"),
    ])


@pytest.fixture()
def offline_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., dict[str, Any]]:
    # an empty store so the plan reads samples/ford.com/ (a developer's out/ara.sqlite may hold a Ford run or a
    # placeholder account named "ford.com", which changed the account name and the target list between runs)
    import ara.facts.store as store_mod
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "plan.sqlite"))
    monkeypatch.setattr(bp, "_network", lambda rep: _network())
    monkeypatch.setattr(bp, "cache_path", lambda domain, rep: tmp_path / domain / f"{rep}.json")

    def run(**kw: Any) -> dict[str, Any]:
        return bp.build_breakin_plan("ford.com", "tester", crm=FakeSalesforce(ROOT / "fixtures" / "crm"), use_llm=False, voice=False,
                                     now=NOW, **kw)
    return run


def test_plan_shape_and_routes(offline_plan: Callable[..., dict[str, Any]]) -> None:
    plan = offline_plan()
    assert set(plan) == TOP_KEYS
    assert plan["account"] == {"name": "Ford Motor Company", "domain": "ford.com"} and plan["rep"] == "tester"
    assert plan["hubspot"] == {"connected": False, "source": "fake", "error": None}
    assert 1 <= len(plan["why_now"]) <= 3
    for w in plan["why_now"]:
        assert {"text", "url", "date", "cls", "strength", "quote", "deal_evidence"} <= set(w)
        assert w["strength"] >= 2  # SIGNAL_FLOOR: nothing weak reaches why-now
        if w["deal_evidence"]:
            assert {"cls", "seen_in", "of", "lift", "median_lead_days", "examples"} <= set(w["deal_evidence"])
    assert bp.MIN_TARGETS <= len(plan["targets"]) <= bp.MAX_TARGETS
    for t in plan["targets"]:
        assert set(t) == TARGET_KEYS and set(t["route"]) == ROUTE_KEYS
        assert set(t["drafts"]) == {"email", "linkedin", "intro_request", "voiced_by"}
        assert all(set(x) == TOUCH_KEYS for x in t["prior_touches"])
        assert t["route"]["type"] in ("warm", "cold") and t["route"]["strength"] in bp.STRENGTH_RANK
        if t["route"]["type"] == "cold" or t["route"]["via_name"] == t["name"]:
            assert t["drafts"]["intro_request"] is None
        else:
            assert t["drafts"]["intro_request"]["body"].startswith(f"Hi {t['route']['via_name'].split()[0]}")
        assert "—" not in json.dumps(t)
    by_name = {t["name"]: t for t in plan["targets"]}
    # direct connection: the rep is connected to Hadi himself
    hadi = by_name["Hadi Saab"]
    assert hadi["route"]["type"] == "warm" and hadi["route"]["strength"] == "strong" and "already connected" in hadi["route"]["relationship"]
    # a strong first-degree connector at Ford routes someone, and the warm routes come first
    assert any(t["route"]["via_name"] == "Priya Raghunathan" for t in plan["targets"])
    ranks = [bp.STRENGTH_RANK[t["route"]["strength"]] for t in plan["targets"]]
    assert ranks == sorted(ranks, reverse=True)
    # prior touches from the fake CRM are attached and drive the next step
    lim = by_name.get("Parshuram Limaye")
    if lim:
        assert len(lim["prior_touches"]) == 5 and lim["last_touch_days"] == 4 and "Sam Patel's sequence" in lim["next_step"]
    assert "Cynthia Gumbs" not in by_name  # blocker and do-not-contact
    assert plan["steps"] and plan["steps"][0]["when"] == "Day 1"


def test_cache_get_and_regenerate(offline_plan: Callable[..., dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> None:
    plan = offline_plan()
    calls: list[int] = []
    real = bp.build_breakin_plan

    def counting(*a: Any, **kw: Any) -> dict[str, Any]:
        calls.append(1)
        return real(*a, crm=FakeSalesforce(ROOT / "fixtures" / "crm"), use_llm=False, voice=False, now=NOW)
    monkeypatch.setattr(bp, "build_breakin_plan", counting)
    monkeypatch.delenv("HUBSPOT_ACCESS_TOKEN", raising=False)
    assert bp.get_plan("ford.com", "tester")["generated_at"] == plan["generated_at"] and not calls
    bp.get_plan("ford.com", "tester", regenerate=True)
    assert len(calls) == 1
    # a new network upload changes the key, so GET rebuilds
    monkeypatch.setattr(bp, "_network", lambda rep: _network().model_copy(update={"uploaded_at": "2026-10-09T00:00:00+00:00"}))
    bp.get_plan("ford.com", "tester")
    assert len(calls) == 2


def test_crm_for_plan_without_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HUBSPOT_ACCESS_TOKEN", raising=False)
    crm, info = bp.crm_for_plan()
    assert isinstance(crm, FakeSalesforce) and info == {"connected": False, "source": "fake", "error": None}
    monkeypatch.setenv("HUBSPOT_ACCESS_TOKEN", "pat-test")
    crm2, info2 = bp.crm_for_plan()
    assert isinstance(crm2, HubSpotCRM) and info2["connected"] and info2["source"] == "hubspot"


# ---------------------------------------------------------------------------------------------------------------
# voice pass bookkeeping (rewrite mocked)
# ---------------------------------------------------------------------------------------------------------------
def test_voice_drafts_records_model(monkeypatch: pytest.MonkeyPatch) -> None:
    import ara.drafting.voice.rewrite as rw
    rlog = logging.getLogger("ara.drafting.voice.rewrite")

    def fake_rewrite(body: str, profile: Any, exemplars: list[str], preserve: list[str], fmt: str | None = None, **kw: Any) -> tuple[str, list[str]]:
        if "REJECT" in body:
            return body, ["voice_check_failed"]
        rlog.info("voice rewrite via together (%s)", "openai/gpt-oss-120b")
        return body.replace("Hello", "Hi") + " — ok", []
    monkeypatch.setattr(rw, "rewrite_in_voice", fake_rewrite)
    targets = [{"contact_id": "a", "name": "Dan Ito", "route": {**WARM, "type": "warm"}},
               {"contact_id": "b", "name": "Kim Lee", "route": COLD}]
    prose = bp._PlanProseV2(summary="s", targets=[
        bp._TargetProse(contact_id="a", email_subject="Backlog", email_body="Hello Dan", linkedin_body="Hello Dan", intro_request_body="Hello Priya"),
        bp._TargetProse(contact_id="b", email_subject="Backlog", email_body="REJECT", linkedin_body="REJECT", intro_request_body="Hello"),
    ])
    out = bp.voice_drafts("nobody-with-a-card", "Test Rep", prose, targets)
    drafts_a, vb_a = out["a"]
    assert drafts_a["email"]["body"] == "Hi Dan, ok" and drafts_a["intro_request"]["body"].startswith("Hi Priya")
    assert vb_a is not None and vb_a.startswith("together:openai/gpt-oss-120b") and "house voice" in vb_a
    drafts_b, vb_b = out["b"]
    assert drafts_b["email"]["body"] == "REJECT" and vb_b is None and drafts_b["intro_request"] is None


def test_banned_hits() -> None:
    assert bp.banned_hits("Our platform helps", ["platform"]) == ["platform"]
    assert bp.banned_hits("Platform-wide", ["platform"]) == []


# ---------------------------------------------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------------------------------------------
def test_api_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    import ara.breakin.routes as routes
    from ara.api import app
    seen: list[tuple[str, str, bool]] = []
    monkeypatch.setattr(routes, "get_plan", lambda d, r, regenerate=False: seen.append((d, r, regenerate)) or {"domain": d, "rep": r})
    client = TestClient(app)
    assert client.get("/accounts/Ford.com/plan", params={"rep": "admin"}).json() == {"domain": "ford.com", "rep": "admin"}
    assert client.post("/accounts/ford.com/plan/regenerate", params={"rep": "admin"}).status_code == 200
    assert seen == [("ford.com", "admin", False), ("ford.com", "admin", True)]
    assert client.get("/accounts/ford.com/plan", params={"rep": "../x"}).status_code == 400
    assert client.get("/accounts/ford.com/plan").status_code == 422


def test_warm_only_through_people_cognition_knows(offline_plan: Callable[..., dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> None:
    """Two Ford people engaging with each other's posts is org-chart evidence, not a route. Only the rep's own
    connections or a colleague's count; cold targets aim below the CXO level."""
    monkeypatch.setattr(bp, "_cognition_networks", lambda rep: [])
    plan = offline_plan()
    for t in plan["targets"]:
        r = t["route"]
        assert r["strength"] != "weak"
        if r["type"] == "warm":
            assert "not connected" not in r["relationship"]
        else:
            assert r["via_name"] is None and r["ask"] is None
    cold = [t for t in plan["targets"] if t["route"]["type"] == "cold"]
    assert all(t["title"] and "Chief" not in t["title"] for t in cold)


def test_colleague_network_is_a_warm_route(offline_plan: Callable[..., dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> None:
    other = NetworkMap(rep_id="sam", owner="Sam Patel", uploaded_at="2026-09-01T00:00:00+00:00", connections=[
        Connection(id="in/suresh-k", name="Suresh Kandula", first="Suresh", last="Kandula", url="https://www.linkedin.com/in/nsk",
                   company="Ford Motor Company", position="Chief Technology Officer, Integrated Services", connected_on="10 Jan 2025")])
    monkeypatch.setattr(bp, "_cognition_networks", lambda rep: [("sam", "Sam Patel", other)])
    plan = offline_plan()
    hit = [t for t in plan["targets"] if t["route"].get("through_rep")]
    assert hit, "a colleague's connection should surface as a warm route"
    r = hit[0]["route"]
    assert r["type"] == "warm" and r["through_rep"] == {"rep": "sam", "name": "Sam Patel"} and "Sam Patel" in r["relationship"]
    assert r["ask"] and "Sam Patel" in r["ask"]


def test_stored_alumni_path_never_reads_as_a_current_colleague(offline_plan: Callable[..., dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> None:
    """A connection who USED to work at the account (connection_alumni) must say so; a stored copy of that path used to
    fall into the 'works alongside' branch and call them a current colleague of the target."""
    from ara.schemas import Evidence, WarmPath
    monkeypatch.setattr(bp, "_cognition_networks", lambda rep: [])
    real = bp.load_context

    def ctx(domain: str, run_id: str | None = None) -> dict[str, Any]:
        c = real(domain, run_id)
        target = next(x for x in c["contacts"] if x.name == "Suresh Kandula")
        c["existing"] = list(c["existing"]) + [WarmPath(
            id="stored-alumni", account_domain="ford.com", type="connection_alumni", target_contact_id=target.id,
            via="Hadi Saab (Founder, ex-Ford Motor Company)", via_url="https://www.linkedin.com/in/hadisaab", via_title="Founder, ex-Ford Motor Company",
            route="Ask Hadi who they still know there", score=0.6, reciprocity=False,
            evidence=[Evidence(source="rep_network:tester", tier=2, quote="Hadi Saab: Sr. Director at Ford Motor Company until 2024-01")])]
        return c
    monkeypatch.setattr(bp, "load_context", ctx)
    plan = offline_plan()
    for t in plan["targets"]:
        assert "works alongside" not in (t["route"]["relationship"] or "")
        assert "ex-" not in (t["route"]["via_title"] or "")


def test_a_student_or_junior_alumnus_is_not_a_route(offline_plan: Callable[..., dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> None:
    """A connection whose only tie to the account was a student or short junior stint goes cold, not warm."""
    from ara.network.connections import Enriched, Job
    monkeypatch.setattr(bp, "_cognition_networks", lambda rep: [])
    net = _network()
    net.connections = [c for c in net.connections if c.first != "Priya" and c.first != "Hadi"]  # keep only the Ramp VP
    net.connections.append(Connection(id="in/jtani", name="Jacob Tani", first="Jacob", last="Tani", url="https://www.linkedin.com/in/jtani",
                                      company="Some School", position="Teacher", connected_on="01 Apr 2024",
                                      enriched=Enriched(status="matched", jobs=[Job(company="Ford Motor Company", title="Honors Student", start="2022-01-01", end="2023-06-01")])))
    net.connections.append(Connection(id="in/sconsult", name="Sri Jay", first="Sri", last="Jay", url="https://www.linkedin.com/in/sconsult",
                                      company="180 Degrees Consulting", position="Internal Vice President", connected_on="01 Jun 2025",
                                      enriched=Enriched(status="matched", jobs=[Job(company="Ford Motor Company", title="Senior Consultant", start="2025-06-01", end="2026-01-01")])))
    monkeypatch.setattr(bp, "_network", lambda rep: net)
    plan = offline_plan()
    vias = {t["route"]["via_name"] for t in plan["targets"] if t["route"]["type"] == "warm"}
    assert "Jacob Tani" not in vias and "Sri Jay" not in vias
    assert all(t["route"]["type"] == "cold" for t in plan["targets"])


def test_followers_rank_connections_by_engagement_with_the_target() -> None:
    """A rep's connection who reacts to the target's posts (any employer) is listed under the target, most engaged
    first, with an ask that only asks whether they know them; the target themself and strangers never appear."""
    from ara.schemas import Account, RelationshipEdge
    net = _network()
    net.connections.append(Connection(id="in/zoe", name="Zoe Park", first="Zoe", last="Park", url="https://www.linkedin.com/in/zoe",
                                      company="Stripe", position="Staff Engineer", connected_on="01 Jan 2024"))
    target = _c("Hadi Saab", cid="h1")
    target.linkedin_url = "https://www.linkedin.com/in/hadisaab"
    def e(src, surl, kind, at="2026-09-01"):
        return RelationshipEdge(src_name=src, src_url=surl, dst_name="Hadi Saab", dst_url=target.linkedin_url, kind=kind, at=at)
    edges = [e("Zoe Park", "https://www.linkedin.com/in/zoe", "reaction"), e("Zoe Park", "https://www.linkedin.com/in/zoe", "reaction"),
             e("Zoe Park", "https://www.linkedin.com/in/zoe", "comment"),
             e("Ann Bo", "https://www.linkedin.com/in/ann-bo", "reaction"),
             e("Stranger", "https://www.linkedin.com/in/stranger", "comment"),
             e("Hadi Saab", target.linkedin_url, "reaction")]
    rows = bp.followers_for(target, edges, net, Account(domain="ford.com", name="Ford Motor Company"), "Anmol Bhide")
    assert [r["name"] for r in rows] == ["Zoe Park", "Ann Bo"]
    assert rows[0]["reactions"] == 2 and rows[0]["comments"] == 1 and rows[0]["total"] == 3 and rows[0]["company"] == "Stripe"
    assert "do you happen to know Hadi Saab" in rows[0]["ask"] and "3" not in rows[0]["ask"]  # the ask never cites counts
