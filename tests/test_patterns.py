"""Deal patterns (ara.signals.patterns, pattern_screen, routes): synthetic dossiers where the right pattern is known,
the match rule, the post cap, the API, and a screen over a fake Crustdata. No network."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ara.signals import pattern_screen as S
from ara.signals import patterns as P
from ara.signals.routes import match_events

CONV = date(2026, 3, 1)


def _ev(cls: str, source: str, days_before: int, title: str = "", url: str | None = "https://example.com/e", reactions: int = 0) -> dict[str, Any]:
    d = (CONV - timedelta(days=days_before)).isoformat()
    return {"id": f"{cls}-{days_before}", "slug": "x", "cls": cls, "source": source, "date": d, "title": title or f"{source} {cls}",
            "quote": None, "url": url, "tier": 1, "days_before_conversion": days_before, "meta": {"reactions": reactions} if source == "posts" else {}}


def _dossier(slug: str, events: list[dict[str, Any]], is_customer: bool = True, paired_with: str | None = None) -> dict[str, Any]:
    d = {"slug": slug, "name": slug.title(), "domain": f"{slug}.com", "industry": "software", "industry_crustdata": "Software Development",
         "employee_range": "1001-5000", "company_id": 1000 + abs(hash(slug)) % 1000, "conversion_date": CONV.isoformat(),
         "window_start": (CONV - timedelta(days=365)).isoformat(), "events": events, "errors": [], "credits": 0.0}
    if not is_customer:
        d.update(is_customer=False, paired_with=paired_with, devin_mentions=[])
    return d


@pytest.fixture()
def universe(tmp_path: Path) -> tuple[Path, Path, Path]:
    """6 customers that all show 'new engineering leader, then an AI-first post within 90 days' (plus noise), and 6
    matched controls that show at most one half of it. Two customers also carry a modernization post."""
    cust, ctrl = tmp_path / "customers", tmp_path / "controls"
    cust.mkdir()
    ctrl.mkdir()
    for i in range(6):
        evs = [_ev("new_leader_champion_role", "hires", 150 - i * 5, "Ada Lead: VP Engineering", "https://linkedin.com/in/ada"),
               _ev("ai_native_mandate", "posts", 100 - i * 5, "employee post by Bo (CTO)", "https://linkedin.com/posts/bo", reactions=50),
               _ev("headcount_flat", "headcount", 0, "Headcount 100 -> 101", None),
               _ev("devin_mention", "devin_mention", 10, "Bo mentions Devin"),  # never a feature
               _ev("customer_why_quote", "case_study", 0, "why")]
        if i < 2:
            evs.append(_ev("modernization_program", "posts", 120, "employee post by Cy (Eng)", reactions=5))
        if i == 5:
            evs.append(_ev("ai_native_mandate", "posts", 300, "old post", reactions=999))  # outside the 180-day window
        (cust / f"c{i}.json").write_text(json.dumps(_dossier(f"c{i}", evs)))
    for i in range(6):
        evs = []
        if i % 2 == 0:
            evs.append(_ev("new_leader_champion_role", "hires", 140, "Dee: Director of Engineering"))
        if i == 1:
            evs.append(_ev("ai_native_mandate", "posts", 90, "employee post by Ed", reactions=3))
        if i == 3:  # both halves, but the post comes BEFORE the leader: the ordered pattern must not fire
            evs += [_ev("ai_native_mandate", "posts", 170, "employee post by Flo", reactions=3), _ev("new_leader_champion_role", "hires", 60, "Gus: VP Eng")]
        (ctrl / f"k{i}.json").write_text(json.dumps(_dossier(f"k{i}", evs, is_customer=False, paired_with=f"c{i}")))
    # a control that mentioned Devin before the date is a possible customer and must be excluded
    (ctrl / "k9.json").write_text(json.dumps(_dossier("k9", [_ev("devin_mention", "devin_mention", 30, "We rolled out Devin")], is_customer=False, paired_with="c0")))
    yml = tmp_path / "customers.yaml"
    yml.write_text("version: 1\ncustomers:\n" + "".join(f"- slug: c{i}\n  domain: c{i}.com\n  date_basis: {'logo page; date approximate' if i == 5 else 'case study'}\n" for i in range(6)))
    return cust, ctrl, yml


# ---------------------------------------------------------------------------------------------- feature mapping
def test_events_by_feature_window_cap_and_exclusions() -> None:
    evs = [_ev("new_cto_cio", "hires", 30, "Ann: CIO"), _ev("devex_platform_org", "hires", 400, "too old"),
           _ev("eng_headcount_cut", "headcount", 0), _ev("headcount_flat", "headcount", 0), _ev("devin_mention", "devin_mention", 5),
           _ev("stated_use_case", "case_study", 0)] + [_ev("ai_native_mandate", "posts", 20 + k, f"employee post by p{k}", reactions=k) for k in range(10)]
    by = P.events_by_feature(evs, CONV.isoformat())
    assert set(by) == {"new_leader_champion_role", "new_cto_cio", "headcount_cut", "ai_native_mandate"}
    assert len(by["ai_native_mandate"]) == P.POST_CAP  # the most-reacted posts only
    assert {e.title for e in by["ai_native_mandate"]} == {f"employee post by p{k}" for k in range(10 - P.POST_CAP, 10)}  # most-reacted kept
    assert [e.date for e in by["ai_native_mandate"]] == sorted(e.date for e in by["ai_native_mandate"])  # oldest first
    assert by["new_leader_champion_role"][0].days_before == 30


def test_match_pattern_ordered_and_unordered() -> None:
    by = P.events_by_feature([_ev("new_leader_champion_role", "hires", 150, "lead"), _ev("ai_native_mandate", "posts", 100, "post", reactions=1)], CONV.isoformat())
    assert P.match_pattern(by, ["new_leader_champion_role", "ai_native_mandate"], False) is not None
    m = P.match_pattern(by, ["new_leader_champion_role", "ai_native_mandate"], True, gap_days=90)
    assert m and [e.feature for e in m] == ["new_leader_champion_role", "ai_native_mandate"] and P.completion_lead(m) == 100
    assert P.match_pattern(by, ["ai_native_mandate", "new_leader_champion_role"], True, gap_days=90) is None  # wrong order
    assert P.match_pattern(by, ["new_leader_champion_role", "ai_native_mandate"], True, gap_days=30) is None  # 50 days apart
    assert P.match_pattern(by, ["new_leader_champion_role", "modernization_program"], False) is None


# ---------------------------------------------------------------------------------------------- analysis
def test_analysis_finds_the_planted_pattern(universe: tuple[Path, Path, Path], tmp_path: Path) -> None:
    cust, ctrl, yml = universe
    out = tmp_path / "out"
    doc = P.run(customers_dir=cust, controls_dir=ctrl, out_dir=out, customers_yaml=yml)
    assert doc["universe"] == {**doc["universe"], "customers": 6, "controls": 6, "customers_firm_date": 5}
    assert [x["slug"] for x in doc["excluded"]] == ["k9"] and "Devin" in doc["excluded"][0]["reason"] and not doc["excluded"][0].get("kept")
    top = doc["patterns"][0]
    assert top["id"] == "then:new_leader_champion_role+ai_native_mandate" and top["ordered"] is True
    assert top["customers_with"] == 6 and top["controls_with"] == 0 and top["precision"] == 1.0 and top["recall"] == 1.0
    assert top["fisher_p"] < 0.05 and top["label"] == "strong pattern"
    assert top["median_lead_days"] == 87  # the AI-first post completes the pattern 100..75 days before
    assert top["firm_only"] == {"customers_with": 5, "customers": 5, "controls_with": 0, "controls": 5, "precision": 1.0}
    ex = top["examples"][0]
    assert ex["firm_date"] and [e["feature"] for e in ex["events"]] == ["new_leader_champion_role", "ai_native_mandate"]
    assert ex["events"][0]["url"] == "https://linkedin.com/in/ada" and ex["events"][1]["date"] < CONV.isoformat()
    # the unordered pair is weaker (control k3 has both halves in the wrong order) and ranks below the ordered one
    un = next(p for p in doc["patterns"] if p["id"] == "and:new_leader_champion_role+ai_native_mandate")
    assert un["controls_with"] == 1 and un["precision"] < 1.0
    # singles: new leader alone is seen at 4 controls, so it is not a pattern on its own
    single = next(s for s in doc["singles"] if s["features"] == ["new_leader_champion_role"])
    assert single["customers_with"] == 6 and single["controls_with"] == 4
    # files
    assert (out / "PATTERNS.md").exists() and (out / "patterns.json").exists()
    js = json.loads((out / "patterns.json").read_text())
    assert js["patterns"][0]["id"] == top["id"] and js["generated_at"] and {"customers", "controls"} <= set(js["universe"])
    md = (out / "PATTERNS.md").read_text()
    assert "New engineering leader, then ai-first post within 90 days" in md and "strong pattern" in md and "k9" in md


def test_support_floor_and_label_words() -> None:
    assert P._label(0.01, 0.9, 5) == "strong pattern"
    assert P._label(0.1, 0.7, 4) == "promising"
    assert P._label(0.1, 0.7, 3) == "hypothesis"
    assert P._label(0.6, 0.95, 10) == "hypothesis"
    name, plain = P._plain(["new_leader_champion_role", "ai_native_mandate"], True, 90)
    assert name == "New engineering leader, then ai-first post within 90 days" and "within 90 days" in plain


# ---------------------------------------------------------------------------------------------- API and the match rule
@pytest.fixture()
def api(universe: tuple[Path, Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    cust, ctrl, yml = universe
    out = tmp_path / "signals"
    P.run(customers_dir=cust, controls_dir=ctrl, out_dir=out, customers_yaml=yml)
    monkeypatch.setattr(P, "SIGNALS_DIR", out)
    monkeypatch.setattr(S, "SCREENS_DIR", tmp_path / "screens")
    import ara.facts.store as store_mod
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "t.sqlite"))
    from ara.api import app
    return TestClient(app)


def test_get_patterns_and_match(api: TestClient) -> None:
    r = api.get("/signals/patterns")
    assert r.status_code == 200
    body = r.json()
    assert body["universe"]["customers"] == 6 and body["patterns"][0]["label"] == "strong pattern"
    today = date.today()
    feed = [{"signal": "new_leader_champion_role", "date": (today - timedelta(days=80)).isoformat(), "title": "Ada started as VP Eng", "url": "u1"},
            {"signal": "ai_native_mandate", "date": (today - timedelta(days=20)).isoformat(), "title": "Bo posted about coding agents", "url": "u2"},
            {"signal": "efficiency_pressure", "date": None}]
    m = api.post("/signals/patterns/match", json={"events": feed, "window_days": 180}).json()["matches"]
    assert m and m[0]["id"] == "then:new_leader_champion_role+ai_native_mandate" and m[0]["matched_on"] == (today - timedelta(days=20)).isoformat()
    assert [e["url"] for e in m[0]["events"]] == ["u1", "u2"]
    # reversed order: only the unordered pair can match
    rev = [{"signal": "ai_native_mandate", "date": (today - timedelta(days=80)).isoformat()}, {"signal": "new_leader_champion_role", "date": (today - timedelta(days=20)).isoformat()}]
    ids = [x["id"] for x in match_events(rev, 180, doc=api.get("/signals/patterns").json())]
    assert "then:new_leader_champion_role+ai_native_mandate" not in ids and "and:new_leader_champion_role+ai_native_mandate" in ids
    assert api.post("/signals/patterns/screen", json={"pattern_id": "nope", "universe": "watchlist"}).status_code == 400
    assert api.get("/signals/patterns/screens").json() == []
    assert api.get("/signals/patterns/screen/none").status_code == 404


# ---------------------------------------------------------------------------------------------- screen over a fake Crustdata
class _Ledger:
    crustdata_credits = 0.0


class FakeCD:
    """people: profiles for person_search; posts: company name -> posts. Credits like the real API."""

    def __init__(self, people: list[dict], posts: dict[str, list[dict]]):
        self.people, self.posts, self.ledger, self.calls = people, posts, _Ledger(), []

    def person_search(self, filters: dict, fields: Any = None, limit: int = 25, sorts: Any = None, cursor: Any = None) -> dict:
        self.calls.append("person_search")
        rows = self.people[:limit]
        self.ledger.crustdata_credits += 0.03 * len(rows)
        return {"profiles": rows, "total_count": len(rows), "next_cursor": None}

    def social_post_search(self, filters: dict, fields: Any = None, limit: int = 10, sorts: Any = None) -> dict:
        name = json.dumps(filters)
        rows = [p for n, ps in self.posts.items() if n in name for p in ps]
        self.calls.append(f"posts:{limit}")
        out = rows[:limit]
        self.ledger.crustdata_credits += 0.5 * len(out)
        return {"posts": out, "total_count": len(rows)}


def _profile(cid: int, name: str, title: str, days_ago: int, seniority: str = "Vice President") -> dict:
    start = (date.today() - timedelta(days=days_ago)).replace(day=1).isoformat()
    return {"crustdata_person_id": hash(name) % 10_000, "basic_profile": {"name": name, "normalized_title": {"department": "Engineering & Technology"}},
            "social_handles": {"professional_network_identifier": {"profile_url": f"https://linkedin.com/in/{name.split()[0].lower()}"}},
            "experience": {"employment_details": {"current": [{"crustdata_company_id": cid, "title": title, "start_date": start, "seniority_level": seniority}]}}}


def test_screen_matches_only_the_company_with_leader_then_post(universe: tuple[Path, Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cust, ctrl, yml = universe
    out = tmp_path / "signals"
    P.run(customers_dir=cust, controls_dir=ctrl, out_dir=out, customers_yaml=yml)
    monkeypatch.setattr(P, "SIGNALS_DIR", out)
    monkeypatch.setattr(S, "SCREENS_DIR", tmp_path / "screens")
    today = date.today()
    people = [_profile(1, "Ada Lead", "VP Engineering", 100), _profile(2, "Old Hand", "Director of Engineering", 100),
              _profile(1, "Pat Assist", "Executive Assistant to the CTO", 100, "Director")]
    posts = {"Alpha": [{"share_url": "https://linkedin.com/posts/a1", "date_posted": (today - timedelta(days=40)).isoformat() + "T10:00:00Z",
                        "text": "Our engineering org is going AI-first with coding agents on every team.", "actor": {"name": "Bo", "title": "CTO"}}]}
    cd = FakeCD(people, posts)
    params = S.ScreenParams(pattern_id="then:new_leader_champion_role+ai_native_mandate", universe="domains", domains=["alpha.com", "beta.com"], max_credits=10)
    doc = S.new_doc(params)
    monkeypatch.setattr(S, "load_targets", lambda p, cd=None: [S.Target("alpha.com", "Alpha", 1), S.Target("beta.com", "Beta", 2)])
    doc = S.execute(doc, cd=cd, persist=False)
    assert doc["status"] == "done" and doc["companies"] == 2
    assert [r["domain"] for r in doc["results"]] == ["alpha.com"]
    r = doc["results"][0]
    assert [e["feature"] for e in r["events"]] == ["new_leader_champion_role", "ai_native_mandate"]
    assert r["events"][0]["title"] == "Ada Lead: VP Engineering" and r["events"][1]["url"] == "https://linkedin.com/posts/a1"
    assert "AI-first" in (r["events"][1]["quote"] or "") and r["matched_on"] == (today - timedelta(days=40)).isoformat()
    # Beta has a leader but no post: its posts were counted (free) and no quote post was paid for
    assert cd.calls.count("posts:1") == 1 and doc["credits_used"] == pytest.approx(0.03 * 3 + 0.5, abs=1e-6)


def test_screen_stops_at_the_credit_cap(universe: tuple[Path, Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cust, ctrl, yml = universe
    out = tmp_path / "signals"
    P.run(customers_dir=cust, controls_dir=ctrl, out_dir=out, customers_yaml=yml)
    monkeypatch.setattr(P, "SIGNALS_DIR", out)
    cd = FakeCD([_profile(1, "Ada Lead", "VP Engineering", 120)], {})
    params = S.ScreenParams(pattern_id="then:new_leader_champion_role+ai_native_mandate", universe="domains", domains=["alpha.com"], max_credits=0.01)
    monkeypatch.setattr(S, "load_targets", lambda p, cd=None: [S.Target("alpha.com", "Alpha", 1)])
    doc = S.execute(S.new_doc(params), cd=cd, persist=False)
    assert doc["status"] == "capped" and doc["results"] == [] and any("credit cap" in n for n in doc["notes"])
    assert cd.calls == []  # the first paid call was refused before it ran
