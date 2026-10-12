"""Tests for ara.researchers.signals and ara.signals.backtest. Offline except the last test (gated on CRUSTDATA_API_KEY)."""
from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

from ara.researchers import signals as S
from ara.schemas import Account, Contact, Evidence, Signal


# ---------------------------------------------------------------- quote verification
def test_normalize_collapses_case_whitespace_and_quotes():
    assert S.normalize_text("  We’re   Embracing\nAI‑first? ") == "we're embracing ai‑first?"
    assert S.normalize_text("“Quoted” — dash") == '"quoted" - dash'


def test_verify_quote_is_case_and_whitespace_insensitive():
    src = "Overview\n\nAt Ford, we’re embracing an   AI-first development model, using spec-driven development."
    assert S.verify_quote("we're embracing an ai-first development model", src)
    assert S.verify_quote("WE’RE EMBRACING AN AI-FIRST", src)
    assert not S.verify_quote("we are embracing an AI-first development model", src)  # paraphrase is rejected
    assert not S.verify_quote("", src)


def test_cut_quote_returns_exact_substring_and_caps_words():
    text = "Intro sentence. " + " ".join(f"w{i}" for i in range(120)) + " then COBOL mainframe migration starts " + " ".join(f"z{i}" for i in range(90)) + ". Tail."
    q = S.cut_quote(text, "cobol")
    assert q is not None and q in text and len(q.split()) <= 60 and "COBOL" in q
    assert S.verify_quote(q, text)
    short = "We use Snowflake and dbt daily. Other sentence."
    assert S.cut_quote(short, "dbt") == "We use Snowflake and dbt daily."
    assert S.cut_quote(short, "kubernetes") is None


def test_html_to_text_strips_tags_and_scripts():
    html = "<html><head><style>p{}</style></head><body><p>Hello &amp; <b>world</b></p><script>var a=1;</script></body></html>"
    t = S.html_to_text(html)
    assert "Hello & world" in t and "var a" not in t and "<" not in t


def test_candidate_verify_drops_unverified():
    c = S.Candidate(cls="modernization_program", source="x", tier=1, url="u", quote="not in source", source_text="the actual text")
    assert c.verify() is False
    c2 = S.Candidate(cls="modernization_program", source="x", tier=1, url="u", quote="ACTUAL   text", source_text="the actual text")
    assert c2.verify() is True


# ---------------------------------------------------------------- taxonomy
def test_taxonomy_loads_and_validates():
    tax = S.load_taxonomy()
    expected = {"modernization_program", "version_upgrade_wave", "data_platform_migration", "test_quality_push", "security_backlog",
                "regulatory_code_change", "ai_native_mandate", "devex_platform_org", "applied_ai_team", "ai_tooling_in_jobs",
                "outsourcing_spend", "efficiency_pressure", "repo_estate_multi_scm", "oncall_toil", "new_leader_champion_role",
                "existing_devin_footprint", "competitor_engagement", "earnings_tech_forward"}
    assert expected <= set(tax)
    for sc in tax.values():
        assert 1 <= sc.ceiling <= 5 and sc.kind in ("need", "timing") and sc.keywords
        assert set(sc.sources) <= S.VALID_SOURCES
        for tpl in sc.query_templates:
            assert "{company}" in tpl
    assert tax["modernization_program"].ceiling == 5 and tax["devex_platform_org"].kind == "timing"
    assert "itau" in tax["modernization_program"].proof_points


def test_taxonomy_rejects_bad_class(tmp_path):
    p = tmp_path / "t.yaml"
    p.write_text("classes:\n  - key: x\n    label: X\n    description: d\n    ceiling: 9\n    kind: need\n    sources: [jobs]\n    keywords: [a]\n")
    with pytest.raises(ValueError):
        S.load_taxonomy(p)
    p.write_text("classes:\n  - key: x\n    label: X\n    description: d\n    ceiling: 3\n    kind: need\n    sources: [tiktok]\n    keywords: [a]\n")
    with pytest.raises(ValueError):
        S.load_taxonomy(p)


# ---------------------------------------------------------------- pick_pair
def _sig(cls: str, strength: int, conf: float, contact_id: str | None = None, verified: bool = True, n: int = 0) -> Signal:
    ev = Evidence(source="test", tier=1, url=f"https://x/{cls}/{n}", quote="q", observed_at=date.today().isoformat())
    return Signal(id=f"{cls}-{n}", account_domain="ford.com", cls=cls, claim="c", quote="q", url=ev.url, strength=strength,
                  confidence=conf, evidence=[ev], quote_verified=verified, contact_id=contact_id)


