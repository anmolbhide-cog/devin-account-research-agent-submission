"""Offline tests for module B (org map, engagers, warm paths). One live test gated on CRUSTDATA_API_KEY."""
from __future__ import annotations

import os

import pytest

from ara.researchers.engagers import classify_engager, company_from_headline, normalize_company
from ara.researchers.org import (background_from_profile, load_personas, off_domain_multiplier, pick_anchors, rank_contact, score_persona,
                                 seniority_weight, timing_boost, title_overlap)
from ara.researchers.warm_paths import community_tags, decay, route_availability, vendor_strength
from ara.schemas import Account, Contact, Evidence

FORD = Account(domain="ford.com", name="Ford Motor Company", crustdata_company_id=681811, employee_range="10001+")


def _c(name: str, title: str, seniority: str, dept: str | None = "Engineering & Technology", sub: str | None = None,
       start: str | None = None) -> Contact:
    role, fit, _ = score_persona(title, seniority, dept, sub)
    c = Contact(id=name.lower().replace(" ", "-"), account_domain="ford.com", name=name, title=title, seniority=seniority,
                department=dept, sub_department=sub, start_date=start, buying_role=role, persona_fit=fit,
                evidence=[Evidence(source="test", tier=2)])
    c.rank_score = rank_contact(c, FORD)
    return c



def test_background_from_profile_orders_roles_and_schools():
    p = {
        "basic_profile": {"profile_picture_permalink": "https://x/p.jpg"},
        "experience": {"employment_details": {
            "current": [{"crustdata_company_id": 681811, "title": "Sr. Director", "start_date": "2024-09-01T00:00:00",
                         "company_website": "https://www.ford.com/", "years_at_company": 6.5}],
            "past": [{"name": "Acme", "title": "Engineer", "start_date": "2010-01-01", "end_date": "2014-06-01"},
                     {"name": "Ford Motor Company", "crustdata_company_id": 681811, "title": "Manager",
                      "start_date": "2018-03-01", "end_date": "2024-08-31"},
                     {"name": "", "title": None}],
        }},
        "education": {"schools": [{"school": "MIT", "degree": "BS", "end_year": 2009}, {"school": "Stanford", "end_year": 2016},
                                  {"school": ""}]},
    }
    bg = background_from_profile(p, FORD)
    assert [r.company for r in bg.roles] == ["Ford Motor Company", "Ford Motor Company", "Acme"]
    assert bg.roles[0].current and bg.roles[0].end is None and bg.roles[0].domain == "ford.com"
    assert bg.roles[1].end == "2024-08-31"
    assert [s.school for s in bg.schools] == ["Stanford", "MIT"]
    assert bg.photo_url == "https://x/p.jpg" and bg.filled and bg.retrieved_at
    assert not background_from_profile({}, FORD).filled


# ---------------------------------------------------------------------------------------------------------------
# persona scoring
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("title,seniority,sub,role", [
    ("SVP - Global Head of Cloud Transformation, SRE and Developer Experience", "Vice President", "Cloud & DevOps Engineering", "champion"),
    ("Director, AI Governance and Acceleration", "Director", "Machine Learning & AI Engineering", "blocker"),
    ("Sr. Director, Enterprise AI Transformation Management", "Director", "Machine Learning & AI Engineering", "champion"),
    ("Chief Technology Officer", "CXO", None, "economic_buyer"),
    ("Chief Information Officer", "CXO", "IT Leadership & Management", "economic_buyer"),
    ("Chief Software Architect", "CXO", "Systems & Solutions Architecture", "economic_buyer"),
    ("Director of Platform Engineering", "Director", "Cloud & DevOps Engineering", "champion"),
    ("VP Developer Productivity", "Vice President", None, "champion"),
    ("Principal Software Engineer", "Senior", "Software Engineering", "technical_evaluator"),
    ("Enterprise Architect", "Director", "Systems & Solutions Architecture", "technical_evaluator"),
    ("Engineering Manager", "Experienced Manager", "Software Engineering", "technical_evaluator"),
    ("Chief Information Security Officer", "CXO", "Cybersecurity & Security Engineering", "blocker"),
    ("Head of Application Security", "Director", None, "blocker"),
    ("Director, Indirect Procurement", "Director", None, "blocker"),
    ("Commercial Counsel", "Senior", None, "blocker"),
    ("VP Data Platform", "Vice President", None, "adjacent"),
    ("Head of QA", "Director", None, "adjacent"),
    ("Chief AI Officer", "CXO", None, "adjacent"),
    ("Director of Innovation", "Director", None, "adjacent"),
])
def test_persona_roles(title, seniority, sub, role):
    got_role, fit, _ = score_persona(title, seniority, "Engineering & Technology" if sub else None, sub)
    assert got_role == role, (title, got_role, fit)
    assert fit >= 0.6


