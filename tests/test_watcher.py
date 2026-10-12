"""Efficiency pressure watcher (ara.watcher): universe, scoring, stage 1/2 with mocked Crustdata, web and EDGAR,
persistence, the API and the CLI dry run. No network."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import ara.facts.store as store_mod
from ara.adapters.cache import ResponseCache
from ara.adapters.web import WebPage, WebResult
from ara.schemas import RunSummary, now_iso
from ara.watcher import pipeline, scoring
from ara.watcher import store as wstore
from ara.watcher.universe import UNIVERSE_PATH, Company, load_universe

TODAY = date.today()


def _d(days_ago: int) -> str:
    return (TODAY - timedelta(days=days_ago)).isoformat()


# ---------------------------------------------------------------------------------------------- fakes
class FakeLedger:
    def __init__(self) -> None:
        self.crustdata_credits = 0.0
        self.cache_hits = 0


class FakeCrustdata:
    """Identify -> search by id -> enrich, with per-call credits like the real endpoints."""

    def __init__(self, companies: dict[str, dict[str, Any]], identify_extra: dict[str, list[dict]] | None = None,
                 domain_search: dict[str, list[dict]] | None = None):
        self.companies = companies  # domain -> {id, total, g3, g6, g12, ts, func}
        self.identify_extra = identify_extra or {}
        self.domain_search = domain_search or {}
        self.ledger = FakeLedger()
        self.calls: list[str] = []

    def _row(self, dom: str) -> dict[str, Any]:
        c = self.companies[dom]
        return {"crustdata_company_id": c["id"],
                "basic_info": {"name": dom.split(".")[0].title(), "primary_domain": dom,
                               "professional_network_url": f"https://www.linkedin.com/company/{dom.split('.')[0]}"},
                "headcount": {"total": c["total"], "growth_percent": {"3m": c.get("g3"), "6m": c.get("g6"), "12m": c.get("g12")}},
                "metadata": {"growth_calculation_date": _d(5)}}

    def identify_by(self, kind: str, values: list[str]) -> list[dict]:
        self.calls.append("identify")
        out = []
        for v in values:
            matches = list(self.identify_extra.get(v, []))
            if v in self.companies:
                matches.append({"confidence_score": 1.0, "company_data": {"crustdata_company_id": self.companies[v]["id"],
                                                                           "basic_info": {"primary_domain": v}}})
            out.append({"matched_on": v, "matches": matches})
        return out

    def company_search(self, filters: dict, fields: list[str] | None = None, limit: int = 25, sorts: list[dict] | None = None) -> dict:
        self.calls.append("search:" + filters["field"])
        if filters["field"] == "crustdata_company_id":
            by_id = {c["id"]: d for d, c in self.companies.items()}
            rows = [self._row(by_id[i]) for i in filters["value"] if i in by_id]
        else:
            rows = [r for d in filters["value"] for r in self.domain_search.get(d, [])]
        self.ledger.crustdata_credits += 0.03 * len(rows)
        return {"companies": rows[:limit]}

    def company_enrich(self, company_id: int, fields: list[str] | None = None) -> dict | None:
        self.calls.append("enrich")
        self.ledger.crustdata_credits += 2
        c = next(c for c in self.companies.values() if c["id"] == company_id)
        return {"headcount": {"timeseries": c.get("ts", []), "by_function_timeseries": {"CURRENT_FUNCTION": c.get("func", {})}}}


def _series(start_days_ago: int, end_days_ago: int, a: float, b: float, step: int = 30) -> list[dict]:
    pts, n = [], max(1, (start_days_ago - end_days_ago) // step)
    for k in range(n + 1):
        days = start_days_ago - k * step
        pts.append({"date": _d(days), "employee_count": round(a + (b - a) * k / n)})
    return pts


@pytest.fixture()
def no_external(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Web search/fetch and EDGAR return canned data; the model writer is unavailable (templates)."""
    state: dict[str, Any] = {"results": [], "pages": [], "edgar_hits": {}, "edgar_text": "", "cik": "0000000001"}
    import ara.researchers.signals as signals_mod
    from ara.adapters import edgar, web
    monkeypatch.setattr(web, "search", lambda q, **kw: list(state["results"]))
    monkeypatch.setattr(web, "fetch", lambda urls: [p for p in state["pages"] if p.url in urls])
    monkeypatch.setattr(edgar, "cik_for", lambda name, ticker=None: state["cik"])
    monkeypatch.setattr(edgar, "fulltext", lambda q, cik, forms=None, start=None, end=None: state["edgar_hits"].get(q.strip('"'), []))
    monkeypatch.setattr(signals_mod, "_edgar_fetch_text", lambda url: state["edgar_text"])

    def no_llm() -> Any:
        raise RuntimeError("no model in tests")
    monkeypatch.setattr("ara.llm.get_llm", no_llm)
    return state


