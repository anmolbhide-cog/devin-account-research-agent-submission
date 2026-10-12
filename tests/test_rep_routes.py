"""Profile similarity scoring and likely-mutual proxy labelling (ara.reps.similarity, ara.reps.mutuals)."""
from __future__ import annotations

from ara.network.connections import Connection, NetworkMap
from ara.reps.background import Job, RepBackground, School
from ara.reps.mutuals import ENGAGEMENT_FLOOR, PROXY_LABEL, mutual_paths, name_key
from ara.reps.similarity import MIN_SIMILARITY, SIMILARITY_CAP, compare, metro_key, role_fit, similarity_paths
from ara.researchers.warm_paths import _merge_paths
from ara.schemas import Account, Contact, Evidence, WarmPath

ACCT = Account(domain="ford.com", name="Ford Motor Company", aliases=["Ford"])


def _bg(**kw) -> RepBackground:
    base = {"rep_id": "rep", "linkedin_url": "https://www.linkedin.com/in/rep-person", "name": "Rep Person",
                "location": "New York City Metropolitan Area",
                "jobs": [Job(company="Cognition", current=True, start="2026-01-01"),
                      Job(company="Amazon", company_id=1, start="2019-01-01", end="2021-06-01", title="SDE", location="Seattle, Washington",
                          industry="Software Development"),
                      Job(company="McKinsey & Company", company_id=2, start="2015-01-01", end="2016-01-01", industry="Business Consulting")],
                "schools": [School(school="University of California, Berkeley", start="2012", end="2016")],
                "skills": ["Strategy", "Leadership"], "posting_themes": ["Agentic AI in sales", "Hiring engineers"]}
    base.update(kw)
    return RepBackground(**base)


def _profile(jobs=(), schools=(), location="Dearborn, Michigan, United States", skills=()) -> dict:
    return {"basic_profile": {"location": {"raw": location}},
            "experience": {"employment_details": {"current": [{"name": "Ford Motor Company", "start_date": "2022-01-01"}],
                                                  "past": list(jobs)}},
            "education": {"schools": list(schools)}, "skills": {"professional_network_skills": list(skills)}}


def _contact(cid="t1", name="Tara Target", role="champion", fit=0.9, themes=(), url="https://www.linkedin.com/in/tara-target") -> Contact:
    return Contact(id=cid, account_domain="ford.com", name=name, title="Director, Platform Engineering", linkedin_url=url,
                   buying_role=role, persona_fit=fit, rank_score=0.9, is_anchor=True, posting_themes=list(themes))


# ---- similarity ---------------------------------------------------------------------------------------------
def test_overlapping_employer_is_strongest_reason():
    sim = compare(_bg(), _profile(jobs=[{"name": "Amazon", "crustdata_company_id": 1, "start_date": "2020-03-01", "end_date": "2022-01-01"}]))
    assert sim.strongest.kind == "employer_overlap"
    assert "Amazon at the same time" in sim.strongest.label
    assert any(r.kind == "alumni" for r in sim.reasons)


def test_employer_at_different_times_scores_lower_than_overlap():
    apart = compare(_bg(), _profile(jobs=[{"name": "Amazon", "start_date": "2010-01-01", "end_date": "2012-01-01"}]))
    together = compare(_bg(), _profile(jobs=[{"name": "Amazon", "start_date": "2020-01-01", "end_date": "2021-01-01"}]))
    assert apart.strongest.kind == "employer"
    assert apart.score < together.score


def test_school_years_metro_skills_industry_themes():
    c = _contact(themes=["Hiring platform engineers", "Cloud cost"])
    sim = compare(_bg(), _profile(schools=[{"school": "UC Berkeley", "start_year": 2014, "end_year": 2018},
                                           {"school": "University of California, Berkeley", "start_year": 2014, "end_year": 2018}],
                                  location="New York, New York, United States", skills=["Leadership"],
                                  jobs=[{"name": "Acme", "company_professional_network_industry": "Software Development"}]), c)
    kinds = {r.kind for r in sim.reasons}
    assert {"school_overlap", "metro", "skill", "industry", "theme"} <= kinds
    assert sim.score > 0.35


def test_skills_and_themes_alone_make_no_route():
    c = _contact(themes=["Hiring engineers"])
    paths = similarity_paths(ACCT, [c], _bg(), {"t1": _profile(skills=["Strategy", "Leadership"])})
    assert paths == []


def test_metro_aliases():
    assert metro_key("New York City Metropolitan Area") == metro_key("Brooklyn, New York") == "New York"
    assert metro_key("Dearborn, Michigan") == metro_key("Detroit Metropolitan Area") == "Detroit"


def test_similarity_route_ranked_by_role_fit_and_capped():
    prof = _profile(jobs=[{"name": "Amazon", "start_date": "2020-01-01", "end_date": "2021-01-01"}])
    champ = _contact("a", "Ann Champ", "champion", 1.0, url="https://www.linkedin.com/in/a")
    block = _contact("b", "Bob Block", "blocker", 1.0, url="https://www.linkedin.com/in/b")
    paths = similarity_paths(ACCT, [champ, block], _bg(), {"a": prof, "b": prof})
    assert [p.target_contact_id for p in paths] == ["a", "b"]
    assert all(p.score <= SIMILARITY_CAP for p in paths)
    assert paths[0].reasons[0].startswith("You both worked at Amazon")
    assert "Amazon" in paths[0].suggested_ask and paths[0].suggested_ask.startswith("Hi Ann")
    assert role_fit(champ) > role_fit(block)
    assert paths[0].similarity is not None and paths[0].similarity >= MIN_SIMILARITY


