"""Rep accounts, LinkedIn background, shared_background overlap, and the /reps API. Offline; the scrypt vector test
shells out to node (skipped when node is missing)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ara.reps import accounts
from ara.reps.background import RepBackground, Job, School, build_background, load_background, parse_person, parse_posts
from ara.reps.overlap import SCORE_EMPLOYER, SCORE_EMPLOYER_OVERLAP, SCORE_SCHOOL, find_overlaps, shared_background_paths
from ara.schemas import Account, Contact, Evidence

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "fixtures" / "reps" / "person_enrich_sample.json"


# ---------------------------------------------------------------- accounts
def test_scrypt_matches_node() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    salt = "00112233445566778899aabbccddeeff"
    password = "correct horse battery staple"
    js = ("const c=require('crypto');process.stdout.write(c.scryptSync(process.argv[1],Buffer.from(process.argv[2],'hex'),32,"
          "{N:16384,r:8,p:1}).toString('hex'))")
    out = subprocess.run([node, "-e", js, password, salt], capture_output=True, text=True, check=True).stdout.strip()
    assert out == accounts.scrypt_hex(password, salt)
    assert len(out) == 64


def test_registry_add_list_verify(tmp_path: Path) -> None:
    reg = tmp_path / "registry.json"
    e = accounts.add_rep("Casey", "Casey Rep", "s3cret-pass-word", email="Casey@Example.com", path=reg)
    assert e["id"] == "casey" and e["email"] == "casey@example.com" and "hash" in e and len(e["salt"]) == 32
    rows = accounts.list_reps(reg)
    assert [r["id"] for r in rows] == ["casey"]
    assert accounts.verify_password(rows[0], "s3cret-pass-word")
    assert not accounts.verify_password(rows[0], "wrong")
    # replace keeps one entry per id; public view has no secrets
    accounts.add_rep("casey", "Casey Two", "another-pass-word", path=reg)
    pub = accounts.public_reps(reg)
    assert pub == [{"id": "casey", "name": "Casey Two", "email": None, "created_at": pub[0]["created_at"]}]
    env = json.loads(accounts.registry_env_json(reg))
    assert set(env[0]) == {"id", "name", "email", "salt", "hash"}
    with pytest.raises(ValueError):
        accounts.add_rep("bad id!", "x", "longenoughpass", path=reg)
    with pytest.raises(ValueError):
        accounts.add_rep("ok", "x", "short", path=reg)


# ---------------------------------------------------------------- background
class _FakeCrustdata:
    def __init__(self) -> None:
        self.ledger = type("L", (), {"crustdata_credits": 0.0})()
        self.calls: list[str] = []

    def person_enrich_batch(self, urls: list[str], fields: list[str] | None = None) -> list[dict[str, Any]]:
        self.calls.append("enrich")
        self.ledger.crustdata_credits += 1
        return json.loads(SAMPLE.read_text())

    def social_post_list_live(self, linkedin_url: str | None = None, limit: int = 5, fields: list[str] | None = None, **kw: Any) -> dict:
        self.calls.append("posts")
        self.ledger.crustdata_credits += limit
        return {"posts": [
            {"share_url": "https://www.linkedin.com/posts/jordan-example_a", "date_posted": "2026-09-20",
             "text": "Platform teams keep asking the same question about migration backlogs: who actually owns the toil? " * 3,
             "engagement": {"total_reactions": 40, "total_comments": 6}},
            {"share_url": "https://www.linkedin.com/posts/jordan-example_b", "date_posted": "2026-09-02",
             "text": "Migration work is where engineering budgets quietly disappear. Backlogs grow, toil grows, nobody celebrates.",
             "engagement": {"total_reactions": 12, "total_comments": 1}},
        ]}


def test_parse_person_from_fixture() -> None:
    rows = json.loads(SAMPLE.read_text())
    bg = parse_person(rows[0]["matches"][0]["person_data"], "jordan", "https://www.linkedin.com/in/jordan-example")
    assert bg.name == "Jordan Example" and bg.current_title == "Enterprise Account Executive" and bg.company == "Cognition"
    assert bg.location == "Detroit, Michigan, United States" and bg.photo_url and bg.connections == 1870
    assert [j.company for j in bg.jobs] == ["Cognition", "Datadog", "Ford Motor Company"]
    assert bg.jobs[0].current and not bg.jobs[1].current
    assert bg.jobs[2].company_id == 681811 and bg.jobs[2].start == "2017-07-01" and bg.jobs[2].end == "2021-05-01"
    assert bg.schools[0].school == "Carnegie Mellon University" and bg.schools[0].end == "2017"
    assert "Enterprise Sales" in bg.skills


def test_build_background_offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import dataclasses
    from ara.reps import background as bgmod
    monkeypatch.setattr(bgmod, "settings", dataclasses.replace(bgmod.settings, context_dir=tmp_path))
    cd = _FakeCrustdata()
    bg = build_background("jordan", "linkedin.com/in/jordan-example/", cd=cd, llm=None, persist=True)
    assert cd.calls == ["enrich", "posts"]
    assert bg.linkedin_url == "https://www.linkedin.com/in/jordan-example"
    assert len(bg.recent_posts) == 2 and len(bg.recent_posts[0].text) <= 200
    assert bg.posting_themes and "migration" in bg.posting_themes
    assert "Jordan Example is Enterprise Account Executive at Cognition." in bg.summary_llm
    assert bg.credits_spent == 11.0 and not bg.placeholder
    assert "crustdata.social_post_list_live" in bg.connected_sources
    loaded = load_background("jordan")
    assert loaded is not None and loaded.model_dump() == bg.model_dump()
    assert RepBackground.model_validate_json((tmp_path / "reps" / "jordan" / "background.json").read_text())


def test_resolve_company_logos_and_download(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ara.reps import background as bgmod
    bg = RepBackground(rep_id="jordan", linkedin_url="u",
                       jobs=[Job(company="McKinsey & Company", company_id=721642, domain="mckinsey.fr"),
                             Job(company="Amazon", company_id=6034577, logo_url="https://x/a.png")],
                       schools=[School(school="University of Pennsylvania", linkedin_id="3165"),
                                School(school="James Logan High School", linkedin_id="6191582")])

    class _CD:
        ledger = type("L", (), {"crustdata_credits": 0.0})()
        bodies: list[dict] = []

        def company_search(self, filters: dict, fields: list[str] | None = None, limit: int = 25) -> dict:
            self.bodies.append(filters)
            self.ledger.crustdata_credits += 0.12
            return {"companies": [
                {"crustdata_company_id": 721642, "basic_info": {"primary_domain": "mckinsey.fr", "website": "http://www.mckinsey.com",
                                                                 "all_domains": ["mckinsey.fr", "mckinsey.com"], "logo_permalink": "https://x/m.jpg"}},
                {"crustdata_company_id": 6034577, "basic_info": {"primary_domain": "amazon.com", "all_domains": ["amazon.com"]}},
                {"crustdata_company_id": 6035672, "basic_info": {"primary_domain": "upenn.edu", "professional_network_id": "3165",
                                                                  "logo_permalink": "https://x/p.jpg"}}]}

    monkeypatch.setattr(bgmod, "_curated_domains", lambda: {"james logan high school": "jameslogan.org"})
    cd = _CD()
    spent = bgmod.resolve_company_logos(bg, cd)
    assert len(cd.bodies) == 1 and abs(spent - 0.12) < 1e-9
    assert bg.jobs[0].domain == "mckinsey.com" and bg.jobs[0].logo_url == "https://x/m.jpg"
    assert bg.jobs[1].domain == "amazon.com" and bg.jobs[1].logo_url == "https://x/a.png"
    assert bg.schools[0].domain == "upenn.edu" and bg.schools[0].company_id == 6035672
    assert bg.schools[1].domain == "jameslogan.org" and bg.schools[1].logo_url is None
    (tmp_path / "amazon.com.png").write_bytes(b"x" * 200)
    monkeypatch.setattr("httpx.get", lambda url, **kw: type("R", (), {"status_code": 200, "content": b"j" * 500,
                                                                    "headers": {"content-type": "image/jpeg"}})())
    out = bgmod.download_logos(bg, tmp_path)
    assert out == {"saved": ["mckinsey.com", "upenn.edu"], "kept": ["amazon.com"], "missing": ["jameslogan.org"]}
    assert (tmp_path / "mckinsey.com.jpg").exists()


def test_parse_posts_tolerates_shapes() -> None:
    assert parse_posts({"posts": []}) == []
    assert parse_posts([{"text": "x" * 300, "share_url": "u"}])[0].text == "x" * 200


# ---------------------------------------------------------------- overlap
def _bg() -> RepBackground:
    return RepBackground(rep_id="jordan", linkedin_url="https://www.linkedin.com/in/jordan-example", name="Jordan Example",
                         current_title="Enterprise Account Executive",
                         jobs=[Job(company="Cognition", title="AE", current=True, start="2025-03-01"),
                               Job(company="Datadog", title="Senior AE", company_id=1234567, start="2021-06-01", end="2025-02-01"),
                               Job(company="Ford Motor Company", title="Software Engineer", company_id=681811, start="2017-07-01", end="2021-05-01")],
                         schools=[School(school="Carnegie Mellon University", degree="BS", start="2013", end="2017")])


def test_find_overlaps_scores() -> None:
    bg = _bg()
    o = find_overlaps(bg, [Job(company="Ford Motor Company", company_id=681811, start="2019-01-01", end="2022-01-01")], [])
    assert len(o) == 1 and o[0].kind == "employer" and o[0].dates_overlap is True and o[0].score == SCORE_EMPLOYER_OVERLAP
    o = find_overlaps(bg, [Job(company="Datadog", start="2015-01-01", end="2017-01-01")], [])  # name match, no overlap
    assert o[0].score == SCORE_EMPLOYER and o[0].dates_overlap is False
    o = find_overlaps(bg, [Job(company="Datadog")], [])  # unknown dates -> non-overlapping score
    assert o[0].score == SCORE_EMPLOYER and o[0].dates_overlap is None
    o = find_overlaps(bg, [], [School(school="Carnegie Mellon", start="2012", end="2016")])
    assert o[0].kind == "school" and o[0].score == SCORE_SCHOOL
    assert find_overlaps(bg, [Job(company="Google")], [School(school="MIT")]) == []


def test_shared_background_paths_with_constructed_contacts() -> None:
    bg = _bg()
    account = Account(domain="ford.com", name="Ford Motor Company", crustdata_company_id=681811)
    ev = [Evidence(source="crustdata.person_search", tier=2, quote="x")]
    contacts = [
        Contact(id="101", account_domain="ford.com", name="Priya Patel", title="Director, Platform Engineering", evidence=ev,
                linkedin_url="https://www.linkedin.com/in/priya-patel"),
        Contact(id="102", account_domain="ford.com", name="Sam Lee", title="Staff Engineer", headline="Staff Engineer at Ford, ex-Datadog", evidence=ev),
        Contact(id="103", account_domain="ford.com", name="Nobody Shared", title="VP", evidence=ev),
    ]
    profiles = [
        {"crustdata_person_id": 101, "basic_profile": {"name": "Priya Patel", "current_title": "Director, Platform Engineering"},
         "social_handles": {"professional_network_identifier": {"profile_url": "https://www.linkedin.com/in/priya-patel"}},
         "experience": {"employment_details": {"past": [{"name": "Datadog", "crustdata_company_id": 1234567,
                                                        "start_date": "2022-01-01T00:00:00", "end_date": "2024-01-01T00:00:00"}]}},
         "education": {"schools": [{"school": "Carnegie Mellon University", "start_year": "2010", "end_year": "2014"}]}},
        {"crustdata_person_id": 999, "basic_profile": {"name": "Alex Outside", "current_title": "Engineer"},
         "social_handles": {"professional_network_identifier": {"profile_url": "https://www.linkedin.com/in/alex-outside"}},
         "education": {"schools": [{"school": "The Carnegie Mellon University", "start_year": "2016", "end_year": "2020"}]}},
    ]
    paths = shared_background_paths(bg, contacts, account, "run1", profiles=profiles)
    assert all(p.type == "shared_background" for p in paths)
    by = {(p.target_contact_id, p.evidence[0].source, round(p.score, 2)) for p in paths}
    assert ("101", "crustdata.person_search", 0.6) in by          # Datadog overlap 2022-2024 within rep's 2021-2025
    assert ("101", "crustdata.person_search", 0.35) in by         # CMU
    assert (None, "crustdata.person_search", 0.35) in by          # Alex, not in the buying map
    assert ("102", "crustdata.person_search:headline", 0.45) in by  # ex-Datadog from the headline, no dates
    assert not any(p.target_contact_id == "103" for p in paths)
    top = paths[0]
    assert top.score == 0.6 and top.route == "You and Priya Patel both worked at Datadog."
    assert "Datadog" in top.suggested_ask and len(re.findall(r"[.?!](\s|$)", top.suggested_ask)) >= 2 and "Ford" in top.suggested_ask
    assert paths == sorted(paths, key=lambda p: p.score, reverse=True)
    # a placeholder background yields nothing, and rep_id resolution with no file yields nothing
    assert shared_background_paths(RepBackground(rep_id="x", linkedin_url="", placeholder=True), contacts, account, "r") == []
    assert shared_background_paths(None, contacts, account, "r", rep_id="no-such-rep") == []


# ---------------------------------------------------------------- API
@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    import dataclasses
    import ara.facts.store as store_mod
    from ara.reps import background as bgmod, routes
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "test.sqlite"))
    monkeypatch.setattr(accounts, "REGISTRY_PATH", tmp_path / "registry.json")
    tmp_settings = dataclasses.replace(bgmod.settings, context_dir=tmp_path)
    monkeypatch.setattr(bgmod, "settings", tmp_settings)
    monkeypatch.setattr(routes, "settings", tmp_settings)
    from ara.api import app
    return TestClient(app)


def test_api_reps(client: TestClient, tmp_path: Path) -> None:
    accounts.add_rep("anmol", "Anmol", "password-one-two", path=tmp_path / "registry.json")
    accounts.add_rep("jordan", "Jordan", "password-three-4", path=tmp_path / "registry.json")
    cd = _FakeCrustdata()
    build_background("jordan", "https://www.linkedin.com/in/jordan-example", cd=cd, llm=None)
    r = client.get("/reps")
    assert r.status_code == 200
    reps = {x["id"]: x for x in r.json()["reps"]}
    assert set(reps) == {"anmol", "jordan"}
    assert reps["jordan"]["has_background"] is True and reps["anmol"]["has_background"] is False
    assert "hash" not in reps["anmol"] and "salt" not in reps["anmol"]
    assert client.get("/reps/anmol/background").status_code == 404
    bg = client.get("/reps/jordan/background")
    assert bg.status_code == 200 and bg.json()["name"] == "Jordan Example"
    assert client.get("/reps/../x/background").status_code in (400, 404)
    assert client.post("/reps/jordan/linkedin", json={"url": "https://example.com/not-linkedin"}).status_code == 400
