"""Company card v2: headcount over time from Crustdata's series, SEC-first answers (fiscal year end, the 10-K employee
count, revenue and net income with the prior year and the filing link), the model's HQ review, and the card's plain
words. All offline: Crustdata, EDGAR, the web and the model are stubbed."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

import ara.facts.store as store_mod
from ara.adapters import edgar
from ara.adapters.edgar import fiscal_year_end, hq_mentions, lookup
from ara.company_card import build_company_card, card_fields, headcount_words
from ara.researchers import company
from ara.researchers.company import _HQPick, _SellsTo, headcount_series, research_company, series_growth
from ara.schemas import Account, CostLedger, Evidence, Fact, RunSummary, now_iso


# ---------------------------------------------------------------- fixtures
def weekly(start: str, end: str, first: int, last: int) -> list[dict[str, Any]]:
    """A weekly Crustdata-style timeseries growing linearly from `first` to `last`."""
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    weeks = (b - a).days // 7
    return [{"date": (a + timedelta(weeks=i)).isoformat(), "employee_count": round(first + (last - first) * i / weeks)} for i in range(weeks + 1)]


def monthly(start: str, n: int, first: int, step: int) -> list[dict[str, Any]]:
    y, m = int(start[:4]), int(start[5:7])
    out = []
    for i in range(n):
        idx = y * 12 + (m - 1) + i
        out.append({"date": f"{idx // 12:04d}-{idx % 12 + 1:02d}-01 00:00:00", "employee_count": first + step * i})
    return out


HC = {
    "total": 187181,
    "timeseries": weekly("2024-01-01", "2026-09-11", 120000, 187181),
    "by_function_timeseries": {"CURRENT_FUNCTION": {"Engineering": monthly("2024-12", 12, 26775, 254), "Finance": monthly("2024-12", 12, 5000, 10)}},
    "growth_percent": {"six_months": 17.4, "yoy": 28.8},
    "growth_absolute": {"six_months": 27000, "yoy": 42000},
    "by_role_absolute": {"Engineering": 33587},
    "by_region_absolute": {"United States": 66581, "India": 26717},
}
ENRICH = {
    "basic_info": {"name": "Ford Motor Company", "company_type": "Public Company", "markets": ["NYSE"], "year_founded": 1903,
                   "description": "Ford put the world on wheels. We serve consumers, commercial customers and fleets around the world."},
    "locations": {"headquarters": "Dearborn, Michigan, United States"},
    "headcount": HC,
    "taxonomy": {"primary_naics_detail": {"naics_code": "336110", "industry": "Automobile and Light Duty Motor Vehicle Manufacturing"},
                 "sic_detail_list": [{"sic_code": "3711", "industry": "Motor Vehicles and Car Bodies"}],
                 "professional_network_industries": ["Motor Vehicle Manufacturing"], "professional_network_industry": "Motor Vehicle Manufacturing"},
}
TENK_URL = "https://www.sec.gov/Archives/edgar/data/37996/000003799626000015/f-20251231.htm"
FILING = "https://www.sec.gov/Archives/edgar/data/37996/000003799626000015/"
SEC = {
    "facts": {"entity_name": "FORD MOTOR CO", "url": "https://data.sec.gov/api/xbrl/companyfacts/CIK0000037996.json",
              "revenue": {"value": 187267000000, "tag": "Revenues", "fiscal_year": 2025, "period_start": "2025-01-01", "period_end": "2025-12-31",
                          "filed": "2026-02-11", "form": "10-K", "accn": "0000037996-26-000015", "filing_url": FILING,
                          "prior": {"value": 184992000000, "fiscal_year": 2024, "period_end": "2024-12-31", "filed": "2026-02-11", "accn": "0000037996-26-000015"}},
              "net_income": {"value": -8200000000, "tag": "NetIncomeLoss", "fiscal_year": 2025, "period_start": "2025-01-01", "period_end": "2025-12-31",
                             "filed": "2026-02-11", "form": "10-K", "accn": "0000037996-26-000015", "filing_url": FILING,
                             "prior": {"value": 5879000000, "fiscal_year": 2024, "period_end": "2024-12-31", "filed": "2026-02-11", "accn": "0000037996-26-000015"}}},
    "tenk": {"accession": "0000037996-26-000015", "form": "10-K", "filed": "2026-02-11", "report_date": "2025-12-31", "url": TENK_URL},
    "employees": (169000, "As of December 31, 2025, we employed approximately 169,000 people worldwide.", TENK_URL),
    "submissions": {"sic": "3711", "sicDescription": "Motor Vehicles & Passenger Car Bodies", "fiscalYearEnd": "1231", "tickers": ["F"], "exchanges": ["NYSE"],
                    "addresses": {"business": {"street1": "ONE AMERICAN ROAD", "city": "DEARBORN", "stateOrCountry": "MI", "zipCode": "48126"},
                                  "mailing": {"street1": "ONE AMERICAN RD", "city": "DEARBORN", "stateOrCountry": "MI", "zipCode": "48126"}}},
    "ticker": {"cik": "0000037996", "ticker": "F", "title": "FORD MOTOR CO"},
}
ACCOUNT = Account(domain="ford.com", name="Ford Motor Company", crustdata_company_id=681811, cik="0000037996", ticker="F", is_public=True,
                  linkedin_url="https://www.linkedin.com/company/ford-motor-company", industries=["Motor Vehicle Manufacturing"])


class _FakeCrustdata:
    def __init__(self) -> None:
        self.ledger = CostLedger()
        self.enrich_calls: list[Any] = []

    def job_search(self, *a: Any, **k: Any) -> dict[str, Any]:
        return {"job_listings": [], "total_count": 0}

    def company_enrich(self, company_id: int, fields: list[str] | None = None) -> dict[str, Any]:
        self.enrich_calls.append(fields)
        return {"headcount": {"timeseries": HC["timeseries"], "by_function_timeseries": HC["by_function_timeseries"]}}


class _FakeLLM:
    def __init__(self, hq: _HQPick | None = None) -> None:
        self.ledger = CostLedger()
        self.calls: list[str] = []
        self.hq = hq

    def structured(self, schema: type, user: str, system: str = "", **k: Any) -> Any:
        self.calls.append(schema.__name__)
        if schema is _SellsTo:
            return _SellsTo(segments=[{"name": "Ford Pro", "who": "fleet customers"}], summary="Ford sells vehicles to retail customers and fleets.",
                            how="through independent dealers", where="United States, Canada and Europe", quote="")
        if schema is _HQPick:
            return self.hq
        return None


@pytest.fixture()
def stubbed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "t.sqlite"))
    llm = _FakeLLM()
    cd = _FakeCrustdata()
    monkeypatch.setattr(company, "get_llm", lambda: llm)
    monkeypatch.setattr(company, "get_crustdata", lambda: cd)
    monkeypatch.setattr(company, "_enrich", lambda account: ENRICH)
    monkeypatch.setattr(company, "_sec", lambda account: SEC)
    monkeypatch.setattr(company.edgar, "business_section", lambda cik: ("Ford sells vehicles through dealers. " * 100, TENK_URL))
    monkeypatch.setattr(company.edgar, "latest_10k", lambda cik: SEC["tenk"])
    monkeypatch.setattr(company.edgar, "tenk_text", lambda cik: ("Our principal executive offices are located at One American Road, Dearborn, Michigan.", TENK_URL))
    monkeypatch.setattr(company.web, "search", lambda *a, **k: [])
    monkeypatch.setattr(company.web, "fetch", lambda *a, **k: [])
    monkeypatch.setattr(company.github_api, "org_profile", lambda org: None)
    return {"llm": llm, "cd": cd}


# ---------------------------------------------------------------- the series, pure
def test_headcount_series_monthly_points_join_engineering_and_growth() -> None:
    s = headcount_series(HC)
    assert s is not None and s["cadence"] == "monthly" and s["months"] == 24
    pts = s["points"]
    raw_last = HC["timeseries"][-1]
    assert len(pts) == 24 and pts[0]["date"].startswith("2024-10") and pts[-1]["date"] == raw_last["date"] and pts[-1]["date"].startswith("2026-09")
    assert pts[-1]["total"] == raw_last["employee_count"] == 187181
    assert all(pts[i]["date"] < pts[i + 1]["date"] for i in range(len(pts) - 1))
    eng = [p for p in pts if p["engineering"] is not None]
    assert len(eng) == 12 and eng[0]["date"].startswith("2024-12") and eng[-1]["date"].startswith("2025-11")
    assert eng[-1]["engineering"] == 26775 + 254 * 11  # Engineering only; Finance is not an engineering function
    assert s["functions"] == ["Engineering"] and s["engineering_as_of"] == eng[-1]["date"]
    assert s["growth_12m_pct"] is not None and 10 < s["growth_12m_pct"] < 20  # linear fixture: about 14% a year
    assert s["growth_6m_pct"] is not None and 0 < s["growth_6m_pct"] < s["growth_12m_pct"]
    assert s["engineering_growth_12m_pct"] == round(254 * 11 / 26775 * 100, 1)  # 12 monthly points cover the window
    assert s["raw_points"] == len(HC["timeseries"])


def test_headcount_series_needs_two_months_and_tolerates_missing_functions() -> None:
    assert headcount_series({"timeseries": [{"date": "2026-09-01", "employee_count": 10}]}) is None
    assert headcount_series(None) is None
    s = headcount_series({"timeseries": weekly("2026-01-05", "2026-03-30", 100, 110)})
    assert s is not None and len(s["points"]) == 3 and all(p["engineering"] is None for p in s["points"])
    assert s["growth_12m_pct"] is None and s["engineering_growth_12m_pct"] is None and s["engineering_as_of"] is None


def test_series_growth_picks_the_point_nearest_the_target_month() -> None:
    pts = [{"date": "2025-01-15", "total": 100}, {"date": "2025-07-15", "total": 110}, {"date": "2026-01-15", "total": 121}]
    assert series_growth(pts, 12) == 21.0
    assert series_growth(pts, 6) == 10.0
    assert series_growth(pts, 24) is None
    assert series_growth([{"date": "2026-01-15", "total": 0}, {"date": "2026-02-15", "total": 5}], 1) is None  # no base


def test_headcount_words() -> None:
    s = headcount_series(HC)
    words = headcount_words(s, 28.8, 17.4)
    assert words is not None and words.startswith("Grew 28.8% in the last 12 months (187,181 people, Sep 2026); engineering grew ")
    assert words.endswith("(29,569, Nov 2025).")
    flat = headcount_words({"points": [{"date": "2026-09-01", "total": 500, "engineering": 40}], "engineering_growth_12m_pct": 0.3}, -0.4, None)
    assert flat == "Flat in the last 12 months (500 people, Sep 2026); engineering flat (40, Sep 2026)."
    assert headcount_words(None, -3.2, None) == "Shrank 3.2% in the last 12 months."
    assert headcount_words(None) is None


# ---------------------------------------------------------------- EDGAR helpers
def test_lookup_matches_a_domain_that_joins_the_filer_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(edgar, "_tickers", lambda: [{"cik_str": 19617, "ticker": "JPM", "title": "JPMORGAN CHASE & CO"},
                                                    {"cik_str": 70858, "ticker": "BAC", "title": "BANK OF AMERICA CORP /DE/"},
                                                    {"cik_str": 37996, "ticker": "F", "title": "FORD MOTOR CO"}])
    assert lookup("jpmorganchase.com")["ticker"] == "JPM"
    assert lookup("bankofamerica.com")["ticker"] == "BAC"
    assert lookup("chase.com") is None  # short bases never match by prefix
    assert lookup("jpmorganchasebank.com") is None  # the joined words must equal the whole base


def test_company_facts_carries_the_prior_year_and_the_filing_link(monkeypatch: pytest.MonkeyPatch) -> None:
    def unit(val: float, end: str, filed: str = "2026-02-11", accn: str = "0000037996-26-000015") -> dict[str, Any]:
        return {"fp": "FY", "form": "10-K", "start": end[:4] + "-01-01", "end": end, "val": val, "fy": int(end[:4]), "filed": filed, "accn": accn}

    data = {"entityName": "FORD MOTOR CO", "facts": {"us-gaap": {
        "Revenues": {"units": {"USD": [unit(184.992e9, "2024-12-31", "2025-02-06", "0000037996-25-000013"), unit(184.992e9, "2024-12-31"), unit(187.267e9, "2025-12-31")]}},
        "NetIncomeLoss": {"units": {"USD": [unit(5.879e9, "2024-12-31"), unit(-8.2e9, "2025-12-31")]}},
    }}}
    monkeypatch.setattr(edgar, "_get", lambda *a, **k: data)
    out = edgar.company_facts("0000037996")
    rev = out["revenue"]
    assert rev["value"] == 187.267e9 and rev["filing_url"] == FILING
    assert rev["prior"]["value"] == 184.992e9 and rev["prior"]["fiscal_year"] == 2024 and rev["prior"]["filed"] == "2026-02-11"  # the latest filing's comparative
    assert out["net_income"]["prior"]["value"] == 5.879e9
    assert edgar.filing_url("0000037996", None) is None


def test_fiscal_year_end_and_hq_mentions() -> None:
    assert fiscal_year_end({"fiscalYearEnd": "1231"}) == {"month": 12, "day": 31, "label": "December 31", "month_name": "December"}
    assert fiscal_year_end({"fiscalYearEnd": "0131"})["label"] == "January 31"
    assert fiscal_year_end({"fiscalYearEnd": "13"}) is None and fiscal_year_end(None) is None and fiscal_year_end({"fiscalYearEnd": "1332"}) is None
    text = ("Table of contents 2023 2024 2025 headquarters 2026. Our principal executive offices are located at One American Road, Dearborn, "
            "Michigan 48126. We sell vehicles. The company is headquartered in Dearborn, Michigan, with operations worldwide.")
    hits = hq_mentions(text)
    assert len(hits) == 2 and hits[0].startswith("Our principal executive offices") and "headquartered in Dearborn" in hits[1]
    assert hq_mentions(None) == [] and hq_mentions("nothing here.") == []


# ---------------------------------------------------------------- the researcher
def test_research_company_writes_series_and_sec_extras(stubbed: dict[str, Any]) -> None:
    facts = research_company(ACCOUNT, "r-v2", "full")
    by = {f.field: f for f in facts}
    s = by["company.headcount.series"]
    assert len(s.value["points"]) == 24 and s.as_of.startswith("2026-09") and s.evidence[0].source == "crustdata.company_enrich"
    assert s.evidence[0].extractor == "rule:headcount.series:v1" and "24 months" in s.rationale
    assert stubbed["cd"].enrich_calls == []  # the profile enrich already had the series: no extra Crustdata call
    assert by["company.headcount.sec_reported"].value == 169000 and by["company.headcount.sec_reported"].evidence[0].url == TENK_URL
    assert by["company.headcount.sec_reported"].evidence[0].quote.startswith("As of December 31, 2025")
    assert by["company.headcount.total"].value == 187181 and by["company.headcount.total"].agreement == "agree_within_tolerance"  # 187k vs 169k, inside 15%
    assert by["company.fiscal_year_end"].value["label"] == "December 31" and by["company.fiscal_year_end"].evidence[0].source == "sec.submissions"
    rev = by["company.revenue"]
    assert rev.value == 187267000000.0 and rev.evidence[0].url == FILING and rev.as_of == "2025-12-31"
    assert by["company.revenue.prior_year"].value == 184992000000.0 and by["company.revenue.prior_year"].as_of == "2024-12-31"
    assert by["company.net_income.prior_year"].value == 5879000000.0
    assert by["company.headcount.growth_12m"].value == 28.8  # Crustdata's own figure wins over the series-derived one
    st = by["company.sells_to"].value
    assert st["how"] == "through independent dealers" and st["where"] == "United States, Canada and Europe" and st["basis"] == "10-K Item 1 Business"
    assert "_HQPick" not in stubbed["llm"].calls  # HQ agreed and had City, State, Country: no model call
    assert store_mod.get_store().fact("r-v2", "ford.com", "company.headcount.series") is not None


def test_growth_is_computed_from_the_series_when_crustdata_has_none(stubbed: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    enr = {**ENRICH, "headcount": {k: v for k, v in HC.items() if k not in ("growth_percent", "growth_absolute")}}
    monkeypatch.setattr(company, "_enrich", lambda account: enr)
    by = {f.field: f for f in research_company(ACCOUNT, "r-g", "watch")}
    g = by["company.headcount.growth_12m"]
    assert g.value == by["company.headcount.series"].value["growth_12m_pct"]
    assert g.evidence[0].extractor == "rule:headcount.series_growth:v1" and "computed from the monthly series" in g.rationale
    assert by["company.headcount.growth_6m"].evidence[0].extractor == "rule:headcount.series_growth:v1"


def test_series_fetches_once_when_the_profile_enrich_has_no_timeseries(stubbed: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    enr = {**ENRICH, "headcount": {"total": 187181, "growth_percent": {"six_months": 17.4, "yoy": 28.8}}}
    monkeypatch.setattr(company, "_enrich", lambda account: enr)
    by = {f.field: f for f in research_company(ACCOUNT, "r-s", "watch")}
    assert stubbed["cd"].enrich_calls == [["headcount.timeseries", "headcount.by_function_timeseries"]]
    assert len(by["company.headcount.series"].value["points"]) == 24


def test_research_company_persist_false_writes_nothing(stubbed: dict[str, Any]) -> None:
    facts = research_company(ACCOUNT, "r-np", "watch", persist=False)
    assert facts and store_mod.get_store().facts("r-np") == []


def test_hq_review_normalises_a_two_part_answer(stubbed: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    enr = {**ENRICH, "locations": {"headquarters": "Dearborn, MI"}}
    sec = {**SEC, "submissions": {**SEC["submissions"], "addresses": {}}}
    monkeypatch.setattr(company, "_enrich", lambda account: enr)
    monkeypatch.setattr(company, "_sec", lambda account: sec)
    stubbed["llm"].hq = _HQPick(city="Dearborn", state="Michigan", country="United States", conflict=False,
                                rationale="LinkedIn says Dearborn, MI and the 10-K says Dearborn, Michigan.")
    by = {f.field: f for f in research_company(ACCOUNT, "r-hq", "full")}
    hq = by["company.hq"]
    assert hq.value == "Dearborn, Michigan, United States" and hq.agreement == "single"
    assert "HQ review (model, from the sources only)" in hq.rationale and "'Dearborn, MI' read as" in hq.rationale
    assert all(e.extractor == "llm:company.hq:v1" for e in hq.evidence)
    assert hq.confidence == pytest.approx(0.8, abs=0.01)  # reconcile's number for one fresh tier-2 source; the model never scores


def test_hq_review_flags_a_real_conflict_instead_of_guessing(stubbed: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    enr = {**ENRICH, "locations": {"headquarters": "Palo Alto, California, United States"}}
    monkeypatch.setattr(company, "_enrich", lambda account: enr)
    stubbed["llm"].hq = _HQPick(city="", state="", country="", conflict=True,
                                rationale="LinkedIn says Palo Alto, California; the SEC business address and the 10-K say Dearborn, Michigan.")
    by = {f.field: f for f in research_company(ACCOUNT, "r-hqc", "full")}
    hq = by["company.hq"]
    assert hq.agreement == "conflict" and hq.conflicts
    assert "left as a conflict rather than guessed" in hq.rationale and "Palo Alto" in hq.rationale
    assert hq.value in ("Palo Alto, California, United States", "Dearborn, MI")  # whichever reconcile ranked first; not invented


def test_hq_review_creates_the_fact_when_the_rules_found_nothing(stubbed: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    enr = {**ENRICH, "locations": {}}
    sec = {**SEC, "submissions": {**SEC["submissions"], "addresses": {}}}
    monkeypatch.setattr(company, "_enrich", lambda account: enr)
    monkeypatch.setattr(company, "_sec", lambda account: sec)
    stubbed["llm"].hq = _HQPick(city="Dearborn", state="Michigan", country="United States", rationale="The 10-K names One American Road, Dearborn, Michigan.")
    by = {f.field: f for f in research_company(ACCOUNT, "r-hqn", "full")}
    hq = by["company.hq"]
    assert hq.value == "Dearborn, Michigan, United States" and hq.evidence[0].source == "sec.10-K" and hq.evidence[0].tier == 1
    assert hq.evidence[0].extractor == "llm:company.hq:v1" and "principal executive offices" in (hq.evidence[0].quote or "")


def test_hq_review_skips_when_there_is_no_evidence_at_all(stubbed: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    enr = {**ENRICH, "locations": {}}
    sec = {**SEC, "submissions": {**SEC["submissions"], "addresses": {}}}
    monkeypatch.setattr(company, "_enrich", lambda account: enr)
    monkeypatch.setattr(company, "_sec", lambda account: sec)
    monkeypatch.setattr(company.edgar, "tenk_text", lambda cik: (None, None))
    by = {f.field: f for f in research_company(ACCOUNT, "r-hq0", "full")}
    assert "company.hq" not in by and "_HQPick" not in stubbed["llm"].calls


# ---------------------------------------------------------------- the card
def _fact(field: str, value: Any, conf: float = 0.9, unit: str | None = None, src: str = "crustdata.company_enrich", tier: int = 2,
          as_of: str | None = None, url: str = "https://example.com/src") -> dict[str, Any]:
    ev = [Evidence(source=src, tier=tier, url=url, observed_at="2026-09-01")]
    return Fact.make("ford.com", field, value, ev, confidence=conf, unit=unit, as_of=as_of).model_dump()


def test_card_plain_words_for_money_headcount_and_fiscal_year() -> None:
    series = headcount_series(HC)
    facts = [
        _fact("company.ownership", {"kind": "public", "ticker": "F", "exchange": "NYSE", "parent": None}, src="sec.submissions", tier=1),
        _fact("company.industry", {"primary": "Motor Vehicle Manufacturing", "sic": "3711", "sic_description": "Motor Vehicles & Passenger Car Bodies"}, src="sec.submissions", tier=1),
        _fact("company.revenue", 187267000000.0, unit="USD", src="sec.xbrl", tier=1, as_of="2025-12-31", url=FILING),
        _fact("company.revenue.prior_year", 184992000000.0, unit="USD", src="sec.xbrl", tier=1, as_of="2024-12-31", url=FILING),
        _fact("company.net_income", -8200000000.0, unit="USD", src="sec.xbrl", tier=1, as_of="2025-12-31", url=FILING),
        _fact("company.net_income.prior_year", 5879000000.0, unit="USD", src="sec.xbrl", tier=1, as_of="2024-12-31", url=FILING),
        _fact("company.fiscal_year_end", {"month": 12, "day": 31, "label": "December 31", "month_name": "December"}, src="sec.submissions", tier=1),
        _fact("company.headcount.total", 187181, unit="employees", as_of="2026-09-11"),
        _fact("company.headcount.sec_reported", 169000, unit="employees", src="sec.10-K", tier=1, as_of="2026-02-11", url=TENK_URL),
        _fact("company.headcount.growth_12m", 28.8, as_of="2026-09-11"),
        _fact("company.headcount.series", series, as_of="2026-09-11"),
        _fact("company.sells_to", {"segments": [{"name": "Ford Pro", "who": "fleets"}], "summary": "Ford sells vehicles to consumers and fleets.",
                                   "how": "through dealers", "where": "United States and Europe"}, src="sec.10-K", tier=1, url=TENK_URL),
    ]
    card = build_company_card(facts, {"domain": "ford.com", "name": "Ford Motor Company"})
    assert card["revenue"]["display"] == "$187.3B (FY2025, 10-K), up 1.2% from FY2024"
    assert card["revenue"]["prior"]["direction"] == "up" and card["revenue"]["prior"]["url"] == FILING
    assert card["net_income"]["display"] == "-$8.2B (FY2025, 10-K), swung to a loss from $5.9B in FY2024"
    assert card["fiscal_year_end"]["display"] == "December"
    assert card["industry"]["display"] == "Motor Vehicle Manufacturing (SIC 3711, Motor Vehicles & Passenger Car Bodies)"
    assert card["sells_to"]["display"] == "Ford sells vehicles to consumers and fleets. How they sell: through dealers. Where: United States and Europe."
    hc = card["headcount"]
    assert hc["total"]["display"] == "187,181" and hc["sec_reported"]["display"] == "169,000" and hc["sec_reported"]["url"] == TENK_URL
    # the series line on its own speaks from the series (14.4% over its own 12 months); the summary below prefers Crustdata's growth fact
    assert hc["series"]["value"]["points"][-1]["total"] == 187181 and hc["series"]["display"].startswith("Grew 14.4% in the last 12 months")
    assert hc["summary"].startswith("Grew 28.8% in the last 12 months (187,181 people, Sep 2026); engineering grew 10.4% (29,569, Nov 2025).")
    assert card["basis"].startswith("Public company: industry, who they sell to, revenue, net income and the reported employee count come from SEC filings")
    assert {"headcount.series", "headcount.sec_reported", "fiscal_year_end"} <= set(card["answered"])
    assert {"company.headcount.series", "company.headcount.sec_reported", "company.fiscal_year_end", "company.revenue.prior_year"} <= card_fields()
    assert any(s["url"] == FILING and "revenue" in s["fields"] for s in card["sources"])


def test_card_private_company_says_where_answers_come_from() -> None:
    facts = [_fact("company.ownership", {"kind": "private", "ticker": None, "exchange": None, "parent": None}),
             _fact("company.revenue", "50,000,000-100,000,000", unit="USD range"),
             _fact("company.headcount.total", 1200, unit="employees", as_of="2026-09-01")]
    card = build_company_card(facts, {"domain": "acme.com", "name": "Acme"})
    assert card["revenue"]["display"] == "$50.0M to $100.0M (estimate)" and card["revenue"]["prior"] is None
    assert card["fiscal_year_end"]["reason"] == "not found (no SEC filer record for a private company)"
    assert card["headcount"]["sec_reported"]["reason"] == "not found (only public companies report it in a 10-K)"
    assert card["headcount"]["summary"] is None and card["headcount"]["series"]["value"] is None
    assert card["basis"].startswith("Private company, so no SEC filings")


# ---------------------------------------------------------------- the CLI refresh keeps the other stages' facts
def test_company_refresh_merges_into_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from ara import cli
    store = store_mod.Store(tmp_path / "c.sqlite")
    monkeypatch.setattr(store_mod, "_store", store)
    monkeypatch.setattr(cli, "get_store", lambda: store)
    store.put_account(ACCOUNT)
    store.put_run(RunSummary(run_id="r-old", account_domain="ford.com", mode="full", started_at=now_iso(), finished_at=now_iso(), stage="done"))
    sumble = Fact.model_validate(_fact("company.hiring.devin_relevant_jobs", [{"title": "ai engineer"}]))
    old_hq = Fact.model_validate(_fact("company.hq", "Dearborn, MI"))
    store.put_facts("r-old", [sumble, old_hq])

    def fake_research(account: Account, run_id: str, mode: str = "full", persist: bool = True) -> list[Fact]:
        assert persist is False and run_id == "r-old"
        return [Fact.model_validate(_fact("company.hq", "Dearborn, Michigan, United States")), Fact.model_validate(_fact("company.headcount.series", headcount_series(HC)))]

    monkeypatch.setattr(company, "research_company", fake_research)
    r = CliRunner().invoke(cli.app, ["company-refresh", "ford.com"])
    assert r.exit_code == 0, r.output
    by = {f.field: f for f in store.facts("r-old")}
    assert set(by) == {"company.hiring.devin_relevant_jobs", "company.hq", "company.headcount.series"}
    assert by["company.hq"].value == "Dearborn, Michigan, United States"
    assert "company.headcount.series" in r.output and "crustdata credits 0.0" in r.output
