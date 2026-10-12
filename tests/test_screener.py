"""Signal screener (ara.screener): catalog, detectors, ranking, runs (cache, cap) and the API, with a fake Crustdata.
No network."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path


import pytest
from fastapi.testclient import TestClient

from ara.researchers.signals import verify_quote
from ara.screener import catalog, detectors, rank, runs
from ara.screener import universe as uni
from ara.screener.detectors import Budget, CreditCap, PartialResult, detect, detect_many, month_floor
from ara.screener.universe import Target
from screener_fakes import TODAY, FakeCrustdata, month, post, profile, weekly

A = Target(domain="alpha.com", name="Alpha", rank=5, industry="Software", company_id=101, cd_name="Alpha Inc")
B = Target(domain="beta.com", name="Beta", rank=50, industry="Banking", company_id=202, cd_name="Beta Bank")
C = Target(domain="gamma.com", name="Gamma", rank=900, industry="Retail", company_id=303, cd_name="Gamma Corp")
AI_TEXT = "Our engineering org is going AI-first this year. Every team now pairs with coding agents on routine tickets."


def _end() -> date:
    return TODAY


def _start(days: int) -> date:
    return TODAY - timedelta(days=days)


def fake() -> FakeCrustdata:
    people = [
        profile(1, "Ada Lead", "VP Engineering", 101, month(20), "Vice President"),
        profile(2, "Old Timer", "Director of Engineering", 101, month(400), "Director"),
        profile(3, "Bea Plat", "Director, Platform Engineering", 202, month(10), "Director", headline="Platform Engineering leader"),
        profile(4, "Pat Present", "VP Developer Experience", 303, month(500), "Vice President", headline="Developer Experience at Gamma"),
        profile(5, "Al Applied", "Head of Applied AI", 101, month(40), "Director", headline="Applied AI leader"),
        profile(6, "Sam Sales", "VP Sales", 202, month(15), "Vice President", department="Sales"),
    ]
    posts = {
        "Alpha Inc": [post(11, "Eng One", "Staff Engineer", AI_TEXT, 5), post(12, "Eng Two", "Engineer", "We are AI-native now.", 9)],
        "Beta Bank": [post(21, "Solo", "Analyst", "Thinking about AI-first banking.", 12)],
    }
    growth = {101: {"total": 20000, "1m": -1.0, "3m": -6.0, "6m": -8.0, "12m": -9.0},
              202: {"total": 50000, "1m": -4.0, "3m": 1.0, "6m": 2.0, "12m": 3.0},
              303: {"total": 400, "1m": -10.0, "3m": -20.0, "6m": -20.0, "12m": -20.0}}  # small page: size gate
    series = {202: weekly(8, 52000, 48000)}
    return FakeCrustdata(people=people, posts=posts, growth=growth, series=series)


@pytest.fixture(autouse=True)
def isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runs, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(runs, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(uni, "COMPANIES_PATH", tmp_path / "companies.json")
    monkeypatch.setattr(detectors, "_ENG", {})
    import ara.tracker.store as tstore
    monkeypatch.setattr(tstore, "TRACKER_DIR", tmp_path / "tracker")


# ---------------------------------------------------------------------------------------------- catalog
def test_signals_payload_matches_hierarchy() -> None:
    rows = catalog.signals_payload()
    assert [r["key"] for r in rows] == catalog.SIGNAL_KEYS
    h = json.loads((catalog.settings.context_dir / "signals" / "hierarchy.json").read_text())
    lifts = {r["feature"]: r["lift"] for r in h["ranked"]}
    by = {r["key"]: r for r in rows}
    assert by["new_leader_champion_role"]["label"] == "New engineering leader"
    assert by["new_leader_champion_role"]["plain"] == "A new VP, Director or C-level engineering leader started"
    assert by["new_leader_champion_role"]["lift"] == lifts["new_leader_champion_role"]
    assert by["efficiency_pressure"]["lift"] == lifts["hiring_freeze_or_cut"]
    assert by["efficiency_pressure"]["strength"] == "hypothesis"
    for r in rows:
        assert set(r) >= {"key", "label", "plain", "strength", "lift", "customers_seen", "customers_total", "lookalikes_seen",
                          "lead_days", "windows", "credits_per_company"}
        assert r["windows"] == ["7d", "30d", "90d", "180d", "365d"]
        assert r["customers_total"] == 14 and 0 <= r["customers_seen"] <= 14
        assert isinstance(r["credits_per_company"], float) and r["credits_per_company"] >= 0


def test_weights_shrink_thin_support() -> None:
    assert catalog.signal_weight("efficiency_pressure") == pytest.approx(1 + 2.0 / 6, abs=1e-3)  # lift 3.0, support 1
    assert catalog.signal_weight("new_leader_champion_role") == pytest.approx(1.46)
    assert catalog.credits_per_company("ai_native_mandate", "365d", 1) > catalog.credits_per_company("ai_native_mandate", "7d", 1)
    assert catalog.credits_per_company("efficiency_pressure", "7d") > catalog.credits_per_company("efficiency_pressure", "90d")
    with pytest.raises(ValueError):
        catalog.window_days("2w")


# ---------------------------------------------------------------------------------------------- detectors
def test_new_leader_in_window_only_engineering_leaders() -> None:
    cd = fake()
    out = detect_many("new_leader_champion_role", [A, B], _start(90), _end(), cd=cd)
    names = [h["person"]["name"] for h in out["alpha.com"]]
    assert "Ada Lead" in names and "Old Timer" not in names  # started 400 days ago: outside the window
    h = next(h for h in out["alpha.com"] if h["person"]["name"] == "Ada Lead")
    assert h["signal"] == "new_leader_champion_role" and h["status"] == "new_in_window"
    assert h["person"]["linkedin"] == "https://www.linkedin.com/in/p1" and h["person"]["started_on"] == month(20)[:10]
    assert h["url"] == h["person"]["linkedin"] and h["quote"] is None and "started as VP Engineering" in h["text"]
    assert "Sam Sales" not in [x["person"]["name"] for x in out.get("beta.com", [])]  # department filter
    assert cd.calls.count("person_search:leader:window") == 1  # one call for both companies


def test_month_precision_window() -> None:
    # a 7-day window still counts a role whose start month is the window's start month
    s = TODAY - timedelta(days=7)
    assert month_floor(s) == s.replace(day=1)
    cd = fake()
    cd.people.append(profile(9, "New This Month", "CTO", 101, month_floor(s).isoformat() + "T00:00:00", "CXO"))
    hits = detect("new_leader_champion_role", A, s, TODAY, cd=cd)
    assert "New This Month" in [h["person"]["name"] for h in hits]


def test_team_leaders_new_vs_already_present() -> None:
    cd = fake()
    # 90d: only new-in-window; Gamma's VP Developer Experience started 500 days ago -> no hit
    out = detect_many("devex_platform_org", [A, B, C], _start(90), _end(), cd=cd, present_for={"gamma.com"})
    assert set(out) == {"beta.com"} and out["beta.com"][0]["status"] == "new_in_window"
    assert out["beta.com"][0]["quote"] and verify_quote(out["beta.com"][0]["quote"], "Director, Platform Engineering | Platform Engineering leader")
    # 365d with Gamma in present_for: already present counts, marked as such
    out = detect_many("devex_platform_org", [A, B, C], _start(365), _end(), cd=cd, present_for={"gamma.com"})
    assert out["gamma.com"][0]["status"] == "already_present" and "in the role since" in out["gamma.com"][0]["text"]
    # 365d, Gamma not passed for the present check -> no present lookup
    cd2 = fake()
    out = detect_many("devex_platform_org", [C], _start(365), _end(), cd=cd2, present_for=set())
    assert out == {} and not any(c.endswith(":present") for c in cd2.calls)
    ai = detect_many("applied_ai_team", [A], _start(90), _end(), cd=fake())
    assert ai["alpha.com"][0]["person"]["name"] == "Al Applied"


def test_ai_native_counts_free_and_quotes_verbatim() -> None:
    cd = fake()
    out = detect_many("ai_native_mandate", [A, B], _start(30), _end(), cd=cd)
    assert "beta.com" not in out  # one post is below MIN_POSTS
    h = out["alpha.com"][0]
    assert h["quote"] and h["quote"] in AI_TEXT and verify_quote(h["quote"], AI_TEXT)
    assert h["meta"]["posts_in_window"] == 2 and h["person"]["name"] == "Eng One"
    assert cd.ledger.crustdata_credits == pytest.approx(0.5)  # counts free, one quote post


def test_ai_native_cap_keeps_count_only_hits() -> None:
    cd = fake()
    with pytest.raises(PartialResult) as ei:
        detect_many("ai_native_mandate", [A, B], _start(30), _end(), cd=cd, budget=Budget(cd, max_credits=0.1))
    hits = ei.value.hits["alpha.com"]
    assert hits[0]["quote"] is None and hits[0]["meta"]["posts_in_window"] == 2
    assert cd.ledger.crustdata_credits == 0


def test_efficiency_windows_and_size_gate() -> None:
    cd = fake()
    out = detect_many("efficiency_pressure", [A, B, C], _start(90), _end(), cd=cd)
    assert set(out) == {"alpha.com"}  # gamma fell 20% but a 400-person page fails the size gate
    assert out["alpha.com"][0]["meta"]["pct"] == -6.0 and "fell 6.0% over the last 3 months" in out["alpha.com"][0]["text"]
    assert "company_enrich" not in cd.calls
    cd = fake()
    out = detect_many("efficiency_pressure", [A, B], _start(30), _end(), cd=cd)
    assert cd.calls.count("company_enrich") == 1  # only beta's 1-month growth is below -3%
    assert set(out) == {"beta.com"} and out["beta.com"][0]["meta"]["pct"] < -3


def test_budget_refuses_calls_past_cap() -> None:
    cd = fake()
    with pytest.raises(CreditCap):
        detect_many("new_leader_champion_role", [A], _start(90), _end(), cd=cd, budget=Budget(cd, max_credits=1))


# ---------------------------------------------------------------------------------------------- ranking
def test_rank_breadth_recency_and_match() -> None:
    end = TODAY
    hit = lambda s, days, status="new_in_window": {"signal": s, "date": (end - timedelta(days=days)).isoformat(), "status": status}  # noqa: E731
    hits = {"new_leader_champion_role": {"alpha.com": [hit("new_leader_champion_role", 5)], "beta.com": [hit("new_leader_champion_role", 80)]},
            "ai_native_mandate": {"alpha.com": [hit("ai_native_mandate", 3)]},
            "devex_platform_org": {"gamma.com": [hit("devex_platform_org", 300, "already_present")]}}
    sigs = ["new_leader_champion_role", "ai_native_mandate", "devex_platform_org"]
    rows = rank.rank_rows([A, B, C], hits, sigs, "any", end, 90)
    assert [r["domain"] for r in rows][0] == "alpha.com"
    assert {r["domain"] for r in rows} == {"alpha.com", "beta.com", "gamma.com"}
    by = {r["domain"]: r for r in rows}
    assert by["alpha.com"]["score"] > by["beta.com"]["score"] > 0
    assert by["alpha.com"]["matched"][0]["label"] == "New engineering leader"
    assert set(by["alpha.com"]) == {"fortune_rank", "name", "domain", "industry", "score", "matched", "researched", "tracked"}
    assert set(by["alpha.com"]["matched"][0]) == {"signal", "label", "count", "latest_date", "hits"}
    # match all: only companies with every chosen signal
    rows = rank.rank_rows([A, B, C], hits, ["new_leader_champion_role", "ai_native_mandate"], "all", end, 90)
    assert [r["domain"] for r in rows] == ["alpha.com"]
    # fresher beats older for the same signal; already_present scores half
    fresh = rank.signal_points("devex_platform_org", [hit("devex_platform_org", 1)], end, 90)
    old = rank.signal_points("devex_platform_org", [hit("devex_platform_org", 89)], end, 90)
    present = rank.signal_points("devex_platform_org", [hit("devex_platform_org", 1, "already_present")], end, 90)
    assert fresh > old and present == pytest.approx(fresh / 2)


# ---------------------------------------------------------------------------------------------- runs
def _patch_universe(monkeypatch: pytest.MonkeyPatch, targets: list[Target]) -> None:
    monkeypatch.setattr(runs, "load_universe", lambda universe, rep=None, limit=None, resolve=True, cd=None: [Target(**t.to_dict()) for t in targets][:limit or None])


def test_run_execute_cache_and_estimate(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_universe(monkeypatch, [A, B, C])
    cd = fake()
    p = runs.RunParams(window="90d", rep="admin")
    est = runs.estimate(p, targets=[A, B, C])
    assert set(est) == {"companies", "credits_estimate", "cached_share", "calls"} and est["companies"] == 3 and est["cached_share"] == 0
    assert {c["signal"] for c in est["calls"]} == set(catalog.SIGNAL_KEYS)
    doc = runs.execute(runs.new_run_doc(p), cd=cd)
    assert doc["status"] == "done" and doc["progress"] == {"done": 15, "total": 15}
    assert doc["results"][0]["domain"] == "alpha.com"  # leader + applied AI + posts + efficiency
    assert doc["credits_used"] == pytest.approx(cd.ledger.crustdata_credits, abs=0.01)
    saved = runs.get_run(doc["run_id"])
    assert saved["status"] == "done" and saved["results"] == doc["results"]
    # same day, same signals and window: the result cache answers, zero calls
    calls_before = list(cd.calls)
    doc2 = runs.execute(runs.new_run_doc(p), cd=cd)
    assert cd.calls == calls_before and doc2["credits_used"] == 0 and doc2["results"] == doc["results"]
    assert runs.estimate(p, targets=[A, B, C])["cached_share"] == 1.0
    assert runs.estimate(p, targets=[A, B, C])["credits_estimate"] == 0
    listed = runs.list_runs(rep="admin")
    assert len(listed) == 2 and listed[0]["counts"]["matched"] == len(doc["results"])
    assert runs.list_runs(rep="someone-else") == []


def test_run_capped_and_match_all(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_universe(monkeypatch, [A, B, C])
    doc = runs.execute(runs.new_run_doc(runs.RunParams(max_credits=0.05)), cd=fake())
    assert doc["status"] == "capped" and doc["notes"]
    cd = fake()
    p = runs.RunParams(signals=["efficiency_pressure", "ai_native_mandate"], match="all", window="30d")
    doc = runs.execute(runs.new_run_doc(p), cd=cd)
    assert doc["status"] == "done"
    # match all: posts only counted for the company that passed efficiency first (beta), not alpha or gamma
    assert not any(c.startswith("posts:Alpha") for c in cd.calls)
    assert doc["results"] == []  # beta has only one post


def test_params_validation() -> None:
    with pytest.raises(ValueError):
        runs.RunParams(signals=["nope"]).validate()
    with pytest.raises(ValueError):
        runs.RunParams(universe="tracked").validate()  # needs a rep
    with pytest.raises(ValueError):
        runs.RunParams(window="2d").validate()


# ---------------------------------------------------------------------------------------------- API
@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    _patch_universe(monkeypatch, [A, B, C])
    cd = fake()
    monkeypatch.setattr("ara.adapters.crustdata.get_crustdata", lambda: cd)
    from ara.api import app
    return TestClient(app)


def test_api_shapes(client: TestClient) -> None:
    sig = client.get("/screener/signals").json()
    assert len(sig) == 5 and sig[0]["key"] == "new_leader_champion_role"
    body = {"signals": ["new_leader_champion_role", "ai_native_mandate"], "window": "30d", "universe": "fortune1000", "match": "any"}
    est = client.post("/screener/estimate", json=body).json()
    assert est["companies"] == 3 and [c["signal"] for c in est["calls"]] == ["new_leader_champion_role", "ai_native_mandate"]
    assert set(est["calls"][0]) >= {"signal", "what", "credits"}
    r = client.post("/screener/runs", json={**body, "max_credits": 50, "rep": "admin"}).json()
    assert set(r) == {"run_id", "status"} and r["status"] == "queued"
    doc = runs.wait(r["run_id"], timeout=20)
    assert doc["status"] == "done"
    got = client.get(f"/screener/runs/{r['run_id']}").json()
    assert set(got) >= {"run_id", "status", "progress", "params", "credits_used", "started_at", "finished_at", "error", "results"}
    assert got["results"][0]["domain"] == "alpha.com"
    hit = got["results"][0]["matched"][0]["hits"][0]
    assert set(hit) >= {"signal", "text", "date", "url", "quote", "person"}
    lst = client.get("/screener/runs", params={"rep": "admin"}).json()
    assert lst[0]["run_id"] == r["run_id"] and set(lst[0]) >= {"params", "status", "counts", "credits_used", "finished_at"}
    assert client.get("/screener/runs/nope_123").status_code == 404
    assert client.post("/screener/estimate", json={**body, "signals": ["bogus"]}).status_code == 400
    assert client.post("/screener/estimate", json={**body, "window": "2w"}).status_code == 422


def test_static_exports_present() -> None:
    root = Path(__file__).resolve().parent.parent / "web" / "public" / "data" / "screener"
    sig = json.loads((root / "signals.json").read_text())
    assert [s["key"] for s in sig] == catalog.SIGNAL_KEYS
    ex = json.loads((root / "runs" / "example.json").read_text())
    assert ex["status"] in ("done", "capped") and ex["results"]
    for r in ex["results"][:20]:
        for m in r["matched"]:
            for h in m["hits"]:
                assert h["signal"] == m["signal"] and h["text"]