def test_pick_pair_one_need_one_timing_by_score():
    sigs = [_sig("modernization_program", 5, 0.9), _sig("version_upgrade_wave", 4, 0.95, n=1), _sig("devex_platform_org", 5, 0.7),
            _sig("new_leader_champion_role", 3, 0.9, n=2)]
    pair = S.pick_pair(sigs)
    assert [s.cls for s in pair] == ["modernization_program", "devex_platform_org"]


def test_pick_pair_never_two_same_class_and_skips_unverified():
    sigs = [_sig("modernization_program", 5, 0.9), _sig("modernization_program", 5, 0.8, n=1), _sig("devex_platform_org", 5, 0.9, verified=False)]
    pair = S.pick_pair(sigs)
    assert len(pair) == 1 and pair[0].cls == "modernization_program"
    assert S.pick_pair([]) == []


def test_pick_pair_prefers_contact_owned_timing():
    # the signal about the contact themself (their own new role) leads; the best need signal of another class follows
    c = Contact(id="p1", account_domain="ford.com", name="Hadi Saab")
    sigs = [_sig("ai_native_mandate", 4, 0.9), _sig("devex_platform_org", 5, 0.8), _sig("new_leader_champion_role", 3, 0.9, contact_id="p1")]
    pair = S.pick_pair(sigs, contact=c)
    assert [s.cls for s in pair] == ["new_leader_champion_role", "ai_native_mandate"]
    # without a contact the account's best signal leads and the pair is one need + one timing
    assert [s.cls for s in S.pick_pair(sigs)] == ["devex_platform_org", "ai_native_mandate"]


# ---------------------------------------------------------------- backtest helpers (offline)
def test_backtest_growth_and_stats():
    from ara.signals import backtest as B
    conv = date(2026, 6, 1)
    ts = [{"date": (conv - timedelta(days=180)).isoformat(), "employee_count": 100}, {"date": conv.isoformat(), "employee_count": 110}]
    assert abs(B._growth(ts, conv - timedelta(days=180), conv) - 0.10) < 1e-9
    assert B._growth([], conv - timedelta(days=180), conv) is None
    rows = [B.CompanyRow("a", "A", "a.com", 1, True, conv, features={"funding_event": True}, feature_dates={"funding_event": "2026-05-01"}),
            B.CompanyRow("b", "B", "b.com", 2, True, conv, features={"funding_event": True}),
            B.CompanyRow("c", "C", "c.com", 3, False, conv, features={"funding_event": False}),
            B.CompanyRow("d", "D", "d.com", 4, False, conv, features={"funding_event": False})]
    st = B._stats(rows)["funding_event"]
    assert st["p_customer"] == 1.0 and st["p_control"] == 0.0 and st["lift"] > 1 and st["support"] == 2 and st["median_lead_days"] == 31
    assert 0 < st["p_value"] <= 1


def test_backtest_writes_outputs(tmp_path):
    from ara.signals import backtest as B
    conv = date(2026, 6, 1)
    rows = [B.CompanyRow("a", "A", "a.com", 1, True, conv, features={"new_leader_champion_role": True}),
            B.CompanyRow("ctrl:z", "Z", "z.com", 9, False, conv, features={"new_leader_champion_role": False})]
    B._write_outputs(tmp_path, B._stats(rows), rows, 1.5, "partial")
    md = (tmp_path / "HIERARCHY.md").read_text()
    assert "hypothesis" in md and "partial" in md and "new_leader_champion_role" in md
    import yaml
    w = yaml.safe_load((tmp_path / "weights.yaml").read_text())["weights"]
    assert "new_leader_champion_role" in w and w["new_leader_champion_role"]["window_days"] == 180


def test_customers_yaml_shape():
    import yaml

    from ara.config import settings
    d = yaml.safe_load((settings.context_dir / "customers.yaml").read_text())
    slugs = [c["slug"] for c in d["customers"]]
    assert len(slugs) == len(set(slugs)) >= 40
    for c in d["customers"]:
        assert c["domain"] and c["source_url"].startswith("http") and c["date_basis"]
        date.fromisoformat(str(c["conversion_date_proxy"]))


# ---------------------------------------------------------------- live
@pytest.mark.skipif(not os.getenv("CRUSTDATA_API_KEY"), reason="needs CRUSTDATA_API_KEY")
def test_live_find_signals_ford_watch():
    acct = Account(domain="ford.com", name="Ford Motor Company", crustdata_company_id=681811, ticker="F", is_public=True)
    sigs = S.find_signals(acct, [], run_id="test-ford-watch", mode="watch")
    devex = [s for s in sigs if s.cls == "devex_platform_org"]
    assert devex, "expected a devex_platform_org signal for ford.com"
    assert any("Developer Experience" in s.quote and s.quote_verified for s in devex)
    for s in sigs:
        assert s.quote_verified and len(s.quote.split()) <= 60 and s.evidence and 1 <= s.strength <= 5
