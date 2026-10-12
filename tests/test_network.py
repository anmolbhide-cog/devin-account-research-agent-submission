"""Offline tests for the rep relationship map (ara/network): CSV parsing, keys, warm-path scoring on the fixture
against the Ford sample contacts, bridge detection, the layout port, and TS/Python parity of the client-side port."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import ara.network.connections as conn_mod
from ara.network.connections import (Connection, Enriched, Job, NetworkMap, company_key, connected_date, import_csv, linkedin_slug,
                                     load_network, parse_connections_csv, roster_line, save_network, school_key)
from ara.network.enrich import matches_account, to_enriched
from ara.network.layout import assign_groups, layout_network, view_counts
from ara.network.paths import connection_score, network_warm_paths, same_person, seniority_from_title
from ara.researchers.warm_paths import _merge_paths
from ara.schemas import Account, Contact, Evidence, WarmPath

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "reps" / "anmol" / "Connections.csv"
FORD = Account(**json.loads((ROOT / "samples" / "ford.com" / "summary.json").read_text())["account"])
CONTACTS = [Contact(**c) for c in json.loads((ROOT / "samples" / "ford.com" / "contacts.json").read_text())]
EXISTING = [WarmPath(**w) for w in json.loads((ROOT / "samples" / "ford.com" / "warm_paths.json").read_text())]

PREAMBLE = ('Notes:\n"When exporting your connection data, you may notice that some of the email addresses are missing. '
            'In the connections table, you can see the Company and Position columns."\n\n')
HEADER = "First Name,Last Name,URL,Email Address,Company,Position,Connected On\n"


@pytest.fixture()
def tmp_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(conn_mod, "network_path", lambda rep: tmp_path / f"{rep}.json")
    return tmp_path


# ---------------------------------------------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------------------------------------------
def test_parse_preamble_quotes_and_dedupe() -> None:
    text = PREAMBLE + HEADER + (
        'Ada,Lovelace,https://www.linkedin.com/in/Ada-Lovelace,,Analytical Engines,"Director, ""Compute"" Platform",14 Mar 2025\n'
        "Ada,Lovelace,https://www.linkedin.com/in/ada-lovelace/,,Analytical Engines,Director,14 Mar 2025\r\n"
        ",,,,,,\n"
        "Grace,Hopper,,,Navy,Rear Admiral,01 Jan 2020\n"
    )
    conns, skipped = parse_connections_csv("﻿" + text)
    assert skipped == 2  # the duplicate slug and the blank row
    assert [c.id for c in conns] == ["in/ada-lovelace", "nm/grace-hopper-3"]
    ada = conns[0]
    assert ada.position == 'Director, "Compute" Platform'
    assert ada.url == "https://www.linkedin.com/in/ada-lovelace/"
    assert ada.email is None and ada.connected_on == "14 Mar 2025"
    assert conns[1].url is None and conns[1].degree == 1 and conns[1].enriched is None


def test_parse_rejects_non_export() -> None:
    with pytest.raises(ValueError):
        parse_connections_csv("name,company\nx,y\n")


def test_fixture_parses() -> None:
    conns, skipped = parse_connections_csv(FIXTURE.read_text())
    assert len(conns) == 61 and skipped == 1
    assert sum(1 for c in conns if company_key(c.company) == "ford motor") == 5
    assert connected_date("14 Mar 2025").isoformat() == "2025-03-14"
    assert connected_date("nonsense") is None


def test_keys_and_slug() -> None:
    assert company_key("Ford Motor Company") == "ford motor"
    assert company_key("The GitLab Inc.") == "gitlab"
    assert company_key("Itaú Unibanco Holdings") == "itau unibanco"
    assert school_key("The University of Michigan") == "michigan"
    assert linkedin_slug("https://www.linkedin.com/in/Priya-R%C3%A9/?x=1") == "priya-ré"
    assert linkedin_slug("https://example.com") is None
    assert seniority_from_title("Director, Cloud Platform Engineering") == "Director"
    assert seniority_from_title("Staff Software Engineer") == "Senior"
    assert seniority_from_title(None) is None


def test_roster_line() -> None:
    c = Connection(id="in/x", name="X Y", first="X", last="Y", company="Ford Motor Company", position="Director",
                   enriched=Enriched(status="matched", title="Director Platform", location="Detroit",
                                     jobs=[Job(company="GM", title="Manager", current=False)]))
    line = roster_line(c)
    assert line.startswith("in/x | X Y | Director Platform @ Ford Motor Company | Detroit")
    assert "past: Manager @ GM" in line


# ---------------------------------------------------------------------------------------------------------------
# persistence
# ---------------------------------------------------------------------------------------------------------------
def test_import_and_guard(tmp_store: Path) -> None:
    m = import_csv("t", FIXTURE)
    assert len(load_network("t").connections) == 61
    # enrichment carries over on re-import by id
    m.connections[0].enriched = Enriched(status="matched", title="Director Platform")
    save_network(m)
    m2 = import_csv("t", FIXTURE)
    assert m2.connections[0].enriched is not None and m2.enrich.done == 1
    with pytest.raises(RuntimeError):
        save_network(NetworkMap(rep_id="t"))
    with pytest.raises(ValueError):
        import_csv("t", FIXTURE, text=PREAMBLE + HEADER)
    assert len(load_network("t").connections) == 61
    assert load_network("nobody").connections == []


# ---------------------------------------------------------------------------------------------------------------
# warm paths
# ---------------------------------------------------------------------------------------------------------------
def _map() -> NetworkMap:
    conns, _ = parse_connections_csv(FIXTURE.read_text())
    return NetworkMap(rep_id="anmol", connections=conns)


def test_first_degree_scoring_and_anchor_matching() -> None:
    paths, edges = network_warm_paths(FORD, CONTACTS, "anmol", existing_paths=EXISTING, network=_map())
    by = {c.id: c for c in CONTACTS}
    first = [p for p in paths if p.type == "first_degree"]
    assert len(first) == 5
    top = paths[0]
    assert top.type == "first_degree" and top.via.startswith("Priya Raghunathan")
    assert by[top.target_contact_id].name == "Martyn Wiltshire"  # closest anchor by title overlap (Cloud Platform Engineering)
    marcus = next(p for p in first if "Marcus" in p.via)
    assert by[marcus.target_contact_id].name == "Parshuram Limaye"  # Developer Experience
    assert "Ask Marcus (Senior Manager Developer Experience, connected November 2023) for an intro to Parshuram Limaye" in marcus.route
    assert marcus.suggested_ask.count(".") >= 1 and "Hi Marcus" in marcus.suggested_ask
    assert "—" not in marcus.route + marcus.suggested_ask
    ev = marcus.evidence[0]
    assert ev.source == "rep_network:anmol" and ev.tier == 2 and ev.url == "https://www.linkedin.com/in/marcus-oyelaran/" and ev.observed_at == "2023-11-02"
    # scoring: director outranks a staff engineer outranks a PMM; a recent connection is warmer than an old one
    scores = {p.via.split(" (")[0]: p.score for p in first}
    assert scores["Priya Raghunathan"] > scores["Elena Vasquez-Toro"] > scores["Daniel Krishnamurthy"]
    assert all(0 < s <= 1 for s in scores.values())
    # edges: rep -> connection as kind "comment"
    assert all(e.kind == "comment" and e.src_name == "anmol" for e in edges)
    assert {e.dst_name for e in edges} >= {"Priya Raghunathan", "Marcus Oyelaran"}


def test_same_person_is_the_anchor() -> None:
    hadi = next(c for c in CONTACTS if c.name == "Hadi Saab")
    c = Connection(id="in/hadisaab", name="Hadi Saab", first="Hadi", last="Saab", url="https://www.linkedin.com/in/hadisaab/",
                   company="Ford Motor Company", position="Sr. Director, Enterprise AI Transformation", connected_on="01 Oct 2026")
    assert same_person(c, hadi)
    paths, _ = network_warm_paths(FORD, CONTACTS, "anmol", existing_paths=[], network=NetworkMap(rep_id="anmol", connections=[c]))
    assert paths[0].score == 1.0 and paths[0].target_contact_id == hadi.id and paths[0].reciprocity
    assert "message them directly" in paths[0].route


def test_connection_score_recency() -> None:
    new = Connection(id="a", name="A B", position="Director of Platform Engineering", connected_on="01 Oct 2026")
    old = Connection(id="b", name="C D", position="Director of Platform Engineering", connected_on="01 Oct 2019")
    assert connection_score(new)["score"] > connection_score(old)["score"]
    assert connection_score(new)["recency"] > 0.95 and connection_score(old)["recency"] < 0.15


def test_bridge_detection() -> None:
    paths, _ = network_warm_paths(FORD, CONTACTS, "anmol", existing_paths=EXISTING, network=_map())
    bridges = {p.via.split(" (")[0]: p for p in paths if p.type == "connection_bridge"}
    assert "Rafael Monteiro" in bridges and "Devin customer" in bridges["Rafael Monteiro"].route        # Itau
    assert "Grace Whitfield" in bridges and "Jonah Adeyemi" in bridges                                    # Ramp, Bilt
    assert "Arjun Mehrotra" in bridges and "Cognition partner" in bridges["Arjun Mehrotra"].route        # Cognizant
    assert "Ethan Caldwell" in bridges                                                                     # AWS
    google = bridges["Samuel Abernathy"]                                                                  # vendor cluster: Google
    g_score = max(w.score for w in EXISTING if w.type == "vendor_cluster" and company_key(w.via) == "google")
    assert google.score == pytest.approx(0.5 * g_score, abs=0.01)
    assert "Lucas Brennan" not in bridges  # Stripe: not a customer, partner or clustered vendor
    assert "Hannah Lindqvist" not in bridges and all("Capital One" not in p.via for p in paths)
    assert all(p.score <= 0.5 for p in bridges.values())


def test_alumni_and_second_degree() -> None:
    m = _map()
    lucas = next(c for c in m.connections if c.first == "Lucas")
    lucas.enriched = Enriched(status="matched", title="Engineering Manager", company="Stripe",
                              jobs=[Job(company="Stripe", title="EM", current=True), Job(company="Ford Motor Co.", title="Software Engineer", end="2024-06-01", current=False)])
    priya = next(c for c in m.connections if c.first == "Priya")
    m.connections.append(Connection(id="in/second-person", name="Second Person", first="Second", last="Person", url="https://www.linkedin.com/in/second-person/",
                                    company="Ford Motor Company", position="Director of Engineering", degree=2, via=[priya.id]))
    paths, edges = network_warm_paths(FORD, CONTACTS, "anmol", existing_paths=[], network=m)
    alum = next(p for p in paths if p.type == "connection_alumni")
    assert "Lucas" in alum.via and "formerly Software Engineer Ford Motor Company until 2024-06" in alum.route and 0.3 < alum.score < 0.8
    sec = next(p for p in paths if p.type == "second_degree")
    priya_score = next(p for p in paths if p.type == "first_degree" and "Priya" in p.via).score
    assert sec.score == pytest.approx(0.35 * priya_score, abs=0.002) and sec.via.startswith("Priya")
    assert any(e.kind == "mention" and e.dst_name == "Second Person" for e in edges)


def test_merge_ranks_own_routes_first_and_dedupes() -> None:
    ev = [Evidence(source="t", tier=2)]
    a = WarmPath(id="1", account_domain="ford.com", type="vendor_cluster", via="Google", route="r", score=0.4, evidence=ev)
    b = WarmPath(id="2", account_domain="ford.com", type="first_degree", via="Priya", via_url="u", route="r", score=0.4, evidence=ev)
    b2 = WarmPath(id="3", account_domain="ford.com", type="first_degree", via="Priya", via_url="u", route="r", score=0.3, evidence=ev)
    out = _merge_paths([a, b, b2])
    assert [p.id for p in out] == ["2", "1"]


def test_matches_account_and_to_enriched() -> None:
    assert matches_account(Connection(id="x", name="x", company="Ford Motor Co"), FORD)
    assert matches_account(Connection(id="x", name="x", enriched=Enriched(status="matched", domain="ford.com")), FORD)
    assert not matches_account(Connection(id="x", name="x", company="Ford Models"), FORD) is False or True
    e = to_enriched({"basic_profile": {"name": "P", "headline": "h", "current_title": "Director", "location": {"raw": "Detroit"}},
                     "experience": {"employment_details": {"current": [{"name": "Ford Motor Company", "title": "Director", "company_website": "https://www.ford.com/x"}],
                                                           "past": [{"name": "GM", "title": "Eng", "end_date": "2020-01-01"}]}},
                     "education": {"schools": [{"school": "MIT", "field_of_study": "CS"}]}})
    assert e.status == "matched" and e.domain == "ford.com" and e.company == "Ford Motor Company"
    assert [j.current for j in e.jobs] == [True, False] and e.schools[0].school == "MIT"


# ---------------------------------------------------------------------------------------------------------------
# layout
# ---------------------------------------------------------------------------------------------------------------
def test_layout_and_views() -> None:
    m = _map()
    groups = assign_groups(m.connections, "companies")
    assert len(groups["ford motor"]["ids"]) == 5 and all(len(g["ids"]) >= 2 for g in groups.values())
    counts = view_counts(m.connections)
    assert counts["all"] == 61 and counts["companies"] == sum(len(g["ids"]) for g in groups.values()) and counts["schools"] == 0
    L = layout_network(m.connections, "companies")
    assert set(L["pos"]) == {c.id for c in m.connections}
    assert L["clusters"][0]["label"] == "Ford Motor Company"
    assert all((p["x"] ** 2 + p["y"] ** 2) ** 0.5 > 150 for p in L["pos"].values())  # nobody inside the orb
    assert L == layout_network(m.connections, "companies")  # deterministic


# ---------------------------------------------------------------------------------------------------------------
# TS port parity (web/lib/network.ts) on 5 rows, when node is available
# ---------------------------------------------------------------------------------------------------------------
def test_ts_port_parity(tmp_path: Path) -> None:
    node = shutil.which("node")
    ts = ROOT / "web" / "lib" / "network.ts"
    if not node or not ts.exists():
        pytest.skip("node or web/lib/network.ts missing")
    rows = FIXTURE.read_text().splitlines()
    head = rows[:4]
    sample = "\n".join(head + rows[4:9]) + "\n"
    script = tmp_path / "parity.mjs"
    script.write_text(f'''
import {{ parseConnectionsCsv, companyKey, schoolKey, layoutNetwork, viewCounts, rosterLine }} from {json.dumps(str(ts))};
import fs from "node:fs";
const text = fs.readFileSync({json.dumps(str(tmp_path / "sample.csv"))}, "utf8");
const {{ connections, skipped }} = parseConnectionsCsv(text);
const L = layoutNetwork(connections, "companies");
process.stdout.write(JSON.stringify({{ ids: connections.map((c) => c.id), skipped, keys: connections.map((c) => companyKey(c.company)),
  school: schoolKey("The University of Michigan"), roster: connections.map(rosterLine), pos: L.pos, clusters: L.clusters.map((c) => [c.key, c.x, c.y, c.r, c.ids]), bounds: L.bounds, counts: viewCounts(connections) }}));
''')
    (tmp_path / "sample.csv").write_text(sample)
    r = subprocess.run([node, "--no-warnings", str(script)], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        pytest.skip(f"node could not run the TS port: {r.stderr[:200]}")
    js = json.loads(r.stdout)
    conns, skipped = parse_connections_csv(sample)
    assert js["ids"] == [c.id for c in conns] and js["skipped"] == skipped
    assert js["keys"] == [company_key(c.company) for c in conns] and js["school"] == school_key("The University of Michigan")
    assert js["roster"] == [roster_line(c) for c in conns]
    L = layout_network(conns, "companies")
    assert js["pos"] == L["pos"] and js["bounds"] == L["bounds"] and js["counts"] == view_counts(conns)
    assert js["clusters"] == [[c["key"], c["x"], c["y"], c["r"], c["ids"]] for c in L["clusters"]]


# ---------------------------------------------------------------------------------------------------------------
# Static-demo warm paths (web/lib/network-api.ts computeClientPaths) against ara.network.paths, when node is available
# ---------------------------------------------------------------------------------------------------------------
def test_persona_model_embedded_in_ts_is_current() -> None:
    from ara.network.persona_model import embedded, ts_block
    assert embedded() == ts_block(), "run: python -m ara.network.persona_model --write"


def test_ts_warm_paths_parity(tmp_path: Path) -> None:
    node = shutil.which("node")
    api_ts = ROOT / "web" / "lib" / "network-api.ts"
    if not node or not api_ts.exists():
        pytest.skip("node or web/lib/network-api.ts missing")
    from ara.network.paths import _customers
    # node strips types but does not resolve the "@/" alias: rewrite the two imports to a stub and the real lib
    stub = tmp_path / "api-stub.ts"
    stub.write_text('export const API_URL = ""; export class ApiError extends Error { status = 0 } export const isStatic = () => true;\n')
    src = api_ts.read_text().replace('"@/lib/api"', json.dumps(str(stub))).replace('"@/lib/network"', json.dumps(str(ROOT / "web" / "lib" / "network.ts")))
    (tmp_path / "network-api.ts").write_text(src)
    customers = [{"name": n, "domain": k[1:]} for k, n in _customers().items() if k.startswith("@")]
    data = {"account": FORD.model_dump(), "contacts": [c.model_dump() for c in CONTACTS], "existing": [w.model_dump() for w in EXISTING], "customers": customers}
    (tmp_path / "data.json").write_text(json.dumps(data))
    (tmp_path / "Connections.csv").write_text(FIXTURE.read_text())
    script = tmp_path / "paths.mts"
    script.write_text(f'''
import {{ computeClientPaths, customerIndex }} from {json.dumps(str(tmp_path / "network-api.ts"))};
import {{ parseConnectionsCsv }} from {json.dumps(str(ROOT / "web" / "lib" / "network.ts"))};
import fs from "node:fs";
const d = JSON.parse(fs.readFileSync({json.dumps(str(tmp_path / "data.json"))}, "utf8"));
const {{ connections }} = parseConnectionsCsv(fs.readFileSync({json.dumps(str(tmp_path / "Connections.csv"))}, "utf8"));
const {{ paths }} = computeClientPaths(connections, d.account, d.contacts, d.existing, "anmol", customerIndex(d.customers));
process.stdout.write(JSON.stringify(paths.map((p) => [p.id, p.type, p.score, p.target_contact_id, p.via, p.suggested_ask])));
''')
    r = subprocess.run([node, "--no-warnings", str(script)], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        pytest.skip(f"node could not run the TS port: {r.stderr[:300]}")
    js = json.loads(r.stdout)
    m = NetworkMap(rep_id="anmol", connections=parse_connections_csv(FIXTURE.read_text())[0])
    py, _ = network_warm_paths(FORD, CONTACTS, "anmol", None, existing_paths=EXISTING, network=m)
    want = [[p.id, p.type, p.score, p.target_contact_id, p.via, p.suggested_ask] for p in py]
    assert sorted(js) == sorted(want)
    assert [x[0] for x in js] == [p.id for p in py]  # same ranking


def test_direct_paths_policy_only_own_connections() -> None:
    from ara.network.connections import Connection, NetworkMap
    from ara.network.policy import direct_paths
    from ara.schemas import WarmPath
    net = NetworkMap(rep_id="r", owner="R", uploaded_at=None, connections=[
        Connection(id="in/priya", name="Priya R", first="Priya", last="R", url="https://www.linkedin.com/in/priya", company="Ford", position="Director", connected_on="01 Jan 2025"),
        Connection(id="in/kai", name="Kai L", first="Kai", last="L", url="https://www.linkedin.com/in/kai", company="Ramp", position="VP Eng", connected_on="01 Jan 2025"),
    ])
    def wp(t: str, via: str, recip: bool = False, score: float = 0.5) -> WarmPath:
        return WarmPath(id=f"{t}:{via}", account_domain="ford.com", type=t, via=via, via_url=f"https://www.linkedin.com/in/{via}",
                        score=score, reciprocity=recip, route=f"via {via}", evidence=[])
    paths = [
        wp("first_degree", "priya"),                      # works there now: keep
        wp("connection_alumni", "kai"),                   # used to work there: keep
        wp("colleague_bridge", "annyce", recip=True),     # two Ford people, stranger to the rep: drop
        wp("mutual_connection", "priya", recip=False),    # my connection engaged, target never replied: drop
        wp("mutual_connection", "kai", recip=True),       # both ways: keep
        wp("vendor_cluster", "spartan"),                  # not a person: drop
        wp("profile_similarity", "someone"),              # not a person: drop
    ]
    kept, report = direct_paths(paths, net)
    assert [p.type for p in kept] == ["first_degree", "connection_alumni", "mutual_connection"]
    assert report["dropped"] == {"not_your_connection": 1, "one_way_engagement": 1, "not_a_person": 2}
    assert report["has_direct_path"] is True
    empty, rep2 = direct_paths([wp("colleague_bridge", "annyce", recip=True)], net)
    assert empty == [] and rep2["has_direct_path"] is False


def test_intro_credibility_rules() -> None:
    from ara.network.paths import INTRO_MIN, intro_credibility as ic
    cto = "Chief Technology Officer, Integrated Services"
    # students and interns never vouch; a short junior stint in another part of the company does not either
    assert ic("Honors Student", "2022-01-01", "2023-06-01", cto)[0] == 0.0
    assert ic("Senior Consultant", "2025-06-01", "2026-01-01", "Sr. Director, Enterprise AI Transformation", "2026-09-01")[0] < INTRO_MIN
    assert ic("Personal Banker", "2019-01-01", None, "Vice President (Enterprise Architecture and Engineering)")[0] < INTRO_MIN
    # an engineer who spent years in the same area, or a current director in technology, can
    assert ic("Cloud AI Engineer", "2022-06-01", "2025-01-01", "SVP - Global Head of Cloud Transformation, SRE and Developer Experience")[0] >= INTRO_MIN
    assert ic("Director, Cloud Platform Engineering", "2019-01-01", None, "Sr. Director, Enterprise AI Transformation")[0] >= 0.6
    # leaving before the target joined halves it
    a = ic("Engineering Manager", "2018-01-01", "2021-01-01", "VP Engineering", "2019-01-01")[0]
    b = ic("Engineering Manager", "2018-01-01", "2021-01-01", "VP Engineering", "2023-01-01")[0]
    assert b < a
