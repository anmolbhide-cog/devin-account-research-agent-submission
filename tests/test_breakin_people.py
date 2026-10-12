"""The plan's people block (ara/breakin/people.py): every name the plan prose uses resolves to a card, a connection
at a Devin customer carries a customer_of_devin relation, a connector known through a colleague says so, and the
sentences are built from data (no model). Offline: samples/ford.com, fixture networks, the fake CRM."""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import ara.breakin.plan as bp
from ara.adapters.crm import FakeSalesforce
from ara.breakin.people import build_people, person_key
from ara.network.connections import Connection, NetworkMap
from ara.schemas import Account, Contact

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 10, 10, 12, tzinfo=UTC)
PERSON_KEYS = {"name", "title", "company", "linkedin", "photo", "kind", "contact_id", "known_by", "connected_since", "how_known",
               "why_relevant", "relations", "evidence"}
REL_KEYS = {"to", "kind", "text", "count", "last_at"}
EV_KEYS = {"text", "url", "date", "source"}


def _mine() -> NetworkMap:
    """The rep knows nobody at Ford, only Andrew at a Devin customer; the Ford connector comes from a colleague's network."""
    return NetworkMap(rep_id="tester", owner="Test Rep", uploaded_at="2026-10-01T00:00:00+00:00", connections=[
        Connection(id="in/andrewfoong", name="Andrew Foong", first="Andrew", last="Foong", url="https://www.linkedin.com/in/andrewfoong/",
                   company="Eight Sleep", position="Vice President of Engineering", connected_on="17 Jun 2026"),
    ])


def _colleague() -> NetworkMap:
    return NetworkMap(rep_id="sam", owner="Sam Patel", uploaded_at="2026-09-01T00:00:00+00:00", connections=[
        Connection(id="in/elena", name="Elena Vasquez-Toro", first="Elena", last="Vasquez-Toro", url="https://www.linkedin.com/in/elenavasqueztoro/",
                   company="Ford Motor Company", position="Staff Software Engineer, SRE Observability", connected_on="21 Jun 2026")])


@pytest.fixture()
def plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    import ara.facts.store as store_mod
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "plan.sqlite"))  # samples only, never a dev's run
    monkeypatch.setattr(bp, "_network", lambda rep: _mine())
    monkeypatch.setattr(bp, "_cognition_networks", lambda rep: [("sam", "Sam Patel", _colleague())])
    monkeypatch.setattr(bp, "cache_path", lambda domain, rep: tmp_path / domain / f"{rep}.json")
    return bp.build_breakin_plan("ford.com", "tester", crm=FakeSalesforce(ROOT / "fixtures" / "crm"), use_llm=False, voice=False, now=NOW)


def _texts(plan: dict[str, Any]) -> list[str]:
    out = [plan["summary"]] + [s["action"] for s in plan["steps"]]
    for t in plan["targets"]:
        out += [t["next_step"] or "", t["route"].get("relationship") or "", t["route"].get("ask") or ""]
    return out


def test_every_mention_resolves_and_every_named_person_has_a_card(plan: dict[str, Any]) -> None:
    people, mentions = plan["people"], plan["mentions"]
    assert people and mentions
    assert all(set(p) == PERSON_KEYS for p in people.values())
    assert all(set(m) == {"text", "key"} and m["key"] in people for m in mentions)
    assert [len(m["text"]) for m in mentions] == sorted((len(m["text"]) for m in mentions), reverse=True)
    names = {m["text"] for m in mentions}
    for t in plan["targets"]:
        assert t["name"] in names and t["contact_id"] in people and people[t["contact_id"]]["kind"] == "target"
        r = t["route"]
        if r["via_name"] and r["via_name"] != t["name"]:
            assert r["via_name"] in names
        if r.get("through_rep"):
            assert r["through_rep"]["name"] in names
    # the bridge step names Andrew Foong; the sequence owner names Sam Patel; both are cards
    assert any("Andrew Foong" in s["action"] for s in plan["steps"]) and "Andrew Foong" in names
    assert "Sam Patel" in names
    # no sentence anywhere carries a dash the UI would have to clean up, and every card has both sentences
    for p in people.values():
        assert p["how_known"].endswith(".") and p["why_relevant"].endswith(".")
        assert "—" not in json.dumps(p)
        assert all(set(r) == REL_KEYS for r in p["relations"]) and all(set(e) == EV_KEYS for e in p["evidence"])
    # every capitalised first name the prose uses that belongs to a plan person is wrapped (first names are unique here)
    firsts = {p["name"].split()[0] for p in people.values()}
    for text in _texts(plan):
        for w in re.findall(r"\b[A-Z][a-z]+\b", text):
            if w in firsts:
                assert w in names