# ---------------------------------------------------------------------------------------------- universe
def test_universe_is_the_fortune_list_with_clean_domains() -> None:
    rows = load_universe()
    assert len(rows) >= 990
    assert rows[0].rank == 1 and rows[0].domain == "walmart.com"
    assert [r.rank for r in rows] == sorted(r.rank for r in rows)
    assert len({r.domain for r in rows}) == len(rows)
    bad = [r.domain for r in rows if r.domain.split(".")[0] in ("investor", "investors", "ir", "stock", "corporate", "about", "corp")]
    assert bad == []
    assert next(r for r in rows if r.name == "Alphabet").domain == "google.com"
    assert len(load_universe(limit=10)) == 10
    assert UNIVERSE_PATH.with_name("README.md").read_text().count("fortune1000_2024.csv") >= 1


# ---------------------------------------------------------------------------------------------- scoring
def test_score_components_and_tiers() -> None:
    s, parts = scoring.score({"now": 20000, "d180_pct": -8.0, "eng_now": 3000, "eng_d180_pct": -10.0}, [], eng_as_of=_d(30))
    assert parts["headcount"] == 40 and parts["engineering"] == 25 and s == 65 and scoring.tier(s) == "hot"
    # stale engineering series is halved; growth scores nothing
    s2, parts2 = scoring.score({"now": 20000, "d180_pct": 2.0, "eng_now": 3000, "eng_d180_pct": -10.0}, [], eng_as_of=_d(300))
    assert parts2 == {"headcount": 0.0, "engineering": 12.5, "news": 0.0, "filing": 0.0} and scoring.tier(s2) == "watch"
    ev = [{"kind": "news", "quote": "q", "url": "u", "date": _d(10)}, {"kind": "news", "quote": "q", "url": "u2", "date": _d(120)},
          {"kind": "news", "quote": None, "url": "u3", "date": _d(5)},  # unquoted: ignored
          {"kind": "news", "quote": "q", "url": "u4", "date": _d(400)},  # outside the window: ignored
          {"kind": "filing", "quote": "q", "url": "f", "date": _d(60)}]
    s3, parts3 = scoring.score({"now": 50000, "d180_pct": -3.0, "eng_now": None, "eng_d180_pct": None}, ev)
    assert parts3["news"] == 20 and parts3["filing"] == 11 and parts3["headcount"] == 15 and s3 == 46
    assert scoring.tier(s3) == "warm"


