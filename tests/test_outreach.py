"""Offline tests for the outreach loop (ara/outreach) and the HeyReach adapter (ara/adapters/heyreach): the guard
never produces a network write without a key, without ARA_SEND_LIVE=1 or for an off-allowlist URL (asserted through a
recording transport), the live happy path against mocked HeyReach HTTP, the loop on the saved Ford research, the reply
webhook, the poller, the report and the API routes. No network, no model calls."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import ara.breakin.plan as bp
import ara.facts.store as store_mod
import ara.outreach.store as ostore
from ara.adapters.crm import FakeSalesforce
from ara.adapters.heyreach import DryRunWrite, HeyReachClient, Lead, allowlisted, linkedin_slug, write_guard
from ara.network.connections import Connection, NetworkMap
from ara.outreach import replies as rp
from ara.outreach.loop import connection_note, run_outreach
from ara.outreach.report import build_report, loop_stats, what_to_change
from ara.outreach.sync import lead_messages, sync_replies

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 10, 10, 12, tzinfo=UTC)
HADI = "https://www.linkedin.com/in/hadisaab"


class Recorder:
    """httpx.MockTransport handler: routes by (method, path regex) and records every request that reaches it."""

    def __init__(self) -> None:
        self.routes: list[tuple[str, re.Pattern[str], Callable[[httpx.Request], Any]]] = []
        self.requests: list[httpx.Request] = []

    def add(self, method: str, pattern: str, resp: Any, status: int = 200) -> None:
        def fn(req: httpx.Request) -> httpx.Response:
            body = resp(req) if callable(resp) else resp
            return body if isinstance(body, httpx.Response) else httpx.Response(status, json=body)
        self.routes.append((method.upper(), re.compile(pattern), fn))

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        for m, pat, fn in self.routes:
            if req.method == m and pat.search(req.url.path):
                return fn(req)
        return httpx.Response(404, json={"error": f"no mock route for {req.method} {req.url.path}"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    def sent(self, pattern: str) -> list[dict[str, Any]]:
        return [json.loads(r.content or b"{}") for r in self.requests if re.search(pattern, r.url.path)]


def _heyreach_routes(rec: Recorder) -> None:
    rec.add("GET", r"/auth/CheckApiKey", {})
    rec.add("POST", r"/campaign/GetAll", {"totalCount": 1, "items": [{"id": 235, "name": "ARA trial", "status": "IN_PROGRESS", "campaignAccountIds": [77]}]})
    rec.add("GET", r"/campaign/GetById", {"id": 235, "name": "ARA trial", "status": "IN_PROGRESS", "campaignAccountIds": [77]})
    rec.add("POST", r"/list/CreateEmptyList", 4242)
    rec.add("POST", r"/list/AddLeadsToListV2", lambda r: {"addedLeadsCount": len(json.loads(r.content)["leads"]), "updatedLeadsCount": 0, "failedLeadsCount": 0})
    rec.add("POST", r"/campaign/AddLeadsToCampaignV2", lambda r: {"addedLeadsCount": len(json.loads(r.content)["accountLeadPairs"]), "updatedLeadsCount": 0, "failedLeadsCount": 0})


@pytest.fixture()
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    for k in ("HEYREACH_API_KEY", "ARA_SEND_LIVE", "ARA_SEND_ALLOWLIST", "HEYREACH_CAMPAIGN_ID", "HEYREACH_LINKEDIN_ACCOUNT_ID",
              "HEYREACH_WEBHOOK_SECRET", "ARA_WEBHOOK_TOKEN", "HUBSPOT_ACCESS_TOKEN", "ARA_CRM_WRITE"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path


@pytest.fixture()
def tmp_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> store_mod.Store:
    s = store_mod.Store(tmp_path / "t.sqlite")
    monkeypatch.setattr(store_mod, "_store", s)
    return s


@pytest.fixture()
def outreach_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    d = tmp_path / "outreach"
    monkeypatch.setattr(ostore, "outreach_dir", lambda: d)
    return d


def _network() -> NetworkMap:
    return NetworkMap(rep_id="tester", owner="Test Rep", uploaded_at="2026-10-01T00:00:00+00:00", connections=[
        Connection(id="in/priya-r", name="Priya Raghunathan", first="Priya", last="Raghunathan", url="https://www.linkedin.com/in/priya-r",
                   company="Ford Motor Company", position="Director, Cloud Platform Engineering", connected_on="14 Mar 2025"),
        Connection(id="in/hadisaab", name="Hadi Saab", first="Hadi", last="Saab", url=HADI, company="Ford Motor Company",
                   position="Sr. Director, Enterprise AI Transformation", connected_on="02 Feb 2024"),
    ])


@pytest.fixture()
def ford_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tmp_store: store_mod.Store) -> dict[str, Any]:
    monkeypatch.setattr(bp, "_network", lambda rep: _network())
    monkeypatch.setattr(bp, "cache_path", lambda domain, rep: tmp_path / "plans" / domain / f"{rep}.json")
    return bp.build_breakin_plan("ford.com", "tester", crm=FakeSalesforce(ROOT / "fixtures" / "crm"), use_llm=False, voice=False, now=NOW, persist=False)


# ============================================================================ guard

def test_guard_matrix(clean_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert write_guard([HADI]) == (False, "HEYREACH_API_KEY is not set")
    monkeypatch.setenv("HEYREACH_API_KEY", "k")
    assert write_guard([HADI]) == (False, "ARA_SEND_LIVE is not 1")
    monkeypatch.setenv("ARA_SEND_LIVE", "true")  # only the literal "1" counts
    assert write_guard([HADI])[0] is False
    monkeypatch.setenv("ARA_SEND_LIVE", "1")
    assert write_guard([HADI]) == (False, "ARA_SEND_ALLOWLIST is empty (nobody may receive a message)")
    assert write_guard([])[0] is False  # even a recipient-less write (list, webhook) waits for an allowlist
    monkeypatch.setenv("ARA_SEND_ALLOWLIST", "https://www.linkedin.com/in/other")
    assert write_guard([HADI]) == (False, "not on ARA_SEND_ALLOWLIST: " + HADI)
    monkeypatch.setenv("ARA_SEND_ALLOWLIST", "https://www.linkedin.com/in/HadiSaab/, someone-else")
    assert write_guard([HADI]) == (True, "live")
    assert write_guard([HADI, "https://www.linkedin.com/in/nope"])[0] is False
    assert write_guard([]) == (True, "live")
    monkeypatch.setenv("ARA_SEND_ALLOWLIST", "*")
    assert allowlisted("https://www.linkedin.com/in/anyone") and write_guard([HADI])[0]
    assert linkedin_slug("https://www.linkedin.com/in/Jane-Doe/?x=1") == "jane-doe" and linkedin_slug(None) is None


@pytest.mark.parametrize("env", [
    {},  # no key
    {"HEYREACH_API_KEY": "k"},  # key, ARA_SEND_LIVE unset
    {"HEYREACH_API_KEY": "k", "ARA_SEND_LIVE": "1"},  # live but nobody allowlisted
    {"HEYREACH_API_KEY": "k", "ARA_SEND_LIVE": "1", "ARA_SEND_ALLOWLIST": "https://www.linkedin.com/in/other"},  # off allowlist
])
def test_no_network_write_without_the_full_guard(clean_env: Path, monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    rec = Recorder()
    _heyreach_routes(rec)
    c = HeyReachClient(transport=rec.transport(), cache=False, dry_run_dir=clean_env / "dry")
    lead = Lead.from_name("Hadi Saab", HADI, custom={"ara_message": "hi"})
    results = [*c.add_leads_to_list(1, [lead]), *c.add_leads_to_campaign(235, 77, [lead])]
    if not env.get("ARA_SEND_ALLOWLIST"):  # with nobody allowlisted even a recipient-less write stays local
        results += [c.create_list("ARA test"), c.create_webhook("ara", "https://x/wh")]
    assert all(isinstance(r, DryRunWrite) for r in results)
    assert rec.requests == []  # nothing touched the transport
    assert results[0].payload["leads"][0]["customUserFields"] == [{"name": "ara_message", "value": "hi"}]
    assert results[1].payload["accountLeadPairs"][0] == {"linkedInAccountId": 77, "lead": lead.to_payload()}
    stored = [json.loads(p.read_text()) for p in (clean_env / "dry").glob("*.json")]
    assert len(stored) == len(results) and {json.dumps(s["payload"], sort_keys=True) for s in stored} == {json.dumps(r.payload, sort_keys=True) for r in results}
    assert all(s["dry_run"] is True and s["reason"] for s in stored)


def test_forced_dry_run_beats_a_live_env(clean_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HEYREACH_API_KEY", "k")
    monkeypatch.setenv("ARA_SEND_LIVE", "1")
    monkeypatch.setenv("ARA_SEND_ALLOWLIST", "*")
    rec = Recorder()
    _heyreach_routes(rec)
    c = HeyReachClient(transport=rec.transport(), cache=False, dry_run_dir=clean_env / "dry")
    c.force_dry_run = True
    r = c.add_leads_to_list(1, [Lead.from_name("Hadi Saab", HADI)])[0]
    assert isinstance(r, DryRunWrite) and r.reason == "forced dry run" and rec.requests == []


def test_live_writes_and_reads(clean_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HEYREACH_API_KEY", "k")
    monkeypatch.setenv("ARA_SEND_LIVE", "1")
    monkeypatch.setenv("ARA_SEND_ALLOWLIST", HADI)
    rec = Recorder()
    _heyreach_routes(rec)
    c = HeyReachClient(transport=rec.transport(), cache=False, dry_run_dir=clean_env / "dry")
    assert c.check_api_key() and rec.requests[-1].headers["X-API-KEY"] == "k"
    assert c.campaigns()[0]["id"] == 235 and c.campaign(235)["campaignAccountIds"] == [77]
    assert c.create_list("ARA Ford") == 4242
    lead = Lead.from_name("Hadi Saab", HADI, email="h@ford.com", custom={"ara_message": "hello"})
    assert c.add_leads_to_list(4242, [lead])[0]["addedLeadsCount"] == 1
    assert c.add_leads_to_campaign(235, 77, [lead])[0]["addedLeadsCount"] == 1
    body = rec.sent(r"AddLeadsToCampaignV2")[0]
    assert body["campaignId"] == 235 and "resumePausedCampaign" not in body and "resumeFinishedCampaign" not in body
    assert body["accountLeadPairs"][0]["lead"]["emailAddress"] == "h@ford.com"
    assert not any(re.search(r"Start|Resume|Pause|SendMessage", r.url.path) for r in rec.requests)
    with pytest.raises(ValueError):
        Lead.from_name("X", HADI, custom={"bad-name": "1"}).to_payload()
    with pytest.raises(ValueError):
        c.create_webhook("ara", "https://x", event_type="NOT_AN_EVENT")
    # a batch with one off-allowlist recipient is refused as a whole
    r = c.add_leads_to_list(4242, [lead, Lead.from_name("Other", "https://www.linkedin.com/in/other")])[0]
    assert isinstance(r, DryRunWrite) and "other" in r.reason


# ============================================================================ the loop

def test_loop_dry_run_on_ford(clean_env: Path, tmp_store: store_mod.Store, outreach_dir: Path, ford_plan: dict[str, Any]) -> None:
    doc = run_outreach("ford.com", "tester", plan=ford_plan, llm_checks=False, now=NOW, crm=FakeSalesforce(ROOT / "fixtures" / "crm"))
    assert doc["mode"] == "dry_run" and doc["guard"] == {"ok": False, "reason": "HEYREACH_API_KEY is not set"} and doc["research_source"] == "samples"
    assert (outreach_dir / f"{doc['outreach_id']}.json").is_file()
    by_name = {c["name"]: c for c in doc["contacts"]}
    assert "Parshuram Limaye" in by_name and by_name["Parshuram Limaye"]["status"] == "skipped" and "Sam Patel" in by_name["Parshuram Limaye"]["reason"]
    hadi = by_name["Hadi Saab"]
    assert hadi["status"] == "dry_run" and hadi["reason"] == "HEYREACH_API_KEY is not set" and hadi["message"] and len(hadi["note"]) <= 300
    assert hadi["checks_passed"] is True and hadi["checks"]["length_by_format"]["passed"] and hadi["draft_id"]
    assert hadi["route"]["type"] == "warm" and hadi["signal_cls"]
    # every warm target with a connector produced a to-do for the rep, never a send to the connector
    warm_with_intro = [t for t in ford_plan["targets"] if t["drafts"].get("intro_request")]
    assert {t["contact_id"] for t in warm_with_intro} == {td["contact_id"] for td in doc["todos"]}
    assert all(td["status"] == "todo" and td["body"].startswith("Hi ") for td in doc["todos"])
    paths = [c["path"] for c in doc["heyreach"]["calls"]]
    assert paths[:2] == ["/list/CreateEmptyList", "/list/AddLeadsToListV2"] and all(c["dry_run"] for c in doc["heyreach"]["calls"])
    leads = doc["heyreach"]["calls"][1]["payload"]["leads"]
    assert {x["profileUrl"] for x in leads} == {c["linkedin"] for c in doc["contacts"] if c["status"] == "dry_run"}
    assert any(f["name"] == "ara_message" for f in leads[0]["customUserFields"])
    assert doc["counts"]["dry_run"] >= 2 and doc["counts"]["skipped"] >= 1
    # dry-run drafts are stored approved, never "sent"; no "sent" feedback
    assert {d.status for d in tmp_store.drafts(rep_id="tester")} <= {"approved", "skipped"}
    assert not tmp_store.feedback(rep_id="tester")
    assert "—" not in json.dumps(doc)


def test_loop_contact_subset_and_unknown_id(clean_env: Path, tmp_store: store_mod.Store, outreach_dir: Path, ford_plan: dict[str, Any]) -> None:
    hadi = next(t for t in ford_plan["targets"] if t["name"] == "Hadi Saab")
    doc = run_outreach("ford.com", "tester", plan=ford_plan, contact_ids=[hadi["contact_id"], "nope"], llm_checks=False, now=NOW)
    assert [c["status"] for c in doc["contacts"]] == ["dry_run", "skipped"] and doc["contacts"][1]["reason"] == "not a target in the plan"


def test_loop_live_sends_only_allowlisted(clean_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_store: store_mod.Store, outreach_dir: Path,
                                          ford_plan: dict[str, Any]) -> None:
    monkeypatch.setenv("HEYREACH_API_KEY", "k")
    monkeypatch.setenv("ARA_SEND_LIVE", "1")
    monkeypatch.setenv("ARA_SEND_ALLOWLIST", HADI)
    monkeypatch.setenv("HEYREACH_CAMPAIGN_ID", "235")
    rec = Recorder()
    _heyreach_routes(rec)
    client = HeyReachClient(transport=rec.transport(), cache=False, dry_run_dir=clean_env / "dry")
    doc = run_outreach("ford.com", "tester", plan=ford_plan, client=client, llm_checks=False, now=NOW)
    assert doc["mode"] == "live" and doc["heyreach"]["campaign_id"] == "235" and doc["heyreach"]["linkedin_account_id"] == 77
    by_name = {c["name"]: c for c in doc["contacts"]}
    assert by_name["Hadi Saab"]["status"] == "queued" and by_name["Hadi Saab"]["heyreach_list_id"] == 4242 and by_name["Hadi Saab"]["sent_at"]
    others = [c for c in doc["contacts"] if c["name"] != "Hadi Saab" and c["status"] != "skipped"]
    assert others and all(c["status"] == "dry_run" and "ARA_SEND_ALLOWLIST" in c["reason"] for c in others)
    # exactly one lead reached HeyReach, in both the list and the campaign; the dry group never hit the transport
    list_leads = [x for b in rec.sent(r"AddLeadsToListV2") for x in b["leads"]]
    camp_leads = [p["lead"] for b in rec.sent(r"AddLeadsToCampaignV2") for p in b["accountLeadPairs"]]
    assert [x["profileUrl"] for x in list_leads] == [HADI] and [x["profileUrl"] for x in camp_leads] == [HADI]
    assert len(rec.sent(r"CreateEmptyList")) == 1
    d = tmp_store.get_draft(by_name["Hadi Saab"]["draft_id"])
    assert d is not None and d.status == "sent"
    assert [f.kind for f in tmp_store.feedback(draft_id=d.id)] == ["sent"]
    # the feedback system counts it as sent
    from ara.feedback.outcomes import outcomes_by_draft
    assert "sent" in outcomes_by_draft(tmp_store, "tester")[d.id]


def test_loop_forced_dry_run_in_live_env(clean_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_store: store_mod.Store, outreach_dir: Path,
                                         ford_plan: dict[str, Any]) -> None:
    monkeypatch.setenv("HEYREACH_API_KEY", "k")
    monkeypatch.setenv("ARA_SEND_LIVE", "1")
    monkeypatch.setenv("ARA_SEND_ALLOWLIST", "*")
    rec = Recorder()
    _heyreach_routes(rec)
    client = HeyReachClient(transport=rec.transport(), cache=False, dry_run_dir=clean_env / "dry")
    doc = run_outreach("ford.com", "tester", plan=ford_plan, client=client, dry_run=True, llm_checks=False, now=NOW)
    assert doc["mode"] == "dry_run" and doc["requested_dry_run"] is True and doc["guard"]["ok"] is True
    assert all(c["reason"] == "forced dry run" for c in doc["contacts"] if c["status"] == "dry_run")
    assert rec.requests == []


def test_loop_email_channel_is_a_handoff(clean_env: Path, tmp_store: store_mod.Store, outreach_dir: Path, ford_plan: dict[str, Any],
                                         monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import ara.outreach.loop as loop_mod
    ledgers: list[Any] = []
    monkeypatch.setattr(loop_mod, "_ledger", lambda: ledgers.append(1) or _FakeLedger())
    doc = run_outreach("ford.com", "tester", plan=ford_plan, channel="email", crm=FakeSalesforce(ROOT / "fixtures" / "crm"), llm_checks=False, now=NOW)
    assert doc["mode"] == "handoff" and doc["heyreach"]["calls"] == []
    hadi = next(c for c in doc["contacts"] if c["name"] == "Hadi Saab")
    assert hadi["status"] == "handoff" and hadi["crm_proposal"]["dry_run"] is True and hadi["crm_proposal"]["field"] == "outreach.email"
    assert hadi["message"] and ledgers


class _FakeLedger:
    def add(self, *a: Any, **kw: Any) -> None:
        return None


def test_loop_needs_research(clean_env: Path, tmp_store: store_mod.Store, outreach_dir: Path) -> None:
    with pytest.raises(LookupError):
        run_outreach("nothing-here.example", "tester", llm_checks=False, now=NOW)


def test_connection_note() -> None:
    long = "One sentence here. " * 30
    note = connection_note(long)
    assert len(note) <= 300 and note.endswith(".") and connection_note("short") == "short"


# ============================================================================ replies

def test_parse_reply_event_shapes() -> None:
    flat = {"event_type": "MESSAGE_REPLY_RECEIVED", "lead_profile_url": HADI, "message": "Sure, send it over", "campaign_id": 235,
            "conversation_id": "conv-1", "timestamp": "2026-10-11T09:00:00Z"}
    ev = rp.parse_reply_event(flat)
    assert ev and ev.linkedin_url == HADI and ev.text == "Sure, send it over" and ev.campaign_id == "235" and ev.external_id == "conv-1"
    nested = {"eventType": "EVERY_MESSAGE_REPLY_RECEIVED", "lead": {"profileUrl": HADI}, "message": {"text": "Not now thanks", "createdAt": "2026-10-11T09:00:00Z"},
              "campaign": {"id": 235}}
    ev2 = rp.parse_reply_event(nested)
    assert ev2 and ev2.text == "Not now thanks" and ev2.linkedin_url == HADI
    assert rp.parse_reply_event({"event_type": "CONNECTION_REQUEST_SENT", "lead_profile_url": HADI}) is None
    assert rp.parse_reply_event({"not": "a dict event"}) is None


def test_classify_rules() -> None:
    assert rp.classify_rules("I am out of the office until Monday") == "out_of_office"
    assert rp.classify_rules("Not interested, please remove me") == "negative"
    assert rp.classify_rules("Sure, happy to chat next week") == "positive"
    assert rp.classify_rules("What does Devin cost?") == "neutral"
    c = rp.classify_reply("Yes, let's talk", use_llm=False)
    assert c["label"] == "positive" and c["quote"] == "Yes, let's talk" and c["model"] is None


def _live_doc(clean_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_store: store_mod.Store, ford_plan: dict[str, Any]) -> dict[str, Any]:
    monkeypatch.setenv("HEYREACH_API_KEY", "k")
    monkeypatch.setenv("ARA_SEND_LIVE", "1")
    monkeypatch.setenv("ARA_SEND_ALLOWLIST", "*")
    monkeypatch.setenv("HEYREACH_CAMPAIGN_ID", "235")
    rec = Recorder()
    _heyreach_routes(rec)
    client = HeyReachClient(transport=rec.transport(), cache=False, dry_run_dir=clean_env / "dry")
    return run_outreach("ford.com", "tester", plan=ford_plan, client=client, llm_checks=False, now=NOW)


def test_record_reply_and_meeting(clean_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_store: store_mod.Store, outreach_dir: Path,
                                  ford_plan: dict[str, Any]) -> None:
    doc = _live_doc(clean_env, monkeypatch, tmp_store, ford_plan)
    hadi = next(c for c in doc["contacts"] if c["name"] == "Hadi Saab")
    ev = rp.ReplyEvent(linkedin_url=HADI.upper() + "/", text="Sure, send it over and let's talk next week", external_id="conv-1", at="2026-10-11T09:00:00Z")
    res = rp.record_reply(ev, use_llm=False, store=tmp_store, now=NOW)
    assert res["matched"] and res["outreach_id"] == doc["outreach_id"] and res["label"] == "positive" and res["contact_id"] == hadi["contact_id"]
    again = rp.record_reply(ev, use_llm=False, store=tmp_store, now=NOW)
    assert again.get("duplicate") is True
    saved = ostore.load_doc(doc["outreach_id"])
    c = next(x for x in saved["contacts"] if x["contact_id"] == hadi["contact_id"])
    assert c["status"] == "replied" and c["reply"]["label"] == "positive" and c["reply"]["quote"].startswith("Sure, send it over") and saved["counts"]["replied"] == 1
    kinds = [f.kind for f in tmp_store.feedback(draft_id=hadi["draft_id"])]
    assert sorted(kinds) == ["replied", "sent"]
    from ara.feedback.outcomes import outcomes_by_draft
    assert outcomes_by_draft(tmp_store, "tester")[hadi["draft_id"]] >= {"sent", "replied"}
    assert rp.mark_meeting(doc["outreach_id"], hadi["contact_id"], store=tmp_store)["contacts"]
    assert "meeting" in outcomes_by_draft(tmp_store, "tester")[hadi["draft_id"]]
    assert ostore.load_doc(doc["outreach_id"])["counts"].get("meeting") == 1
    assert rp.record_reply(rp.ReplyEvent(linkedin_url="https://www.linkedin.com/in/stranger", text="hi"), use_llm=False, store=tmp_store)["matched"] is False


def test_sync_polls_conversations(clean_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_store: store_mod.Store, outreach_dir: Path,
                                  ford_plan: dict[str, Any]) -> None:
    doc = _live_doc(clean_env, monkeypatch, tmp_store, ford_plan)
    rec = Recorder()

    def convs(req: httpx.Request) -> Any:
        body = json.loads(req.content)
        url = body["filters"].get("leadProfileUrl")
        assert body["filters"]["campaignIds"] == [235]
        if url == HADI:
            return {"totalCount": 1, "items": [{"id": "conv-9", "lastMessageText": "Out of office until the 20th", "lastMessageAt": "2026-10-12T08:00:00Z",
                                                "correspondentProfile": {"profileUrl": HADI}, "messages": [
                                                    {"isFromMe": True, "body": "Hi Hadi ...", "createdAt": "2026-10-10T12:00:01Z"},
                                                    {"isFromMe": False, "body": "Out of office until the 20th", "createdAt": "2026-10-12T08:00:00Z"}]}]}
        return {"totalCount": 0, "items": []}
    rec.add("POST", r"/inbox/GetConversationsV2", convs)
    client = HeyReachClient(api_key="k", transport=rec.transport(), cache=False)
    res = sync_replies(client=client, use_llm=False, store=tmp_store, now=datetime(2026, 10, 13, tzinfo=UTC))
    assert res["ok"] and res["checked"] == sum(1 for c in doc["contacts"] if c["status"] == "queued") and len(res["replies"]) == 1
    assert res["replies"][0]["label"] == "out_of_office"
    again = sync_replies(client=client, use_llm=False, store=tmp_store, now=datetime(2026, 10, 13, tzinfo=UTC))
    assert again["replies"] == []  # duplicate suppressed
    # unknown shapes record nothing
    assert lead_messages({"lastMessageText": "hi"}) == [] and lead_messages({"messages": [{"body": "x"}]}) == []
    assert lead_messages({"lastMessageText": "hi", "isLastMessageFromMe": False, "lastMessageAt": "t"})[0]["text"] == "hi"


# ============================================================================ report

def test_report_numbers_and_advice(clean_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_store: store_mod.Store, outreach_dir: Path,
                                   ford_plan: dict[str, Any]) -> None:
    doc = _live_doc(clean_env, monkeypatch, tmp_store, ford_plan)
    queued = [c for c in doc["contacts"] if c["status"] == "queued"]
    rp.record_reply(rp.ReplyEvent(linkedin_url=queued[0]["linkedin"], text="Not interested, remove me", external_id="a"), use_llm=False, store=tmp_store, now=NOW)
    rp.record_reply(rp.ReplyEvent(linkedin_url=queued[1]["linkedin"], text="Sure, let's chat", external_id="b"), use_llm=False, store=tmp_store, now=NOW)
    saved = ostore.load_doc(doc["outreach_id"])
    s = loop_stats(saved)
    assert s["sent"] == len(queued) and s["replied"] == 2 and s["labels"]["negative"] == 1 and s["labels"]["positive"] == 1
    assert s["by_route"]["warm"]["sent"] >= 1 and s["reply_rate"] == round(2 / len(queued), 3)
    later = datetime(2026, 10, 20, tzinfo=UTC)
    rep = build_report(saved, use_llm=False, now=later)
    assert rep["mode"] == "live" and {r["label"] for r in rep["replied"]} == {"negative", "positive"}
    changes = " ".join(c["change"] for c in rep["what_to_change"])
    assert "Park " in changes and "book the meeting" in changes and "No reply after a week" in changes and "intro requests" in changes
    assert rep["paragraph"] and rep["model"] is None and rep["rep_wide"]["loops"] == 1 and rep["rep_wide"]["sent"] == len(queued)
    # route comparison appears once both cells have MIN_CELL sends
    agg = {"loops": 2, "sent": 8, "replied": 3, "meetings": 0, "by_route": {"warm": {"sent": 4, "replied": 3, "rate": 0.75, "positive": 2, "meeting": 0},
                                                                            "cold": {"sent": 4, "replied": 0, "rate": 0.0, "positive": 0, "meeting": 0}},
           "by_role": {}, "by_signal": {}, "by_strength": {}}
    adv = what_to_change(saved, agg, now=later)
    assert any("warm routes" in a["change"] and "75% (3/4)" in a["because"] for a in adv)


def test_report_dry_run(clean_env: Path, tmp_store: store_mod.Store, outreach_dir: Path, ford_plan: dict[str, Any]) -> None:
    doc = run_outreach("ford.com", "tester", plan=ford_plan, llm_checks=False, now=NOW)
    rep = build_report(doc, use_llm=False, now=NOW)
    assert rep["loop"]["sent"] == 0 and rep["what_to_change"][0]["change"].startswith("Go live for a trial")
    assert "dry run" in rep["paragraph"]


# ============================================================================ API

@pytest.fixture()
def client(clean_env: Path, tmp_store: store_mod.Store, outreach_dir: Path) -> TestClient:
    from ara.api import app
    return TestClient(app)


def test_api_routes(client: TestClient, monkeypatch: pytest.MonkeyPatch, ford_plan: dict[str, Any], tmp_store: store_mod.Store) -> None:
    import ara.outreach.loop as loop_mod
    real = loop_mod.run_outreach
    monkeypatch.setattr(loop_mod, "run_outreach", lambda d, r, **kw: real(d, r, plan=ford_plan, llm_checks=False, now=NOW, **kw))
    r = client.post("/accounts/Ford.com/outreach", json={"rep": "tester", "channel": "linkedin"})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["mode"] == "dry_run" and doc["contacts"]
    assert client.post("/accounts/ford.com/outreach", json={"rep": "../x"}).status_code == 400
    assert client.post("/accounts/none.example/outreach", json={"rep": "tester"}).status_code == 409
    rows = client.get("/outreach", params={"rep": "tester"}).json()
    assert rows and rows[0]["outreach_id"] == doc["outreach_id"] and rows[0]["contacts"][0]["status"]
    assert client.get("/outreach", params={"rep": "nobody"}).json() == []
    cfg = client.get("/outreach/config").json()
    assert cfg["heyreach"]["mode"] == "dry_run" and cfg["heyreach"]["configured"] is False
    assert client.get(f"/outreach/{doc['outreach_id']}").json()["outreach_id"] == doc["outreach_id"]
    assert client.get("/outreach/zzzzzzzz").status_code == 404
    monkeypatch.setattr("ara.outreach.report.build_report", lambda d, **kw: {"outreach_id": d["outreach_id"], "stub": True})
    assert client.get(f"/outreach/{doc['outreach_id']}/report").json()["stub"] is True
    cid = next(c["contact_id"] for c in doc["contacts"] if c["status"] == "dry_run")
    r = client.post(f"/outreach/{doc['outreach_id']}/contacts/{cid}/reply", json={"text": "Sure, happy to chat"})
    assert r.status_code == 200 and r.json()["label"] == "positive"
    r = client.post(f"/outreach/{doc['outreach_id']}/contacts/{cid}/meeting", json={"note": "Thursday"})
    assert r.status_code == 200 and next(c for c in r.json()["contacts"] if c["contact_id"] == cid)["status"] == "meeting"
    assert client.post("/outreach/sync").json()["skipped"] == "HEYREACH_API_KEY not set"


def test_webhook_secret_and_reply(client: TestClient, monkeypatch: pytest.MonkeyPatch, ford_plan: dict[str, Any], tmp_store: store_mod.Store,
                                  clean_env: Path) -> None:
    doc = _live_doc(clean_env, monkeypatch, tmp_store, ford_plan)
    monkeypatch.setattr(rp, "classify_reply", lambda text, use_llm=None: {"label": rp.classify_rules(text), "quote": text[:240], "model": None, "reason": "rules"})
    monkeypatch.setenv("HEYREACH_WEBHOOK_SECRET", "s3cret")
    payload = {"event_type": "MESSAGE_REPLY_RECEIVED", "lead_profile_url": HADI, "message": "Interested, what times work?", "conversation_id": "c1",
               "campaign_id": 235, "timestamp": "2026-10-11T09:00:00Z"}
    assert client.post("/webhooks/heyreach", json=payload).status_code == 401
    assert client.post("/webhooks/heyreach", json=payload, headers={"X-HeyReach-Secret": "wrong"}).status_code == 401
    r = client.post("/webhooks/heyreach?secret=s3cret", json=payload)
    assert r.status_code == 200 and r.json()["results"][0]["matched"] and r.json()["results"][0]["label"] == "positive"
    r = client.post("/webhooks/heyreach", json={"event_type": "CONNECTION_REQUEST_SENT", "lead_profile_url": HADI}, headers={"X-HeyReach-Secret": "s3cret"})
    assert r.json()["results"][0]["ignored"] is True
    assert client.post("/webhooks/heyreach", content=b"{bad", headers={"X-HeyReach-Secret": "s3cret", "Content-Type": "application/json"}).status_code == 400
    saved = ostore.load_doc(doc["outreach_id"])
    hadi = next(c for c in saved["contacts"] if c["name"] == "Hadi Saab")
    assert hadi["status"] == "replied" and hadi["reply"]["source"] == "heyreach_webhook"
    # the health route reports the HeyReach switches
    h = client.get("/webhooks/health").json()
    assert h["heyreach"] is True and h["heyreach_send_live"] is True and h["heyreach_webhook_secret"] is True