def test_persona_fit_is_bounded_and_deterministic():
    a = score_persona("VP Cloud Platform Engineering", "Vice President", "Engineering & Technology", None)
    b = score_persona("VP Cloud Platform Engineering", "Vice President", "Engineering & Technology", None)
    assert a == b
    assert 0.0 <= a[1] <= 1.0


def test_no_keyword_match_is_ambiguous_not_confident():
    role, fit, pat = score_persona("Vice President", "Vice President", "Engineering & Technology", "Software Engineering")
    assert pat == ""
    assert fit <= load_personas()["no_title_match_cap"]
    assert load_personas()["ambiguous"]["low"] <= fit <= load_personas()["ambiguous"]["high"]


def test_off_domain_titles_are_penalised():
    P = load_personas()
    assert off_domain_multiplier("Director, Offboard Cybersecurity", None, P) < 1.0
    assert off_domain_multiplier("Executive Assistant to CIO", None, P) <= 0.1
    assert off_domain_multiplier("Director of Platform Engineering", "Cloud & DevOps Engineering", P) == 1.0
    _, fit_vehicle, _ = score_persona("Director, Vehicle Cybersecurity", "Director", "Engineering & Technology", None)
    _, fit_it, _ = score_persona("Director, Information Security", "Director", "Engineering & Technology", None)
    assert fit_vehicle < fit_it


def test_timing_boost_and_size_band():
    from datetime import date, timedelta
    recent = (date.today() - timedelta(days=30)).isoformat()
    year = (date.today() - timedelta(days=300)).isoformat()
    old = (date.today() - timedelta(days=900)).isoformat()
    assert timing_boost(recent) == 1.3
    assert timing_boost(year) == 1.1
    assert timing_boost(old) == 1.0
    assert timing_boost(None) == 1.0
    # >5000 employees: VP/Director +4 points (= +0.10), CXO +3
    assert seniority_weight("Director", "Director of Platform Engineering", FORD) == pytest.approx(0.85 + 0.1)
    assert seniority_weight("CXO", "CTO", FORD) == pytest.approx(1.0 + 0.075)
    small = Account(domain="x.com", employee_range="11-50")
    assert seniority_weight("CXO", "Founder & CEO", small) == pytest.approx(1.0 + 9 / 40)


def test_hadi_saab_outranks_same_fit_without_timing():
    from datetime import date, timedelta
    saab = _c("Hadi Saab", "Sr. Director, Enterprise AI Transformation", "Director", sub="Machine Learning & AI Engineering",
              start=(date.today() - timedelta(days=40)).isoformat())
    peer = _c("Some Peer", "Sr. Director, Enterprise AI Transformation", "Director", sub="Machine Learning & AI Engineering",
              start="2022-01-01")
    assert saab.rank_score > peer.rank_score
    assert saab.rank_score == pytest.approx(peer.rank_score * 1.3, rel=1e-3)


def test_pick_anchors_spans_roles_and_reserves_blocker():
    cs = [_c(f"Champ {i}", "Director Platform Engineering", "Director", sub="Cloud & DevOps Engineering") for i in range(15)]
    cs.append(_c("Cynthia Gumbs", "Director, AI Governance and Acceleration", "Director", sub="Machine Learning & AI Engineering"))
    cs.append(_c("Suresh Kandula", "Chief Technology Officer", "CXO", sub="IT Leadership & Management"))
    anchors = pick_anchors(cs)
    assert 8 <= len(anchors) <= 12
    roles = {a.buying_role for a in anchors}
    assert {"champion", "blocker", "economic_buyer"} <= roles
    assert all(a.is_anchor for a in anchors)
    assert any(a.name == "Cynthia Gumbs" for a in anchors)


