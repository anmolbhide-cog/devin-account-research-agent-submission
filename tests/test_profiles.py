"""Offline tests for profile enrichment and relationship-edge detail (ara.researchers.profiles)."""
from __future__ import annotations

from ara.adapters.cache import CacheMiss
from ara.researchers.profiles import annotate_edges, edge_detail, enrich_contact_profiles, post_excerpt
from ara.schemas import Contact, RelationshipEdge


def _contact(name: str, url: str | None, anchor: bool = False) -> Contact:
    return Contact(id=name.lower().replace(" ", "-"), account_domain="ford.com", name=name, linkedin_url=url, is_anchor=anchor)


class FakeCD:
    def __init__(self, rows=None, posts=None, miss=False):
        self.rows, self.posts, self.miss, self.calls = rows or [], posts or {}, miss, []

    def person_enrich_batch(self, urls, fields=None):
        self.calls.append(list(urls))
        if self.miss:
            raise CacheMiss("offline")
        return [r for r in self.rows if r["matched_on"] in urls]

    def social_post_list_live(self, url, **kw):
        if self.miss:
            raise CacheMiss("offline")
        return {"posts": self.posts.get(url, [])}


def _row(url: str, pic: str | None, followers: int = 10) -> dict:
    return {"matched_on": url, "match_status": "matched", "matches": [{"person_data": {
        "basic_profile": {"headline": "VP Platform", "summary": "Builds things", "profile_picture_permalink": pic, "location": {"raw": "Dearborn, MI"}},
        "professional_network": {"followers": followers, "connections": 500}}}]}


def test_enrich_fills_photo_headline_followers_and_skips_unmatched():
    a = _contact("Hadi Saab", "https://www.linkedin.com/in/hadisaab/")
    b = _contact("No Match", "https://www.linkedin.com/in/nomatch")
    c = _contact("No Url", None)
    cd = FakeCD(rows=[_row("https://www.linkedin.com/in/hadisaab/", "https://cdn.crustdata/p/hadi.jpg", 1234),
                      {"matched_on": "https://www.linkedin.com/in/nomatch", "match_status": "not_found", "matches": []}])
    assert enrich_contact_profiles(cd, [a, b, c]) == 1
    assert a.photo_url == "https://cdn.crustdata/p/hadi.jpg" and a.headline == "VP Platform" and a.followers == 1234
    assert a.connections == 500 and a.location == "Dearborn, MI" and a.evidence[-1].source == "crustdata.person_enrich"
    assert b.photo_url is None and not b.evidence
    assert all(None not in batch for batch in cd.calls)  # contacts without a URL are never sent


def test_enrich_only_missing_and_batches_of_25():
    people = [_contact(f"P {i}", f"https://www.linkedin.com/in/p{i:03d}") for i in range(30)]
    people[0].photo_url = "https://already/there.jpg"
    cd = FakeCD(rows=[])
    enrich_contact_profiles(cd, people)
    assert [len(b) for b in cd.calls] == [25, 4]


def test_enrich_offline_cache_miss_does_not_raise():
    assert enrich_contact_profiles(FakeCD(miss=True), [_contact("A", "https://www.linkedin.com/in/a")]) == 0


def test_edge_detail_reaction_uses_post_excerpt_and_comment_uses_text():
    long_post = " ".join(f"w{i}" for i in range(50))
    r = edge_detail({"profile_picture_url": "https://pic"}, "reaction", None, long_post, "PRAISE")
    assert r["reaction_type"] == "PRAISE" and r["src_photo_url"] == "https://pic"
    assert r["text"].endswith(" …") and len(r["text"].split()) == 31
    c = edge_detail({}, "comment", "  Great work  ", long_post, "LIKE")
    assert c == {"reaction_type": None, "text": "Great work", "src_photo_url": None}
    assert post_excerpt(None) is None


def test_annotate_edges_matches_reactors_commenters_and_replies():
    anchor = _contact("Hadi Saab", "https://www.linkedin.com/in/hadisaab", anchor=True)
    anchor.photo_url = "https://cdn/hadi.jpg"
    post = {"share_url": "https://li/post/1", "text": "We shipped the new platform",
            "reactors": [{"reactor": {"name": "Ann Lee", "professional_network_url": "https://www.linkedin.com/in/ann", "profile_picture_url": "https://pic/ann"}, "reaction_type": "LIKE"}],
            "comments": [{"commenter": {"name": "Bo Chen", "professional_network_url": "https://www.linkedin.com/in/bo"}, "comment_text": "Congrats!"},
                         {"commenter": {"name": "Hadi Saab", "professional_network_url": "https://www.linkedin.com/in/hadisaab"}, "comment_text": "Thanks Bo"}]}
    edges = [
        RelationshipEdge(src_name="Ann Lee", src_url="https://www.linkedin.com/in/ann/", dst_name="Hadi Saab", kind="reaction", post_url="https://li/post/1"),
        RelationshipEdge(src_name="Bo Chen", dst_name="Hadi Saab", kind="comment", post_url="https://li/post/1"),
        RelationshipEdge(src_name="Hadi Saab", src_url=anchor.linkedin_url, dst_name="Bo Chen", kind="reply", post_url="https://li/post/1"),
        RelationshipEdge(src_name="Zed", dst_name="Hadi Saab", kind="reaction", post_url="https://li/post/other"),
    ]
    n = annotate_edges(FakeCD(posts={anchor.linkedin_url: [post]}), [anchor], edges, 5, [], 60, 30, 10)
    assert n == 3
    assert edges[0].reaction_type == "LIKE" and edges[0].text == "We shipped the new platform" and edges[0].src_photo_url == "https://pic/ann"
    assert edges[1].text == "Congrats!" and edges[1].reaction_type is None
    assert edges[2].text == "Thanks Bo" and edges[2].src_photo_url == "https://cdn/hadi.jpg"
    assert edges[3].text is None
