"""Company card: the new company facts (industry, business model, who they sell to, ownership, engineering locations,
one-liner), the card built from them, the API block, and the optional deep / photos stages of the graph. All offline:
Crustdata, EDGAR, the web and the model are stubbed."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import ara.facts.store as store_mod
from ara.adapters.edgar import extract_item1
from ara.company_card import build_company_card, card_fields, fmt_money
from ara.researchers import company
from ara.researchers.company import (
    _ModelPick,
    _OneLiner,
    _SellsTo,
    business_model_rule,
    ownership_from,
    research_company,
)
from ara.schemas import Account, CostLedger, Evidence, Fact, RunSummary, now_iso

ITEM1 = ("Ford Motor Company was incorporated in Delaware in 1919. We are a global company based in Dearborn, Michigan. "
         "Our Ford Blue segment sells internal combustion vehicles to retail customers through dealers, Ford Model e sells "
         "electric vehicles, and Ford Pro sells commercial vehicles and services to fleet customers of all sizes. "
         "Ford Credit provides financing to dealers and retail customers.")
TENK_TEXT = ("Table of Contents Item 1 Business 1 Item 1A Risk Factors 18 ... PART I. ITEM 1. Business. " + ITEM1 + " " * 2500
             + "See “Item 1A. Risk Factors” above for more. More words here. " * 50 + " ITEM 1A. Risk Factors. Risks follow.")


# ---------------------------------------------------------------- pure rules
def test_extract_item1_skips_toc_and_quoted_cross_references():
    body = extract_item1(TENK_TEXT)
    assert body is not None
    assert body.startswith("Ford Motor Company was incorporated")
    assert "Risks follow" not in body
    assert "See “Item 1A. Risk Factors” above" in body  # the quoted cross-reference did not end the section
    assert extract_item1("Item 1. Business 1 Item 1A. Risk Factors 18 short") is None


@pytest.mark.parametrize("sic,text,expected,tie", [
    ("7372", "A SaaS platform for enterprises and developers.", "b2b", False),
    ("5411", "Grocery stores serving families and shoppers.", "b2c", False),
    ("3711", "Vehicles for consumers and fleet customers; commercial and consumer.", "both", True),
    ("8742", "We help federal agencies and state and local government modernize.", "public_sector", False),
    (None, "A marketplace that connects buyers and sellers; riders and drivers.", "marketplace", False),
    (None, "", None, False),
])
def test_business_model_rule(sic, text, expected, tie):
    model, detail = business_model_rule(sic, text)
    assert model == expected
    assert detail["tie"] is tie


def test_ownership_from():
    assert ownership_from("Public Company", "F", "NYSE", "x") == {"kind": "public", "ticker": "F", "exchange": "NYSE", "parent": None}
    sub = ownership_from("Privately Held", None, None, "Acme is a wholly owned subsidiary of Globex Corporation. We are a global company.")
    assert sub["kind"] == "subsidiary" and sub["parent"] == "Globex Corporation"
    assert ownership_from("Privately Held", None, None, "Slack, a Salesforce company, builds chat.")["parent"] == "Salesforce"
    assert ownership_from("Privately Held", None, None, "A fast-growing company.")["kind"] == "private"
    assert ownership_from(None, None, None, None)["kind"] == "unknown"


def test_fmt_money():
    assert fmt_money(187267000000.0) == "$187.3B"
    assert fmt_money(-8200000000) == "-$8.2B"
    assert fmt_money(2500000) == "$2.5M"
    assert fmt_money("50,000,000-100,000,000") == "$50.0M to $100.0M (estimate)"


# ---------------------------------------------------------------- the researcher, stubbed end to end
class _FakeCrustdata:
    def __init__(self) -> None:
        self.ledger = CostLedger()

    def job_search(self, *a: Any, **k: Any) -> dict[str, Any]:
        rows = [{"job_details": {"title": f"Software Engineer {i}", "url": f"https://jobs.example.com/{i}"},
                 "location": {"raw": loc}, "metadata": {"date_added": "2026-10-01"}}
                for i, loc in enumerate(["Dearborn, MI, US", "Dearborn, MI, US", "Chennai, Tamil Nadu, IN", "Palo Alto, CA, US"])]
        return {"job_listings": rows, "total_count": 4}


class _FakeLLM:
    def __init__(self) -> None:
        self.ledger = CostLedger()
        self.calls: list[str] = []

    def structured(self, schema: type, user: str, system: str = "", **k: Any) -> Any:
        self.calls.append(schema.__name__)
        if schema is _SellsTo:
            return _SellsTo(segments=[{"name": "Ford Blue", "who": "retail customers through dealers"},
                                      {"name": "Ford Pro", "who": "fleet customers of all sizes"}],
                            summary="Ford sells vehicles to retail customers through dealers and to commercial fleets.",
                            quote="sells commercial vehicles and services to fleet customers of all sizes")
        if schema is _OneLiner:
            ids = [s.split('"id": "')[1].split('"')[0] for s in user.split("{")[1:] if '"id": "' in s]
            return _OneLiner(one_liner="Ford Motor Company is a public Dearborn carmaker with about 187,000 employees selling vehicles to consumers and fleets.",
                             fact_ids_used=ids[:4])
        if schema is _ModelPick:
            return _ModelPick(business_model="both", why="sells to consumers and to fleets")
        return None


ENRICH = {
    "basic_info": {"name": "Ford Motor Company", "company_type": "Public Company", "markets": ["NYSE"], "year_founded": 1903,
                   "description": "Ford put the world on wheels. We serve consumers, commercial customers and fleets around the world."},
    "locations": {"headquarters": "Dearborn, Michigan, United States"},
    "headcount": {"total": 187181, "timeseries": [{"date": "2026-09-01", "employee_count": 187181}],
                  "growth_percent": {"six_months": 2.0, "yoy": 4.0}, "growth_absolute": {"six_months": 3000, "yoy": 7000},
                  "by_region_absolute": {"United States": 66581, "India": 26717, "Michigan, United States": 33472, "Detroit Metropolitan Area": 32524}},
    "taxonomy": {"primary_naics_detail": {"naics_code": "336110", "industry": "Automobile and Light Duty Motor Vehicle Manufacturing"},
                 "sic_detail_list": [{"sic_code": "3711", "industry": "Motor Vehicles and Car Bodies"}],
                 "categories": ["Automotive", "Fleet Management", "Consumer"],
                 "professional_network_industries": ["Motor Vehicle Manufacturing"], "professional_network_industry": "Motor Vehicle Manufacturing"},
}
SEC = {
    "facts": {"entity_name": "FORD MOTOR CO", "url": "https://data.sec.gov/api/xbrl/companyfacts/CIK0000037996.json",
              "revenue": {"value": 187267000000, "tag": "Revenues", "fiscal_year": 2025, "period_start": "2025-01-01", "period_end": "2025-12-31", "filed": "2026-02-11", "form": "10-K"},
              "net_income": {"value": -8200000000, "tag": "NetIncomeLoss", "fiscal_year": 2025, "period_start": "2025-01-01", "period_end": "2025-12-31", "filed": "2026-02-11"}},
    "tenk": {"accession": "x", "form": "10-K", "filed": "2026-02-11", "report_date": "2025-12-31", "url": "https://www.sec.gov/Archives/edgar/data/37996/x/f.htm"},
    "employees": (169000, "With about 169,000 employees worldwide", "https://www.sec.gov/Archives/edgar/data/37996/x/f.htm"),
    "submissions": {"sic": "3711", "sicDescription": "Motor Vehicles & Passenger Car Bodies", "tickers": ["F"], "exchanges": ["NYSE"],
                    "addresses": {"business": {"city": "DEARBORN", "stateOrCountry": "MI"}}},
    "ticker": {"cik": "0000037996", "ticker": "F", "title": "FORD MOTOR CO"},
}
ACCOUNT = Account(domain="ford.com", name="Ford Motor Company", crustdata_company_id=681811, cik="0000037996", ticker="F", is_public=True,
                  linkedin_url="https://www.linkedin.com/company/ford-motor-company", industries=["Motor Vehicle Manufacturing"])


@pytest.fixture()
def stubbed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _FakeLLM:
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "t.sqlite"))
    llm = _FakeLLM()
    monkeypatch.setattr(company, "get_llm", lambda: llm)
    monkeypatch.setattr(company, "get_crustdata", lambda: _FakeCrustdata())
    monkeypatch.setattr(company, "_enrich", lambda account: ENRICH)
    monkeypatch.setattr(company, "_sec", lambda account: SEC)
    monkeypatch.setattr(company.edgar, "business_section", lambda cik: (ITEM1, SEC["tenk"]["url"]))
    monkeypatch.setattr(company.edgar, "latest_10k", lambda cik: SEC["tenk"])
    monkeypatch.setattr(company.web, "search", lambda *a, **k: [])
    monkeypatch.setattr(company.web, "fetch", lambda *a, **k: [])
    monkeypatch.setattr(company.github_api, "org_profile", lambda org: None)
    return llm


def test_research_company_builds_card_facts(stubbed: _FakeLLM) -> None:
    facts = research_company(ACCOUNT, "r-test", "full")
    by = {f.field: f for f in facts}
    assert {"company.industry", "company.business_model", "company.sells_to", "company.ownership", "company.engineering_locations",
            "company.headcount.by_country", "company.one_liner", "company.founded", "company.hq"} <= set(by)

    ind = by["company.industry"]
    assert ind.value["primary"] == "Motor Vehicle Manufacturing" and ind.value["sic"] == "3711" and ind.value["naics"] == "336110"
    assert ind.agreement == "agree" and {e.source for e in ind.evidence} == {"sec.submissions", "crustdata.company_enrich"}
    assert ind.confidence >= 0.95

    own = by["company.ownership"]
    assert own.value == {"kind": "public", "ticker": "F", "exchange": "NYSE", "parent": None}
    assert own.evidence[0].tier == 1 and own.agreement == "agree"

    bm = by["company.business_model"]
    assert bm.value == "both" and "SIC prior both" in bm.rationale
    assert all(e.extractor and e.extractor.startswith("rule") for e in bm.evidence)

    st = by["company.sells_to"]
    assert st.value["summary"].startswith("Ford sells vehicles")
    assert [s["name"] for s in st.value["segments"]] == ["Ford Blue", "Ford Pro"]
    assert st.evidence[0].source == "sec.10-K" and st.evidence[0].tier == 1
    assert st.evidence[0].quote == "sells commercial vehicles and services to fleet customers of all sizes"  # verified verbatim
    assert "verified verbatim" in st.rationale and st.evidence[0].extractor == "llm:company.sells_to:v1"

    loc = by["company.engineering_locations"]
    assert loc.value[0] == {"location": "Dearborn, MI", "postings": 2} and len(loc.value) == 3

    bc = by["company.headcount.by_country"]
    assert [r["country"] for r in bc.value] == ["United States", "India"]  # state and metro rows are not countries

    one = by["company.one_liner"]
    assert one.value.startswith("Ford Motor Company is a public")
    assert one.evidence[0].extractor == "llm:company.one_liner:v1"
    assert one.confidence <= min(by[f].confidence for f in ("company.industry", "company.hq"))
    assert "Written by the model from these facts only" in one.rationale
    assert "_ModelPick" not in stubbed.calls  # no exact tie, so no model tie-break
    assert store_mod.get_store().fact("r-test", "ford.com", "company.one_liner") is not None


def test_hq_and_legal_name_do_not_conflict_on_spelling(stubbed: _FakeLLM, monkeypatch: pytest.MonkeyPatch) -> None:
    enr = {**ENRICH, "basic_info": {**ENRICH["basic_info"], "name": "Capital One"}, "locations": {"headquarters": "Mc Lean, Virginia, United States"}}
    sec = {**SEC, "facts": {**SEC["facts"], "entity_name": "CAPITAL ONE FINANCIAL CORP"},
           "submissions": {**SEC["submissions"], "addresses": {"business": {"city": "MCLEAN", "stateOrCountry": "VA"}}}}
    monkeypatch.setattr(company, "_enrich", lambda account: enr)
    monkeypatch.setattr(company, "_sec", lambda account: sec)
    by = {f.field: f for f in research_company(ACCOUNT, "r-hq", "watch")}
    assert by["company.hq"].value == "Mc Lean, Virginia, United States" and by["company.hq"].agreement == "agree" and by["company.hq"].conflicts == []
    assert by["company.legal_name"].value == "CAPITAL ONE FINANCIAL CORP" and by["company.legal_name"].agreement == "agree"
    assert "brand name Capital One" in by["company.legal_name"].rationale


def test_xbrl_revenue_prefers_the_broadest_measure_for_the_same_year(monkeypatch: pytest.MonkeyPatch) -> None:
    from ara.adapters import edgar

    def unit(val: float, end: str = "2025-12-31") -> dict[str, Any]:
        return {"fp": "FY", "form": "10-K", "start": end[:4] + "-01-01", "end": end, "val": val, "fy": int(end[:4]), "filed": "2026-02-19"}

    data = {"entityName": "CAPITAL ONE FINANCIAL CORP", "facts": {"us-gaap": {
        "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [unit(8.062e9)]}},
        "Revenues": {"units": {"USD": [unit(53.434e9), unit(39.112e9, "2024-12-31")]}},
        "NetIncomeLoss": {"units": {"USD": [unit(2.5e9)]}},
    }}}
    monkeypatch.setattr(edgar, "_get", lambda *a, **k: data)
    out = edgar.company_facts("0000927628")
    assert out["revenue"]["tag"] == "Revenues" and out["revenue"]["value"] == 53.434e9 and out["revenue"]["period_end"] == "2025-12-31"
    assert out["net_income"]["value"] == 2.5e9
    data["facts"]["us-gaap"]["Revenues"]["units"]["USD"] = [unit(39.112e9, "2024-12-31")]  # an older year never beats the latest
    assert edgar.company_facts("0000927628")["revenue"]["tag"] == "RevenueFromContractWithCustomerExcludingAssessedTax"


def test_watch_mode_has_rule_facts_but_no_model_facts(stubbed: _FakeLLM) -> None:
    facts = research_company(ACCOUNT, "r-watch", "watch")
    fields = {f.field for f in facts}
    assert {"company.industry", "company.business_model", "company.ownership"} <= fields
    assert not {"company.sells_to", "company.one_liner"} & fields
    assert stubbed.calls == []


def test_sells_to_quote_not_verified_falls_back_to_source_text(stubbed: _FakeLLM, monkeypatch: pytest.MonkeyPatch) -> None:
    def bad(schema: type, user: str, system: str = "", **k: Any) -> Any:
        if schema is _SellsTo:
            return _SellsTo(segments=[], summary="Sells to everyone.", quote="this sentence is not in the filing at all")
        return None
    monkeypatch.setattr(stubbed, "structured", bad)
    facts = research_company(ACCOUNT, "r-q", "full")
    st = next(f for f in facts if f.field == "company.sells_to")
    assert st.evidence[0].quote.startswith("Ford Motor Company was incorporated")
    assert "not found verbatim" in st.rationale


# ---------------------------------------------------------------- the card
def _fact(field: str, value: Any, conf: float = 0.9, unit: str | None = None, src: str = "crustdata.company_enrich", tier: int = 2) -> dict[str, Any]:
    ev = [Evidence(source=src, tier=tier, url="https://example.com/src", observed_at="2026-09-01")]
    return Fact.make("acme.com", field, value, ev, confidence=conf, unit=unit).model_dump()


def test_build_company_card_shape_and_reasons() -> None:
    facts = [
        _fact("company.hq", "Austin, Texas, United States"),
        _fact("company.industry", {"primary": "Software Development", "sic": "7372", "sic_description": "Prepackaged Software", "naics": None, "naics_description": None, "linkedin": []}, src="sec.submissions", tier=1),
        _fact("company.business_model", "b2b"),
        _fact("company.sells_to", {"segments": [{"name": "Enterprise", "who": "large companies"}], "summary": "Acme sells to large companies."}),
        _fact("company.headcount.total", 1200, unit="employees"),
        _fact("company.headcount.growth_6m", -3.25),
        _fact("company.revenue", "50,000,000-100,000,000", unit="USD range"),
        _fact("company.founded", 2015, unit="year"),
        _fact("company.ownership", {"kind": "private", "ticker": None, "exchange": None, "parent": None}),
        _fact("company.funding.last_round", {"type": "Series C", "amount_usd": 120000000, "date": "2025-06-01", "investors": ["A"]}),
        _fact("company.funding.total", 200000000, unit="USD"),
        _fact("company.one_liner", "Acme makes billing software for large companies.", conf=0.75),
    ]
    card = build_company_card(facts, {"domain": "acme.com", "name": "Acme"})
    assert card["domain"] == "acme.com" and card["name"] == "Acme"
    assert card["hq"]["display"] == "Austin, Texas, United States" and card["hq"]["fact_id"] and card["hq"]["confidence"] == 0.9
    assert card["hq"]["url"] == "https://example.com/src" and card["hq"]["reason"] is None
    assert card["industry"]["display"] == "Software Development (SIC 7372, Prepackaged Software)" and card["industry"]["tier"] == 1
    assert card["business_model"]["display"] == "B2B"
    assert card["sells_to"]["display"] == "Acme sells to large companies."
    assert card["headcount"]["total"]["display"] == "1,200"
    assert card["headcount"]["growth_6m"]["display"] == "-3.2% over 6 months"
    assert card["headcount"]["engineering"]["value"] is None and card["headcount"]["engineering"]["reason"] == "not found"
    assert card["revenue"]["display"] == "$50.0M to $100.0M (estimate)"
    assert card["net_income"]["value"] is None and card["net_income"]["reason"] == "not found (only public companies file it)"
    assert card["funding"]["display"] == "Series C $120.0M (2025-06-01); $200.0M raised in total"
    assert card["funding"]["value"]["total_usd"] == 200000000
    assert card["ownership"]["display"] == "Private"
    assert card["one_liner"]["display"].startswith("Acme makes") and card["one_liner"]["confidence"] == 0.75
    assert card["engineering_locations"]["value"] is None
    assert card["sources"][0]["source"] == "sec.submissions"  # tier 1 first
    assert "hq" in card["answered"] and "headcount.total" in card["answered"] and "net_income" not in card["answered"]
    assert {"company.hq", "company.headcount.growth_12m", "company.funding.total", "company.is_public"} <= card_fields()


def test_build_company_card_public_reasons() -> None:
    facts = [_fact("company.ownership", {"kind": "public", "ticker": "ACME", "exchange": "NASDAQ", "parent": None}, src="sec.tickers", tier=1),
             _fact("company.revenue", 1.5e9, unit="USD", src="sec.xbrl", tier=1)]
    card = build_company_card(facts, {})
    assert card["ownership"]["display"] == "Public (NASDAQ: ACME)"
    assert card["revenue"]["display"] == "$1.5B (10-K)"  # a filed figure says so; no as_of, so no fiscal year label
    assert card["funding"]["reason"] == "public company; venture funding rounds do not apply"
    assert build_company_card([], {})["hq"] == {"value": None, "display": None, "fact_id": None, "confidence": None, "as_of": None,
                                                 "agreement": None, "source": None, "url": None, "tier": None, "evidence": [], "reason": "not found"}


# ---------------------------------------------------------------- the API
@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "api.sqlite"))
    from ara.api import app
    return TestClient(app)


def test_brief_and_card_endpoint(client: TestClient) -> None:
    store = store_mod.get_store()
    store.put_account(Account(domain="acme.com", name="Acme", is_public=False))
    store.put_run(RunSummary(run_id="r1", account_domain="acme.com", mode="full", started_at=now_iso(), stage="done", finished_at=now_iso()))
    store.put_facts("r1", [Fact.model_validate(_fact("company.hq", "Austin, Texas, United States")),
                           Fact.model_validate(_fact("company.ownership", {"kind": "private", "ticker": None, "exchange": None, "parent": None}))])
    brief = client.get("/accounts/acme.com/brief").json()
    card = brief["company_card"]
    assert card["hq"]["display"] == "Austin, Texas, United States"
    assert card["industry"]["value"] is None and card["industry"]["reason"] == "not found"
    assert any(m.startswith("company.industry: not found") for m in brief["missing"])
    assert any(m.startswith("company.funding.total") for m in brief["missing"])  # private: funding is expected
    assert not any(m.startswith("company.net_income") for m in brief["missing"])  # private: no filing expected
    direct = client.get("/accounts/acme.com/company-card")
    assert direct.status_code == 200
    body = direct.json()
    assert body["run_id"] == "r1" and body["hq"]["fact_id"] == card["hq"]["fact_id"] and body["headcount"]["total"]["value"] is None
    assert client.get("/accounts/nope.com/company-card").status_code == 404
    md = client.get("/accounts/acme.com/brief.md").text
    assert "## Company card" in md and "| HQ | Austin, Texas, United States |" in md and "_not found_" in md


# ---------------------------------------------------------------- the optional graph stages
def test_optional_stages_are_silent_when_off(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from ara import graph
    monkeypatch.delenv("ARA_DEEP", raising=False)
    monkeypatch.delenv("ARA_PHOTOS", raising=False)
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "g.sqlite"))
    state: dict[str, Any] = {"run_id": "g1", "mode": "full", "account": ACCOUNT.model_dump(), "contacts": []}
    assert graph.n_deep(state) == {}
    assert graph.n_photos(state) == {}
    assert store_mod.get_store().events("g1") == []
    monkeypatch.setenv("ARA_DEEP", "1")
    assert graph.n_deep({**state, "mode": "watch"}) == {}
    assert graph.deep_enabled() is True and graph.photos_enabled() is False
    monkeypatch.setenv("ARA_DEEP_BUDGET", "42.5")
    assert graph.deep_budget() == 42.5


def test_deep_stage_reads_posts_within_budget(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from ara import graph
    from ara.researchers import deep
    from ara.schemas import Contact

    monkeypatch.setenv("ARA_DEEP", "1")
    monkeypatch.setenv("ARA_DEEP_BUDGET", "10")
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "g.sqlite"))
    cd = _FakeCrustdata()
    monkeypatch.setattr("ara.adapters.crustdata.get_crustdata", lambda: cd)
    seen: dict[str, Any] = {}
    post = {"share_url": "https://www.linkedin.com/posts/x", "date_posted": "2026-09-01", "post_type": "original", "text": "hello",
            "actor": {"name": "Hadi Saab", "professional_network_url": "https://www.linkedin.com/in/hadisaab"},
            "reactors": [{"reactor": {"name": "Jane Ford", "professional_network_url": "https://www.linkedin.com/in/janeford",
                                      "headline": "Engineer at Ford Motor Company", "company": "Ford Motor Company"}, "reaction_type": "LIKE"}],
            "comments": [], "engagement": {"reactions": 1, "comments": 0}}

    def fake_posts(cd_: Any, account: Account, contacts: list[Contact], today: Any = None, keep_going: Any = None, tag: str = "") -> list[dict]:
        seen["anchors"] = [c.name for c in contacts]
        assert keep_going(3.0) is True
        cd.ledger.crustdata_credits += 3.0
        return [post]

    monkeypatch.setattr(deep, "year_of_posts", fake_posts)
    monkeypatch.setattr(deep, "fill_engagers", lambda cd_, domain, posts, keep_going, owner, workers=1: (0, 0.0))
    monkeypatch.setattr(deep, "contacts_from_profiles", lambda rows, account, engagers: [])
    cd.person_enrich_batch = lambda urls, fields=None: []  # type: ignore[attr-defined]
    contacts = [Contact(id="1", account_domain="ford.com", name="Hadi Saab", title="Sr Director AI", linkedin_url="https://www.linkedin.com/in/hadisaab", is_anchor=True),
                Contact(id="2", account_domain="ford.com", name="Jane Ford", title="Engineer", linkedin_url="https://www.linkedin.com/in/janeford")]
    state: dict[str, Any] = {"run_id": "g2", "mode": "full", "account": ACCOUNT.model_dump(), "contacts": [c.model_dump() for c in contacts],
                             "relationships": [], "max_contacts": 5}
    out = graph.n_deep(state)
    assert seen["anchors"] == ["Hadi Saab"]
    assert out["deep_credits"] == 3.0
    assert len(out["relationships"]) == 1 and out["relationships"][0]["kind"] == "reaction"
    assert out["relationships"][0]["src_name"] == "Jane Ford" and out["relationships"][0]["dst_name"] == "Hadi Saab"
    # the hierarchy module is on this branch, so the hook runs it and reports how many contacts it placed
    assert any(e["detail"].startswith("reporting lines:") for e in store_mod.get_store().events("g2"))
    kinds = [e["kind"] for e in store_mod.get_store().events("g2")]
    assert kinds[0] == "start" and kinds[-1] == "done"
    assert len(store_mod.get_store().relationships("g2")) == 1


def test_deep_stage_reads_posts_live_when_the_index_is_empty(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Bank of America: the index held no posts for any anchor, so the stage used to add nothing. Now the anchors'
    posts are read live, most senior first, inside the budget."""
    from ara import graph
    from ara.researchers import deep
    from ara.schemas import Contact
    import ara.facts.store as store_mod
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "s.sqlite"))
    monkeypatch.setenv("ARA_DEEP", "1")
    monkeypatch.setenv("ARA_DEEP_BUDGET", "60")
    monkeypatch.setenv("ARA_DEEP_LIVE_ANCHORS", "2")
    read: list[str] = []
    monkeypatch.setattr(deep, "year_of_posts", lambda cd, acct, anchors, **kw: [])
    monkeypatch.setattr(deep, "live_person_posts", lambda cd, url, name, **kw: (read.append(name), [{"actor": {"name": name, "professional_network_url": url}, "date_posted": "2026-09-01", "share_url": f"https://x/{name}", "num_reactions": 0, "num_comments": 0}])[1])
    monkeypatch.setattr(deep, "fill_engagers", lambda cd, domain, posts, keep_going, owner, workers=1: (0, 0.0))
    monkeypatch.setattr(deep, "new_engagers", lambda posts, contacts, is_emp, owner: [])

    class FakeCD:
        class ledger:  # noqa: N801
            crustdata_credits = 0.0
    monkeypatch.setattr("ara.adapters.crustdata.get_crustdata", lambda: FakeCD())
    contacts = [Contact(id="1", account_domain="ford.com", name="Hadi Saab", title="Sr. Director", linkedin_url="https://www.linkedin.com/in/hadisaab", is_anchor=True, rank_score=1.2),
                Contact(id="2", account_domain="ford.com", name="Uma Arjunan", title="SVP", linkedin_url="https://www.linkedin.com/in/uma", is_anchor=True, rank_score=1.1),
                Contact(id="3", account_domain="ford.com", name="Low Rank", title="Engineer", linkedin_url="https://www.linkedin.com/in/low", is_anchor=True, rank_score=0.2)]
    state: dict[str, Any] = {"run_id": "g3", "mode": "full", "account": ACCOUNT.model_dump(), "contacts": [c.model_dump() for c in contacts],
                             "relationships": [], "max_contacts": 5}
    out = graph.n_deep(state)
    assert read == ["Hadi Saab", "Uma Arjunan"], read  # two anchors (the cap), most senior first
    assert any("read live for 2 anchors" in e["detail"] for e in store_mod.get_store().events("g3"))
    assert out["deep_credits"] >= 0
