"""Module A tests: resolver normalisation, EDGAR 10-K parsing, reconcile usage in the company researcher.
All offline except the last test, which needs CRUSTDATA_API_KEY (and is a cache hit after the first run)."""
from __future__ import annotations

import os

import pytest

from ara.adapters.edgar import extract_employee_count, html_to_text, lookup
from ara.adapters.web import domain_of
from ara.researchers.company import headcount_fact, quote_of, verify_quote
from ara.resolver import _pick_match, guess_github_org, normalize_domain
from ara.schemas import now_iso


# ---------------------------------------------------------------- resolver
@pytest.mark.parametrize("q,expected", [
    ("ford.com", "ford.com"),
    ("https://www.Ford.com/about/us", "ford.com"),
    ("http://ford.com", "ford.com"),
    ("www.ford.com/", "ford.com"),
    ("careers.ford.com:443/path", "careers.ford.com"),
    ("Ford Motor Company", None),
    ("ford", None),
    ("", None),
])
def test_normalize_domain(q, expected):
    assert normalize_domain(q) == expected


def _match(domain: str, rng: str, cid: int) -> dict:
    return {"confidence_score": 0.9, "company_data": {"crustdata_company_id": cid, "basic_info": {"primary_domain": domain, "employee_count_range": rng}}}


def test_pick_match_prefers_domain_containing_query_token():
    ms = [_match("acme-widgets.io", "10001+", 1), _match("acme.com", "51-200", 2)]
    m, note = _pick_match(ms, "acme")
    assert m["company_data"]["crustdata_company_id"] == 1  # first whose domain contains the token
    assert "contains the query token" in note


def test_pick_match_falls_back_to_largest_headcount():
    ms = [_match("foo.io", "51-200", 1), _match("bar.com", "10001+", 2)]
    m, note = _pick_match(ms, "zeta")
    assert m["company_data"]["crustdata_company_id"] == 2
    assert "largest headcount" in note


# ---------------------------------------------------------------- edgar
SAMPLE_10K = ("Ford Motor Company was incorporated in Delaware in 1919. We are a global company based in Dearborn, Michigan. "
              "With about 169,000 employees worldwide, the Company is committed to helping build a better world. "
              "Item 1A. Risk Factors. In 2024 we had 2,100 dealers.")


def test_extract_employee_count_sentence():
    n, quote = extract_employee_count(SAMPLE_10K)
    assert n == 169000
    assert "169,000 employees" in quote
    assert len(quote.split()) <= 60


@pytest.mark.parametrize("text,expected", [
    ("As of December 31, 2025, we employed approximately 12,345 people worldwide.", 12345),
    ("We had 4,200 full-time employees and 300 part-time employees at year end.", 4200),
    ("Our workforce totaled 98,000 at year-end.", 98000),
    ("As of January 31, 2026, Walmart Inc. employed approximately 2.1 million associates worldwide.", 2100000),
    ("Revenue was $2,100 million in 2024 (see table).", None),
])
def test_extract_employee_count_variants(text, expected):
    n, _ = extract_employee_count(text)
    assert n == expected


def test_html_to_text_strips_markup():
    raw = "<html><head><style>p{}</style></head><body><p>With about <b>169,000</b> employees&nbsp;worldwide.</p></body></html>"
    assert html_to_text(raw) == "With about 169,000 employees worldwide."


def test_lookup_offline_without_cache_returns_none(monkeypatch):
    from ara.adapters import edgar
    monkeypatch.setattr(edgar, "_tickers", list)
    assert lookup("ford.com") is None
    monkeypatch.setattr(edgar, "_tickers", lambda: [{"cik_str": 37996, "ticker": "F", "title": "FORD MOTOR CO"},
                                                    {"cik_str": 1467858, "ticker": "GM", "title": "General Motors Co"}])
    assert lookup("ford.com") == {"cik": "0000037996", "ticker": "F", "title": "FORD MOTOR CO"}
    assert lookup("General Motors")["ticker"] == "GM"
    assert lookup("whatever", ticker="gm")["cik"] == "0001467858"
    assert lookup("tesla.com") is None


# ---------------------------------------------------------------- reconcile usage
def test_headcount_fact_prefers_fresh_within_tolerance():
    today = now_iso()[:10]
    tenk = {"count": 169000, "quote": "With about 169,000 employees worldwide", "url": "https://sec.gov/x.htm",
            "report_date": "2025-12-31", "filed": "2026-02-11"}
    f = headcount_fact("ford.com", 187181, today, "https://www.linkedin.com/company/ford-motor-company", tenk)
    assert f is not None
    assert f.field == "company.headcount.total"
    assert f.value == 187181  # fresher LinkedIn-derived figure wins over Tier 1 when prefer_fresh_over_tier1
    assert f.agreement == "agree_within_tolerance"  # 187181 vs 169000 is within 15%
    assert f.conflicts == []
    assert len(f.evidence) == 2 and {e.source for e in f.evidence} == {"crustdata.company_enrich", "sec.10-K"}
    assert "official (FY-end 2025-12-31" in f.rationale
    assert 0.8 <= f.confidence <= 1.0


def test_headcount_fact_flags_conflict_outside_tolerance():
    tenk = {"count": 100000, "quote": "100,000 employees", "url": "u", "report_date": "2025-12-31", "filed": "2026-02-11"}
    f = headcount_fact("x.com", 187181, now_iso()[:10], None, tenk)
    assert f.agreement == "conflict"
    assert f.conflicts and f.conflicts[0]["value"] == 100000
    single = headcount_fact("x.com", None, None, None, tenk)
    assert single.value == 100000 and single.agreement == "single"
    assert headcount_fact("x.com", None, None, None, None) is None


def test_verify_quote_and_quote_of():
    page = "Ford said:  “We will keep investing in software”, adding more.\nEnd."
    assert verify_quote('we will keep investing in software', page)
    assert not verify_quote("we will stop investing", page)
    assert not verify_quote("short", page)
    assert quote_of(" ".join(["w"] * 100)).count("w") == 60
    assert domain_of("https://www.Ford.com/x") == "ford.com"


def test_guess_github_org_offline(monkeypatch):
    from ara import resolver
    monkeypatch.setattr(resolver.web, "search", lambda *a, **k: [])
    profiles = {"ford": {"login": "Ford", "name": "Ford Motor Company", "blog": "https://www.ford.com/", "html_url": "https://github.com/Ford"}}
    monkeypatch.setattr(resolver.github_api, "org_profile", lambda org: profiles.get(org.lower()))
    org, note = guess_github_org("Ford Motor Company", "ford.com")
    assert org == "Ford" and "homepage" in note
    monkeypatch.setattr(resolver.github_api, "org_profile", lambda org: None)
    assert guess_github_org("Ford Motor Company", "ford.com")[0] is None


# ---------------------------------------------------------------- live
@pytest.mark.skipif(not os.getenv("CRUSTDATA_API_KEY"), reason="needs CRUSTDATA_API_KEY")
def test_resolve_ford_live():
    from ara.resolver import resolve
    a = resolve("ford.com")
    assert a.crustdata_company_id == 681811
    assert a.domain == "ford.com"
    assert a.is_public is True
    assert a.ticker == "F" and a.cik == "0000037996"
    assert a.resolution_confidence >= 0.9
