"""Offline tests for the voice-learning loop: compiled rep rules in run_checks, the coach (fake LLM), preference
pairs, outcomes + matcher, retrieval ranking, the cross-rep corpus and hints, the adapter registry, the fine-tune
dataset builder (dry run), the eval harness (fake judge), the positioning-freshness check, the plan text gate and
the API endpoints. No network, no model calls."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import ara.facts.store as store_mod
from ara.config import settings
from ara.drafting import checks
from ara.drafting.voice import registry
from ara.drafting.voice import rewrite as rewrite_mod
from ara.drafting.voice.style_card import RepProfile, StyleCard
from ara.facts.store import Store
from ara.feedback import coach as coach_mod
from ara.feedback import corpus as corpus_mod
from ara.feedback import rules as rules_mod
from ara.feedback.capture import record
from ara.feedback.outcomes import ab_report, match_draft, outcomes_by_draft, record_outcome
from ara.feedback.pairs import pair_from_edit, pairs_from_outcomes, sync_pairs
from ara.feedback.retrieval import accepted_examples
from ara.feedback.rule_checks import compile as compile_rule
from ara.feedback.rule_checks import describe, normalize_check, violates_global
from ara.feedback.rules import Rule, active_rule_objects, load_rules, save_rules, set_enabled
from ara.positioning.loader import load_kb
from ara.schemas import Account, Contact, Draft, Evidence, Feedback, Signal

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from evals.voice import judge  # noqa: E402

GOOD = ("Hi Parshuram,\n\nYour SRE and developer experience group now owns the Java upgrade backlog across the cloud teams. "
        "Bilt merged 800+ PRs with Devin on exactly that kind of work. If it helps, I can send a DeepWiki of your public AVData "
        "repo: https://deepwiki.com/Ford/AVData\n\n- Anmol")
OFFER = "a DeepWiki of your public AVData repo: https://deepwiki.com/Ford/AVData"


def _draft(body: str = GOOD, fmt: str = "email", did: str = "d1", rep: str = "anmol", **kw: Any) -> Draft:
    base = dict(id=did, account_domain="ford.com", contact_id="c1", rep_id=rep, format=fmt, variant="signal_led",
                subject="java upgrade backlog", body=body, offer=OFFER, positioning_version=load_kb().version, persona="champion")
    base.update(kw)
    return Draft(**base)


def _set(name: str, value: Any) -> Any:
    """Settings is a frozen dataclass; tests flip a field for their duration."""
    old = getattr(settings, name)
    object.__setattr__(settings, name, value)
    return old


@pytest.fixture(autouse=True)
def no_network() -> Any:
    """No keys: every model call in this file goes through a fake or is skipped."""
    olds = {k: _set(k, None) for k in ("anthropic_api_key", "together_api_key")}
    off = _set("offline", False)
    yield
    for k, v in olds.items():
        _set(k, v)
    _set("offline", off)


@pytest.fixture()
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.sqlite")


@pytest.fixture()
def reps_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Rules, adapters and corpus live under tmp so tests never touch context/."""
    monkeypatch.setattr(rules_mod, "rules_path", lambda rep: tmp_path / "reps" / rep / "rules.yaml")
    monkeypatch.setattr(registry, "registry_path", lambda rep: tmp_path / "reps" / rep / "adapters.json")
    monkeypatch.setattr(corpus_mod, "corpus_path", lambda: tmp_path / "corpus" / "converted.jsonl")
    return tmp_path


@pytest.fixture()
def profile() -> RepProfile:
    card = StyleCard(avg_sentence_len=10, typical_length_words=50, greeting_forms=["hi <name>,"], signoff_forms=["- <name>"],
                     banned_phrases=["I hope this finds you well"], question_rate=0.2, first_person_rate=0.04, contraction_rate=0.03,
                     paragraphs_mean=3)
    return RepProfile(rep_id="anmol", name="Anmol", style_card=card, voice_profile_id="v1")


# ---------------- 1. rule enforcement ----------------

