"""Tie strength and reciprocity (ara.researchers.ties), colleague edges and colleague warm routes. Offline."""
from __future__ import annotations

from datetime import date, timedelta

from ara.researchers.colleagues import _Builder, merge_edges, profile_edges
from ara.researchers.ties import (
    ICP_MANAGER_BOOST,
    RECIPROCAL_BOOST,
    STRENGTH_SCALE,
    apply_ties,
    compute_ties,
    decay,
    is_strong_tie,
)
from ara.researchers.warm_paths import colleague_routes, rank_paths
from ara.schemas import (
    Account,
    Contact,
    PersonBackground,
    PersonRole,
    PersonSchool,
    RelationshipEdge,
    WarmPath,
)

TODAY = date(2026, 10, 8)
ACCT = Account(domain="ford.com", name="Ford Motor Company", crustdata_company_id=681811)


def _d(days_ago: int) -> str:
    return (TODAY - timedelta(days=days_ago)).isoformat()


def _c(cid: str, name: str, fit: float = 0.3, role: str = "adjacent", manager: str | None = None) -> Contact:
    return Contact(id=cid, account_domain="ford.com", name=name, linkedin_url=f"https://www.linkedin.com/in/{cid}",
                   persona_fit=fit, buying_role=role, manager_id=manager)


def _e(src: Contact, dst: Contact, kind: str = "comment", at: str | None = None) -> RelationshipEdge:
    return RelationshipEdge(src_name=src.name, src_url=src.linkedin_url, src_company="Ford Motor Company", dst_name=dst.name,
                            dst_url=dst.linkedin_url, dst_company="Ford Motor Company", kind=kind, at=at or _d(10),
                            post_url=f"https://www.linkedin.com/posts/{dst.id}-{kind}-{at}")


MGR = _c("mgr", "Maria Lopez", fit=0.8, role="champion")
EMP = _c("emp", "Evan Park", manager="mgr")
PEER = _c("peer", "Pat Quinn")
PEOPLE = [MGR, EMP, PEER]


def _tie(edges: list[RelationshipEdge]):
    ties = compute_ties(edges, PEOPLE, today=TODAY)
    assert len(ties) == 1
    return next(iter(ties.values()))


def test_one_way_vs_two_way_vs_two_way_with_icp_manager():
    one_way = _tie([_e(EMP, PEER)])
    two_way = _tie([_e(EMP, PEER), _e(PEER, EMP, "reaction")])
    icp_mgr = _tie([_e(EMP, MGR), _e(MGR, EMP, "reaction")])
    assert not one_way.reciprocal and two_way.reciprocal and icp_mgr.reciprocal
    assert icp_mgr.icp_manager == "mgr" and two_way.icp_manager is None
    assert one_way.strength < two_way.strength < icp_mgr.strength
    assert icp_mgr.reason.startswith("strong: two-way with Maria")
    raw = 2.0 * decay(_d(10), today=TODAY) + 1.0 * decay(_d(10), today=TODAY)
    assert two_way.strength == round(raw / STRENGTH_SCALE * RECIPROCAL_BOOST, 3)
    assert icp_mgr.strength == round(raw / STRENGTH_SCALE * RECIPROCAL_BOOST * ICP_MANAGER_BOOST, 3)


def test_reply_is_two_way_on_its_own_and_window_is_180_days():
    assert _tie([_e(MGR, EMP, "reply")]).reciprocal
    far = _tie([_e(EMP, PEER, at=_d(10)), _e(PEER, EMP, "reaction", at=_d(300))])
    assert not far.reciprocal


def test_icp_boost_needs_the_reporting_line():
    # Peer is ICP-fit but not in Evan's reporting line: two-way, no ICP-manager boost
    icp_peer = _c("peer", "Pat Quinn", fit=0.9, role="economic_buyer")
    t = compute_ties([_e(EMP, icp_peer), _e(icp_peer, EMP, "reaction")], [MGR, EMP, icp_peer], today=TODAY)
    (tie,) = t.values()
    assert tie.reciprocal and tie.icp_manager is None


def test_decay_halves_every_180_days():
    assert decay(_d(0), today=TODAY) == 1.0
    assert decay(_d(180), today=TODAY) == 0.5
    assert decay(None, today=TODAY) == round(0.5 ** (365 / 180), 4)
    fresh, old = _tie([_e(EMP, PEER, at=_d(1))]), _tie([_e(EMP, PEER, at=_d(360))])
    assert old.strength < fresh.strength


def test_strength_caps_at_one():
    t = _tie([_e(EMP, MGR, at=_d(i)) for i in range(20)] + [_e(MGR, EMP, "reply", at=_d(1))])
    assert t.strength == 1.0


