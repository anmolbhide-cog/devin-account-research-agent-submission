"""Offline tests for deep enrichment parsing (ara.researchers.deep): full profiles, contact details, a year of posts,
live engager fill, new engagers and employer / school domains."""
from __future__ import annotations

import pytest

from ara.researchers import deep
from ara.schemas import Account, Contact

ACCT = Account(domain="ford.com", name="Ford Motor Company", crustdata_company_id=681811)


@pytest.fixture(autouse=True)
def _raw_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(deep, "_raw_dir", lambda domain: tmp_path)


def _c(name: str, url: str | None, cid: str | None = None) -> Contact:
    return Contact(id=cid or name.lower().replace(" ", "-"), account_domain="ford.com", name=name, linkedin_url=url)


def _profile(cid: int = 681811) -> dict:
    return {
        "crustdata_person_id": 42,
        "basic_profile": {"name": "Hadi Saab", "headline": "Sr Director AI", "summary": "About me", "languages": ["English"],
                          "profile_picture_permalink": "https://crustdata-media/p/hadi.jpg", "location": {"raw": "Dearborn, MI"},
                          "current_title": "Sr. Director"},
        "professional_network": {"followers": 4303, "connections": 4035, "headline": "Senior Director, Enterprise AI"},
        "skills": {"professional_network_skills": ["Strategy", "Six Sigma"]},
        "social_handles": {"professional_network_identifier": {"profile_url": "https://www.linkedin.com/in/hadisaab"}},
        "experience": {"employment_details": {
            "current": [{"name": "Ford Motor Company", "title": "Sr. Director", "crustdata_company_id": cid,
                         "company_website": "https://www.careers.ford.com/", "company_website_domain": "ford.com",
                         "company_profile_picture_permalink": "https://crustdata-media/c/ford.jpg",
                         "start_date": "2026-09-01T00:00:00+00:00", "seniority_level": "Director"}],
            "past": [{"name": "Bosch", "title": "Engineer", "crustdata_company_id": 7, "company_website_domain": "bosch.com",
                      "start_date": "2010-01-01", "end_date": "2014-01-01"}]}},
        "education": {"schools": [{"school": "MIT", "degree": "Certificate", "field_of_study": "Systems", "end_year": 2018,
                                   "institute_logo_permalink": "https://crustdata-media/c/mit.jpg", "professional_network_id": "1503"}]},
    }


def test_full_profile_fills_career_schools_skills_and_keeps_local_face():
    c = _c("Hadi Saab", "https://www.linkedin.com/in/hadisaab")
    c.photo_url = "/faces/abc.jpg"
    deep.apply_full_profile(c, _profile(), ACCT)
    assert c.photo_url == "/faces/abc.jpg"  # a downloaded face is never replaced by a remote link
    assert c.background.photo_url == "https://crustdata-media/p/hadi.jpg"
    assert c.headline == "Senior Director, Enterprise AI" and c.summary == "About me"
    assert (c.followers, c.connections, c.location) == (4303, 4035, "Dearborn, MI")
    cur, past = c.background.roles
    assert cur.current and cur.domain == "ford.com" and cur.logo_url == "https://crustdata-media/c/ford.jpg"
    assert past.domain == "bosch.com" and past.end == "2014-01-01"
    s = c.background.schools[0]
    assert (s.school, s.field_of_study, s.linkedin_id, s.logo_url) == ("MIT", "Systems", "1503", "https://crustdata-media/c/mit.jpg")
    assert c.background.skills == ["Strategy", "Six Sigma"] and c.background.languages == ["English"]


class FakeCD:
    def __init__(self):
        self.calls: list[tuple[str, object]] = []
        self.ledger = type("L", (), {"crustdata_credits": 0.0})()

    def person_enrich_batch(self, urls, fields=None):
        self.calls.append(("enrich", list(urls)))
        return [{"matched_on": u, "match_status": "matched", "matches": [{"person_data": _profile()}]} for u in urls if "hadisaab" in u] + [
            {"matched_on": u, "match_status": "not_found", "matches": []} for u in urls if "hadisaab" not in u]

    def person_contact_enrich(self, urls, fields=None):
        self.calls.append(("contact", list(urls)))
        rows = []
        for u in urls:
            ct = {"business_emails": [{"email": "hsaab@ford.com"}], "phone_numbers": ["+1 313 555 0100"]} if "hadisaab" in u else {}
            rows.append({"matched_on": u, "match_status": "matched", "matches": [{"person_data": {"contact": ct}}]})
        return rows