def test_bridge_person_is_a_devin_customer(plan: dict[str, Any]) -> None:
    andrew = plan["people"]["in/andrewfoong"]
    assert andrew["kind"] == "bridge" and andrew["company"] == "Eight Sleep" and andrew["title"] == "Vice President of Engineering"
    assert andrew["known_by"] == {"rep": "tester", "name": "Test Rep"} and andrew["connected_since"] == "2026-06"
    assert andrew["how_known"] == "You have been connected on LinkedIn since Jun 2026; Andrew is Vice President of Engineering at Eight Sleep."
    assert andrew["why_relevant"].startswith("Andrew is Vice President of Engineering at Eight Sleep, a Devin customer (case study, Sep 2025)")
    assert "Ford Motor Company's engineering side" in andrew["why_relevant"]
    rel = [r for r in andrew["relations"] if r["kind"] == "customer_of_devin"]
    assert rel and rel[0]["to"] is None and rel[0]["last_at"] == "2025-09" and "Eight Sleep is a Devin customer" in rel[0]["text"]
    assert any(e["source"] == "context/customers.yaml" and e["url"] == "https://devin.ai/customers/eight-sleep" for e in andrew["evidence"])
    assert any(e["source"] == "rep_network:tester" and "connected 17 Jun 2026" in e["text"] for e in andrew["evidence"])


def test_connector_known_through_a_colleague(plan: dict[str, Any]) -> None:
    people = plan["people"]
    elena = people["in/elenavasqueztoro"]
    assert elena["kind"] == "connector" and elena["known_by"] == {"rep": "sam", "name": "Sam Patel"} and elena["connected_since"] == "2026-06"
    assert elena["how_known"].startswith("Your colleague Sam Patel has been connected to Elena on LinkedIn since Jun 2026")
    assert "can introduce you to" in elena["why_relevant"]
    # Sam is one card whether the plan names him as the network owner or as the CRM sequence owner (sam.patel@cognition.com)
    sam_keys = [k for k, p in people.items() if p["name"] == "Sam Patel"]
    assert sam_keys == [person_key("Sam Patel", rep_id="sam")]
    sam = people[sam_keys[0]]
    assert sam["kind"] == "colleague" and sam["company"] == "Cognition" and sam["how_known"].startswith("Sam Patel is your colleague at Cognition")
    assert any(r["kind"] == "connected_to" and r["to"] == "in/elenavasqueztoro" for r in sam["relations"])
    assert any(r["kind"] == "engages_with" and "sequence" in r["text"] for r in sam["relations"])
    assert "connected on LinkedIn to Elena Vasquez-Toro" in sam["why_relevant"]
    assert any(r["kind"] == "connected_to" and r["to"] == sam_keys[0] for r in elena["relations"])
    # a route through her to a target gives both ends a works_with relation
    tid = next(t["contact_id"] for t in plan["targets"] if t["route"]["via_name"] == "Elena Vasquez-Toro")
    assert any(r["kind"] == "works_with" and r["to"] == tid for r in elena["relations"])
    assert any(r["kind"] == "works_with" and r["to"] == "in/elenavasqueztoro" for r in people[tid]["relations"])
    assert people[tid]["why_relevant"].endswith("the way in is through Elena Vasquez-Toro.")


def test_engagement_edges_count_both_directions_and_profile_overlap() -> None:
    """Pure build: two contacts who react to each other's posts, one who used to work with the other."""
    acct = Account(domain="ford.com", name="Ford Motor Company")
    contacts = [
        Contact(id="a", account_domain="ford.com", name="Suresh Kandula", title="CTO", linkedin_url="https://www.linkedin.com/in/nsk", buying_role="economic_buyer"),
        Contact(id="b", account_domain="ford.com", name="Parshuram Limaye", title="SVP", linkedin_url="https://www.linkedin.com/in/parshuramlimaye", buying_role="champion"),
    ]
    cold = {"type": "cold", "via_name": None, "relationship": "cold", "strength": "none", "_kind": "cold", "_direct": False}
    targets = [{"contact_id": c.id, "name": c.name, "title": c.title, "role": c.buying_role, "linkedin": c.linkedin_url, "photo": None,
                "route": dict(cold), "prior_touches": [], "next_step": "x"} for c in contacts]
    out = build_people(account=acct, rep="tester", rep_name="Test Rep", contacts=contacts, existing=[], network=NetworkMap(rep_id="tester"),
                       colleague_nets=[], targets=targets, bridge=None, run_id=None)
    a, b = out["people"]["a"], out["people"]["b"]
    ab = [r for r in a["relations"] if r["kind"] == "engages_with" and r["to"] == "b"]
    assert ab and any(r["text"].startswith("Reacts to Parshuram's posts: 3") and r["count"] == 3 and r["last_at"] == "2026-05" for r in ab)
    assert any(r["text"].startswith("Parshuram reacts to their posts: 5") and r["count"] == 5 for r in ab)
    assert any(r["kind"] == "engages_with" and r["to"] == "a" and r["text"].startswith("Reacts to Suresh's posts: 5") for r in b["relations"])
    assert any(e["source"] == "crustdata.social_post" and e["url"] for e in a["evidence"])
    assert a["how_known"] == "No one at Cognition is connected to Suresh on LinkedIn yet; Suresh is CTO at Ford Motor Company."
    assert a["why_relevant"].endswith("the economic buyer this plan targets; no one at Cognition knows them yet, so this one starts cold.")
    assert sorted(m["text"] for m in out["mentions"]) == ["Parshuram", "Parshuram Limaye", "Suresh", "Suresh Kandula"]
