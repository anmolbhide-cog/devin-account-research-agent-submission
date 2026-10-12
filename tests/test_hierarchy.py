"""Inferred reporting tree (ara.researchers.hierarchy). Offline: synthetic contacts and engagement edges where the
right tree is obvious."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from ara.researchers.hierarchy import (
    MIN_CONF,
    RANK_NAMES,
    W_ONE_WAY,
    W_TWO_WAY,
    apply_hierarchy,
    chart_payload,
    infer_hierarchy,
    score_line,
    title_rank,
)
from ara.schemas import Account, Contact, RelationshipEdge

TODAY = date(2026, 10, 8)
ACCT = Account(domain="acme.com", name="Acme", crustdata_company_id=1)
ENG = "Engineering & Technology"


def _d(days_ago: int) -> str:
    return (TODAY - timedelta(days=days_ago)).isoformat()


def _c(cid: str, name: str, title: str, seniority: str | None = None, sub: str | None = None, dept: str | None = ENG,
       role: str = "wider_net", fit: float = 0.3, anchor: bool = False, start: str | None = None, followers: int = 0,
       manager: str | None = None, mconf: float = 0.0) -> Contact:
    return Contact(id=cid, account_domain="acme.com", name=name, title=title, seniority=seniority, department=dept,
                   sub_department=sub, buying_role=role, persona_fit=fit, is_anchor=anchor, start_date=start,
                   followers=followers, linkedin_url=f"https://www.linkedin.com/in/{cid}", rank_score=fit,
                   manager_id=manager, manager_confidence=mconf)


def _e(src: Contact, dst: Contact, kind: str = "comment", days: int = 10) -> RelationshipEdge:
    return RelationshipEdge(src_name=src.name, src_url=src.linkedin_url, src_company="Acme", dst_name=dst.name,
                            dst_url=dst.linkedin_url, dst_company="Acme", kind=kind, at=_d(days),
                            post_url=f"https://www.linkedin.com/posts/{dst.id}-{kind}-{days}")


# ---------------------------------------------------------------------------------------------------------------
# the obvious org: CEO > CTO > VP Platform Engineering > Director, Platform Engineering > Senior Manager > engineer
# ---------------------------------------------------------------------------------------------------------------
CEO = _c("ceo", "Alex Chief", "Chief Executive Officer", "CXO", dept="Executive Leadership", followers=50_000, start="2015-01-01")
CTO = _c("cto", "Casey Tech", "Chief Technology Officer", "CXO", sub="IT Leadership & Management", role="economic_buyer", fit=0.9,
         anchor=True, start="2018-01-01", followers=8000)
VP = _c("vp", "Vera Platform", "VP Platform Engineering", "Vice President", sub="Cloud & DevOps Engineering", role="champion", fit=0.9,
        anchor=True, start="2019-06-01", followers=3000)
DIR = _c("dir", "Dana Director", "Director, Platform Engineering", "Director", sub="Cloud & DevOps Engineering", role="champion",
         fit=0.8, anchor=True, start="2021-03-01")
SRM = _c("srm", "Sam Manager", "Senior Manager, Platform Engineering", "Experienced Manager", sub="Cloud & DevOps Engineering",
         role="technical_evaluator", fit=0.5, start="2022-01-01")
ENGR = _c("eng", "Eli Engineer", "Senior Platform Engineer", "Senior", sub="Cloud & DevOps Engineering", start="2023-01-01")
PEER_VP = _c("vp2", "Pat Peer", "VP Data Platform Engineering", "Vice President", sub="Data Engineering & Analytics", role="champion",
             fit=0.7, anchor=True, start="2020-01-01")
HR = _c("hr", "Harper People", "VP Human Resources", "Vice President", sub="People & HR", dept="People & HR")
CHIEF_OF_STAFF = _c("cos", "Chris Staff", "Chief of Staff to the CTO", "Director", sub="IT Leadership & Management", start="2020-01-01")
ORG = [CEO, CTO, VP, DIR, SRM, ENGR, PEER_VP, HR, CHIEF_OF_STAFF]


def _tree(contacts: list[Contact], edges: list[RelationshipEdge] | None = None, **kw):
    h = infer_hierarchy(contacts, edges or [], ACCT, today=TODAY, **kw)
    return h, {cid: ln.manager_id for cid, ln in h.lines.items()}


@pytest.mark.parametrize("title,seniority,rank", [
    ("Chief Executive Officer", "CXO", 10),
    ("Chief Technology Officer", "CXO", 9),
    ("CTO, Enterprise Platform Engineering", "CXO", 9),
    ("SVP - Global Head of Cloud Transformation", "Vice President", 8),
    ("Managing Vice President of Engineering", "Vice President", 8),
    ("VP Platform Engineering", "Vice President", 7),
    ("Senior Director, AI Engineering", "Director", 6),
    ("Head of Software Engineering", "Director", 6),
    ("Director of AI Engineering", "Director", 5),
    ("Chief Engineer - Technology Platforms", "CXO", 5),  # an automotive program chief, not a C-level
    ("Chief of Staff to the CTO", "Director", 5),  # the CTO's office, not a CTO
    ("Office of the CIO, Program Lead", "Senior", 2),
    ("Senior Manager, Platform Engineering", "Experienced Manager", 4),
    ("AI Engineering Manager", "Entry Level Manager", 3),
    ("Technical Program Manager", "Entry Level Manager", 2),  # an IC role with "manager" in it
    ("Principal Engineer", "Senior", 2),
    ("Senior Software Engineer", "Entry Level Manager", 1),  # Crustdata's manager label does not make an IC a manager
    (None, "Vice President", 7),
    (None, None, 0),
])
def test_title_ladder(title, seniority, rank):
    assert title_rank(title, seniority) == rank, RANK_NAMES[title_rank(title, seniority)]


def test_obvious_tree_is_recovered():
    h, mgr = _tree(ORG)
    assert mgr["vp"] == "cto" and mgr["dir"] == "vp" and mgr["srm"] == "dir" and mgr["eng"] == "srm"
    assert mgr["cto"] == "ceo" and h.roots == ["ceo"]
    assert h.top_leader_id == "cto" and h.ceo_id == "ceo"
    assert set(h.tree) >= {"ceo", "cto", "vp", "dir", "srm", "eng"}
    assert "hr" not in h.tree  # off-domain, never a report of a technology leader
    for cid, ln in h.lines.items():
        assert 0 < ln.confidence <= 0.9
        assert ln.rationale.startswith("INFERRED")
        assert ln.rationale.count(".") == 1 and ln.rationale.endswith(".")  # one plain sentence
    assert h.lines["dir"].confidence >= MIN_CONF
    assert "names Vera's area" in h.lines["dir"].rationale  # "Director, Platform Engineering" under "VP Platform Engineering"
    assert "only plausible manager" in h.lines["dir"].rationale


def test_lateral_peer_is_never_a_manager_and_office_titles_attach_to_their_principal():
    h, mgr = _tree(ORG)
    assert mgr.get("vp2") != "vp" and mgr.get("vp") != "vp2"  # two VPs: neither manages the other
    assert mgr["cos"] == "cto" and "names Casey's office" in h.lines["cos"].rationale
    s, parts, _ = score_line(VP, PEER_VP)
    assert s == 0 and parts == {}  # same rung: no score at all
    s, parts, _ = score_line(ENGR, _c("lead", "Lee Lead", "Principal Platform Engineer", "Senior", sub="Cloud & DevOps Engineering"))
    assert s == 0  # a principal is an individual contributor, never a manager


def test_two_way_engagement_only_raises_an_already_plausible_line():
    base, _, _ = score_line(DIR, VP)
    two_way = [_e(DIR, VP, "comment"), _e(VP, DIR, "reaction")]
    boosted, parts, why = score_line(DIR, VP, ties=_ties(two_way, [DIR, VP]))
    assert boosted > base and parts["engagement"] >= W_TWO_WAY
    one_way, parts1, _ = score_line(DIR, VP, ties=_ties([_e(DIR, VP, "comment")], [DIR, VP]))
    assert parts1["engagement"] == W_ONE_WAY and base < one_way < boosted
    # the same two-way engagement between the engineer and the HR VP (above on the ladder, nothing else in common)
    # adds nothing: engagement never makes a line on its own
    hr_edges = [_e(ENGR, HR, "comment"), _e(HR, ENGR, "reaction")]
    s_hr, parts_hr, _ = score_line(ENGR, HR, ties=_ties(hr_edges, [ENGR, HR]))
    assert "engagement" not in parts_hr and s_hr < MIN_CONF
    h, mgr = _tree(ORG, hr_edges)
    assert mgr.get("eng") == "srm"


def test_existing_higher_confidence_line_is_kept():
    other_dir = _c("dir2", "Drew Other", "Director, Developer Experience", "Director", sub="Cloud & DevOps Engineering", manager="vp2", mconf=0.95)
    h, mgr = _tree(ORG + [other_dir])
    assert mgr["dir2"] == "vp2" and h.lines["dir2"].confidence == 0.95
    low = _c("dir3", "Dale Low", "Director, Platform Engineering Operations", "Director", sub="Cloud & DevOps Engineering", manager="vp2", mconf=0.2)
    h, mgr = _tree(ORG + [low])
    assert mgr["dir3"] == "vp" and h.lines["dir3"].confidence > 0.2  # the new inference beats a weaker existing line


def test_cap_holds_and_is_explained():
    many = [_c(f"m{i}", f"Mia Many{i}", "Senior Manager, Platform Engineering", "Experienced Manager", sub="Cloud & DevOps Engineering",
               fit=0.5, role="technical_evaluator") for i in range(40)]
    h, _ = _tree(ORG + many, max_nodes=12, reports_per_anchor=20)
    assert len(h.tree) == 12
    assert all(a in h.tree for a in ("cto", "vp", "dir", "vp2"))  # anchors always fit
    assert any("capped at 12" in n for n in h.notes)
    h2, _ = _tree(ORG + many, max_nodes=200, reports_per_anchor=50)
    assert len(h2.tree) < 200 and len(h2.tree) > 12


def test_apply_writes_fields_and_payload_shape():
    contacts = [c.model_copy(deep=True) for c in ORG]
    edges = [_e(DIR, VP, "comment"), _e(VP, DIR, "reply"), _e(SRM, VP, "reaction", 40)]
    h = apply_hierarchy(contacts, edges, ACCT, today=TODAY)
    by_id = {c.id: c for c in contacts}
    assert by_id["dir"].manager_id == "vp" and by_id["dir"].manager_confidence >= MIN_CONF
    assert by_id["dir"].manager_rationale.startswith("INFERRED")
    assert by_id["vp"].reports_count >= 1 and "dir" in by_id["vp"].closeness
    assert by_id["vp"].closeness["dir"]["reciprocal"] is True and by_id["vp"].closeness["dir"]["engagements"] == 2
    p = chart_payload(h, contacts, "acme.com", "run1")
    assert set(p) >= {"domain", "run_id", "generated_at", "roots", "nodes", "edges", "stats"}
    node = next(n for n in p["nodes"] if n["id"] == "dir")
    assert set(node) >= {"id", "name", "title", "role", "photo_url", "linkedin_url", "seniority", "department", "sub_department",
                         "persona_fit", "is_anchor", "manager_id", "manager_confidence", "manager_rationale", "reports",
                         "email_known", "phone_known"}
    assert node["manager_id"] == "vp" and node["role"] == "champion"
    kinds = {e["kind"] for e in p["edges"]}
    assert kinds == {"reports_to", "engagement"}
    eng = next(e for e in p["edges"] if e["kind"] == "engagement" and {e["src"], e["dst"]} == {"vp", "dir"})
    assert eng["reciprocal"] and eng["count"] == 2 and eng["items"][0]["post_url"]
    rep = next(e for e in p["edges"] if e["kind"] == "reports_to" and e["dst"] == "dir")
    assert rep["src"] == "vp" and 0 < rep["strength"] <= 0.9 and rep["reason"].startswith("INFERRED")
    assert p["stats"]["people_in_account"] == len(contacts) and p["stats"]["nodes"] == len(h.tree)
    assert p["nodes"][0]["is_anchor"]  # anchors first, in approach order (champions before the economic buyer)
    assert p["nodes"][0]["id"] == "vp" and p["nodes"][3]["id"] == "cto"


def _ties(edges, contacts):
    from ara.researchers.ties import compute_ties
    return compute_ties(edges, contacts, today=TODAY)