def test_compile_kinds_and_describe() -> None:
    d = _draft()
    assert compile_rule(Rule(id="r", text="t", check={"kind": "max_sentences", "args": {"n": 3}}))(d, {})["passed"]
    assert not compile_rule(Rule(id="r", text="t", check={"kind": "max_sentences", "args": {"n": 2}}))(d, {})["passed"]
    assert compile_rule(Rule(id="r", text="t", check={"kind": "require_number", "args": {}}))(d, {})["passed"]
    assert not compile_rule(Rule(id="r", text="t", check={"kind": "forbid_number", "args": {}}))(d, {})["passed"]
    bp = compile_rule(Rule(id="r", text="t", check={"kind": "banned_phrase", "args": {"phrases": ["I hope this finds you well"]}}))
    assert bp(d, {})["passed"] and not bp(_draft("Hi Parshuram,\n\nI hope this finds you well. " + GOOD), {})["passed"]
    assert compile_rule(Rule(id="r", text="t", check={"kind": "greeting_form", "args": {"forms": ["hi <name>,"]}}))(d, {})["passed"]
    assert not compile_rule(Rule(id="r", text="t", check={"kind": "signoff_form", "args": {"forms": ["best, <name>"]}}))(d, {})["passed"]
    assert compile_rule(Rule(id="r", text="t", check={"kind": "regex_forbid", "args": {"pattern": r"\bsynergy\b"}}))(d, {})["passed"]
    assert not compile_rule(Rule(id="r", text="t", check={"kind": "regex_require", "args": {"pattern": r"\bsynergy\b"}}))(d, {})["passed"]
    assert compile_rule(Rule(id="r", text="t", check={"kind": "max_words", "args": {"n": 60}}))(d, {})["passed"]
    assert compile_rule(Rule(id="r", text="t", check={"kind": "max_paragraphs", "args": {"n": 3}}))(d, {})["passed"]
    assert compile_rule(Rule(id="r", text="t", check={"kind": "forbid_question", "args": {}}))(d, {})["passed"]
    assert not compile_rule(Rule(id="r", text="t", check={"kind": "require_question", "args": {}}))(d, {})["passed"]
    # format scoping: a linkedin rule never fails an email
    scoped = compile_rule(Rule(id="r", text="t", formats=["linkedin_message"], check={"kind": "max_sentences", "args": {"n": 1}}))
    assert scoped(d, {})["passed"] and "n/a" in scoped(d, {})["detail"]
    # prompt-only rules compile to None; bad kinds / empty args too
    assert compile_rule(Rule(id="r", text="t")) is None
    assert normalize_check({"kind": "banned_phrase", "args": {}}) is None
    assert normalize_check({"kind": "nope", "args": {}}) is None
    assert normalize_check({"kind": "regex_forbid", "args": {"pattern": "("}}) is None
    assert describe({"kind": "max_sentences", "args": {"n": 3}}) == "max 3 sentences"
    assert describe(None) == "prompt only"
    # llm_judge is advisory and skipped offline
    judge_fn = compile_rule(Rule(id="r", text="be warm", check={"kind": "llm_judge", "args": {"question": "is it warm?"}}))
    r = judge_fn(d, {})
    assert r["advisory"] is True and r["passed"] is True


def test_rep_rule_cannot_relax_global() -> None:
    kb = load_kb()
    assert violates_global({"kind": "required_phrase", "args": {"phrases": ["book 15 minutes on my calendly"]}}, kb)
    assert violates_global({"kind": "regex_require", "args": {"pattern": "https://calendly.com/anmol"}}, kb)
    assert violates_global({"kind": "required_phrase", "args": {"phrases": ["our platform"]}}, kb)  # banned word
    assert violates_global({"kind": "signoff_form", "args": {"forms": ["cheers — anmol"]}}, kb)
    assert violates_global({"kind": "required_phrase", "args": {"phrases": ["Worth a look?"]}}, kb) is None
    assert violates_global({"kind": "max_sentences", "args": {"n": 3}}, kb) is None


def test_run_checks_with_rep_rules_gate_and_advisory() -> None:
    kb = load_kb()
    d = _draft()
    d.checks = {"claims": {"passed": True, "detail": "", "items": [
        {"text": "owns the Java upgrade backlog", "support": "s1"}, {"text": "Bilt merged 800+ PRs with Devin", "support": "kb:bilt"}]}}
    sig = Signal(id="s1", account_domain="ford.com", cls="devex_platform_org", claim="x", quote="x", url="https://x", strength=3,
                 confidence=0.9, evidence=[Evidence(source="t", tier=1)], quote_verified=True)
    gate = Rule(id="g1", text="max 2 sentences", status="active", check={"kind": "max_sentences", "args": {"n": 2}})
    adv = Rule(id="a1", text="no numbers (prefer)", status="active", severity="advisory", check={"kind": "forbid_number", "args": {}})
    checks.run_checks(d, [], kb, signals=[sig], allowed_names={"Ford"}, llm_checks=False, rep_rules=[gate, adv])
    assert d.checks["rep_rule:g1"]["passed"] is False and d.checks["rep_rule:g1"]["advisory"] is False
    assert d.checks["rep_rule:a1"]["passed"] is False and d.checks["rep_rule:a1"]["advisory"] is True
    assert d.passed_all_checks is False
    assert d.checks["genericity_judge"]["skipped"]  # a failed gate skips the LLM judge
    # only the advisory rule: the draft still passes everything deterministic
    checks.run_checks(d, [], kb, signals=[sig], allowed_names={"Ford"}, llm_checks=False, rep_rules=[adv])
    failed = [k for k, v in d.checks.items() if isinstance(v, dict) and k not in checks.KEEP_KEYS and not v.get("passed") and not v.get("advisory") and not v.get("skipped")]
    assert failed == [], failed


def test_positioning_fresh_and_proof_hashes() -> None:
    kb = load_kb()
    d = _draft()
    d.checks = {"claims": {"passed": True, "detail": "", "items": [{"text": "Bilt merged 800+ PRs with Devin", "support": "kb:bilt"}]}}
    d.checks["kb_proof_hashes"] = checks.proof_hashes_for(d, kb)
    assert set(d.checks["kb_proof_hashes"]) == {"bilt"}
    assert checks.c_positioning_fresh(d, {"kb": kb})["passed"]
    d.positioning_version = "2020.01.01-0"
    assert "written against KB" in checks.c_positioning_fresh(d, {"kb": kb})["detail"]
    d.positioning_version = kb.version
    d.checks["kb_proof_hashes"] = {"bilt": "deadbeef0000"}
    assert "changed since drafting" in checks.c_positioning_fresh(d, {"kb": kb})["detail"]
    d.checks["claims"]["items"][0]["support"] = "kb:not-a-customer"
    assert "no longer in the KB" in checks.c_positioning_fresh(d, {"kb": kb})["detail"]