def test_enrich_full_profiles_batches_and_skips_unmatched():
    a, b = _c("Hadi Saab", "https://www.linkedin.com/in/hadisaab/"), _c("Nobody", "https://www.linkedin.com/in/nobody")
    cd = FakeCD()
    got = deep.enrich_full_profiles(cd, ACCT, [a, b, _c("No Url", None)])
    assert "hadisaab" in got and a.background.skills and not b.background.roles
    assert cd.calls == [("enrich", ["https://www.linkedin.com/in/hadisaab/", "https://www.linkedin.com/in/nobody"])]


def test_enrich_full_profiles_respects_the_balance():
    cd = FakeCD()
    deep.enrich_full_profiles(cd, ACCT, [_c("Hadi Saab", "https://www.linkedin.com/in/hadisaab")], keep_going=lambda cost: False)
    assert cd.calls == []


def test_contact_details_dedupes_by_slug_and_records_empty_answers():
    cd = FakeCD()
    out = deep.enrich_contact_details(cd, "ford.com", ["https://www.linkedin.com/in/hadisaab", "https://linkedin.com/in/HadiSaab/",
                                                       "https://www.linkedin.com/in/nobody"])
    assert out["hadisaab"] == ("hsaab@ford.com", "+1 313 555 0100")
    assert out["nobody"] == (None, None)
    assert len(cd.calls) == 1 and len(cd.calls[0][1]) == 2


@pytest.mark.parametrize("ct,email,phone", [
    ({"business_emails": ["a@x.com"], "phone_numbers": [{"number": "+1 2"}]}, "a@x.com", "+1 2"),
    ({"business_emails": [{"value": "b@x.com"}], "phone_numbers": [" "]}, "b@x.com", None),
    ({"business_emails": ["not-an-email"]}, None, None),
])
def test_first_email_and_phone_shapes(ct, email, phone):
    assert deep.first_email(ct) == email and deep.first_phone(ct) == phone


def _post(url: str, author: str, r: int, c: int, reactors=None, comments=None, at: str = "2026-07-01") -> dict:
    return {"share_url": url, "date_posted": at, "post_type": "original", "text": "Shipping a new platform today " * 3,
            "actor": {"name": author, "professional_network_url": f"https://www.linkedin.com/in/{author.split()[0].lower()}",
                      "actor_type": "person"},
            "engagement": {"total_reactions": r, "total_comments": c},
            "reactors": reactors or [], "comments": comments or []}


def test_needs_live_and_cost():
    full = _post("u1", "Ann Lee", 2, 0, reactors=[{}, {}])
    assert not deep.needs_live(full)
    assert deep.needs_live(_post("u2", "Ann Lee", 10, 0))
    assert deep.needs_live(_post("u3", "Ann Lee", 0, 3))
    assert not deep.needs_live(_post("u4", "Ann Lee", 0, 0))
    assert deep.live_cost(_post("u5", "Ann Lee", 101, 19)) == 16.0  # observed: 1 + 2 x 5 reactor tiers + 5 comments
    assert deep.live_cost(_post("u6", "Ann Lee", 40, 0)) == 6.0


class PostsCD:
    def __init__(self, pages, live=None):
        self.pages, self.live, self.bodies = pages, live or {}, []
        self.ledger = type("L", (), {"crustdata_credits": 0.0})()

    def _post(self, path, body, limit_class, ttl_days=None):
        self.bodies.append(body)
        return self.pages[len(self.bodies) - 1]

    def social_post_list_live(self, post_url=None, **kw):
        self.ledger.crustdata_credits += 11
        return {"posts": [self.live[post_url]]} if post_url in self.live else {"posts": []}


def test_year_of_posts_paginates_filters_own_posts_and_dedupes():
    p1, p2 = _post("u1", "Ann Lee", 5, 0), _post("u2", "Ann Lee", 0, 0, at="2026-01-01")
    cd = PostsCD([{"posts": [p1], "next_cursor": "c1"}, {"posts": [p2, p1], "next_cursor": None}])
    posts = deep.year_of_posts(cd, ACCT, [_c("Ann Lee", "https://www.linkedin.com/in/ann")])
    assert [p["share_url"] for p in posts] == ["u1", "u2"]
    assert cd.bodies[1]["cursor"] == "c1"
    conds = cd.bodies[0]["filters"]["conditions"]
    assert {"field": "post_type", "type": "in", "value": ["original", "repost_quote"]} in conds
    assert "https://www.linkedin.com/in/ann/" in conds[0]["value"]