# ---------------------------------------------------------------------------------------------------------------
# engagers
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("headline,expected", [
    ("Enterprise Account Executive at Workday", "seller"),
    ("Staff Cloud SRE", "practitioner"),
    ("SVP, Cloud Transformation, SRE & Developer Experience at Ford Motor Company", "eng_leader"),
    ("Senior Technical Recruiter @ Google", "recruiter"),
    ("Reporter, The Information", "media"),
    ("Principal Analyst at Gartner", "media"),
    ("VP Engineering at Stripe", "eng_leader"),
    ("Software Engineer II at Microsoft", "practitioner"),
    ("Helping companies scale with AI | Founder", "seller"),
    ("Student at University of Michigan", "other"),
    ("Partnerships Lead at GitLab", "seller"),
    ("Chief Architect at Ford", "eng_leader"),
    ("Data Scientist, Netflix", "practitioner"),
    ("Engineering Manager at Datadog", "eng_leader"),
    ("VP Sales Engineering at Snowflake", "seller"),
    ("Podcast host | Software Engineering Daily", "media"),
])
def test_classify_engager(headline, expected):
    assert classify_engager(None, headline, None, None) == expected


def test_classify_engager_uses_title_and_handles_empty():
    assert classify_engager("A", None, "Director of Engineering", "X") == "eng_leader"
    assert classify_engager("A", None, None, None) == "other"
    assert classify_engager("Company", "12,345 followers", None, None) == "other"


@pytest.mark.parametrize("headline,expected", [
    ("Enterprise Account Executive at Workday", "Workday"),
    ("VP Engineering @ Stripe | ex-Google", "Stripe"),
    ("Director of Platform Engineering | GitLab", "GitLab"),
    ("GitLab | Staff Engineer", "GitLab"),
    ("Software Engineer, Netflix", "Netflix"),
    ("Senior Analyst at Infosys Limited | Power BI", "Infosys"),
    ("Head of AI @ Snowflake · Speaker", "Snowflake"),
    ("Account Executive at Datadog - we're hiring!", "Datadog"),
    ("Solutions Architect at GitLab's AI-powered DevSecOps Platform", "GitLab"),
    ("Staff Cloud SRE", None),
    ("Engineer at the moment", None),
    ("Strategic Planning| Transformation | Business Analytics | AI", None),
])
def test_company_from_headline(headline, expected):
    assert company_from_headline(headline) == expected


def test_normalize_company():
    assert normalize_company("Ford Motor Company") == normalize_company("Ford Motor Co.")
    assert normalize_company("Dell Technologies") == "dell"


# ---------------------------------------------------------------------------------------------------------------
# wider net overlap ranking
# ---------------------------------------------------------------------------------------------------------------
def test_title_overlap_ranks_reports_by_content_words():
    anchor = "SVP - Global Head of Cloud Transformation, SRE and Developer Experience"
    close = "Senior Director, Cloud Network, SRE, & Observability"
    far = "Senior Director, Marketing Analytics"
    none = "Director"
    assert title_overlap(anchor, close) > title_overlap(anchor, far)
    assert title_overlap(anchor, none) == 0.0
    assert title_overlap("Director of Platform Engineering", "Platform Engineering Manager") == 1.0
    ov = title_overlap(anchor, close)
    conf = 0.35 + 0.4 * ov + 0.1
    assert 0.35 < conf < 0.85


# ---------------------------------------------------------------------------------------------------------------
# warm path scoring helpers
# ---------------------------------------------------------------------------------------------------------------
def test_route_availability_tiers():
    assert route_availability("Cognizant", "vendor_cluster") == 0.7
    assert route_availability("Amazon Web Services (AWS)", "vendor_cluster") == 0.7
    assert route_availability("GitLab Inc.", "vendor_cluster") == 0.5
    assert route_availability("Google Cloud", "vendor_cluster") == 0.5
    assert route_availability("UKG", "vendor_cluster") == 0.3
    assert route_availability(None, "alumni_bridge") == 1.0


def test_vendor_strength_weights_and_decay():
    from datetime import date, timedelta
    fresh = date.today().isoformat()
    old = (date.today() - timedelta(days=180)).isoformat()
    assert decay(fresh) == 1.0
    assert decay(old) == pytest.approx(0.5, abs=0.01)
    eng_comment = vendor_strength([{"role_class": "eng_leader", "kind": "comment", "at": fresh}])
    seller_comment = vendor_strength([{"role_class": "seller", "kind": "comment", "at": fresh}])
    recruiter = vendor_strength([{"role_class": "recruiter", "kind": "comment", "at": fresh}])
    reaction = vendor_strength([{"role_class": "practitioner", "kind": "reaction", "at": fresh}])
    assert eng_comment == pytest.approx(0.5)
    assert reaction == pytest.approx(0.25)
    assert seller_comment == pytest.approx(0.1)
    assert recruiter == 0.0
    assert vendor_strength([{"role_class": "practitioner", "kind": "reaction", "at": old}]) < reaction