def test_dash_check_every_format_and_plan_gate() -> None:
    kb = load_kb()
    for fmt in ("email", "email_followup", "linkedin_note", "linkedin_message", "internal_forward"):
        d = _draft("Hi Dan, quick one – about the backlog.", fmt=fmt)
        assert checks.c_no_em_dash(d, {"kb": kb})["passed"] is False, fmt
    from ara.breakin.plan import plan_text_checks
    assert plan_text_checks("Hi Dan — do you have 15 minutes on our platform?", "email")
    assert plan_text_checks("Hi Dan, saw the Java 17 note. Worth a look at the public repo?", "email") == []
    assert plan_text_checks("Hi Dan, we built Devin, want a demo?", "linkedin_note")  # pitch in a note


def test_rules_scope_enable_and_active_objects(reps_dir: Path) -> None:
    rules = [Rule(id="a", text="rep rule", status="active", scope="rep", scope_id="anmol"),
             Rule(id="b", text="ciso rule", status="active", scope="persona", scope_id="economic_buyer"),
             Rule(id="c", text="li rule", status="active", formats=["linkedin_message"]),
             Rule(id="d", text="off", status="active", enabled=False),
             Rule(id="e", text="old", status="retired", superseded_by="a")]
    save_rules("anmol", rules)
    assert [r.id for r in active_rule_objects("anmol", "champion", "email")] == ["a"]
    assert [r.id for r in active_rule_objects("anmol", "economic_buyer", "linkedin_message")] == ["a", "b", "c"]
    assert rules_mod.active_rules("anmol", "champion", "email") == ["rep rule"]
    set_enabled("anmol", "a", False)
    assert active_rule_objects("anmol", "champion", "email") == []
    with pytest.raises(KeyError):
        set_enabled("anmol", "zzz", True)
    assert rules_mod.promote(Rule(id="x", text="t", source="coach", support=1, applicable=1)) == "active"
    assert rules_mod.promote(Rule(id="x", text="t", source="coach", support=1, applicable=1, superseded_by="y")) == "retired"


# ---------------- 2. coach ----------------

class FakeCoachLLM:
    """Emits the design's example answer for the example instruction; refuses a Calendly link."""

    def __init__(self) -> None:
        self.calls = 0

    def structured(self, schema, user, system="", **kw):  # noqa: ANN001
        self.calls += 1
        out = schema.model_validate({
            "summary": "Shorter emails, no pleasantries, always a number.",
            "rules": [
                {"text": "Keep emails to three sentences or fewer", "scope": "rep", "formats": ["email"], "severity": "gate",
                 "check": {"kind": "max_sentences", "n": 3}},
                {"text": "Never say 'I hope this finds you well'", "scope": "rep", "severity": "gate",
                 "check": {"kind": "banned_phrase", "phrases": ["I hope this finds you well", "hope you are doing well"]}},
                {"text": "Always mention a number", "scope": "rep", "formats": ["email", "linkedin_message"], "severity": "gate",
                 "check": {"kind": "require_number"}},
                {"text": "Add my Calendly link", "scope": "rep", "severity": "gate",
                 "check": {"kind": "required_phrase", "phrases": ["https://calendly.com/anmol"]}},
            ],
            "style_card_patch": {"banned_phrases_add": ["I hope this finds you well", "hope you are doing well"], "typical_length_words": 40},
            "preference_pair": {"non_preferred": "Hi Dan,\n\nI hope this finds you well. Saw the Java note. Worth a chat?\n\n- Anmol",
                                "preferred": "Hi Dan,\n\nSaw the Java 17 note: 140 services. Worth a look at a scoped estimate?\n\n- Anmol",
                                "changed_facts": []},
            "conflicts": [{"existing_rule_id": "old-no-numbers", "relation": "contradicts", "resolution": "retire_existing"},
                          {"existing_rule_id": "old-three", "relation": "duplicates", "resolution": "merge"}],
            "draft_rewrite": "Hi Parshuram,\n\nYour SRE group owns the Java upgrade backlog across the cloud teams. Bilt merged 800+ PRs with Devin on that work. I can send a DeepWiki of your public AVData repo: https://deepwiki.com/Ford/AVData\n\n- Anmol",
            "clarification": "I did not add the Calendly link: links other than the offer are banned on every draft.",
        })
        return out