def test_score_size_gate() -> None:
    # "2 -> 1 engineers" on a 20-person page (a mismatched page for a Fortune 1000 company) is not pressure
    s, parts = scoring.score({"now": 20, "d180_pct": -4.8, "eng_now": 1, "eng_d180_pct": -50.0}, [], eng_as_of=_d(30))
    assert parts["engineering"] < 1 and s < 5 and scoring.tier(s) == "watch"
    # a 75-engineer team counts half; quoted news is never gated
    ev = [{"kind": "news", "quote": "q", "url": "u", "date": _d(10)}]
    s2, parts2 = scoring.score({"now": 900, "d180_pct": -8.0, "eng_now": 75, "eng_d180_pct": None}, ev)
    assert parts2["headcount"] == 20 and parts2["news"] == 12 and s2 == 32
    # no size at all: the headcount move is not believed
    assert scoring.size_factor({"d180_pct": -8.0}) == 0.0
    assert scoring.pressure(-5.0, -2.0) > scoring.pressure(-5.0, 1.0) > scoring.pressure(1.0, -9.0)


def test_series_change_uses_point_closest_to_180_days() -> None:
    ts = _series(400, 10, 1000, 800)
    _then, now, pct, a, b = pipeline._series_change(ts)
    assert now == 800 and b == _d(10)
    assert abs((date.fromisoformat(b) - date.fromisoformat(a)).days - 180) <= 30
    assert pct is not None and pct < 0
    assert pipeline._series_change(ts[-2:]) is None  # a month of history is not a 180-day trend


# ---------------------------------------------------------------------------------------------- stage 1
def test_stage1_identify_then_search_by_id_with_domain_fallback() -> None:
    cd = FakeCrustdata(
        {"acme.com": {"id": 1, "total": 9000, "g3": -2.0, "g6": -6.0, "g12": -9.0},
         "globex.com": {"id": 2, "total": 50000, "g3": 1.0, "g6": 3.0}},
        # identify also returns a subsidiary on another domain; the own-domain match must win
        identify_extra={"acme.com": [{"confidence_score": 1.0, "company_data": {"crustdata_company_id": 99,
                                                                                 "basic_info": {"primary_domain": "acmecloud.com"}}}]},
        domain_search={"initech.com": [
            {"crustdata_company_id": 7, "basic_info": {"primary_domain": "initech.com"}, "headcount": {"total": 40, "growth_percent": {"6m": 0}}},
            {"crustdata_company_id": 8, "basic_info": {"primary_domain": "initech.com"}, "headcount": {"total": 4000, "growth_percent": {"6m": -4.0}}}]})
    unis = [Company(1, "Acme Corp", "acme.com", "Widgets"), Company(2, "Globex", "globex.com", "Energy"),
            Company(3, "Initech", "initech.com", "Software"), Company(4, "Nobody", "nobody.com", "None")]
    st = pipeline.stage1(unis, cd)
    assert st["acme.com"].company_id == 1 and st["acme.com"].d180_pct == -6.0 and st["acme.com"].now == 9000
    assert st["acme.com"].then == round(9000 / 0.94)
    assert st["initech.com"].company_id == 8  # largest company on the shared domain
    assert st["nobody.com"].company_id is None and st["nobody.com"].evidence == []
    hc = st["acme.com"].evidence[0]
    assert hc["kind"] == "headcount" and "-6.0%" in hc["text"] and hc["url"].startswith("https://www.linkedin.com/company/")
    assert cd.ledger.crustdata_credits == pytest.approx(0.03 * 2 + 0.03 * 2)
    assert "enrich" not in cd.calls


def test_stage1_replays_from_cache_with_no_key(tmp_path: Path) -> None:
    """The real client: every call goes through the response cache, so a cached refresh needs no network or key."""
    from ara.adapters.crustdata import Crustdata, in_
    cd = Crustdata(api_key="")
    cd.api_key = None
    cd.cache = ResponseCache(tmp_path)
    cd.cache.put("crustdata.company.identify", {"domains": ["acme.com"]},
                 [{"matched_on": "acme.com", "matches": [{"confidence_score": 1, "company_data": {"crustdata_company_id": 5,
                                                                                                    "basic_info": {"primary_domain": "acme.com"}}}]}])
    cd.cache.put("crustdata.company.search", {"filters": in_("crustdata_company_id", [5]), "limit": 1, "fields": pipeline.STAGE1_FIELDS},
                 {"companies": [{"crustdata_company_id": 5, "basic_info": {"primary_domain": "acme.com"},
                                 "headcount": {"total": 100, "growth_percent": {"6m": -10.0}}}]})
    st = pipeline.stage1([Company(1, "Acme", "acme.com", "x")], cd)
    assert st["acme.com"].d180_pct == -10.0 and cd.ledger.crustdata_credits == 0 and cd.ledger.cache_hits == 2