def test_fill_engagers_replaces_lists_and_stops_on_balance():
    lee = {"name": "Bo Chan", "headline": "Engineer at Ford", "actor_type": "person"}
    big, small = _post("big", "Ann Lee", 90, 2), _post("small", "Ann Lee", 3, 0)
    live = {"big": {**big, "reactors": [{"reaction_type": "LIKE", "reactor": lee}] * 90,
                    "comments": [{"commenter": lee, "comment_text": "Great"}] * 2}}
    cd = PostsCD([], live)
    spent: list[float] = []

    def keep(cost: float) -> bool:
        spent.append(cost)
        return len(spent) == 1  # one call's worth of balance
    n, credits = deep.fill_engagers(cd, "ford.com", [small, big], keep, lambda p: None)
    assert n == 1 and credits == 11
    assert len(big["reactors"]) == 90 and len(big["comments"]) == 2 and big["_source"] == "index+live"
    assert small["reactors"] == []  # the better value per credit went first; the balance ran out before this one


def test_new_engagers_needs_a_comment_or_two_mapped_people():
    ann, raj = _c("Ann Lee", "https://www.linkedin.com/in/ann"), _c("Raj Iyer", "https://www.linkedin.com/in/raj")
    owner = {"u1": ann, "u2": raj, "u3": ann}
    two = {"name": "Two People", "headline": "Manager at Ford Motor Company", "professional_network_url": "https://www.linkedin.com/in/ACoAAA2"}
    one = {"name": "Once Only", "headline": "Analyst at Ford Motor Company", "professional_network_url": "https://www.linkedin.com/in/ACoAAA1"}
    talker = {"name": "Commenter Kay", "headline": "Engineer at Ford", "professional_network_url": "https://www.linkedin.com/in/kay"}
    outsider = {"name": "Vendor Vic", "headline": "AE at Acme", "professional_network_url": "https://www.linkedin.com/in/vic"}
    posts = [_post("u1", "Ann Lee", 3, 1, reactors=[{"reactor": two}, {"reactor": one}, {"reactor": outsider}],
                   comments=[{"commenter": talker, "comment_text": "Nice"}]),
             _post("u2", "Raj Iyer", 1, 0, reactors=[{"reactor": two}]),
             _post("u3", "Ann Lee", 1, 0, reactors=[{"reactor": {"name": "Raj Iyer", "headline": "x"}}])]
    is_emp = lambda p: "ford" in (p.get("headline") or "").lower()  # noqa: E731
    got = deep.new_engagers(posts, [ann, raj], is_emp, lambda p: owner[p["share_url"]])
    assert [e["name"] for e in got] == ["Two People", "Commenter Kay"]
    assert got[0]["authors"] == {ann.id, raj.id} and got[1]["comments"] == 1


def _left() -> dict:
    pd = _profile(cid=99)
    pd["crustdata_person_id"] = 7
    pd["experience"]["employment_details"]["current"][0].update(name="Bosch", company_website_domain="bosch.com",
                                                                 company_website="https://www.bosch.com")
    return pd


def test_at_account_by_id_domain_or_name():
    assert deep.at_account(_profile(), ACCT)
    assert not deep.at_account(_left(), ACCT)
    sub = _left()
    sub["experience"]["employment_details"]["current"][0].update(name="Ford Motor Company", company_website_domain="ford.com")
    assert deep.at_account(sub, ACCT)  # another Crustdata id for the same employer (a regional or subsidiary page)
    assert deep.current_employers(_left())[0]["domain"] == "bosch.com"


def test_contacts_from_profiles_keeps_only_current_employees():
    eng = [{"name": "Hadi Saab", "url": "https://www.linkedin.com/in/hadisaab", "authors": {"a", "b"}, "comments": 1, "reactions": 2}]
    rows = [{"matched_on": "https://www.linkedin.com/in/hadisaab", "match_status": "matched", "matches": [{"person_data": _profile()}]},
            {"matched_on": "https://www.linkedin.com/in/left", "match_status": "matched", "matches": [{"person_data": _left()}]}]
    out = deep.contacts_from_profiles(rows, ACCT, eng)
    assert [c.name for c in out] == ["Hadi Saab"]
    c = out[0]
    assert c.id == "42" and c.background.skills and c.buying_role != "unknown"
    assert any("engaged with 2 mapped colleague" in (e.quote or "") for e in c.evidence)


def test_attach_recent_posts_summarizes_newest_first():
    ann = _c("Ann Lee", "https://www.linkedin.com/in/ann")
    posts = [_post("u1", "Ann Lee", 5, 1, at="2026-03-01"), _post("u2", "Ann Lee", 7, 0, at="2026-08-01")]
    assert deep.attach_recent_posts([ann], posts, lambda p: ann) == 1
    assert [p.url for p in ann.recent_posts] == ["u2", "u1"] and ann.last_post_at == "2026-08-01"
    assert ann.engagement_summary.startswith("2 posts in the last year; 12 reactions, 1 comments")