def test_teach_end_to_end(store: Store, reps_dir: Path, profile: RepProfile, monkeypatch: pytest.MonkeyPatch) -> None:
    import ara.drafting.voice.style_card as sc
    saved: dict[str, Any] = {}
    monkeypatch.setattr(sc, "load_rep", lambda rep: profile)
    monkeypatch.setattr(sc, "save_rep", lambda prof, emails=None: saved.setdefault("prof", prof))
    save_rules("anmol", [
        Rule(id="old-no-numbers", text="Do not include numbers or metrics in the email", status="active", source="note", support=1, applicable=1),
        Rule(id="old-no-numbers-2", text="Do not include numeric metrics or statistics in the email", status="active", source="note", support=1, applicable=1),
        Rule(id="old-three", text="Keep the email body to three sentences or fewer", status="active", source="note", support=2, applicable=2),
    ])
    long_body = ("Hi Parshuram,\n\nI hope this finds you well. Your group owns the Java backlog. Bilt merged many PRs with Devin. "
                 "It is boring work. I can send a DeepWiki of your public AVData repo: https://deepwiki.com/Ford/AVData\n\n- Anmol")
    store.put_drafts("r1", [_draft(did="d1"), _draft(long_body, did="d2"), _draft(did="d3", status="sent"),
                            _draft(long_body, did="d4", fmt="linkedin_note")])
    llm = FakeCoachLLM()
    res = coach_mod.teach("anmol", "Shorter, drop the pleasantries, never say 'I hope this finds you well', always mention a number, add my Calendly link",
                          "d2", llm=llm, store=store)
    assert llm.calls == 1
    # "Keep emails to three sentences or fewer" is a restatement of old-three (similarity > 0.8): merged, and the old
    # prompt-only rule gains the code check
    merged = next(a for a in res.added if a["merged_into"] == "old-three")
    assert merged["text"] == "Keep the email body to three sentences or fewer" and merged["check_label"] == "max 3 sentences"
    texts = {a["text"] for a in res.added}
    assert texts == {"Keep the email body to three sentences or fewer", "Never say 'I hope this finds you well'", "Always mention a number"}
    assert {a["check_label"] for a in res.added} == {"max 3 sentences", "never: I hope this finds you well, hope you are doing well", "must mention a number"}
    assert len(res.refused) == 1 and "link" in res.refused[0]
    retired = {r["id"]: r["relation"] for r in res.retired}
    assert retired["old-no-numbers"] == "contradicts" and retired["old-no-numbers-2"] == "contradicts" and "old-three" not in retired
    rules = {r.id: r for r in load_rules("anmol")}
    assert rules["old-no-numbers"].status == "retired" and rules["old-no-numbers"].superseded_by
    assert all(r.status == "active" and r.source == "coach" and r.check for r in rules.values() if r.id not in retired)
    assert rules["old-three"].status == "active" and rules["old-three"].check == {"kind": "max_sentences", "args": {"n": 3}}
    # 'I hope this finds you well' was already on the card: only the new phrase and the length change are reported
    assert res.style_card_changes == ["never writes 'hope you are doing well'", "typical length 50 -> 40 words"]
    assert saved["prof"].style_card.typical_length_words == 40
    assert res.preference_pair_id and store.pref_pairs(rep_id="anmol")[0].source == "teach"
    assert res.before == long_body and res.after and "I hope" not in res.after and res.after_passed is True
    # affected: d2 (5 sentences, pleasantry) fails; d1 passes; d3 is sent (not open); d4 is a note: the sentence and
    # number rules are scoped to email, but the pleasantry ban applies to every format and the note has it
    assert res.affected_draft_ids == ["d2", "d4"] and res.open_drafts == 3
    assert "Merged into existing rule: Keep the email body to three sentences or fewer [max 3 sentences (checked in code)]" in res.message
    assert "Affects 2 of your 3 open drafts. Regenerate them?" in res.message
    assert "Retired: 'Do not include numbers or metrics in the email' (contradicted)" in res.message
    assert res.clarification and "Calendly" in res.clarification
    fbs = store.feedback(rep_id="anmol")
    assert any(f.kind == "teach" and f.note.startswith("Shorter") for f in fbs)
    # the new rules now gate run_checks on the rep's drafts
    d2 = store.get_draft("d2")
    checks.run_checks(d2, [], load_kb(), llm_checks=False, rep_rules=active_rule_objects("anmol", "champion", "email"))
    failing = [k for k, v in d2.checks.items() if k.startswith("rep_rule:") and not v["passed"]]
    assert len(failing) == 3  # too many sentences, the pleasantry, and no number ("many PRs")
    assert "the closing question counts" in d2.checks["rep_rule:old-three"]["detail"]
    with pytest.raises(ValueError):
        coach_mod.teach("anmol", "   ", None, llm=llm, store=store)


# ---------------- 3. pairs, outcomes, matcher, retrieval ----------------

def test_pairs_from_edits_and_outcomes(store: Store) -> None:
    store.put_drafts("r1", [_draft(did="a", body_pre_voice="neutral a"), _draft(did="b", body="Hi Parshuram,\n\nOther body about Java.\n\n- Anmol")])
    tiny = Feedback(id="f1", draft_id="a", rep_id="anmol", kind="edit", before=GOOD, after=GOOD.replace("exactly", "just"))
    assert pair_from_edit(tiny, store) is None
    big = Feedback(id="f2", draft_id="a", rep_id="anmol", kind="edit", before=GOOD, after="Hi Parshuram,\n\nTotally new short body. Worth a look?\n\n- Anmol")
    record(big, store)  # capture.record mines the pair itself
    pairs = store.pref_pairs(rep_id="anmol")
    assert len(pairs) == 1 and pairs[0].source == "edit" and pairs[0].prompt_json["neutral"] == "neutral a" and pairs[0].prompt_json["format"] == "email"
    # siblings: same contact + run, one replied, one sent without reply
    record(Feedback(id="s1", draft_id="a", rep_id="anmol", kind="sent"), store)
    record(Feedback(id="s2", draft_id="b", rep_id="anmol", kind="sent"), store)
    record(Feedback(id="rp", draft_id="b", rep_id="anmol", kind="replied"), store)
    out = pairs_from_outcomes("anmol", store)
    assert len(out) == 1 and out[0].preferred.startswith("Hi Parshuram,\n\nOther body") and out[0].source == "outcome"
    counts = sync_pairs("anmol", store)
    assert counts == {"edit": 1, "teach": 0, "outcome": 1}
    assert len(store.pref_pairs(rep_id="anmol")) == 2  # idempotent