# ---------------------------------------------------------------------------------------------- stage 2
NEWS_TEXT = ("* [Home](https://news.example) * Acme layoffs\n"
             "Acme Corp said on Tuesday it will cut 1,200 jobs and impose a hiring freeze across its engineering division "
             "as it pursues cost discipline. Analysts expected more.")


def _acme_cd() -> FakeCrustdata:
    return FakeCrustdata({"acme.com": {"id": 1, "total": 9000, "g3": -2.0, "g6": -6.0,
                                       "ts": _series(400, 7, 10000, 9000),
                                       "func": {"Engineering": _series(400, 40, 1000, 850), "Information Technology": _series(400, 40, 200, 150),
                                                "Sales": _series(400, 40, 500, 600)}}})


def test_stage2_news_quote_is_verified_and_prose_not_nav(no_external: dict[str, Any]) -> None:
    url = "https://news.example/2026/acme-cuts"
    no_external["results"] = [
        WebResult(url=url, title="Acme to cut jobs, freeze hiring", snippet="Acme layoffs", published_at=_d(12), source="parallel"),
        WebResult(url="https://www.tiktok.com/discover/acme-layoffs", title="Acme layoffs", snippet="", published_at=_d(3), source="parallel"),
        WebResult(url="https://news.example/old", title="Acme layoffs of old", snippet="", published_at=_d(500), source="parallel"),
        WebResult(url="https://news.example/undated", title="Acme layoffs undated", snippet="", published_at=None, source="parallel"),
    ]
    no_external["pages"] = [WebPage(url=u, title="", text=NEWS_TEXT, fetched_at=now_iso())
                            for u in (url, "https://news.example/old", "https://news.example/undated")]
    cd = _acme_cd()
    sc = pipeline._taxonomy_class()
    st = pipeline.stage1([Company(1, "Acme Corp", "acme.com", "Widgets")], cd)["acme.com"]
    pipeline.stage2_company(st, sc, cd)
    news = [e for e in st.evidence if e["kind"] == "news"]
    assert len(news) == 1, news  # tiktok skipped, the 500-day-old item and the undated item dropped (only 2 fetched)
    q = news[0]["quote"]
    assert q.startswith("Acme Corp said on Tuesday") and "](" not in q
    from ara.researchers.signals import verify_quote
    assert verify_quote(q, NEWS_TEXT) and news[0]["url"] == url and news[0]["date"] == _d(12)
    # enrich replaced the headcount numbers with the timeseries, and engineering = Engineering + IT
    assert st.now == 9000 and st.d180_pct is not None and st.d180_pct < 0
    assert st.eng_now == 1000 and st.eng_d180_pct is not None and st.eng_d180_pct < 0
    assert sum(1 for e in st.evidence if e["kind"] == "headcount") == 2
    assert cd.calls.count("enrich") == 1


def test_stage2_filing_skips_contract_exhibits(no_external: dict[str, Any]) -> None:
    no_external["edgar_hits"] = {"reduction in force": [
        {"url": "https://www.sec.gov/Archives/edgar/data/1/0001/ex10-5.htm", "form": "10-Q", "file_date": _d(30)},
        {"url": "https://www.sec.gov/Archives/edgar/data/1/0002/acme-8k.htm", "form": "8-K", "file_date": _d(20)}]}
    no_external["edgar_text"] = ("Item 2.05. On September 1, Acme Corp approved a reduction in force affecting approximately "
                                 "8% of its global workforce to reduce operating costs. Other items follow.")
    cd = _acme_cd()
    st = pipeline.stage1([Company(1, "Acme Corp", "acme.com", "Widgets")], cd)["acme.com"]
    pipeline.stage2_company(st, pipeline._taxonomy_class(), cd)
    filings = [e for e in st.evidence if e["kind"] == "filing"]
    assert len(filings) == 1 and filings[0]["url"].endswith("acme-8k.htm") and filings[0]["date"] == _d(20)
    assert "reduction in force" in filings[0]["quote"]


