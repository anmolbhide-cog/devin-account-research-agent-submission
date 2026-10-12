"""Company tracker (ara.tracker): relevance rules, checks with a fake Crustdata, `new` across checks, and the API.
No network."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ara.screener import detectors
from ara.screener import universe as uni
from ara.tracker import relevance, store, updates
from screener_fakes import TODAY, FakeCrustdata, d, month, post, profile, weekly

START, END = TODAY - timedelta(days=30), TODAY
AI_TEXT = "Starting this quarter we are an AI-first engineering org, and every squad uses coding agents."


def cand(**kw: Any) -> dict[str, Any]:
    base = {"id": kw.pop("id", "u1"), "signal": "new_leader_champion_role", "label": "New engineering leader", "kind": "leader",
            "title": "New VP Engineering: Ada", "detail": "", "date": d(5),
            "source": {"kind": "crustdata.person", "url": "https://www.linkedin.com/in/ada", "quote": None},
            "people": [{"name": "Ada", "title": "VP Engineering", "linkedin": "https://www.linkedin.com/in/ada",
                        "started_on": d(5), "seniority": "Vice President"}],
            "meta": {"status": "new_in_window"}}
    base.update(kw)
    return base


def _reason(c: dict[str, Any]) -> str | None:
    shown, sup = relevance.evaluate([c], START, END)
    return sup[0]["reason"] if sup else None


# ---------------------------------------------------------------------------------------------- relevance
def test_leader_relevant_with_reasons() -> None:
    shown, sup = relevance.evaluate([cand()], START, END)
    assert len(shown) == 1 and sup == []
    r = shown[0]["relevance"]
    assert r["score"] >= relevance.THRESHOLD
    assert any("seniority (Vice President)" in x for x in r["reasons"]) and any("engineering" in x for x in r["reasons"])
    assert shown[0]["new"] is True


def test_suppression_rules() -> None:
    p = lambda title, lvl=None: [{"name": "X", "title": title, "linkedin": "https://www.linkedin.com/in/x", "seniority": lvl}]  # noqa: E731
    assert "not an engineering role" in _reason(cand(people=p("VP Sales", "Vice President")))
    assert "below Director" in _reason(cand(people=p("Senior Software Engineer", "Senior")))
    assert "not new" in _reason(cand(meta={"status": "already_present"}))
    assert "outside the 30-day window" in _reason(cand(date=d(200)))
    news = dict(kind="news", signal="efficiency_pressure", label="Efficiency pressure", people=[],
                source={"kind": "news", "url": "https://www.reuters.com/x", "quote": None}, meta={})
    assert "no verbatim quote" in _reason(cand(**news))
    news_denial = {**news, "source": {"kind": "news", "url": "https://www.reuters.com/x", "quote": "The company said no layoffs are planned this year."},
                   "meta": {"denial": True, "quote_verified": True}}
    assert "denial" in _reason(cand(**news_denial))
    assert "undated" in _reason(cand(**{**news, "date": None}))
    ic = dict(kind="post", signal="ai_native_mandate", label="AI-first mandate",
              source={"kind": "linkedin.post", "url": "https://www.linkedin.com/posts/1", "quote": "We are AI-first."},
              people=[{"name": "Solo", "title": "Software Engineer", "linkedin": "https://www.linkedin.com/in/solo"}],
              meta={"distinct_authors": 1, "posts_in_window": 1, "quote_verified": True})
    assert "single individual contributor" in _reason(cand(**ic))
    mkt = {**ic, "meta": {**ic["meta"], "actor_type": "company", "distinct_authors": 3}}
    assert "generic marketing" in _reason(cand(**mkt))
    webinar = {**ic, "source": {**ic["source"], "quote": "Register now for our AI-first webinar"}, "meta": {**ic["meta"], "distinct_authors": 3}}
    assert "generic marketing" in _reason(cand(**webinar))
    # a leader's AI-first post passes even alone
    lead = {**ic, "people": [{"name": "Cy", "title": "CTO", "linkedin": "https://www.linkedin.com/in/cy"}]}
    assert _reason(cand(**lead)) is None


def test_duplicates_threshold_and_corroboration() -> None:
    a = cand(id="a")
    b = cand(id="b", title="Same person again")
    weak = cand(id="w", signal="oncall_toil", label="On-call toil", kind="job", people=[], date=d(29),
                source={"kind": "crustdata.job_post", "url": "https://jobs/x", "quote": "on-call rotation"},
                meta={"quote_verified": True, "job_title": "Site Reliability Engineer"})
    shown, sup = relevance.evaluate([a, b, weak], START, END)
    assert [s["id"] for s in shown] == ["a"]
    reasons = {s["title"]: s["reason"] for s in sup}
    assert "duplicate" in reasons["Same person again"] and "below the threshold" in reasons[weak["title"]]
    # a second leader for the same signal corroborates
    c = cand(id="c", people=[{"name": "Bo", "title": "Director of Engineering", "linkedin": "https://www.linkedin.com/in/bo",
                              "seniority": "Director"}], source={"kind": "crustdata.person", "url": "https://www.linkedin.com/in/bo", "quote": None})
    shown, _ = relevance.evaluate([cand(id="a2"), c], START, END)
    assert all(any("corroborated" in x for x in s["relevance"]["reasons"]) for s in shown)
    shown, _ = relevance.evaluate([cand(id="a3")], START, END, previous_ids={"a3"})
    assert shown[0]["new"] is False


def test_jobs_fold_and_headcount_lag() -> None:
    job = lambda i, title: cand(id=f"j{i}", signal="devex_platform_org", label="Platform", kind="job", people=[], date=d(2),  # noqa: E731
                                title=f"Job post '{title}'", source={"kind": "crustdata.job_post", "url": f"https://jobs/{i}", "quote": "platform engineering"},
                                meta={"quote_verified": True, "job_title": title})
    shown, sup = relevance.evaluate([job(1, "Staff Platform Engineer"), job(2, "SRE, Developer Platform"), job(3, "Sales Intern")], START, END)
    assert len(shown) == 1 and "1 more job post" in shown[0]["detail"]
    reasons = [s["reason"] for s in sup]
    assert any("one job-post update per signal" in r for r in reasons) and any("non-engineering" in r for r in reasons)
    assert shown[0]["relevance"]["score"] >= relevance.THRESHOLD  # corroborated by the second posting
    alone, _ = relevance.evaluate([job(4, "Staff Platform Engineer")], START, END)
    assert alone == []  # one job post never clears the bar alone
    # headcount dated 40 days ago (the series lag) still counts in a 30-day window, as fresh
    hc = cand(id="h", signal="efficiency_pressure", label="Efficiency pressure", kind="headcount", people=[], date=d(40),
              source={"kind": "crustdata.headcount", "url": "https://www.linkedin.com/company/x", "quote": None}, meta={"pct": -8.0})
    shown, _ = relevance.evaluate([hc], START, END)
    assert shown and any("recency" in r for r in shown[0]["relevance"]["reasons"])
    assert "outside" in _reason({**hc, "date": d(80)})


def test_seniority_of() -> None:
    assert relevance.seniority_of("Chief Technology Officer") == "CXO"
    assert relevance.seniority_of("SVP, Platform") == "Vice President"
    assert relevance.seniority_of("Head of Developer Experience") == "Vice President"
    assert relevance.seniority_of("Sr. Director, Engineering") == "Director"
    assert relevance.seniority_of("Staff Engineer") is None
    assert relevance.seniority_of("Executive Vice President") == "Vice President"


def test_relevance_doc_in_step_with_code() -> None:
    doc = (Path(__file__).resolve().parent.parent / "context" / "tracker" / "RELEVANCE.md").read_text()
    assert relevance.RULES_VERSION in doc and f"{relevance.THRESHOLD}" in doc


# ---------------------------------------------------------------------------------------------- checks
def fake() -> FakeCrustdata:
    people = [profile(1, "Ada Lead", "VP Engineering", 101, month(10), "Vice President"),
              profile(2, "Sam Sales", "VP Sales Operations", 101, month(12), "Vice President"),
              profile(3, "Pia Platform", "Director, Platform Engineering", 101, month(400), "Director", headline="Platform Engineering")]
    posts = {"Alpha Inc": [post(11, "Eng One", "Staff Engineer", AI_TEXT, 4), post(12, "Eng Two", "Engineer", "We went AI-native on tests.", 8)]}
    jobs = {101: [{"job_details": {"title": "Senior Engineer", "url": "https://jobs.alpha.com/1"},
                   "content": {"description": "You will use GitHub Copilot and Cursor daily. Strong Python."},
                   "metadata": {"date_added": d(6)}}]}
    return FakeCrustdata(people=people, posts=posts, growth={101: {"total": 20000, "1m": -5.0, "3m": -6.0}},
                         series={101: weekly(8, 21000, 18000)}, jobs=jobs,
                         identify={"alpha.com": {"crustdata_company_id": 101, "basic_info": {"name": "Alpha Inc", "primary_domain": "alpha.com",
                                                                                              "professional_network_url": "https://www.linkedin.com/company/alpha"}}})


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeCrustdata:
    monkeypatch.setattr(store, "TRACKER_DIR", tmp_path / "tracker")
    monkeypatch.setattr(uni, "COMPANIES_PATH", tmp_path / "companies.json")
    monkeypatch.setattr(detectors, "_ENG", {})
    monkeypatch.setattr(updates, "_news_and_filings", lambda t: [{
        "id": "u_news1", "signal": "efficiency_pressure", "label": "Efficiency pressure", "kind": "news",
        "title": "News: Alpha trims staff", "detail": "News mentions layoffs.", "date": d(3),
        "source": {"kind": "news", "url": "https://www.reuters.com/alpha", "quote": "Alpha said it laid off 4% of staff in its software unit."},
        "people": [], "meta": {"keyword": "laid off", "quote_verified": True, "denial": False}}])
    cd = fake()
    monkeypatch.setattr("ara.adapters.crustdata.get_crustdata", lambda: cd)
    return cd


def test_track_and_check(env: FakeCrustdata) -> None:
    row = updates.track_company("admin", "https://www.alpha.com/")
    assert row["domain"] == "alpha.com" and row["crustdata_company_id"] == 101 and row["cd_name"] == "Alpha Inc"
    doc = updates.check_company("admin", "alpha.com", window="30d", cd=env)
    assert set(doc) >= {"domain", "name", "window", "checked_at", "updates", "suppressed", "rules_version"}
    sigs = {u["signal"] for u in doc["updates"]}
    assert {"new_leader_champion_role", "ai_native_mandate", "efficiency_pressure"} <= sigs
    # one job post asking for Copilot is a weak class on its own: listed as below the threshold, not shown
    job = next(s for s in doc["suppressed"] if s["signal"] == "ai_tooling_in_jobs")
    assert "below the threshold" in job["reason"]
    for u in doc["updates"]:
        assert set(u) == {"id", "signal", "label", "title", "detail", "date", "source", "people", "relevance", "new"}
        assert u["relevance"]["score"] >= relevance.THRESHOLD and u["new"] is True
        assert set(u["source"]) == {"kind", "url", "quote"}
        if u["source"]["kind"] in ("linkedin.post", "crustdata.job_post"):
            assert u["source"]["quote"]
    sup = {s["title"]: s["reason"] for s in doc["suppressed"]}
    assert any("not an engineering role" in r for r in sup.values())  # the sales VP
    post_u = next(u for u in doc["updates"] if u["signal"] == "ai_native_mandate")
    assert post_u["source"]["quote"] in AI_TEXT or post_u["source"]["quote"] in "We went AI-native on tests."
    assert doc["credits_used"] <= updates.TRACK_MAX_CREDITS
    # second check: same updates, none new
    doc2 = updates.check_company("admin", "alpha.com", window="30d", cd=env)
    assert doc2["updates"] and not any(u["new"] for u in doc2["updates"])
    rows = updates.companies_payload("admin")
    assert rows[0]["domain"] == "alpha.com" and rows[0]["new_updates"] == 0 and rows[0]["top_update"]["title"]
    assert set(rows[0]) == {"domain", "name", "tracked_at", "last_checked", "new_updates", "top_update"}


def test_store_validation(env: FakeCrustdata) -> None:
    with pytest.raises(ValueError):
        store.check_rep("../etc")
    with pytest.raises(ValueError):
        store.clean_domain("not a domain")
    assert store.remove_tracked("admin", "nothing.com") is False


def test_api(env: FakeCrustdata) -> None:
    from ara.api import app
    c = TestClient(app)
    r = c.post("/tracker/companies", params={"rep": "admin"}, json={"domain": "alpha.com", "name": "Alpha"})
    assert r.status_code == 200 and r.json()["domain"] == "alpha.com"
    lst = c.get("/tracker/companies", params={"rep": "admin"}).json()
    assert lst[0]["domain"] == "alpha.com" and lst[0]["last_checked"] is None and lst[0]["top_update"] is None
    up = c.get("/tracker/companies/alpha.com/updates", params={"rep": "admin", "window": "30d"}).json()
    assert up["window"] == "30d" and up["updates"] and up["rules_version"] == relevance.RULES_VERSION
    again = c.post("/tracker/companies/alpha.com/check", params={"rep": "admin"}).json()
    assert not any(u["new"] for u in again["updates"])
    assert c.get("/tracker/companies/zzz.com/updates", params={"rep": "admin"}).status_code == 404
    assert c.get("/tracker/companies", params={"rep": "Bad Rep"}).status_code == 400
    s = c.post("/tracker/check-all").json()
    assert s["status"] in ("running", "done")
    import time
    for _ in range(200):  # let the background thread finish while the fakes are still patched in
        st = c.get("/tracker/check-all").json()
        if st["status"] != "running":
            break
        time.sleep(0.05)
    assert st["status"] == "done" and st["summary"]["checked"] == 1
    assert c.delete("/tracker/companies/alpha.com", params={"rep": "admin"}).json()["removed"] is True
    assert c.delete("/tracker/companies/alpha.com", params={"rep": "admin"}).status_code == 404


def test_static_tracker_exports() -> None:
    root = Path(__file__).resolve().parent.parent / "web" / "public" / "data" / "tracker"
    import json
    comps = json.loads((root / "companies" / "anmol.json").read_text())
    assert {c["domain"] for c in comps} >= {"intuit.com", "crowncastle.com", "crowdstrike.com"}
    for c in comps:
        doc = json.loads((root / "updates" / "anmol" / f"{c['domain']}.json").read_text())
        assert doc["domain"] == c["domain"] and "suppressed" in doc