def test_record_outcome_and_match_draft(store: Store) -> None:
    ev = [Evidence(source="t", tier=2)]
    store.put_contacts("r1", [Contact(id="c1", account_domain="ford.com", name="Parshuram Limaye", linkedin_url="https://www.linkedin.com/in/parshuramlimaye/",
                                      email="p@ford.com", buying_role="champion", evidence=ev)])
    store.put_drafts("r1", [_draft(did="e1", created_at="2026-10-01T10:00:00+00:00"), _draft(did="e2", created_at="2026-10-05T10:00:00+00:00"),
                            _draft(did="l1", fmt="linkedin_message", created_at="2026-10-06T10:00:00+00:00")])
    assert match_draft("anmol", linkedin_url="linkedin.com/in/parshuramlimaye", store=store) is None  # nothing sent yet
    for did in ("e1", "e2", "l1"):
        record_outcome(did, "sent", source="ui", store=store, at=f"2026-10-0{did[-1]}T12:00:00+00:00")
    assert store.get_draft("e1").status == "sent"
    m = match_draft("anmol", linkedin_url="https://linkedin.com/in/parshuramlimaye", channel="email", store=store, now="2026-10-10T00:00:00+00:00")
    assert m and m.id == "e2"
    m = match_draft("anmol", email="P@ford.com", channel="linkedin", store=store, now="2026-10-10T00:00:00+00:00")
    assert m and m.id == "l1"
    assert match_draft("anmol", email="p@ford.com", within_days=1, store=store, now="2026-11-10T00:00:00+00:00") is None
    o = record_outcome("e2", "replied", source="heyreach", external_id="evt-1", raw={"x": 1}, store=store)
    assert o.channel == "email" and o.source == "heyreach"
    record_outcome("e2", "replied", source="heyreach", external_id="evt-1", store=store)  # idempotent
    record_outcome("e2", "opened", source="hubspot", store=store)
    assert len(store.outcomes(draft_id="e2")) == 3
    ob = outcomes_by_draft(store, "anmol")
    assert ob["e2"] == {"sent", "replied"} and "opened" not in ob["e2"]
    rep = ab_report(store, "anmol", by="adapter")
    assert rep["by"] == "adapter" and rep["cells"]["base|email"]["sent"] == 2 and rep["cells"]["base|email"]["replied"] == 1


def test_retrieval_ranking(store: Store) -> None:
    mk = lambda did, fmt, cls, status="sent", at="2026-09-01T00:00:00Z": _draft(did=did, fmt=fmt, status=status, created_at=at,  # noqa: E731
                                                                            checks={"lead_signal_cls": cls}, body=f"Body {did}")
    store.put_drafts("r1", [mk("li", "linkedin_message", "ai_tooling_in_jobs"), mk("em-old", "email", "ai_tooling_in_jobs"),
                            mk("em-new", "email", "modernization_program", at="2026-10-01T00:00:00Z"),
                            mk("em-appr", "email", "ai_tooling_in_jobs", status="approved", at="2026-10-02T00:00:00Z"),
                            mk("rej", "email", "ai_tooling_in_jobs", status="rejected")])
    record_outcome("em-old", "meeting", store=store)
    ids = [d.id for d in accepted_examples("anmol", "champion", k=5, store=store, format="email", signal_cls="ai_tooling_in_jobs")]
    assert ids[0] == "em-old" and "li" not in ids and "rej" not in ids  # channel first, then signal, then outcome weight
    assert ids.index("em-appr") < ids.index("em-new")  # signal match beats recency
    ids = [d.id for d in accepted_examples("anmol", None, k=5, store=store, channel="linkedin")]
    assert ids == ["li"]


# ---------------- 4. corpus + hints ----------------

def test_corpus_seed_hints_examples_and_redaction(reps_dir: Path, store: Store) -> None:
    p, n = corpus_mod.seed(force=True)
    assert p.exists() and n >= 60
    rows = corpus_mod.load_corpus()
    assert all(r.body_redacted and "—" not in r.body_redacted for r in rows)
    assert {r.outcome for r in rows} == {"sent", "replied", "meeting"}
    h = corpus_mod.hints("ai_tooling_in_jobs", "champion", "email")
    assert h and all("n=" in x["text"] for x in h) and all(x["label"] in ("insufficient", "candidate", "rule") for x in h)
    assert corpus_mod.hints(None, "champion", None)[0]["n"] >= corpus_mod.MIN_HINT_N
    ex = corpus_mod.team_examples("test_quality_push", "champion", "email", k=2, exclude_rep="anmol")
    assert len(ex) == 2 and all(e.rep_id != "anmol" and e.outcome in ("replied", "meeting") for e in ex)
    assert ex[0].signal_cls == "test_quality_push"
    assert corpus_mod.redact("Hi Parshuram Limaye at Ford Motor, see https://x.y/z or p@ford.com", ["Parshuram Limaye"], ["Ford Motor"]) == \
        "Hi [name] at [company], see [link] or [email]"
    # nightly append from outcomes, redacted, idempotent
    store.put_account(Account(domain="ford.com", name="Ford Motor Company"))
    store.put_contacts("r1", [Contact(id="c1", account_domain="ford.com", name="Parshuram Limaye", buying_role="champion")])
    store.put_drafts("r1", [_draft(did="x1", checks={"lead_signal_cls": "devex_platform_org"})])
    record_outcome("x1", "replied", store=store)
    assert corpus_mod.append_from_outcomes(store) == 1 and corpus_mod.append_from_outcomes(store) == 0
    from ara.schemas import stable_id
    row = next(r for r in corpus_mod.load_corpus() if r.id == stable_id("corpus", "x1"))
    assert "[name]" in row.body_redacted and "[link]" in row.body_redacted and "Parshuram" not in row.body_redacted and "Ford" not in row.body_redacted
    assert row.outcome == "replied" and row.persona == "champion"


# ---------------- 5. registry, datasets, rewrite chain ----------------