def test_writer_rejects_invented_numbers(monkeypatch: pytest.MonkeyPatch) -> None:
    st = pipeline.CompanyState(company=Company(1, "Acme Corp", "acme.com", "Widgets"), d180_pct=-6.0, stage2=True)
    st.evidence = [{"kind": "headcount", "text": "Total headcount 10,000 -> 9,400 (-6.0%)", "quote": None, "url": None, "date": _d(5)}]

    class FakeLLM:
        def structured(self, schema: Any, user: str, system: str = "", **kw: Any) -> Any:
            assert "<data" in user  # evidence goes in as data
            return schema(why_now="Acme cut 4,000 jobs last week.", devin_angle="Devin helps Acme hold output on flat headcount.")
    monkeypatch.setattr("ara.llm.get_llm", lambda: FakeLLM())
    why, angle = pipeline.write_text(st, "warm", "use case")
    assert "4,000" not in why and why.startswith("Acme: headcount fell 6.0%")  # invented number -> template
    assert angle == "Devin helps Acme hold output on flat headcount."
    assert pipeline._grounded("Headcount fell 6.0% to 9,400.", "10,000 -> 9,400 (-6.0%)", [])
    assert not pipeline._grounded("A seamless fix.", "", ["seamless"])


# ---------------------------------------------------------------------------------------------- refresh + store
def test_refresh_end_to_end_and_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_external: dict[str, Any]) -> None:
    cd = FakeCrustdata({"a.com": {"id": 1, "total": 1000, "g3": -3, "g6": -9.0, "ts": _series(300, 5, 1100, 1000)},
                        "b.com": {"id": 2, "total": 1000, "g3": 0, "g6": 2.0},
                        "c.com": {"id": 3, "total": 1000, "g3": -1, "g6": -4.0}})
    monkeypatch.setattr("ara.adapters.crustdata.get_crustdata", lambda: cd)
    monkeypatch.setattr(pipeline, "load_universe", lambda limit=None: [Company(1, "Alpha", "a.com", "x"), Company(2, "Beta", "b.com", "y"),
                                                                      Company(3, "Gamma", "c.com", "z")][:limit])
    doc = pipeline.refresh(top_k=2, write=False)
    by = {c["domain"]: c for c in doc["companies"]}
    assert doc["universe"] == "fortune1000" and doc["count"] == 3
    assert by["a.com"]["_detail"]["stage2"] and by["c.com"]["_detail"]["stage2"] and not by["b.com"]["_detail"]["stage2"]
    assert doc["credits_used"] == pytest.approx(0.09 + 4.0)
    assert doc["companies"][0]["domain"] == "a.com" and by["a.com"]["score"] > by["c.com"]["score"] > by["b.com"]["score"] == 0
    assert by["b.com"]["why_now"].startswith("No efficiency pressure signal")
    # budget: only stage 1 fits
    monkeypatch.setenv("ARA_WATCH_CREDIT_BUDGET", "5")
    cd2 = FakeCrustdata(cd.companies)
    monkeypatch.setattr("ara.adapters.crustdata.get_crustdata", lambda: cd2)
    doc2 = pipeline.refresh(top_k=3, write=False)
    assert doc2["run"]["budget_stopped"] and doc2["run"]["stage2"] == 0
    # persistence: latest + dated snapshot
    p = wstore.save_latest(doc, tmp_path / "latest.json")
    assert json.loads(p.read_text())["count"] == 3
    assert (tmp_path / "snapshots" / f"{doc['refreshed_at'][:10]}.json").exists()


