"""Drafter behaviour with a fake model: offers read as sentences, dashes are sanitized without artifacts, the greeting,
opener, route-framing and cross-channel checks gate drafts, the lead signal and route are chosen per contact, cold vs
warm framing changes the prompt, and a draft that fails its checks never comes back (it is stored as rejected)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

import ara.facts.store as store_mod
from ara.drafting import checks, drafter
from ara.drafting.checks import run_checks
from ara.positioning.loader import load_kb
from ara.schemas import Account, Connector, Contact, Draft, Evidence, Signal, WarmPath

ROOT = Path(__file__).resolve().parent.parent
FORD = Account(domain="ford.com", name="Ford Motor Company", industries=["Automotive"])
EV = Evidence(source="crustdata.job_search", tier=1, url="https://jobs.example/1", quote="q")
SIG_COSMOS = Signal(id="s-cosmos", account_domain="ford.com", cls="modernization_program", strength=5, confidence=0.94,
                    claim="Modernization program: Job post 'Software Engineering Manager' mentions mainframe. Named program COSMOS",
                    quote="COSMOS, a modern global inventory management platform that replaces six legacy mainframe applications",
                    url="https://jobs.example/cosmos", published_at="2026-09-30", evidence=[EV], quote_verified=True,
                    devin_use_case="Devin translates mainframe inventory logic into Java/GCP services.", proof_point="itau")
SIG_DEVEX = Signal(id="s-devex", account_domain="ford.com", cls="devex_platform_org", strength=4, confidence=0.8, contact_id="p-lim",
                   claim="Developer experience or platform org: Parshuram Limaye is SVP, Cloud Transformation, SRE and Developer Experience",
                   quote="SVP - Global Head of Cloud Transformation, SRE and Developer Experience", url="https://linkedin.com/in/plimaye",
                   published_at="2026-01-01", evidence=[EV], quote_verified=True)
SIG_WEAK = Signal(id="s-weak", account_domain="ford.com", cls="earnings_tech_forward", strength=1, confidence=0.95, claim="weak",
                  quote="software", url="https://news.example/1", evidence=[EV], quote_verified=True)
LIMAYE = Contact(id="p-lim", account_domain="ford.com", name="Parshuram Limaye", title="SVP Cloud Transformation, SRE and Developer Experience",
                 buying_role="champion", seniority="Vice President")
AKSHARA = Contact(id="p-aks", account_domain="ford.com", name="Akshara Venkatesh", title="Chief Software Architect", buying_role="economic_buyer")
PRIYA = WarmPath(id="wp-priya", account_domain="ford.com", type="mutual_connection", target_contact_id="p-lim",
                 via="Priya Raghunathan (Director, Cloud Platform Engineering, Ford)", via_url="https://linkedin.com/in/priya",
                 route="Ask Priya, one of your connections, whether they work with Parshuram Limaye: Priya is at Ford.", score=0.45,
                 connector=Connector(name="Priya Raghunathan", in_rep_network=True, basis="colleague_at_account"),
                 evidence=[Evidence(source="rep_network:anmol", tier=2)])
VENDOR = WarmPath(id="wp-vendor", account_domain="ford.com", type="vendor_cluster", target_contact_id="p-lim", via="Spartan Carrier Group",
                  route="Ford engineers react to Spartan Carrier Group's posts", score=0.9, evidence=[Evidence(source="crustdata", tier=2)])
STRANGER = WarmPath(id="wp-stranger", account_domain="ford.com", type="mutual_connection", target_contact_id="p-aks", via="Someone Else",
                    route="Someone Else is in both your orbit and Akshara's", score=0.8,
                    connector=Connector(name="Someone Else", in_rep_network=False, basis="shared_engager"), evidence=[Evidence(source="x", tier=2)])
ACCOUNT_WIDE = WarmPath(id="wp-alumni", account_domain="ford.com", type="alumni_bridge", target_contact_id=None, via="Charity Quinn (Cognition; ex-Ford)",
                        route="Ask Charity who they still know", score=0.5, evidence=[Evidence(source="x", tier=2)])


@pytest.fixture()
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> store_mod.Store:
    s = store_mod.Store(tmp_path / "t.sqlite")
    monkeypatch.setattr(store_mod, "_store", s)
    return s


@pytest.fixture(scope="module")
def kb():
    return load_kb()


# ---------------------------------------------------------------- offers and sanitize

def test_candidate_offers_are_sentences():
    offers = drafter.candidate_offers(Account(domain="ford.com", name="Ford"), [SIG_COSMOS, SIG_DEVEX], [])
    assert offers == ["a scoped estimate for the legacy migration you are running, built from what you have described publicly"]
    assert all(re.match(r"^a (scoped estimate for|DeepWiki|Devin Review) ", o) for o in offers)
    assert not any("devin translates" in o for o in offers)     # never the model's use-case sentence
    assert drafter.candidate_offers(Account(domain="x.com"), [], []) == [
        "a scoped estimate for the migration or upgrade you are planning, built with Cognition's estimator method"]
    assert all(cls in drafter.OFFER_BY_CLASS for cls in ("modernization_program", "oncall_toil", "ai_native_mandate", "efficiency_pressure"))


@pytest.mark.parametrize("raw,clean", [
    ("one — two", "one, two"),
    ("one – two", "one, two"),
    ("one -- two", "one, two"),
    ("one--two", "one, two"),
    ("one ― two ⸺ three", "one, two, three"),
    ("done — , next", "done, next"),
    ("done, — next", "done, next"),
    ("the end —", "the end"),
    ("ask — ?", "ask?"),
    ("Hi Sam,\n\nA line — with a dash.\n\n- Anmol", "Hi Sam,\n\nA line, with a dash.\n\n- Anmol"),
    ("on-call and Java 8-to-17 keep their hyphens", "on-call and Java 8-to-17 keep their hyphens"),
])
def test_sanitize_every_dash_without_artifacts(raw: str, clean: str):
    out = drafter.sanitize(raw)
    assert out == clean
    assert ", ," not in out and " ," not in out and not checks._DASH.search(out)


def test_dash_check_covers_every_dash_form(kb):
    for ch in ("—", "–", "‒", "―", "⸺", "⸻"):
        d = Draft(id="d", account_domain="a.com", contact_id="c", rep_id="r", format="email", variant="signal_led", subject="x", body=f"one {ch} two")
        assert not checks.c_no_em_dash(d, {})["passed"], ch
    for body in ("one -- two", "one--two"):
        d = Draft(id="d", account_domain="a.com", contact_id="c", rep_id="r", format="email", variant="signal_led", subject="x", body=body)
        assert not checks.c_no_em_dash(d, {})["passed"], body
    d = Draft(id="d", account_domain="a.com", contact_id="c", rep_id="r", format="email", variant="signal_led", subject="java 8-to-17", body="on-call\n\n- Anmol")
    assert checks.c_no_em_dash(d, {})["passed"]
    d.subject = "java — upgrade"
    assert not checks.c_no_em_dash(d, {})["passed"]


# ---------------------------------------------------------------- the new checks

def _d(body: str, fmt: str = "email", **kw: Any) -> Draft:
    base = dict(id="d", account_domain="ford.com", contact_id="p-lim", rep_id="anmol", format=fmt, variant="signal_led", subject="cosmos", body=body)
    base.update(kw)
    return Draft(**base)


def test_greeting_must_be_hi_first_name():
    ctx = {"contact_first_name": "Parshuram", "rep_first_name": "Anmol"}
    assert checks.c_greeting_signoff(_d("Hi Parshuram,\n\nCOSMOS is big.\n\n- Anmol"), ctx)["passed"]
    assert not checks.c_greeting_signoff(_d("hi Parshuram,\n\nCOSMOS is big."), ctx)["passed"]
    assert not checks.c_greeting_signoff(_d("Hey Parshuram,\n\nCOSMOS is big."), ctx)["passed"]
    assert not checks.c_greeting_signoff(_d("Hi Parshuram\n\nCOSMOS is big."), ctx)["passed"]
    assert not checks.c_greeting_signoff(_d("COSMOS is big with no greeting."), ctx)["passed"]
    assert checks.c_greeting_signoff(_d("COSMOS is big; a note may skip the greeting.", fmt="linkedin_note"), ctx)["passed"]
    assert checks.c_greeting_signoff(_d("Hi Parshuram, a note on one line works too.", fmt="linkedin_note"), ctx)["passed"]
    # the internal forward is the champion's own note: no greeting to them, no sign-off
    assert checks.c_greeting_signoff(_d("COSMOS replaces six mainframes. Cognition offered a scoped estimate. Worth a look?", fmt="internal_forward"), ctx)["passed"]
    r = checks.c_greeting_signoff(_d("COSMOS replaces six mainframes.\n\n- Parshuram", fmt="internal_forward"), ctx)
    assert not r["passed"] and "sign-off" in r["detail"]
    assert not checks.c_greeting_signoff(_d("Hi Parshuram,\n\nforward text", fmt="internal_forward"), ctx)["passed"]


def test_opener_bans_quick_one_and_vendor_cluster():
    assert not checks.c_opener(_d("Hi Parshuram,\n\nQuick one. COSMOS is big."), {})["passed"]
    assert not checks.c_opener(_d("Hi Parshuram, Quick question about COSMOS.", fmt="linkedin_note"), {})["passed"]
    assert not checks.c_opener(_d("Hi Parshuram,\n\nHope you are well. COSMOS is big."), {})["passed"]
    assert not checks.c_opener(_d("Hi Parshuram,\n\nI noticed COSMOS is big."), {})["passed"]
    r = checks.c_opener(_d("Hi Parshuram,\n\nA few Ford engineers follow Spartan Carrier Group, which is how your team came up."), {})
    assert not r["passed"] and "vendor-cluster" in r["detail"]
    assert checks.c_opener(_d("Hi Parshuram,\n\nCOSMOS replacing six mainframe applications is a big bet."), {})["passed"]


def test_route_framing_cold_vs_warm():
    cold = {"route_kind": "cold"}
    assert checks.c_route_framing(_d("Hi Parshuram,\n\nCOSMOS is big. Which service goes first?"), cold)["passed"]
    assert not checks.c_route_framing(_d("Hi Parshuram,\n\nPriya suggested I reach out about COSMOS."), cold)["passed"]
    assert not checks.c_route_framing(_d("Hi Parshuram,\n\nHappy to get an intro to the right person."), cold)["passed"]
    assert not checks.c_route_framing(_d("Hi Parshuram,\n\nYou look like the decision maker for COSMOS."), cold)["passed"]
    warm = {"route_kind": "warm_via", "connector_name": "Priya Raghunathan"}
    ok = _d("Hi Parshuram,\n\nI am connected with Priya Raghunathan on your cloud team. COSMOS is big. Which service goes first?",
            blurb="Anmol at Cognition works on Devin for migration backlogs.\nHe offered a scoped estimate for COSMOS.")
    assert checks.c_route_framing(ok, warm)["passed"]
    r = checks.c_route_framing(_d("Hi Parshuram,\n\nCOSMOS is big. Which service goes first?", blurb="x"), warm)
    assert not r["passed"] and "not named" in r["detail"]
    r = checks.c_route_framing(_d("Hi Parshuram,\n\nPriya Raghunathan suggested I write. COSMOS is big.", blurb="x"), warm)
    assert not r["passed"] and "invents" in r["detail"]
    r = checks.c_route_framing(_d("Hi Parshuram,\n\nI am connected with Priya Raghunathan. COSMOS is big."), warm)
    assert not r["passed"] and "blurb" in r["detail"]
    assert checks.c_route_framing(_d("Hi Parshuram,\n\nI am connected with Priya Raghunathan. COSMOS is big.", fmt="linkedin_message"), warm)["passed"]
    assert checks.c_route_framing(_d("anything"), {})["passed"]


def test_channel_consistency_same_lead_signal_and_ask():
    email_ask = "Which of the six mainframe applications moves first?"
    ctx = {"lead_signal_id": "s-cosmos", "shared_ask": email_ask}
    li = _d("Hi Parshuram, COSMOS retires six mainframe apps. Which of the six applications moves first?", fmt="linkedin_message", signal_ids=["s-cosmos"])
    assert checks.c_channel_consistency(li, ctx)["passed"]
    r = checks.c_channel_consistency(_d("Hi Parshuram, COSMOS is big. Do you want a demo of Devin?", fmt="linkedin_message", signal_ids=["s-cosmos"]), ctx)
    assert not r["passed"] and "ask differs" in r["detail"]
    r = checks.c_channel_consistency(_d("Hi Parshuram, something else. Which application moves first?", fmt="linkedin_message", signal_ids=["s-devex"]), ctx)
    assert not r["passed"] and "lead signal" in r["detail"]
    # the email itself (no shared ask yet) only needs the lead signal; note and forward carry no ask
    assert checks.c_channel_consistency(_d("Hi Parshuram,\n\nCOSMOS. Which app first?", signal_ids=["s-cosmos"]), {"lead_signal_id": "s-cosmos"})["passed"]
    assert checks.c_channel_consistency(_d("COSMOS retires six mainframe apps.", fmt="linkedin_note", signal_ids=["s-cosmos"]), ctx)["passed"]
    assert checks.c_channel_consistency(_d("x", variant="use_case_led"), ctx)["passed"]
    assert checks.c_channel_consistency(_d("x"), {})["passed"]


def test_run_checks_passes_extra_ctx_and_stamps_survive(kb):
    d = _d("hi Parshuram,\n\nQuick one. COSMOS is big.", signal_ids=["s-cosmos"])
    run_checks(d, [], kb, llm_checks=False, signals=[SIG_COSMOS], contact_first_name="Parshuram", route_kind="cold", lead_signal_id="s-cosmos")
    assert not d.checks["greeting_signoff"]["passed"] and not d.checks["opener"]["passed"]
    assert d.checks["route_framing"]["passed"] and d.checks["channel_consistency"]["passed"]
    assert d.passed_all_checks is False


# ---------------------------------------------------------------- routes

def test_route_for_contact_uses_own_route_only_and_never_a_stranger_or_vendor():
    assert drafter.route_for_contact(LIMAYE, [VENDOR, PRIYA, ACCOUNT_WIDE])[0] == "warm_via"
    assert drafter.route_for_contact(LIMAYE, [VENDOR])[0] == "cold"                       # vendor cluster is never a route
    assert drafter.route_for_contact(AKSHARA, [STRANGER, ACCOUNT_WIDE, PRIYA])[0] == "cold"  # a stranger, an account-wide bridge, someone else's route
    direct = PRIYA.model_copy(update={"type": "first_degree", "reciprocity": True, "connector": None})
    assert drafter.route_for_contact(LIMAYE, [direct])[0] == "warm_direct"
    colleague = ACCOUNT_WIDE.model_copy(update={"target_contact_id": "p-lim"})
    assert drafter.route_for_contact(LIMAYE, [colleague])[0] == "colleague_via"
    assert drafter.route_kind_from_route({"type": "cold"}) == "cold"
    assert drafter.route_kind_from_route({"type": "warm", "_direct": True}) == "warm_direct"
    assert drafter.route_kind_from_route({"type": "warm", "through_rep": {"rep": "jordan", "name": "Jordan"}}) == "colleague_via"
    assert drafter.route_kind_from_route({"type": "warm"}) == "warm_via"


# ---------------------------------------------------------------- the drafter with a fake model

class FakeLLM:
    """Writes a passable draft from the prompt it is given; records prompts; can be told to misbehave once."""

    def __init__(self, bad_first: set[str] | None = None, generic_first: set[str] | None = None, always_bad: set[str] | None = None):
        self.prompts: list[str] = []
        self.bad_first = set(bad_first or [])
        self.always_bad = set(always_bad or [])
        self.calls: dict[str, int] = {}

    def structured(self, schema, user: str, system: str = "", **kw: Any):
        self.prompts.append(user)
        fmt = re.search(r"FORMAT: (\w+)", user).group(1)
        variant = re.search(r"VARIANT: (\w+)", user).group(1)
        key = f"{fmt}/{variant}"
        self.calls[key] = self.calls.get(key, 0) + 1
        first = re.search(r'"first_name": "([^"]+)"', user).group(1)
        route = re.search(r"ROUTE: (\w+)", user).group(1)
        lead = re.search(r"id=(\S+) \[LEAD SIGNAL", user)
        lead_id = lead.group(1) if lead else None
        offer = [ln[2:] for ln in user.splitlines() if ln.startswith("- a scoped estimate") or ln.startswith("- a DeepWiki") or ln.startswith("- a Devin Review")][0]
        shared = re.search(r'<shared_ask>(.*?)</shared_ask>', user, re.DOTALL)
        ask = shared.group(1).strip() if shared else "Which of the six applications moves first?"
        if lead_id == "s-devex":
            obs = "Your remit now spans cloud transformation, SRE and developer experience across Ford."
        else:
            obs = "COSMOS replacing six legacy mainframe applications with a Java and GCP build is a big bet for Ford."
        broken = key in self.always_bad or (key in self.bad_first and self.calls[key] == 1)
        opener = "Quick one. " if broken else ""
        greet = "hi" if broken else "Hi"
        connector = ""
        blurb = ""
        if route in ("warm_via", "colleague_via"):
            connector = "I am connected with Priya Raghunathan on your cloud team, and " if route == "warm_via" else "My colleague Charity Quinn at Cognition used to work at Ford, and "
            obs = obs[0].lower() + obs[1:]
            blurb = "Anmol at Cognition works on Devin for migration backlogs.\nHe can send a scoped estimate for COSMOS."
        proof = "Itau Unibanco moved .NET to Java 6x faster with Devin."
        if fmt == "email":
            body = f"{greet} {first},\n\n{opener}{connector}{obs} {proof} I can send a scoped estimate for the legacy migration you are running. {ask}\n\n- Anmol"
            subject = "cosmos migration"
        elif fmt == "email_followup":
            body = f"{greet} {first},\n\nShort add to my last note on COSMOS. {proof} The scoped estimate offer stands. {ask}\n\n- Anmol"
            subject = ""
        elif fmt == "linkedin_message":
            body = f"{greet} {first},\n\n{opener}{connector}{obs} {proof} I can send a scoped estimate. {ask}"
            subject = ""
        elif fmt == "linkedin_note":
            body = f"{opener}{obs} Most teams just keep patching."
            subject = ""
            ask = ""
        else:
            body = f"{obs} Cognition offered a scoped estimate for the migration, based on what we have described publicly. It shows us output on our code before we commit budget."
            subject = ""
            ask = ""
        return schema(subject=subject, body=body, ask=ask, blurb=blurb if fmt == "email" else "", offer=offer,
                      signal_ids_used=[lead_id] if lead_id else [], claims=[{"text": obs, "support": lead_id or "kb:itau"}, {"text": proof, "support": "kb:itau"}])


def _patch_llm(monkeypatch: pytest.MonkeyPatch, llm: FakeLLM) -> None:
    monkeypatch.setattr(drafter, "get_llm", lambda: llm)
    monkeypatch.setattr(drafter, "_top_public_repo", lambda org: None)
    # these tests exercise the drafter's own gates; the rep's taught rules (context/reps/anmol/rules.yaml) are covered elsewhere
    monkeypatch.setattr(drafter, "_rule_objects", lambda *a, **k: [])
    monkeypatch.setattr(drafter, "_team_examples", lambda *a, **k: [])


def test_cold_contact_gets_cold_framing_lead_signal_and_shared_ask(monkeypatch: pytest.MonkeyPatch, store: store_mod.Store, kb):
    llm = FakeLLM()
    _patch_llm(monkeypatch, llm)
    out = drafter.draft_for_contact(FORD, AKSHARA, [SIG_COSMOS, SIG_DEVEX, SIG_WEAK], [STRANGER, VENDOR, ACCOUNT_WIDE], [], kb,
                                    rep_id="anmol", run_id="r1", llm_checks=False, apply_voice=False)
    assert {(d.format, d.variant) for d in out} == {("email", "signal_led"), ("email", "use_case_led"), ("email_followup", "signal_led"),
                                                    ("linkedin_note", "signal_led"), ("linkedin_message", "signal_led"), ("internal_forward", "signal_led")}
    assert all(drafter._cleared(d) and d.checks["genericity_judge"].get("skipped") for d in out)   # judge skipped: llm_checks=False
    assert all(d.route_kind == "cold" and d.checks["route_kind"]["detail"] == "cold" for d in out)
    assert all(d.checks["lead_signal_id"]["detail"] == "s-cosmos" and d.checks["lead_signal_cls"]["detail"] == "modernization_program" for d in out)
    assert all(d.warm_path_id is None and d.blurb is None for d in out)
    assert all(p.startswith("FORMAT") and "ROUTE: cold" in p for p in llm.prompts)
    assert not any("Spartan" in p or "Someone Else" in p or "Charity" in p for p in llm.prompts)   # vendor cluster, stranger, account-wide: never in the prompt
    assert not any("id=s-weak" in p for p in llm.prompts)                                             # under the floor: never offered to the model
    assert llm.prompts[0].startswith("FORMAT: email  VARIANT: signal_led")                            # the anchor email goes first
    email = next(d for d in out if d.format == "email" and d.variant == "signal_led")
    li = next(d for d in out if d.format == "linkedin_message")
    assert email.ask and email.ask == li.ask and email.ask in li.body
    assert email.body.startswith("Hi Akshara,\n") and li.body.startswith("Hi Akshara,\n")
    assert "SHARED ASK" in [p for p in llm.prompts if "FORMAT: linkedin_message" in p][0]
    assert store.drafts(run_id="r1") and all(d.status == "draft" for d in store.drafts(run_id="r1"))
    assert "a scoped estimate for the legacy migration you are running" in email.offer


def test_warm_contact_names_the_connector_and_carries_a_blurb(monkeypatch: pytest.MonkeyPatch, store: store_mod.Store, kb):
    llm = FakeLLM()
    _patch_llm(monkeypatch, llm)
    out = drafter.draft_for_contact(FORD, LIMAYE, [SIG_COSMOS, SIG_DEVEX], [VENDOR, PRIYA], [], kb, rep_id="anmol", llm_checks=False, apply_voice=False)
    variants = {(d.format, d.variant) for d in out}
    assert ("email", "warm_path_led") in variants and ("email", "signal_led") in variants
    assert all(drafter._cleared(d) and d.route_kind == "warm_via" for d in out)
    assert all(d.checks["lead_signal_id"]["detail"] == "s-devex" for d in out)       # the signal about him leads, not the account's biggest program
    email = next(d for d in out if d.format == "email" and d.variant == "signal_led")
    assert "Priya Raghunathan" in email.body and email.blurb and len(email.blurb.splitlines()) == 2
    assert email.warm_path_id is None and next(d for d in out if d.variant == "warm_path_led").warm_path_id == "wp-priya"
    assert all("ROUTE: warm_via" in p and "Priya Raghunathan" in p and "Spartan" not in p for p in llm.prompts)
    assert any("never claim Priya Raghunathan said" in p for p in llm.prompts)


def test_route_kind_override_and_validation(monkeypatch: pytest.MonkeyPatch, kb):
    llm = FakeLLM()
    _patch_llm(monkeypatch, llm)
    out = drafter.draft_for_contact(FORD, LIMAYE, [SIG_COSMOS], [PRIYA], [], kb, formats=["email"], rep_id="anmol", llm_checks=False,
                                    apply_voice=False, route_kind="cold")
    assert [d.variant for d in out] == ["signal_led", "use_case_led"] and all(d.route_kind == "cold" for d in out)
    with pytest.raises(ValueError):
        drafter.draft_for_contact(FORD, LIMAYE, [SIG_COSMOS], [], [], kb, formats=["email"], llm_checks=False, route_kind="warm")


def test_failed_draft_is_rejected_not_returned_and_retry_fixes_it(monkeypatch: pytest.MonkeyPatch, store: store_mod.Store, kb):
    llm = FakeLLM(bad_first={"email/signal_led"}, always_bad={"linkedin_note/signal_led"})
    _patch_llm(monkeypatch, llm)
    out = drafter.draft_for_contact(FORD, AKSHARA, [SIG_COSMOS], [], [], kb, rep_id="anmol", run_id="r1",
                                    formats=["email", "linkedin_note"], variants=["signal_led"], llm_checks=False, apply_voice=False)
    assert [(d.format, drafter._cleared(d)) for d in out] == [("email", True)]       # the note never cleared and is not returned
    assert llm.calls["email/signal_led"] == 2 and llm.calls["linkedin_note/signal_led"] == drafter.MAX_GENERATIONS
    assert any("YOUR PREVIOUS ATTEMPT FAILED" in p and "greeting" in p for p in llm.prompts)
    stored = {d.format: d for d in store.drafts(run_id="r1")}
    assert stored["email"].status == "draft" and stored["linkedin_note"].status == "rejected"
    assert not drafter._cleared(stored["linkedin_note"]) and not stored["linkedin_note"].checks["opener"]["passed"]
    # the brief and messages/ show the gap instead of the draft
    from ara.outputs import draft_gaps, visible_drafts
    rows = [d.model_dump() for d in store.drafts(run_id="r1")]
    assert [d["format"] for d in visible_drafts(rows)] == ["email"]
    gaps = draft_gaps(rows, {"p-aks": "Akshara Venkatesh"})
    assert len(gaps) == 1 and gaps[0]["text"].startswith("No draft cleared the checks for Akshara Venkatesh: linkedin_note / signal_led failed")
    assert "opener" in gaps[0]["failed"] and gaps[0]["all_rejected"] is False


def test_voice_distance_is_advisory_but_other_failures_reject():
    base = {k: {"passed": True, "detail": ""} for k in ("no_em_dash", "greeting_signoff", "opener")}
    d = _d("Hi Parshuram,\n\nCOSMOS.", checks={**base, "voice_distance": {"passed": False, "detail": "max |z| 3.1"},
                                             "genericity_judge": {"passed": False, "detail": "skipped", "skipped": True}})
    assert drafter._cleared(d)
    d.checks["opener"] = {"passed": False, "detail": "canned opener"}
    assert not drafter._cleared(d)


def test_no_signal_above_floor_means_no_signal_led_and_no_forced_hook(monkeypatch: pytest.MonkeyPatch, kb):
    llm = FakeLLM()
    _patch_llm(monkeypatch, llm)
    out = drafter.draft_for_contact(FORD, AKSHARA, [SIG_WEAK], [], [], kb, formats=["email"], rep_id="anmol", llm_checks=False, apply_voice=False)
    assert [d.variant for d in out] == ["use_case_led"]
    assert all(d.checks["lead_signal_id"]["detail"] == "none" for d in out)
    assert all("(no verified signals)" in p for p in llm.prompts)


def test_genericity_verdict_triggers_one_more_generation(monkeypatch: pytest.MonkeyPatch, kb):
    llm = FakeLLM()
    _patch_llm(monkeypatch, llm)
    verdicts = iter([{"passed": False, "detail": "no named program"}, {"passed": True, "detail": "names COSMOS"}])
    monkeypatch.setattr(checks, "c_genericity_judge", lambda d, ctx: next(verdicts))
    monkeypatch.setattr(checks, "LLM_CHECKS", [("genericity_judge", lambda d, ctx: next(verdicts))])
    out = drafter.draft_for_contact(FORD, AKSHARA, [SIG_COSMOS], [], [], kb, formats=["email"], variants=["signal_led"], rep_id="anmol",
                                    llm_checks=True, apply_voice=False)
    assert len(out) == 1 and out[0].passed_all_checks and llm.calls["email/signal_led"] == 2
    assert any("genericity_judge: no named program" in p for p in llm.prompts)


def test_sample_messages_have_no_dash_and_proper_greetings():
    """The committed sample outputs follow the rules the checks enforce."""
    for md in (ROOT / "samples").glob("*/messages/*.md"):
        text = md.read_text()
        assert not re.search(r"[‒–—―⸺⸻]", text), md
        for m in re.finditer(r"^(hi|hey|hello) ", text, re.MULTILINE | re.IGNORECASE):
            assert m.group(0).startswith("Hi "), (md, m.group(0))
        assert "Quick one." not in text, md
        sigs = json.loads((md.parent.parent / "signals.json").read_text())
        assert sigs and all("deal_evidence" in s for s in sigs), md.parent.parent