def test_registry_lifecycle(reps_dir: Path) -> None:
    assert registry.active("anmol") is None
    v1 = registry.add_candidate("anmol", job_id="ft-1", rows_sft=40, rows_dpo=0, rows_total_at_train=45)
    assert v1.version == 1 and v1.status == "candidate"
    with pytest.raises(ValueError):
        registry.promote("anmol", 1)  # no output_name yet
    registry.set_status("anmol", 1, "candidate", output_name="acct/Qwen3.5-9B-anmol-sft-abc")
    registry.set_eval("anmol", 1, {"voice_score": 71.0, "pass_rate": 1.0})
    assert registry.promote("anmol", 1).status == "active" and registry.active("anmol").output_name.endswith("abc")
    v2 = registry.add_candidate("anmol", job_id="ft-2", output_name="acct/v2", stage="dpo", from_checkpoint="acct/Qwen3.5-9B-anmol-sft-abc")
    registry.promote("anmol", 2)
    assert registry.active("anmol").version == 2 and registry.load("anmol")[0].status == "rolled_back"
    assert registry.rollback("anmol").version == 1
    assert registry.rollback("anmol") is None and registry.active("anmol") is None
    assert rewrite_mod.adapter_model_for("anmol") == (None, None)
    registry.set_status("anmol", 2, "active")
    assert rewrite_mod.adapter_model_for("anmol") == ("acct/v2", 2)


