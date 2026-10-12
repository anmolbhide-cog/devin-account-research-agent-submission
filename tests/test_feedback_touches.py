"""Offline tests for module E: CRM adapter, touches policy, conversations (ingest/extract validation/next step),
feedback capture, rules, retrieval, outcomes. No network, no model calls (a FakeLLM stands in)."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from ara.adapters.crm import FakeSalesforce, Proposal
from ara.config import settings
from ara.conversations.extract import CallExtraction, facts_from_extraction, to_extraction_dict, validate_citations
from ara.conversations.ingest import ingest_account_calls
from ara.conversations.next_step import _parse_date, propose_next_step
from ara.facts.store import Store
from ara.feedback import rules as rules_mod
from ara.feedback.capture import diff_words, edit_distance_norm, outcome_kind, record
from ara.feedback.outcomes import ab_report, call_feature_report, label, two_proportion_z
from ara.feedback.retrieval import accepted_examples
from ara.feedback.rules import Rule, canonicalize, extract_rules, promote, similarity
from ara.feedback.show import summary
from ara.researchers.touches import check_touches, touch_map
from ara.schemas import Account, Contact, Draft, Evidence, Feedback, Interaction, Signal, Utterance

NOW = "2026-10-08T12:00:00Z"
FORD = Account(domain="ford.com", name="Ford Motor Company")


def _contact(cid: str, name: str, url: str | None, role: str = "unknown") -> Contact:
    return Contact(id=cid, account_domain="ford.com", name=name, linkedin_url=url, buying_role=role)  # type: ignore[arg-type]


CONTACTS = [
    _contact("limaye", "Parshuram Limaye", "https://www.linkedin.com/in/parshuramlimaye", "champion"),
    _contact("gumbs", "Cynthia Gumbs", "https://www.linkedin.com/in/cynthiagumbs", "blocker"),
    _contact("sayee", "Kishore Sayee", "https://www.linkedin.com/in/kishoresayee", "technical_evaluator"),
    _contact("saab", "Hadi Saab", "https://www.linkedin.com/in/hadisaab", "economic_buyer"),
]


@pytest.fixture()
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "test.sqlite")


@pytest.fixture()
def crm(tmp_path: Path) -> FakeSalesforce:
    # copy fixtures so proposal write-through never touches the repo's proposals.json
    src = settings.fixtures_dir / "crm"
    dst = tmp_path / "crm"
    dst.mkdir()
    for p in src.glob("*.json"):
        (dst / p.name).write_text(p.read_text())
    return FakeSalesforce(dst, now=NOW)


# ---------------- CRM adapter ----------------

def test_crm_lookups(crm: FakeSalesforce) -> None:
    c = crm.get_contact(linkedin_url="HTTPS://linkedin.com/in/ParshuramLimaye/")
    assert c and c.owner == "sam.patel@cognition.com"
    assert [s.sequence_name for s in c.active_sequences] == ["Q4 DevEx Leaders"]
    assert crm.get_contact(email="CGUMBS@ford.com").do_not_contact is True
    assert crm.get_contact(name="Hadi Saab").owner is None
    assert crm.get_contact(name="Nobody Here") is None
    a = crm.account_status("https://www.ford.com/")
    assert a.owner == "jordan.lee@cognition.com" and a.tier == 1 and a.product_users == 2
    assert [o["name"] for o in a.open_opportunities] == ["Ford Platform Eng pilot"]
    assert a.closed_lost_recent == [] and len(a.closed_lost_all) == 1
    assert a.abm_campaigns[0]["theme"] == "legacy migration"
    acme = crm.account_status("acme-sample.com")
    assert acme.found and not acme.open_opportunities and not acme.abm_campaigns and acme.product_users == 0
    assert crm.account_status("nope.example").found is False


def test_crm_proposals_write_through(crm: FakeSalesforce) -> None:
    p = crm.propose_update("Contact", "003Hs00000Saab01", "Title", "Senior Director, Enterprise AI Transformation",
                           "Sr Director, Enterprise AI Transformation", "quote", "https://linkedin.com/in/hadisaab", NOW)
    assert isinstance(p, Proposal) and p.status == "proposed"
    again = FakeSalesforce(crm.dir, now=NOW)
    assert [x.id for x in again.list_proposals("ford.com")] == [p.id]


# ---------------- touches ----------------

def test_touches_rules_on_fixtures(store: Store, crm: FakeSalesforce) -> None:
    touches = check_touches(FORD, CONTACTS, "run-t", "jordan.lee@cognition.com", crm, store=store, now=NOW)
    m = touch_map(touches)
    assert m["limaye"]["status"] == "suppressed"
    assert "sam.patel@cognition.com" in m["limaye"]["reason"] and "Q4 DevEx Leaders" in m["limaye"]["reason"]
    assert "2026-10-02" in m["limaye"]["reason"]
    assert m["gumbs"]["status"] == "blocked" and m["gumbs"]["kind"] == "dnc"
    assert m["saab"]["status"] == "owner_review" and "Ford Platform Eng pilot" in m["saab"]["reason"]
    assert m["sayee"]["status"] == "owner_review"  # touched 40d ago: cooldown elapsed, open opp still gates
    assert m["__account__"]["product_signups"] == 2
    assert m["saab"]["campaign_theme"] == "legacy migration"
    kinds = {t.kind for t in touches if t.contact_id is None}
    assert {"open_opportunity", "abm_campaign", "product_signups"} <= kinds
    assert len(store.touches("run-t")) == len(touches)
    assert all(t.detail.get("rule_id") for t in touches)


def test_touches_clear_control(store: Store, crm: FakeSalesforce) -> None:
    acme = Account(domain="acme-sample.com")
    touches = check_touches(acme, [Contact(id="x", account_domain="acme-sample.com", name="Pat Doe")], "run-a", "jordan.lee",
                            crm, store=store, now=NOW, persist=False)
    assert [t.status for t in touches] == ["clear"] and touches[0].kind == "none"


def test_touches_signal_override_and_run_log(store: Store, crm: FakeSalesforce) -> None:
    sayee = CONTACTS[2]
    early = "2026-09-15T12:00:00Z"  # Kishore touched 2026-08-29 -> 17 days
    base = check_touches(FORD, [sayee], "r1", "jordan.lee", crm, store=store, now=early, persist=False)
    row = next(t for t in base if t.kind == "touched_no_reply")
    assert row.status == "suppressed"
    sig = Signal(id="s1", account_domain="ford.com", cls="modernization_program", claim="Ford posts Java modernization roles",
                 quote="q", url="https://x", published_at="2026-09-10", strength=4, confidence=0.8, quote_verified=True,
                 evidence=[Evidence(source="web", tier=1, observed_at="2026-09-10")])
    over = check_touches(FORD, [sayee], "r1", "jordan.lee", crm, store=store, now=early, signals=[sig], persist=False)
    row = next(t for t in over if t.kind == "touched_no_reply")
    assert row.status == "clear" and row.reason.startswith("follow-up style")
    weak = sig.model_copy(update={"strength": 3})
    assert next(t for t in check_touches(FORD, [sayee], "r1", "jordan.lee", crm, store=store, now=early, signals=[weak],
                                         persist=False) if t.kind == "touched_no_reply").status == "suppressed"
    # own run log: a sent draft 5 days ago to Hadi suppresses him
    store.put_drafts("r0", [Draft(id="d1", account_domain="ford.com", contact_id="saab", rep_id="jordan.lee", format="email",
                                  variant="signal_led", body="hi", status="sent", created_at="2026-10-03T10:00:00Z")])
    rows = check_touches(FORD, [CONTACTS[3]], "r2", "jordan.lee", crm, store=store, now=NOW, persist=False)
    assert touch_map(rows)["saab"]["status"] == "suppressed"
    assert any(t.source == "own_run_log" and t.status == "suppressed" for t in rows)
    store.put_feedback(Feedback(id="f1", draft_id="d1", rep_id="jordan.lee", kind="sent", note="they replied, meeting booked"))
    rows = check_touches(FORD, [CONTACTS[3]], "r3", "jordan.lee", crm, store=store, now=NOW, persist=False)
    assert next(t for t in rows if t.source == "own_run_log").status == "clear"


# ---------------- conversations ----------------

def test_ingest_fixture_call(store: Store) -> None:
    its = ingest_account_calls(FORD, store, prefer_fixtures=True)
    assert len(its) == 1 and its[0].id == "fathom:918273645"
    utts = store.utterances(its[0].id)
    assert len(utts) >= 40
    assert {u.speaker_side for u in utts} == {"rep", "prospect"}
    assert utts[0].id.endswith("#u000") and utts[4].t_seconds == 50.0
    assert ingest_account_calls(Account(domain="acme-sample.com"), store, prefer_fixtures=True) == []


def _utts(n: int = 5) -> list[Utterance]:
    return [Utterance(id=f"i#u{k:03d}", interaction_id="i", speaker="A", text=f"t{k}") for k in range(n)]


def test_extraction_validation_drops_unknown_ids() -> None:
    parsed = CallExtraction.model_validate({
        "pains": [{"text": "ok", "use_case": "Dependency Upgrade", "utterance_ids": ["u001"]},
                  {"text": "bad", "utterance_ids": ["u999"]}],
        "objections": [{"category": "weird", "text": "x", "utterance_ids": ["i#u002"]}],
        "meddpicc": [{"key": "champion", "value": "A", "confidence": 2.0, "utterance_ids": ["u003"]},
                     {"key": "economic_buyer", "value": "B", "confidence": 0.5, "utterance_ids": ["u777"]}],
        "numbers_stated": [{"value": "120", "about": "Services in upgrade", "utterance_ids": ["u004"]}],
        "sentiment": "lukewarm", "sentiment_utterance_ids": ["u001", "u888"],
    })
    clean, report = validate_citations(to_extraction_dict(parsed), _utts())
    assert [p["text"] for p in clean["pains"]] == ["ok"] and clean["pains"][0]["utterance_ids"] == ["i#u001"]
    assert clean["pains"][0]["use_case"] == "dependency_upgrade"
    assert clean["objections"][0]["category"] == "other"
    assert clean["meddpicc"]["champion"]["confidence"] == 1.0 and clean["meddpicc"]["champion"]["utterance_ids"] == ["i#u003"]
    assert clean["meddpicc"]["economic_buyer"]["value"] is None
    assert clean["sentiment"] == {"label": "warm", "utterance_ids": ["i#u001"]}
    assert len(report["dropped"]) == 2 and set(report["unknown_ids"]) == {"u999", "u777", "u888"}
    it = Interaction(id="i", account_domain="ford.com", kind="call", source="fathom", at="2026-10-02T16:00:00Z", url="https://f/1")
    facts = facts_from_extraction(it, _utts(), clean)
    assert len(facts) == 1 and facts[0].field == "call.services_in_upgrade" and facts[0].evidence[0].tier == 1
    assert facts[0].evidence[0].quote == "t4" and 0 < facts[0].confidence <= 0.95


INLINE_EXTRACTION = {
    "pains": [{"text": "Java 8 to 17 upgrade across 120 services", "use_case": "dependency_upgrade", "utterance_ids": ["u004"]}],
    "objections": [
        {"category": "security", "text": "VPC with private subnets and no public egress", "utterance_ids": ["u017", "u019"]},
        {"category": "security", "text": "Does Devin train on our code", "utterance_ids": ["u021"]},
        {"category": "prior_tool", "text": "AI assistant showed no measurable gain", "utterance_ids": ["u011"]},
    ],
    "commitments": [
        {"who": "Jordan Lee", "what": "Send a scoped estimate for the Java 8 to 17 upgrade", "due": "Friday the ninth (end of next week)",
         "utterance_ids": ["u031", "u040"]},
        {"who": "Jordan Lee", "what": "Send the security packet with architecture doc and training policy", "due": "end of next week",
         "utterance_ids": ["u018", "u022", "u040"]},
        {"who": "Kishore Sayee", "what": "Send the service inventory", "due": "Monday", "utterance_ids": ["u033"]},
        {"who": "Parshuram Limaye", "what": "Introduce Vivek if security answers hold up", "due": None, "utterance_ids": ["u034"]},
    ],
    "asks": [
        {"text": "Scoped estimate for the whole Java upgrade", "by_whom": "Kishore Sayee", "artifact": "scoped estimate", "utterance_ids": ["u029"]},
        {"text": "Confirm VPC deployment supports private subnets", "by_whom": "Kishore Sayee", "artifact": "architecture doc", "utterance_ids": ["u019"]},
        {"text": "List of the 120 services", "by_whom": "Jordan Lee", "artifact": "service inventory", "utterance_ids": ["u032"]},
    ],
    "people_mentioned": [
        {"name": "Hadi Saab", "role_hint": "runs enterprise AI transformation", "on_call": False, "utterance_ids": ["u023"]},
        {"name": "Vivek", "role_hint": "leads AppSec", "on_call": False, "utterance_ids": ["u034"]},
    ],
    "meddpicc": {k: {"value": None, "confidence": 0.0, "utterance_ids": []} for k in
                 ("metrics", "economic_buyer", "decision_criteria", "decision_process", "paper_process", "identified_pain", "champion", "competition")},
    "competitors_tools": [{"name": "GitHub Copilot agent mode", "sentiment": "negative", "utterance_ids": ["u036"]}],
    "numbers_stated": [{"value": "120", "about": "services in Java upgrade", "utterance_ids": ["u004"]},
                       {"value": "2,400", "about": "developers", "utterance_ids": ["u007"]}],
    "sentiment": {"label": "warm", "utterance_ids": ["u015"]},
    "summary": "Discovery call on a Java upgrade.",
}


def _assert_ford_next_step(ns: dict) -> None:
    step = ns["step"]
    assert step["rule"] == "deliver_artifact"
    assert "estimate" in step["artifact"].lower()
    assert step["their_deadline"] == "2026-10-09"
    assert step["contact_id"] == "sayee"
    assert ns["draft_request"]["variant"] == "call_led" and ns["draft_request"]["format"] == "email"
    assert any("estimate" in m.lower() for m in ns["draft_request"]["must_include"])
    sec = next(a for a in ns["alternatives"] if a["rule"] == "security_note")
    assert "Vivek" in sec["action"] and sec["contact_id"] == "gumbs"
    assert any(e["quote"] for e in ns["evidence"])
    add = next(a for a in ns["alternatives"] if a["rule"] == "add_to_buying_map")
    assert "Vivek" in add["action"] and "Hadi" not in add["action"]  # Hadi is already a contact
    rem = next(a for a in ns["alternatives"] if a["rule"] == "commitment_reminder")
    assert any(c["remind_on"] == "2026-10-07" for c in rem["commitments"])
    assert "pilot_scoping" in ns["rules_fired"]
    assert ns["crm_task"]["field"] == "NextStep" and ns["crm_task"]["status"] == "proposed"


def test_next_step_on_fixture_call(store: Store) -> None:
    it = ingest_account_calls(FORD, store, prefer_fixtures=True)[0]
    utts = store.utterances(it.id)
    clean, report = validate_citations(INLINE_EXTRACTION, utts)
    assert not report["dropped"]
    it.extracted = clean
    store.put_interaction(it, utts)
    ns = propose_next_step(FORD, store.interactions("ford.com"), CONTACTS, "run-n", store=store, write_rationale=False)
    _assert_ford_next_step(ns)
    saved = settings.fixtures_dir / "calls" / "ford_discovery_2026-10-02.extracted.json"
    if saved.exists():  # the real Opus extraction, if the smoke run left it behind
        it.extracted = json.loads(saved.read_text())
        store.put_interaction(it, utts)
        _assert_ford_next_step(propose_next_step(FORD, store.interactions("ford.com"), CONTACTS, "run-n2", store=store, write_rationale=False))


def test_next_step_other_rules(store: Store) -> None:
    it = Interaction(id="i2", account_domain="ford.com", kind="call", source="fathom", at="2026-09-20T10:00:00Z")
    utts = [Utterance(id="i2#u000", interaction_id="i2", speaker="Jordan Lee", speaker_side="rep", text="Hello"),
            Utterance(id="i2#u001", interaction_id="i2", speaker="Kishore Sayee", speaker_side="prospect", text="Copilot works well for us.")]
    it.extracted = {"competitors_tools": [{"name": "Copilot", "sentiment": "positive", "utterance_ids": ["i2#u001"]}],
                    "sentiment": {"label": "cold", "utterance_ids": ["i2#u001"]},
                    "meddpicc": {"champion": {"value": "Kishore Sayee", "confidence": 0.8, "utterance_ids": ["i2#u001"]},
                                 "economic_buyer": {"value": None, "confidence": 0, "utterance_ids": []}}}
    store.put_interaction(it, utts)
    ns = propose_next_step(FORD, [it], CONTACTS, "run-o", store=store, write_rationale=False)
    assert ns["rules_fired"] == ["exec_touch", "battle_card_reframe", "pause_then_value_touch"]
    assert ns["step"]["contact_id"] == "sayee" and ns["draft_request"]["format"] == "internal_forward"
    assert propose_next_step(FORD, [], CONTACTS, "run-e", store=store, write_rationale=False)["step"] is None


def test_parse_relative_dates() -> None:
    a = date(2026, 10, 2)
    assert _parse_date("Friday the ninth", a) == date(2026, 10, 9)
    assert _parse_date("end of next week", a) == date(2026, 10, 9)
    assert _parse_date("Monday", a) == date(2026, 10, 5)
    assert _parse_date("tonight", a) == a
    assert _parse_date("2026-12-01T00:00:00Z", a) == date(2026, 12, 1)
    assert _parse_date("whenever", a) is None


# ---------------- feedback: capture ----------------

def test_edit_distance_and_diff() -> None:
    assert edit_distance_norm("a b c d", "a b c d") == 0.0
    assert edit_distance_norm("", "") == 0.0
    assert edit_distance_norm("a b c d", "a b x d") == 0.5  # one replace = 1 delete + 1 insert over 4
    assert edit_distance_norm("hello", "completely different text here") == 1.0
    ops = diff_words("I hope this finds you well", "I hope this helps")
    assert ("=", "I hope this") in ops and ("-", "finds you well") in ops and ("+", "helps") in ops
    assert outcome_kind(Feedback(id="x", draft_id="d", rep_id="r", kind="thumbs_up", note="They replied today")) == "replied"
    assert outcome_kind(Feedback(id="x", draft_id="d", rep_id="r", kind="sent", note="meeting booked for Tue")) == "meeting"
    assert outcome_kind(Feedback(id="x", draft_id="d", rep_id="r", kind="sent")) == "sent"
    assert outcome_kind(Feedback(id="x", draft_id="d", rep_id="r", kind="skip")) is None


# ---------------- feedback: rules ----------------

class FakeLLM:
    """Deterministic stand-in: proposes one rule per feedback item, judges consistency by keyword."""

    def __init__(self) -> None:
        self.calls = 0
        self.ledger = type("L", (), {"anthropic_usd": 0.0, "calls": 0})()

    def structured(self, schema, user, system="", **kw):  # noqa: ANN001
        self.calls += 1
        if schema is rules_mod.ProposedRules:
            if "NOTE:" in user:
                return schema(rules=[rules_mod.ProposedRule(text="Never open with the prospect's job title", scope="rep")])
            return schema(rules=[rules_mod.ProposedRule(text="Do not open with the prospect's job title.", scope="rep")])
        if schema is rules_mod.Consistency:
            return schema(verdict="consistent" if "SVP" in user and "AFTER:\nHi" in user else "not_applicable")
        return None

    def text(self, user, system="", **kw):  # noqa: ANN001
        return "rationale"


def test_rule_canonicalization_and_thresholds(store: Store, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(rules_mod, "rules_path", lambda rep: tmp_path / "reps" / rep / "rules.yaml")
    existing = [Rule(id="r1", text="Do not open with the prospect's job title", scope="rep", scope_id="jordan")]
    assert similarity("Never open with the prospect's job title", "Do not open with the prospect's job title") > 0.8
    assert canonicalize("Never open with the prospect's job title.", existing) is existing[0]
    assert canonicalize("Keep subject lines under four words", existing) is None
    # promotion arithmetic
    assert promote(Rule(id="a", text="t", support=6, applicable=8)) == "active"
    assert promote(Rule(id="b", text="t", support=5, applicable=8)) == "candidate"
    assert promote(Rule(id="c", text="t", support=7, applicable=7)) == "candidate"  # applicable < 8
    assert promote(Rule(id="d", text="t", support=1, applicable=1, source="note")) == "active"
    assert promote(Rule(id="e", text="t", support=9, applicable=9, status="active", contradictions=3)) == "retired"
    # end to end with the fake model: 3 edits + 1 note collapse to one rule
    for k in range(3):
        store.put_drafts("r", [Draft(id=f"d{k}", account_domain="ford.com", contact_id="limaye", rep_id="jordan", format="email",
                                     variant="signal_led", body="x")])
        record(Feedback(id=f"e{k}", draft_id=f"d{k}", rep_id="jordan", kind="edit",
                        before=f"As SVP Cloud Transformation at Ford you must be busy. Note {k} about the platform.",
                        after=f"Hi Parshuram, saw the Java note {k}. Worth a look at the platform?"), store)
    record(Feedback(id="n1", draft_id="d0", rep_id="jordan", kind="thumbs_down", note="stop opening with their title"), store)
    record(Feedback(id="tiny", draft_id="d1", rep_id="jordan", kind="edit",
                    before="Hi Parshuram, hope the Java upgrade is going well this quarter and the team is fine.",
                    after="Hi Parshuram, hope the Java upgrade is going smoothly this quarter and the team is fine."), store)
    llm = FakeLLM()
    out = extract_rules("jordan", llm, store=store)
    assert len(out) == 1
    r = out[0]
    assert r.source == "note" and r.status == "active"
    assert set(r.evidence_ids) == {"e0", "e1", "e2", "n1"} and r.support == 4 and r.applicable == 4 and r.confidence == 1.0
    assert "tiny" not in r.evaluated_ids  # below the 0.15 distance gate
    assert (tmp_path / "reps" / "jordan" / "rules.yaml").exists()
    assert rules_mod.active_rules("jordan") == [r.text]
    assert rules_mod.active_rules("jordan", persona="ciso") == [r.text]
    calls = llm.calls
    again = extract_rules("jordan", llm, store=store)  # idempotent: nothing new to mine or evaluate
    assert again[0].support == 4 and llm.calls == calls


# ---------------- feedback: retrieval + outcomes + show ----------------

def _seed_drafts(store: Store, n_signal: int = 12, n_warm: int = 12) -> None:
    k = 0
    for variant, n, replies in (("signal_led", n_signal, 9), ("warm_path_led", n_warm, 2)):
        for i in range(n):
            did = f"{variant}-{i}"
            store.put_drafts("r", [Draft(id=did, account_domain="ford.com", contact_id="limaye", rep_id="jordan", format="email",
                                         variant=variant, body=f"Body {variant} {i} about Java services", subject="Java",
                                         status="sent", created_at=f"2026-09-{(i % 28) + 1:02d}T10:00:00Z")])
            store.put_feedback(Feedback(id=f"s{k}", draft_id=did, rep_id="jordan", kind="sent"))
            k += 1
            if i < replies:
                store.put_feedback(Feedback(id=f"rp{k}", draft_id=did, rep_id="jordan", kind="thumbs_up", note="replied"))
                k += 1


def test_outcomes_thresholds(store: Store) -> None:
    assert label(5, 0.001) == "insufficient" and label(10, 0.001) == "candidate" and label(30, 0.04) == "rule"
    assert label(30, 0.2) == "candidate"
    z, p = two_proportion_z(9, 12, 2, 12)
    assert z and z > 2 and p is not None and p < 0.05
    assert two_proportion_z(0, 0, 1, 2) == (None, None)
    _seed_drafts(store)
    rep = ab_report(store, "jordan")
    c = rep["cells"]["signal_led|email"]
    assert c["sent"] == 12 and c["replied"] == 9 and c["reply_rate"] == 0.75 and c["label"] == "candidate"
    assert rep["ranked"][0] == "signal_led|email" and rep["totals"]["replied"] == 11
    assert rep["cells"]["warm_path_led|email"]["label"] == "candidate"


def test_call_feature_report(store: Store) -> None:
    for i in range(12):
        iid = f"c{i}"
        booked = i % 3 != 0
        dom = f"acct{i}.example"  # one account per call so "a later interaction exists" never fires here
        store.put_account(Account(domain=dom))
        it = Interaction(id=iid, account_domain=dom, kind="call", source="fathom", at=f"2026-08-{i + 1:02d}T10:00:00Z",
                         extracted={"commitments": [{"who": "Jordan Lee", "what": "send", "due": "2026-09-01" if booked else None, "utterance_ids": []}],
                                    "pains": [{"text": "p", "use_case": "dependency_upgrade" if booked else None, "utterance_ids": []}],
                                    "objections": [{"category": "security", "text": "x", "utterance_ids": []}] if i % 2 else []})
        utts = [Utterance(id=f"{iid}#u000", interaction_id=iid, speaker="Jordan Lee", speaker_side="rep",
                          text="I will send the estimate. One of our customers cut it in half." if booked else "Hello? How are you? Busy?")]
        store.put_interaction(it, utts)
    rep = call_feature_report(store)
    assert rep["n_calls"] == 12
    pat = rep["patterns"]["use_case_named"]
    assert pat["table"] == [[8, 0], [0, 4]] and pat["p"] is not None and pat["p"] < 0.05 and pat["label"] == "candidate"
    assert rep["patterns"]["objection:security"]["label"] == "candidate"
    assert rep["patterns"]["proof_point_cited"]["with_rate"] == 1.0


def test_accepted_examples_and_summary(store: Store, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(rules_mod, "rules_path", lambda rep: tmp_path / "reps" / rep / "rules.yaml")
    _seed_drafts(store, 3, 2)
    store.put_contacts("r", [CONTACTS[0]])
    store.put_feedback(Feedback(id="ed", draft_id="signal_led-0", rep_id="jordan", kind="edit", before="Body", after="Edited body about Java"))
    store.put_drafts("r", [Draft(id="rej", account_domain="ford.com", contact_id="limaye", rep_id="jordan", format="email",
                                 variant="use_case_led", body="nope", status="rejected")])
    ex = accepted_examples("jordan", persona="champion", k=3, store=store, query="Java services")
    assert len(ex) == 3 and all(d.status == "sent" for d in ex)
    ex = accepted_examples("jordan", persona="champion", k=10, store=store, query="Java services")
    assert len(ex) == 5 and "rej" not in {d.id for d in ex}
    edited = next(d for d in ex if d.id == "signal_led-0")
    assert edited.body == "Edited body about Java" and edited.checks["edited_by_rep"] is True
    assert accepted_examples("jordan", None, k=10, store=store, format="linkedin_note") == []
    md = summary("jordan", store=store)
    assert md.startswith("# Learning summary for jordan") and "signal_led" in md and "A/B cells" in md