def test_plan_refresh_spends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> Any:
        raise AssertionError("dry run must not build a Crustdata client")
    monkeypatch.setattr("ara.adapters.crustdata.get_crustdata", boom)
    plan = pipeline.plan_refresh()
    assert plan["companies"] >= 990 and plan["stage2_companies"] == 100
    assert 200 <= plan["est_credits"] <= 1200
    small = pipeline.plan_refresh(limit=10)
    assert small["companies"] == 10 and small["stage2_companies"] == 10


# ---------------------------------------------------------------------------------------------- API + CLI
SAMPLE_DOC = {
    "refreshed_at": "2026-10-10T00:00:00+00:00", "universe": "fortune1000", "count": 3, "credits_used": 20.7,
    "companies": [
        {"fortune_rank": 5, "name": "Hot Co", "domain": "hot.com", "industry": "x", "score": 70, "tier": "hot",
         "headcount": {"now": 900, "d180_pct": -9.0, "eng_now": 100, "eng_d180_pct": -12.0},
         "evidence": [{"kind": "news", "text": "News: cuts", "quote": "Hot Co will cut jobs", "url": "https://n", "date": _d(3), "keyword": "x"}],
         "why_now": "w", "devin_angle": "a", "researched": False, "_detail": {"secret": 1}},
        {"fortune_rank": 2, "name": "Warm Co", "domain": "ford.com", "industry": "x", "score": 40, "tier": "warm",
         "headcount": {"now": None, "d180_pct": None, "eng_now": None, "eng_d180_pct": None}, "evidence": [],
         "why_now": "w", "devin_angle": "a", "researched": False},
        {"fortune_rank": 1, "name": "Calm Co", "domain": "calm.com", "industry": "x", "score": 0, "tier": "watch",
         "headcount": {"now": 10, "d180_pct": 1.0, "eng_now": None, "eng_d180_pct": None}, "evidence": [],
         "why_now": "w", "devin_angle": "a", "researched": False},
    ],
    "run": {"tiers": {"hot": 1}},
}


@pytest.fixture()
def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "test.sqlite"))
    latest = tmp_path / "latest.json"
    latest.write_text(json.dumps(SAMPLE_DOC))
    monkeypatch.setattr(wstore, "LATEST_PATH", latest)
    from ara.api import app
    return TestClient(app)


def test_get_watchlist_exact_shape(api_client: TestClient) -> None:
    store_mod.get_store().put_run(RunSummary(run_id="r1", account_domain="ford.com", mode="full", started_at=now_iso(), stage="done"))
    body = api_client.get("/watchlist").json()
    assert set(body) == {"refreshed_at", "universe", "count", "credits_used", "companies"}
    assert body["count"] == 3 and body["universe"] == "fortune1000" and body["credits_used"] == 20.7
    c = body["companies"][0]
    assert set(c) == {"fortune_rank", "name", "domain", "industry", "score", "tier", "headcount", "evidence", "why_now",
                      "devin_angle", "researched"}
    assert set(c["headcount"]) == {"now", "d180_pct", "eng_now", "eng_d180_pct"}
    assert set(c["evidence"][0]) == {"kind", "text", "quote", "url", "date"}
    assert [x["score"] for x in body["companies"]] == [70, 40, 0]
    assert {x["domain"]: x["researched"] for x in body["companies"]} == {"hot.com": False, "ford.com": True, "calm.com": False}
    assert body["companies"][1]["headcount"]["d180_pct"] is None
    warm = api_client.get("/watchlist", params={"tier": "warm"}).json()
    assert [x["domain"] for x in warm["companies"]] == ["ford.com"] and warm["count"] == 1
    assert api_client.get("/watchlist", params={"limit": 1}).json()["count"] == 1
    assert api_client.get("/watchlist", params={"tier": "cold"}).status_code == 422