def test_datasets_holdout_thresholds_and_dry_run(store: Store, reps_dir: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from ara.drafting.voice import finetune as ft
    _set("together_api_key", None)
    _set("context_dir", tmp_path / "ctx")
    (tmp_path / "ctx" / "reps" / "anmol").mkdir(parents=True)
    emails = [f"Hi Dan,\n\nNote {i}: the Java {i} services moved. Worth a look?\n\n- Anmol" for i in range(12)]
    for i in range(10):
        store.put_drafts("r1", [_draft(did=f"s{i}", status="sent", body=f"Hi Dan,\n\nVoiced body {i} about Java. Worth a look?\n\n- Anmol",
                                       body_pre_voice=f"Neutral body {i} about Java.")])
    for i in range(3):
        record(Feedback(id=f"e{i}", draft_id=f"s{i}", rep_id="anmol", kind="edit", before=f"Voiced body {i} about Java.",
                        after=f"Totally rewritten by the rep number {i} with more words and a question?"), store)
    ds = ft.build_datasets("anmol", store, emails=emails, neutralize=False)
    c = ds["counts"]
    assert c["sft_total"] == 22 and c["sft_holdout"] == 8 and c["sft_train"] == 14  # 20% with a floor of 8
    assert c["dpo_total"] == 3 and c["dpo_train"] + c["dpo_holdout"] == 3
    train, hold = ft.split_holdout([{"messages": [{"role": "assistant", "content": f"t{i}"}]} for i in range(100)])
    assert len(hold) == 20 and len(train) == 80
    again_train, again_hold = ft.split_holdout([{"messages": [{"role": "assistant", "content": f"t{i}"}]} for i in range(100)])
    assert [r["messages"][0]["content"] for r in hold] == [r["messages"][0]["content"] for r in again_hold]  # stable split
    for p in ds["paths"].values():
        assert Path(p).exists()
    row = json.loads(Path(ds["paths"]["sft_train"]).read_text().splitlines()[0])
    assert set(row) == {"messages"} and row["messages"][0]["role"] == "system" and row["messages"][1]["content"].startswith("Rewrite this neutral draft")
    drow = json.loads(Path(ds["paths"]["dpo_train"]).read_text().splitlines()[0]) if c["dpo_train"] else None
    if drow:
        assert set(drow) == {"input", "preferred_output", "non_preferred_output"}
    plan = ft.plan_training("anmol", store, datasets=ds)
    assert plan["ok"] is False and any("SFT needs 40" in r for r in plan["reasons"]) and plan["stage"] == "sft"
    out = ft.train("anmol", store, dry_run=True)
    assert out["submitted"] is False and out["would_submit"]["stage"] == "sft" and out["would_submit"]["base"] == "Qwen/Qwen3.5-9B"
    assert registry.load("anmol") == []  # a dry run registers nothing
    # thresholds unmet and not forced: still no submission even with dry_run False
    out = ft.train("anmol", store, dry_run=False)
    assert out["submitted"] is False
    # forced without a key: submit_job dry-runs and the candidate is registered with no job id
    out = ft.train("anmol", store, dry_run=False, force=True)
    assert out["submitted"] is False and out["job"]["dry_run"] is True and out["job"]["training_method"] == {"method": "sft", "train_on_inputs": "auto"}
    assert out["job"]["lora"] is True and out["job"]["lora_r"] == ft.LORA_R and registry.load("anmol")[0].note == "dry run"
    st = ft.status("anmol", poll=False)
    assert st["active"] is None and st["adapters"][0]["rows_sft"] == 14
    # weekly cap and the new-rows rule
    registry.set_status("anmol", 1, "active", output_name="acct/x", trained_at=datetime.now(timezone.utc).isoformat(), rows_total_at_train=25)
    plan = ft.plan_training("anmol", store, datasets=ds)
    assert any("new rows" in r for r in plan["reasons"]) and any("weekly" in r for r in plan["reasons"])


def test_rewrite_chain_adapter_then_base_then_claude(profile: RepProfile, monkeypatch: pytest.MonkeyPatch, reps_dir: Path) -> None:
    import ara.llm as llm_mod
    calls: list[str] = []

    class FakeTogether:
        available = True

        def chat_json(self, schema, name, user, system, model=None, **kw):  # noqa: ANN001
            calls.append(model)
            if model == "acct/adapter-v1":
                raise RuntimeError("endpoint stopped")
            return {"rewritten": "Hi Dan,\n\nRewritten by base. Worth a look?\n\n- Anmol", "changed_facts": []}

    monkeypatch.setattr(llm_mod, "_together", FakeTogether())
    _set("offline", False)
    monkeypatch.setattr(rewrite_mod.checker, "voice_distance", lambda text, card: {"passed": True, "violations": [], "max_abs_z": 0})
    registry.add_candidate("anmol", output_name="acct/adapter-v1")
    registry.promote("anmol", 1)
    body, changed = rewrite_mod.rewrite_in_voice("Neutral.", profile, [], [], fmt="email")
    assert changed == [] and "base" in body and calls == ["acct/adapter-v1", settings.together_model]
    assert rewrite_mod.last_model_used()["stage"] == "base"
    # explicit model skips the registry
    calls.clear()
    rewrite_mod.rewrite_in_voice("Neutral.", profile, [], [], fmt="email", model="acct/other")
    assert calls == ["acct/other"]


# ---------------- 6. eval harness ----------------

class FakeJudge:
    def structured(self, schema, user, system="", **kw):  # noqa: ANN001
        if schema is judge.Rubric:
            msg = user.split('<data label="message">')[1]
            good = "I hope this finds you well" not in msg
            return schema(specific_observation=4, signal_led_opening=4, implication_for_reader=3, one_ask=5 if good else 2, offer_natural=4,
                          voice_match=4 if good else 2, no_pleasantries=5 if good else 1, concision=4, note="fine")
        # pairwise: prefer the message that contains 'Worth a look?' whichever position it is in; B on a tie
        a = user.split('<data label="message_A">')[1].split("</data>")[0]
        return schema(winner="A" if "Worth a look?" in a else "B", why="voice")


def test_eval_harness_scores_and_gate(store: Store, profile: RepProfile, monkeypatch: pytest.MonkeyPatch, reps_dir: Path) -> None:
    import ara.drafting.voice.style_card as sc
    monkeypatch.setattr(sc, "load_rep", lambda rep: profile)
    store.put_drafts("r1", [_draft(did="g1"), _draft("Hi Parshuram,\n\nI hope this finds you well. " + GOOD.split("\n\n", 1)[1], did="b1")])
    fake = FakeJudge()
    holdout = [{"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "Rewrite this neutral draft in my voice:\nNeutral one."},
                             {"role": "assistant", "content": "Hi Dan,\n\nReal text, no ask.\n\n- Anmol"}], "_meta": {"format": "email"}}] * 4
    rep = judge.evaluate("anmol", holdout=holdout, rewrite=lambda neutral, fmt: "Hi Dan,\n\nCandidate without the ask.\n\n- Anmol",
                         llm=fake, store=store, limit=8, rep_rules=[])
    assert rep["n_drafts"] == 2 and rep["pass_rate"] == 0.5  # b1 fails banned_words (the rep's own banned phrase)
    assert rep["holdout_win_rate"] == 0.5 and rep["n_holdout"] == 4  # the judge disagrees with itself across positions: a tie
    assert rep["rubric_by_dimension"]["no_pleasantries"] == 3.0
    expected = round(0.5 * (rep["rubric_mean"] - 1) / 4 * 100 + 0.3 * 50 + 0.2 * 50, 1)
    assert rep["voice_score"] == expected
    rep2 = judge.evaluate("anmol", holdout=holdout, rewrite=lambda neutral, fmt: "Hi Dan,\n\nCandidate. Worth a look?\n\n- Anmol",
                          llm=fake, store=store, limit=8, rep_rules=[])
    assert rep2["holdout_win_rate"] == 1.0 and rep2["voice_score"] > rep["voice_score"]
    assert judge.voice_score(None, 1.0, None) == 65.0  # neutral rubric 3/5 -> 50, pass 100, holdout 0.5
    assert judge.should_promote(80.0, 0.96, 77.0) == (True, "ok")
    assert judge.should_promote(80.0, 0.9, 77.0)[0] is False
    assert judge.should_promote(78.0, 1.0, 77.0)[0] is False
    assert judge.should_promote(60.0, 1.0, None)[0] is True


# ---------------- 7. API ----------------

@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reps_dir: Path) -> TestClient:
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "api.sqlite"))
    _set("together_api_key", None)
    from ara.api import app
    return TestClient(app)