def test_community_tags_canonical():
    text = "Honored to be at #GoogleNext26 in Las Vegas for Google Cloud Next '26 and later KubeCon"
    tags = community_tags(text)
    assert "googlenext26" in tags and "kubecon" in tags
    assert len([t for t in tags if "next26" in t]) == 1


# ---------------------------------------------------------------------------------------------------------------
# live (gated)
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.skipif(not os.getenv("CRUSTDATA_API_KEY"), reason="needs CRUSTDATA_API_KEY")
def test_live_ford_limaye_is_anchor(tmp_path):
    from ara.researchers.org import map_buying_center
    acct = Account(domain="ford.com", name="Ford Motor Company", crustdata_company_id=681811, employee_range="10001+")
    contacts = map_buying_center(acct, run_id="test-ford-live", mode="watch")
    anchors = {c.name: c for c in contacts if c.is_anchor}
    assert "Parshuram Limaye" in anchors
    assert anchors["Parshuram Limaye"].buying_role == "champion"
    gumbs = next((c for c in contacts if c.name == "Cynthia Gumbs"), None)
    assert gumbs is not None and gumbs.buying_role == "blocker"
    assert all(c.evidence for c in contacts)
    wider = [c for c in contacts if c.buying_role == "wider_net"]
    assert all(c.manager_id and "INFERRED" in c.manager_rationale for c in wider)


# ---------------------------------------------------------------------------------------------------------------
# warm-path faces and contact details
# ---------------------------------------------------------------------------------------------------------------
class _FakeCd:
    """Stands in for Crustdata: screener rows for faces, contact-enrich rows for email and phone."""

    def __init__(self) -> None:
        from ara.schemas import CostLedger
        self.ledger = CostLedger()
        self.photo_calls: list[list[str]] = []

    def person_photos(self, urls: list[str]) -> list[dict]:
        self.photo_calls.append(urls)
        return [{"linkedin_flagship_url": "https://www.linkedin.com/in/sam-amorin", "name": "Samuel Amorin",
                 "title": "Product Manager", "profile_picture_permalink": "https://crustdata-media.example/sam.jpg",
                 "query_linkedin_profile_urn_or_slug": ["sam-amorin"]},
                {"linkedin_flagship_url": "https://www.linkedin.com/in/charity-quinn", "name": "Charity Quinn",
                 "profile_picture_permalink": "", "profile_picture_url": ""}]

    def person_contact_enrich(self, urls: list[str], fields: list[str] | None = None) -> list[dict]:
        return [{"matched_on": "https://www.linkedin.com/in/sam-amorin/", "match_status": "matched",
                 "matches": [{"person_data": {"contact": {"business_emails": [{"email": "sam@example.com"}],
                                                          "phone_numbers": ["+1 555 0100"]}}}]}]


def _wp(via: str, url: str | None, type_: str = "prior_exposure"):
    from ara.schemas import WarmPath
    return WarmPath(id=via, account_domain="capitalone.com", type=type_, via=via, via_url=url, route="r", score=0.4,
                    evidence=[Evidence(source="test", tier=2)])


def test_enrich_via_people_fills_face_email_phone_and_keeps_via_title():
    from ara.researchers.warm_paths import enrich_via_people
    cd = _FakeCd()
    paths = [_wp("Samuel Amorin (Product Manager - AI Enablement), formerly at Citi", "https://www.linkedin.com/in/sam-amorin"),
             _wp("Charity Quinn (Applied AI Engineer, Cognition; ex-Capital One)", "https://linkedin.com/in/charity-quinn",
                 "alumni_bridge"),
             _wp("Cigna", None, "vendor_cluster")]
    out = enrich_via_people(cd, paths)  # type: ignore[arg-type]
    sam, charity, vendor = out
    assert sam.via_name == "Samuel Amorin"
    assert sam.via_title == "Product Manager - AI Enablement, formerly at Citi"   # the route's context beats the bare title
    assert sam.via_photo_url == "https://crustdata-media.example/sam.jpg"
    assert (sam.via_email, sam.via_phone) == ("sam@example.com", "+1 555 0100")
    assert charity.via_name == "Charity Quinn" and charity.via_photo_url is None   # empty permalink stays None
    assert vendor.via_name is None and vendor.via_email is None                    # vendor routes are untouched
    assert len(cd.photo_calls) == 1 and len(cd.photo_calls[0]) == 2                # one batched call for both people
