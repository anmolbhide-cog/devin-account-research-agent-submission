import json

from ara import company_logos, people_photos as pp


def test_slug_and_face_path_are_stable():
    assert pp.slug_of("https://www.linkedin.com/in/HadiSaab/?x=1") == "hadisaab"
    assert pp.slug_of("https://www.linkedin.com/company/ford") is None
    assert pp.face_path("hadisaab") == pp.face_path("hadisaab")
    assert pp.face_path("hadisaab").startswith("/faces/") and pp.face_path("hadisaab").endswith(".jpg")


def test_same_person_rejects_strangers():
    assert pp._same_person("Omar Haddad", "Omar HADDAD")
    assert pp._same_person("Lucas Brennan", "Lucas Brennan-Almaraz")
    assert not pp._same_person("Ibrahim Yilmaz", "Jane Doe")
    assert not pp._same_person("", "Jane Doe")


def test_cached_photos_prefers_permalink_and_records_no_photo(tmp_path):
    ns = tmp_path / "crustdata.person.enrich"
    ns.mkdir()
    rows = [
        {"crustdata_person_id": 1, "basic_profile": {"name": "A", "profile_picture_permalink": "https://crustdata-media.s3/x.jpg"},
         "social_handles": {"professional_network_identifier": {"profile_url": "https://www.linkedin.com/in/a"}}},
        {"crustdata_person_id": 2, "basic_profile": {"name": "B", "profile_picture_permalink": ""}},
    ]
    (ns / "k.json").write_text(json.dumps({"response": [{"matches": [{"person_data": r}]} for r in rows]}))
    reactor = tmp_path / "crustdata.social_post.search"
    reactor.mkdir()
    (reactor / "k.json").write_text(json.dumps({"response": {"reactors": [
        {"name": "C", "professional_network_url": "https://www.linkedin.com/in/c", "profile_picture_url": None}]}}))
    pics, empty = pp.cached_photos(tmp_path)
    assert pics["p:1"] == "https://crustdata-media.s3/x.jpg"
    assert "p:2" in empty and "s:c" in empty


def test_patchers_write_photo_fields():
    photo = {"a": "/faces/aaaa.jpg"}
    contacts = [{"linkedin_url": "https://www.linkedin.com/in/a"}, {"linkedin_url": None}]
    assert pp._patch_contacts(contacts, photo) == 1 and contacts[0]["photo_url"] == "/faces/aaaa.jpg"
    edges = [{"src_url": "https://www.linkedin.com/in/a", "dst_url": "https://www.linkedin.com/company/x"}]
    assert pp._patch_edges(edges, photo) == 1 and edges[0]["src_photo_url"] == "/faces/aaaa.jpg" and "dst_photo_url" not in edges[0]
    paths = [{"connector": {"url": "https://www.linkedin.com/in/a"}}, {"connector": None}]
    assert pp._patch_paths(paths, photo) == 1 and paths[0]["connector"]["photo_url"] == "/faces/aaaa.jpg"


def test_company_logo_row_choice_skips_subsidiaries():
    assert company_logos._score("salesforce.com", "Salesforce") > company_logos._score("salesforce.com", "EdgeSpring (acquired by Salesforce)")
    assert company_logos._score("salesforce.com", "Tableau, a Salesforce Company") == 0
    assert company_logos._score("cigna.com", "Cigna Healthcare") == 3