def test_get_watchlist_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wstore, "LATEST_PATH", tmp_path / "none.json")
    body = wstore.watchlist_payload()
    assert body == {"refreshed_at": None, "universe": "fortune1000", "count": 0, "credits_used": 0, "companies": []}


def test_post_refresh_dry_run_and_background(api_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> Any:
        raise AssertionError("dry run must not call Crustdata")
    monkeypatch.setattr("ara.adapters.crustdata.get_crustdata", boom)
    r = api_client.post("/watchlist/refresh", json={"limit": 10, "dry_run": True}).json()
    assert r["status"] == "dry_run" and r["plan"]["companies"] == 10
    import threading

    from ara.watcher import routes
    done = threading.Event()

    def fake_refresh(limit: int | None = None, progress: Any = None, **kw: Any) -> dict[str, Any]:
        done.set()
        return {"credits_used": 1.5, "count": limit, "refreshed_at": "t"}
    monkeypatch.setattr(pipeline, "refresh", fake_refresh)
    routes.refresh_state.clear()
    routes.refresh_state["status"] = "idle"
    r2 = api_client.post("/watchlist/refresh", json={"limit": 3}).json()
    assert r2["status"] == "running" and r2["limit"] == 3
    assert done.wait(5)
    for _ in range(50):
        if routes.refresh_state.get("status") == "done":
            break
        threading.Event().wait(0.05)
    assert api_client.get("/watchlist/status").json()["status"] == "done"


def test_cli_dry_run_and_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from ara.cli import app
    monkeypatch.setattr("ara.adapters.crustdata.get_crustdata", lambda: (_ for _ in ()).throw(AssertionError("no spend")))
    res = CliRunner().invoke(app, ["watch", "refresh", "--dry-run", "--limit", "10"])
    assert res.exit_code == 0, res.output
    assert "Nothing was spent" in " ".join(res.output.split())
    latest = tmp_path / "latest.json"
    latest.write_text(json.dumps(SAMPLE_DOC))
    monkeypatch.setattr(wstore, "LATEST_PATH", latest)
    res2 = CliRunner().invoke(app, ["watch", "list", "--json", "--tier", "hot"])
    assert res2.exit_code == 0 and '"Hot Co"' in res2.output


def test_static_export_writes_watchlist_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ara.export_static import export_watchlist
    latest = tmp_path / "latest.json"
    latest.write_text(json.dumps(SAMPLE_DOC))
    monkeypatch.setattr(wstore, "LATEST_PATH", latest)
    out = tmp_path / "data"
    assert "watchlist.json" in export_watchlist(out)
    body = json.loads((out / "watchlist.json").read_text())
    assert body["count"] == 3 and "_detail" not in body["companies"][0]
    monkeypatch.setattr(wstore, "LATEST_PATH", tmp_path / "missing.json")
    assert export_watchlist(tmp_path / "data2") == {}


def test_denials_are_not_evidence() -> None:
    from ara.watcher.pipeline import best_quote, denies
    assert denies("Google has not announced a single 2026 layoff number for its engineering teams", "layoff")
    assert denies("The company said layoffs are not planned for the engineering organization this year", "layoffs")
    assert not denies("Intuit announced layoffs affecting about 1,800 employees across engineering and product", "layoffs")
    text = ("Acme has not announced a single layoff for its engineering teams this year at all. "
            "Separately, Acme confirmed a hiring freeze across engineering through the end of the fiscal year.")
    q = best_quote(text, ["layoff", "hiring freeze"], "Acme")
    assert q and q[1] == "hiring freeze"


def test_past_tense_after_keyword_is_still_evidence() -> None:
    from ara.watcher.pipeline import denies
    assert not denies("Specific locations impacted by the Synopsys layoffs were not fully disclosed in the initial filing", "layoffs")