class IdentifyCD:
    def __init__(self):
        self.calls = []

    def identify_by(self, kind, values):
        self.calls.append((kind, list(values)))
        out = []
        for v in values:
            if kind == "crustdata_company_ids" and v == 7:
                bi = {"name": "Bosch", "primary_domain": "bosch.com", "logo_permalink": "https://l/bosch.jpg"}
            elif kind == "professional_network_profile_urls" and v.endswith("/1503"):
                bi = {"name": "Massachusetts Institute of Technology", "primary_domain": "mit.edu", "logo_permalink": "https://l/mit.jpg"}
            elif kind == "names" and v == "Wayne State":
                bi = {"name": "Wayne State University", "primary_domain": "wayne.edu"}
            else:
                continue
            out.append({"matched_on": v, "matches": [{"confidence_score": 1.0, "company_data": {"basic_info": bi}}]})
        return out


def test_resolve_domains_by_id_linkedin_id_and_exact_name_only():
    from ara.schemas import PersonRole, PersonSchool
    c = _c("Ann Lee", "https://www.linkedin.com/in/ann")
    c.background.roles = [PersonRole(company="Bosch", company_id=7)]
    c.background.schools = [PersonSchool(school="MIT", linkedin_id="1503"), PersonSchool(school="Wayne State")]
    deep.resolve_domains(IdentifyCD(), [c])
    assert (c.background.roles[0].domain, c.background.roles[0].logo_url) == ("bosch.com", "https://l/bosch.jpg")
    assert c.background.schools[0].domain == "mit.edu"
    assert c.background.schools[1].domain is None  # "Wayne State University" is not an exact name match


def test_company_logo_score_allows_universities_only_on_school_domains():
    from ara.company_logos import _score
    assert _score("umich.edu", "University of Michigan") > 0
    assert _score("ox.ac.uk", "University of Oxford") > 0
    assert _score("acme.com", "Acme University") == 0  # a corporate university page is not the company's logo


def test_live_urls_fall_back_to_the_activity_urn():
    assert deep._live_urls("https://www.linkedin.com/posts/activity-7453486493190438912-ODXk") == [
        "https://www.linkedin.com/posts/activity-7453486493190438912-ODXk",
        "https://www.linkedin.com/feed/update/urn:li:activity:7453486493190438912/"]
    assert deep._live_urls("https://www.linkedin.com/feed/update/urn:li:activity:7453486493190438912/") == [
        "https://www.linkedin.com/feed/update/urn:li:activity:7453486493190438912/"]
    assert deep.post_key({"share_url": "https://www.linkedin.com/posts/ann_x-activity-7453486493190438912-ODXk"}) == \
        deep.post_key({"share_url": "https://www.linkedin.com/feed/update/urn:li:activity:7453486493190438912/"})


def test_fill_engagers_with_workers_fetches_every_post():
    posts = [_post(f"p{i}", "Ann Lee", 5, 0) for i in range(7)]
    live = {p["share_url"]: {**p, "reactors": [{"reactor": {"name": "Bo"}}] * 5} for p in posts}
    n, credits = deep.fill_engagers(PostsCD([], live), "ford.com", posts, lambda c: True, lambda p: None, workers=3)
    assert n == 7 and credits == 77 and all(len(p["reactors"]) == 5 for p in posts)


class ListCD(PostsCD):
    def social_post_list_live(self, linkedin_url=None, limit=5, **kw):
        self.bodies.append(limit)
        return {"posts": self.pages[:limit]}


def test_live_person_posts_keeps_own_posts_from_the_last_year():
    from datetime import date
    me = {"name": "Madhu Lokanath", "professional_network_url": "https://www.linkedin.com/in/madhulokanath?miniProfileUrn=x"}
    other = {"name": "Bill Ford", "professional_network_url": "https://www.linkedin.com/in/billford"}
    rows = [{"share_url": "a", "post_type": "original", "date_posted": "2026-08-10", "actor": me},
            {"share_url": "b", "post_type": "repost_quote", "date_posted": "2026-05-12", "actor": me, "reposter": me},
            {"share_url": "c", "post_type": "original", "date_posted": "2026-05-12", "actor": other},  # the quoted original
            {"share_url": "d", "post_type": "repost", "date_posted": "2026-05-01", "actor": other, "reposter": me},
            {"share_url": "e", "post_type": "original", "date_posted": "2025-09-01", "actor": me}]  # older than a year
    cd = ListCD(rows)
    got = deep.live_person_posts(cd, "https://www.linkedin.com/in/madhulokanath", "Madhu Lokanath", today=date(2026, 10, 9))
    assert [p["share_url"] for p in got] == ["a", "b"] and got[0]["_source"] == "live_list"
    assert cd.bodies == [25]  # fewer than 25 came back: no second, larger read