# ---- mutual proxies -------------------------------------------------------------------------------------------
def _net(*conns: Connection) -> NetworkMap:
    return NetworkMap(rep_id="rep", connections=list(conns))


def _post(*, reactors=(), comments=(), at="2026-09-20") -> dict:
    return {"share_url": "https://www.linkedin.com/posts/tara-1", "date_posted": at, "text": "Shipping our platform",
            "reactors": [{"reactor": r} for r in reactors], "comments": list(comments)}


def test_connection_engaging_with_target_is_labelled_likely_and_outranks_similarity():
    conn = Connection(id="in/sam-conn", name="Sam Conn", first="Sam", url="https://www.linkedin.com/in/sam-conn/", company="GitLab",
                      position="Solutions Architect", connected_on="01 Jan 2025")
    t = _contact()
    post = _post(comments=[{"commenter": {"name": "Sam Conn", "professional_network_url": "https://www.linkedin.com/in/sam-conn",
                                          "profile_picture_url": "https://img/sam.jpg"}, "comment_text": "Great work Tara"},
                           {"commenter": {"name": "Tara Target"}, "comment_text": "Thanks Sam!"}])
    paths = mutual_paths(ACCT, [t], "rep", _net(conn), {"t1": [post]}, [])
    assert len(paths) == 1
    p = paths[0]
    assert p.type == "mutual_connection" and p.connector and p.connector.basis == "engaged_with_target"
    assert p.connector.in_rep_network and p.connector.photo_url == "https://img/sam.jpg"
    assert p.proxy_label == PROXY_LABEL["engaged_with_target"] and "Not a confirmed" in p.proxy_label
    assert p.reciprocity is True and p.score > ENGAGEMENT_FLOOR > SIMILARITY_CAP
    assert p.suggested_ask.count(".") + p.suggested_ask.count("?") >= 2 and "Tara Target" in p.suggested_ask
    assert p.evidence[0].url == "https://www.linkedin.com/posts/tara-1"


def test_name_only_match_is_labelled_as_such():
    conn = Connection(id="in/sam-conn", name="Sam Conn", url="https://www.linkedin.com/in/sam-conn/", company="GitLab")
    post = _post(reactors=[{"name": "Sam Conn", "professional_network_url": "https://www.linkedin.com/in/ACoAAAxyz"}])
    p = mutual_paths(ACCT, [_contact()], "rep", _net(conn), {"t1": [post]}, [])[0]
    assert p.proxy_label == PROXY_LABEL["engaged_with_target_name"] and "name only" in p.proxy_label
    assert p.reciprocity is False


def test_shared_engager_and_colleague_proxies():
    colleague = Connection(id="in/pat", name="Pat Colleague", first="Pat", url="https://www.linkedin.com/in/pat/", company="Ford Motor Company",
                           position="Senior Manager Platform Engineering")
    t = _contact()
    eng = {"name": "Erin Both", "professional_network_url": "https://www.linkedin.com/in/erin-both", "headline": "Staff Engineer"}
    rep_post = _post(reactors=[eng])
    paths = mutual_paths(ACCT, [t], "rep", _net(colleague), {"t1": [_post(reactors=[eng])]}, [rep_post])
    by_basis = {p.connector.basis: p for p in paths}
    assert set(by_basis) == {"shared_engager", "colleague_at_account"}
    assert by_basis["shared_engager"].connector.in_rep_network is False
    assert by_basis["shared_engager"].score >= ENGAGEMENT_FLOOR > by_basis["colleague_at_account"].score
    assert all(p.proxy_label and p.proxy_label.startswith("Likely mutual") for p in paths)


def test_no_engagement_no_route_and_name_key():
    assert mutual_paths(ACCT, [_contact()], "rep", _net(), {"t1": [_post()]}, []) == []
    assert name_key("Dr. Jane Q. Doe, PhD") == "jane doe"


def test_mutual_supersedes_first_degree_and_old_rows_load():
    ev = [Evidence(source="x", tier=2)]
    fd = WarmPath(id="1", account_domain="ford.com", type="first_degree", target_contact_id="t1", via="Pat", via_url="https://www.linkedin.com/in/pat/",
                  route="r", score=0.4, evidence=ev)
    mu = WarmPath(id="2", account_domain="ford.com", type="mutual_connection", target_contact_id="t1", via="Pat",
                  via_url="https://www.linkedin.com/in/pat/", route="r", score=0.35, evidence=ev)
    assert [w.id for w in _merge_paths([fd, mu])] == ["2"]
    old = WarmPath.model_validate({"id": "3", "account_domain": "ford.com", "type": "vendor_cluster", "via": "GitLab", "route": "r",
                                   "score": 0.1, "evidence": [{"source": "x", "tier": 2}]})
    assert old.reasons == [] and old.connector is None and old.proxy_label is None


def test_colleague_proxy_needs_a_shared_functional_area():
    from ara.reps.mutuals import area_overlap
    assert area_overlap("Senior Recruiter Technology", "Managing Vice President, Technology Chief of Staff") == 0.0
    assert area_overlap("Software Engineer", "Chief Software Architect") == 0.0
    assert area_overlap("Director, Cloud Platform Engineering", "VP Cloud Platform Engineering Operations") == 1.0
    recruiter = Connection(id="in/r", name="Rae Recruiter", url="https://www.linkedin.com/in/r/", company="Ford", position="Senior Recruiter Technology")
    assert mutual_paths(ACCT, [_contact()], "rep", _net(recruiter), {}, []) == []