def test_api_feedback_kinds_outcomes_rules_hints_voice(client: TestClient, monkeypatch: pytest.MonkeyPatch, profile: RepProfile) -> None:
    store = store_mod.get_store()
    store.put_account(Account(domain="ford.com", name="Ford"))
    store.put_drafts("r1", [_draft(did="d1")])
    # replied / meeting / reason chips
    r = client.post("/drafts/d1/feedback", json={"rep_id": "anmol", "kind": "replied"})
    assert r.status_code == 200 and r.json()["draft"]["status"] == "sent"
    r = client.post("/drafts/d1/feedback", json={"rep_id": "anmol", "kind": "meeting"})
    assert r.status_code == 200
    r = client.post("/drafts/d1/feedback", json={"rep_id": "anmol", "kind": "thumbs_down", "reasons": ["too long", "generic"], "note": "meh"})
    assert r.json()["feedback"]["note"] == "reasons: too long, generic; meh"
    r = client.get("/drafts/d1")
    assert {o["kind"] for o in r.json()["outcomes"]} == {"replied", "meeting"} and "positioning_fresh" in r.json()["draft"]["checks"]
    # plan-page outcome without a stored draft creates a sent draft row
    r = client.post("/reps/anmol/outcomes", json={"kind": "sent", "contact_id": "c9", "domain": "ford.com", "channel": "linkedin",
                                                   "body": "Hi Dan, saw the Java note. Worth a look?", "source": "plan"})
    assert r.status_code == 200 and r.json()["draft"]["status"] == "sent" and r.json()["draft"]["format"] == "linkedin_message"
    did = r.json()["draft"]["id"]
    r = client.post("/reps/anmol/outcomes", json={"kind": "replied", "draft_id": did})
    assert r.status_code == 200 and r.json()["outcome"]["kind"] == "replied"
    assert client.post("/reps/anmol/outcomes", json={"kind": "replied"}).status_code == 400
    assert client.post("/reps/anmol/outcomes", json={"kind": "replied", "draft_id": "nope"}).status_code == 404
    # rules: list, toggle
    save_rules("anmol", [Rule(id="r1", text="Keep emails to three sentences", status="active", source="coach", check={"kind": "max_sentences", "args": {"n": 3}})])
    r = client.get("/reps/anmol/rules")
    assert r.json()["rules"][0]["check_label"] == "max 3 sentences" and r.json()["rules"][0]["enabled"] is True
    r = client.patch("/reps/anmol/rules/r1", json={"enabled": False})
    assert r.status_code == 200 and r.json()["rule"]["enabled"] is False and load_rules("anmol")[0].enabled is False
    assert client.patch("/reps/anmol/rules/zz", json={"enabled": True}).status_code == 404
    # rep page: rules from disk with labels, no Opus; voice card present
    r = client.get("/reps/anmol")
    assert r.status_code == 200 and r.json()["rules"][0]["check_label"] == "max 3 sentences"
    assert r.json()["voice"]["progress"]["sft"]["need"] == 40 and r.json()["voice"]["can_train"] is False
    # hints
    corpus_mod.seed(force=True)
    r = client.get("/reps/anmol/hints?signal_cls=ai_tooling_in_jobs&persona=champion&format=email")
    assert r.status_code == 200 and r.json()["hints"] and r.json()["corpus"]["rows"] >= 60
    # voice: train dry run, promote gate, rollback
    r = client.post("/reps/anmol/voice/train", json={"dry_run": True})
    assert r.status_code == 200 and r.json()["submitted"] is False and r.json()["would_submit"]["base"] == "Qwen/Qwen3.5-9B"
    registry.add_candidate("anmol", output_name="acct/v1", eval={"voice_score": 70.0, "pass_rate": 0.9})
    assert client.post("/reps/anmol/voice/promote", json={"version": 1}).status_code == 409
    registry.set_eval("anmol", 1, {"voice_score": 70.0, "pass_rate": 1.0})
    assert client.post("/reps/anmol/voice/promote", json={"version": 1}).json()["adapter"]["status"] == "active"
    assert client.get("/reps/anmol/voice").json()["active"]["version"] == 1
    assert client.post("/reps/anmol/voice/rollback").json()["active"] is None
    assert client.post("/reps/anmol/voice/promote", json={"version": 9}).status_code == 404


def test_api_teach_and_regenerate_many(client: TestClient, monkeypatch: pytest.MonkeyPatch, profile: RepProfile) -> None:
    import ara.drafting.drafter as drafter
    import ara.drafting.voice.style_card as sc
    monkeypatch.setattr(sc, "load_rep", lambda rep: profile)
    monkeypatch.setattr(sc, "save_rep", lambda prof, emails=None: None)
    monkeypatch.setattr(coach_mod, "get_llm", lambda: FakeCoachLLM(), raising=False)
    import ara.llm as llm_mod
    monkeypatch.setattr(llm_mod, "_llm", FakeCoachLLM())
    store = store_mod.get_store()
    store.put_drafts("r1", [_draft(did="d1"), _draft("Hi Parshuram,\n\nI hope this finds you well. One. Two. Three. Four. Five.\n\n- Anmol", did="d2")])
    assert client.post("/reps/anmol/teach", json={"instruction": "  "}).status_code == 400
    r = client.post("/reps/anmol/teach", json={"instruction": "shorter, always mention a number", "draft_id": "d2"})
    assert r.status_code == 200
    body = r.json()
    assert body["affected"] == 1 and body["affected_draft_ids"] == ["d2"] and body["after"] and body["before"].startswith("Hi Parshuram")
    assert any(a["check_label"] == "max 3 sentences" for a in body["added"]) and body["refused"]
    # teach from a plan message (no stored draft)
    r = client.post("/reps/anmol/teach", json={"instruction": "shorter", "draft_text": "Hi Dan, long plan email.", "format": "email"})
    assert r.status_code == 200 and r.json()["draft_id"] is None and r.json()["before"] == "Hi Dan, long plan email."

    def fake_regen(draft_id: str, note: str, *a: Any, **kw: Any) -> Draft:
        d = store.get_draft(draft_id)
        d.body = f"regenerated {draft_id} ({note})"
        return d
    monkeypatch.setattr(drafter, "regenerate", fake_regen)
    r = client.post("/reps/anmol/teach/regenerate", json={"draft_ids": ["d2", "missing"]})
    assert r.status_code == 200 and r.json()["regenerated"][0]["body"].startswith("regenerated d2") and r.json()["failed"][0]["draft_id"] == "missing"