def test_apply_ties_writes_fields_and_old_edges_load_without_them():
    old = RelationshipEdge.model_validate({"src_name": "A", "dst_name": "B", "kind": "reaction"})
    assert old.reciprocal is False and old.strength == 0.0 and old.strength_reason == ""
    edges = [_e(EMP, PEER), _e(PEER, EMP, "reaction")]
    apply_ties(edges, PEOPLE, today=TODAY)
    assert all(e.reciprocal and e.strength > 0 and "two-way" in e.strength_reason for e in edges)


def test_strong_tie_rules():
    assert is_strong_tie(_tie([_e(EMP, PEER), _e(PEER, EMP, "reaction")]), today=TODAY)  # two-way
    assert is_strong_tie(_tie([_e(EMP, PEER, at=_d(i)) for i in (1, 2, 3)]), today=TODAY)  # 3 comments
    assert not is_strong_tie(_tie([_e(EMP, PEER, "reaction", at=_d(170))]), today=TODAY)  # one old reaction


def test_colleague_routes_rank_two_way_above_one_way():
    target_a = _c("ta", "Tara Adams", fit=0.8, role="champion")
    target_b = _c("tb", "Tom Baker", fit=0.8, role="champion")
    via_a, via_b = _c("va", "Vic Allen"), _c("vb", "Val Brown")
    people = [target_a, target_b, via_a, via_b]
    edges = [_e(via_a, target_a, "comment"), _e(target_a, via_a, "reaction"),  # two-way
             _e(via_b, target_b, "comment"), _e(via_b, target_b, "reaction")]  # one-way, same base
    ties = apply_ties(edges, people, today=TODAY)
    routes = colleague_routes(ACCT, people, ties)
    assert [r.target_contact_id for r in routes[:2]] == ["ta", "tb"]
    assert routes[0].reciprocity and "comment on each other's posts" in routes[0].route
    assert "one way so far" in routes[1].route


def test_rank_paths_breaks_score_ties_on_reciprocity():
    mk = lambda i, r: WarmPath(id=i, account_domain="x", type="colleague_bridge", via="v", route="r", score=0.4, reciprocity=r, evidence=[])
    assert [p.id for p in rank_paths([mk("one", False), mk("two", True)])] == ["two", "one"]


def test_builder_keeps_only_colleague_edges_and_finds_replies():
    b = _Builder(ACCT, PEOPLE)
    post = {"share_url": "https://www.linkedin.com/posts/x", "date_posted": _d(5), "text": "Shipping the new platform",
            "actor": {"name": "Maria Lopez", "professional_network_url": "https://www.linkedin.com/in/mgr", "actor_type": "person"},
            "reactors": [{"reaction_type": "LIKE", "reactor": {"name": "Evan Park", "company": "Ford Motor Company"}},
                         {"reaction_type": "LIKE", "reactor": {"name": "Someone Else", "company": "Acme Corp"}}],
            "comments": [{"comment_text": "Great work team", "created_at": _d(5), "commenter": {"name": "Jo Smith", "company": "Ford Motor Company"}},
                         {"comment_text": "Thanks Jo, couldn't have done it without you", "created_at": _d(4), "commenter": {"name": "Maria Lopez"}}]}
    b.post(post)
    kinds = sorted((e.src_name, e.kind) for e in b.edges)
    assert kinds == [("Evan Park", "reaction"), ("Jo Smith", "comment"), ("Maria Lopez", "reply")]
    reply = next(e for e in b.edges if e.kind == "reply")
    assert reply.dst_name == "Jo Smith" and "Thanks Jo" in (reply.text or "")


def test_profile_edges_and_merge():
    x = _c("x", "Xan Y")
    y = _c("y", "Yul Z")
    x.background = PersonBackground(roles=[PersonRole(company="Acme", company_id=5, start="2015-01-01", end="2018-01-01")],
                                    schools=[PersonSchool(school="MIT", start_year=2008, end_year=2012)])
    y.background = PersonBackground(roles=[PersonRole(company="Acme", company_id=5, start="2016-01-01", end="2019-01-01"),
                                           PersonRole(company="Ford Motor Company", company_id=681811, start="2019-01-01", current=True)],
                                    schools=[PersonSchool(school="MIT", start_year=2010, end_year=2014)])
    edges = profile_edges([x, y], ACCT, today=TODAY)
    assert sorted(e.kind for e in edges) == ["same_school", "worked_together"]
    assert merge_edges(edges, edges) == edges
    t = compute_ties(edges, [x, y], today=TODAY)
    (tie,) = t.values()
    assert not tie.reciprocal and 0 < tie.strength < 0.2 and "no engagement seen" in tie.reason
