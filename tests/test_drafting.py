"""Offline tests for module D: checks, stylometrics, voice distance, KB loader. No network, no model calls."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ara.drafting import checks
from ara.drafting.voice import checker
from ara.drafting.voice.style_card import build_style_card, load_corpus
from ara.positioning.loader import load_kb, proof_for
from ara.schemas import Draft, Evidence, Fact, Signal

ROOT = Path(__file__).resolve().parent.parent
GOOD_BODY = ("Hi Parshuram,\n\nYour SRE and developer experience group now owns the Java upgrade backlog across the "
             "cloud teams. Bilt merged 800+ PRs with Devin on exactly that kind of work. If it helps, I can send a "
             "DeepWiki of your public AVData repo: https://deepwiki.com/Ford/AVData\n\n- Anmol")
OFFER = "a DeepWiki of your public AVData repo: https://deepwiki.com/Ford/AVData"


def _draft(body: str = GOOD_BODY, subject: str = "java upgrade backlog", fmt: str = "email", **kw) -> Draft:
    base = dict(id="d1", account_domain="ford.com", contact_id="c1", rep_id="anmol", format=fmt, variant="signal_led",
                subject=subject, body=body, offer=OFFER, positioning_version=load_kb().version)
    base.update(kw)
    return Draft(**base)


def _fact(fid: str, conf: float, value="Ford") -> Fact:
    return Fact(id=fid, entity_id="ford.com", field="company.name", value=value, confidence=conf,
                evidence=[Evidence(source="test", tier=1)])


@pytest.fixture(scope="module")
def kb():
    return load_kb()


@pytest.fixture(scope="module")
def corpus() -> list[str]:
    emails = load_corpus("anmol")
    assert len(emails) == 12
    return emails


# ---------- KB ----------

def test_kb_loads(kb):
    assert kb.version == "2026.10.08-1"
    assert "bilt" in kb.proof_points and kb.proof_points["bilt"].url.startswith("https://devin.ai/customers/bilt")
    assert len(kb.proof_points) >= 28
    assert "platform" in kb.banned_words and "hope this finds you well" in kb.banned_words
    assert any("Nasdaq" in c for c in kb.banned_claims)
    man = json.loads((ROOT / "ara/positioning/kb/manifest.json").read_text())
    assert man["version"] == kb.version and "proof.md" in man["files"] and len(man["sources"]) > 40


def test_proof_for_routing(kb):
    assert proof_for("Java upgrade", "automotive", None, kb).slug in ("bilt", "mercedes")
    assert proof_for(None, None, "we have security and data residency concerns", kb).slug == "enterprise"
    assert proof_for(None, None, "this is too expensive for us", kb).slug == "guarantee"
    assert proof_for(None, None, "we already have Copilot", kb).slug in ("wpp", "modal")
    assert proof_for("test automation", "legal", None, kb).slug == "litera"
    assert proof_for(None, "fintech", None, kb).industry == "fintech"


# ---------- deterministic checks ----------

def test_good_draft_passes_deterministic(kb):
    d = _draft()
    d.checks = {"claims": {"passed": True, "detail": "", "items": [
        {"text": "Your SRE and developer experience group now owns the Java upgrade backlog", "support": "s1"},
        {"text": "Bilt merged 800+ PRs with Devin", "support": "kb:bilt"}]}}
    sig = Signal(id="s1", account_domain="ford.com", cls="devex_platform_org", claim="x", quote="x", url="https://x",
                 strength=3, confidence=0.9, evidence=[Evidence(source="t", tier=1)], quote_verified=True)
    checks.run_checks(d, [], kb, signals=[sig], allowed_names={"Ford"}, llm_checks=False)
    failed = {k: v for k, v in d.checks.items() if k != "claims" and not v.get("passed") and not v.get("skipped")}
    assert not failed, failed


def test_em_dash_fails(kb):
    d = _draft(body=GOOD_BODY.replace("cloud teams.", "cloud teams — all of them."))
    checks.run_checks(d, [], kb, llm_checks=False)
    assert d.checks["no_em_dash"]["passed"] is False
    assert d.passed_all_checks is False
    assert d.checks["genericity_judge"].get("skipped") is True
    d2 = _draft(body=GOOD_BODY.replace("cloud teams.", "cloud teams – all of them."))
    checks.run_checks(d2, [], kb, llm_checks=False)
    assert d2.checks["no_em_dash"]["passed"] is False


def test_over_90_words_fails(kb):
    long_body = "Hi Parshuram,\n\n" + " ".join(["word"] * 95) + ". Second sentence here. Third one. https://deepwiki.com/Ford/AVData\n\n- Anmol"
    d = _draft(body=long_body)
    checks.run_checks(d, [], kb, llm_checks=False)
    assert d.checks["length_by_format"]["passed"] is False
    assert "words" in d.checks["length_by_format"]["detail"]


def test_banned_word_in_subject_fails(kb):
    d = _draft(subject="Quick question about your platform")
    checks.run_checks(d, [], kb, llm_checks=False)
    assert d.checks["subject_rules"]["passed"] is False
    assert "platform" in d.checks["subject_rules"]["detail"] or "quick question" in d.checks["subject_rules"]["detail"]
    assert d.checks["banned_words"]["passed"] is False


def test_meeting_ask_first_touch_fails(kb):
    d = _draft(body=GOOD_BODY.replace("If it helps, I can send", "Got 15 minutes next week? If so I can send"))
    checks.run_checks(d, [], kb, llm_checks=False)
    assert d.checks["no_meeting_ask_first_touch"]["passed"] is False
    # follow-ups are allowed to ask
    d2 = _draft(body=d.body, fmt="email_followup", subject=None)
    checks.run_checks(d2, [], kb, is_followup=True, llm_checks=False)
    assert d2.checks["no_meeting_ask_first_touch"]["passed"] is True


def test_one_question_max(kb):
    d = _draft(body=GOOD_BODY.replace("If it helps,", "Sound right? Worth a look? If it helps,"))
    checks.run_checks(d, [], kb, llm_checks=False)
    assert d.checks["one_question_max"]["passed"] is False


def test_citation_coverage_confidence_rules(kb):
    facts = [_fact("f_hi", 0.9), _fact("f_mid", 0.7), _fact("f_lo", 0.4)]
    d = _draft()
    d.checks = {"claims": {"items": [{"text": "plain claim", "support": "f_hi"},
                                     {"text": "it looks like a hedged claim", "support": "f_mid"}]}}
    checks.run_checks(d, facts, kb, llm_checks=False)
    assert d.checks["citation_coverage"]["passed"] is True
    d.checks = {"claims": {"items": [{"text": "unhedged mid claim", "support": "f_mid"}]}}
    checks.run_checks(d, facts, kb, llm_checks=False)
    assert d.checks["citation_coverage"]["passed"] is False and "hedge" in d.checks["citation_coverage"]["detail"]
    d.checks = {"claims": {"items": [{"text": "low conf claim", "support": "f_lo"}]}}
    checks.run_checks(d, facts, kb, llm_checks=False)
    assert d.checks["citation_coverage"]["passed"] is False
    d.checks = {"claims": {"items": [{"text": "made up", "support": "nope"}]}}
    checks.run_checks(d, facts, kb, llm_checks=False)
    assert d.checks["citation_coverage"]["passed"] is False


def test_customer_outside_kb_and_banned_claims(kb):
    d = _draft(body=GOOD_BODY.replace("Bilt merged 800+ PRs with Devin", "Customers like Globex Dynamics merged 800+ PRs with Devin"))
    checks.run_checks(d, [], kb, llm_checks=False)
    assert d.checks["no_customer_outside_kb"]["passed"] is False
    d2 = _draft(body=GOOD_BODY.replace("Bilt merged 800+ PRs", "Nasdaq merged 800+ PRs"))
    checks.run_checks(d2, [], kb, llm_checks=False)
    assert d2.checks["no_banned_claims"]["passed"] is False
    d3 = _draft(body=GOOD_BODY.replace("800+ PRs", "4,321 PRs"))
    checks.run_checks(d3, [], kb, llm_checks=False)
    assert d3.checks["no_banned_claims"]["passed"] is False and "unsourced" in d3.checks["no_banned_claims"]["detail"]


def test_offer_and_links(kb):
    d = _draft(body=GOOD_BODY.replace("If it helps, I can send a DeepWiki of your public AVData repo: https://deepwiki.com/Ford/AVData", "Happy to share more."))
    checks.run_checks(d, [], kb, llm_checks=False)
    assert d.checks["offer_present"]["passed"] is False
    d2 = _draft(body=GOOD_BODY + "\nAlso see https://example.com/x")
    checks.run_checks(d2, [], kb, llm_checks=False)
    assert d2.checks["no_extra_links"]["passed"] is False


def test_linkedin_note_limits(kb):
    note = "Your write-up on moving the Ford cloud teams to one developer experience group was the clearest thing I read this month. The bit on paved roads over mandates stuck with me."
    d = _draft(body=note, fmt="linkedin_note", subject=None, offer=None)
    checks.run_checks(d, [], kb, allowed_names={"Ford"}, llm_checks=False)
    assert d.checks["length_by_format"]["passed"] and d.checks["no_pitch_in_note"]["passed"]
    d2 = _draft(body=note + " Devin could help here, want a demo?", fmt="linkedin_note", subject=None, offer=None)
    checks.run_checks(d2, [], kb, llm_checks=False)
    assert d2.checks["no_pitch_in_note"]["passed"] is False and d2.checks["one_question_max"]["passed"] is False


# ---------- stylometrics / voice ----------

def test_style_card_deterministic_without_llm(corpus):
    p1 = build_style_card("anmol_test", corpus, name="Anmol", llm=None, persist=False)
    p2 = build_style_card("anmol_test", corpus, name="Anmol", llm=None, persist=False)
    c1, c2 = p1.style_card, p2.style_card
    for f in ("avg_sentence_len", "sentence_len_sd", "avg_word_len", "contraction_rate", "question_rate",
              "typical_length_words", "paragraphs_mean"):
        assert getattr(c1, f) == getattr(c2, f)
    assert c1.source_count == 12
    assert 6 <= c1.avg_sentence_len <= 16
    assert 40 <= c1.typical_length_words <= 90
    assert "hi <name>," in c1.greeting_forms
    assert "- <name>" in c1.signoff_forms
    assert c1.question_rate > 0.1
    assert c1.contraction_rate > 0


def test_stylometrics_features(corpus):
    m = checker.stylometrics(corpus[0])
    assert m["greeting"] == "hi <name>," and m["signoff"] == "- <name>"
    assert m["word_count"] > 30 and m["question_rate"] > 0
    assert checker.strip_quoted("hello\n\nOn Mon, Jan 1, 2026 at 9:00 AM Bob <b@x.com> wrote:\n> old") == "hello"


def test_voice_distance_in_and_out_of_corpus(corpus):
    card = build_style_card("anmol_test", corpus, llm=None, persist=False).style_card
    inside = checker.voice_distance(corpus[3], card)
    assert inside["passed"], inside
    formal = ("Dear Mr. Limaye,\n\nI hope this message finds you well. I am writing to introduce our organization and to "
              "respectfully request the opportunity to discuss how our comprehensive engineering services might align with "
              "the strategic objectives of your cloud transformation initiative, which I understand encompasses site "
              "reliability engineering as well as developer experience across a very large and distributed portfolio of "
              "applications. Our organization has extensive experience supporting enterprises of comparable scale and "
              "complexity through multi-year modernization programs, and we have consistently delivered measurable "
              "improvements in reliability, throughput and cost efficiency for our clients. I would welcome the "
              "opportunity to arrange a formal presentation at a time that is convenient for you and your leadership team, "
              "during which we could explore potential areas of collaboration in greater depth and address any questions "
              "that you or your colleagues may have regarding our methodology, our governance model and our commercial "
              "framework. Please do not hesitate to contact me should you require any additional information in advance "
              "of such a discussion, and I thank you in advance for your consideration of this request.\n\n"
              "Yours sincerely,\nA. Consultant")
    outside = checker.voice_distance(formal, card)
    assert not outside["passed"]
    assert outside["max_abs_z"] > 2.5
    assert abs(outside["z"]["word_count"]) > 2.5 or abs(outside["z"]["avg_sentence_len"]) > 2.5


def test_voice_check_in_run_checks(kb, corpus):
    prof = build_style_card("anmol_test", corpus, llm=None, persist=False)
    d = _draft()
    checks.run_checks(d, [], kb, rep_profile=prof, llm_checks=False)
    assert "voice_distance" in d.checks and "z" in d.checks["voice_distance"]
