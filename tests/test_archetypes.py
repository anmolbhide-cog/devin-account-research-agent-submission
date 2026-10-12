"""Offline tests for the lookalike archetypes and the iterative customer loop."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from ara.researchers.org import apply_archetype, approach_order_for, rank_contact, score_persona
from ara.schemas import Account, Contact, Evidence
from ara.signals import archetypes as A

FORD = Account(domain="ford.com", name="Ford Motor Company", crustdata_company_id=681811, employee_range="10001+",
               industries=["Motor Vehicle Manufacturing"])
BANK = Account(domain="bigbank.com", name="Big Bank", employee_range="10001+", industries=["Banking"])


# ---------------------------------------------------------------------------------------------------------------
# industry group mapping
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("industry,crust,group", [
    ("automotive", "Motor Vehicle Manufacturing", "automotive_and_mobility"),
    ("automotive software", "Motor Vehicle Manufacturing", "automotive_and_mobility"),
    ("car rental", "Travel Arrangements", "automotive_and_mobility"),
    ("fintech", "Technology, Information and Internet", "financial_services"),
    ("banking", "Banking", "financial_services"),
    ("payments", None, "financial_services"),
    ("investment banking", "Financial Services", "financial_services"),
    ("insurance", "Insurance", "insurance"),
    ("health insurance", None, "insurance"),
    ("health tech", "Software Development", "healthcare_and_pharma"),
    (None, "Pharmaceutical Manufacturing", "healthcare_and_pharma"),
    ("aerospace", "Aviation and Aerospace Component Manufacturing", "industrial_and_aerospace"),
    ("IT services", "IT Services and IT Consulting", "it_services_and_consulting"),
    ("logistics", None, "logistics_and_transport"),
    ("telecommunications", None, "telecom_and_media"),
    ("media", None, "telecom_and_media"),
    ("retail", None, "retail_and_consumer"),
    ("grocery e-commerce", "Food and Beverage Services", "retail_and_consumer"),
    ("enterprise software", "Software Development", "software_and_internet"),
    ("compliance SaaS", "Legal Services", "software_and_internet"),  # curated label beats the Crustdata taxonomy
    (None, "Government Administration", "government_and_defense"),
    ("utilities", None, "energy_and_utilities"),
    (None, None, "other"),
    ("", "", "other"),
    ("basket weaving", None, "other"),
])
def test_industry_group(industry, crust, group):
    assert A.industry_group(industry, crust) == group


def test_group_for_account_uses_industries():
    assert A.group_for_account(FORD) == "automotive_and_mobility"
    assert A.group_for_account(BANK) == "financial_services"
    assert A.group_for_account(Account(domain="x.com")) == "other"


def test_canonical_steps():
    assert A.canonical_step("DevOps/SRE lead") == "platform / DevEx / SRE leader"
    assert A.canonical_step("Director, AI Governance") == "AI governance / model risk"
    assert A.canonical_step("Chief Information Security Officer") == "CISO / security / third-party risk"
    assert A.canonical_step("CTO (economic buyer)") == "CTO / CIO / Chief Software Officer"
    assert A.canonical_step("Senior/Staff Software Engineers on pilot team") == "engineers on the pilot team"
    assert A.canonical_step("General Counsel / Chief Compliance Officer") == "legal / compliance / privacy"
    assert A.canonical_step("Director, Functional Safety (ISO 26262)") == "functional safety / homologation"
    assert A.canonical_step("") is None


# ---------------------------------------------------------------------------------------------------------------
# aggregation on a temp dir
# ---------------------------------------------------------------------------------------------------------------
def _dossier(slug: str, industry: str, crust: str, champions: list[str], ebs: list[str], pattern: str, order: list[str],
             rows: list[tuple[str, str, float, str | None]], classes: list[str]) -> dict:
    return {
        "slug": slug, "name": slug.title(), "domain": f"{slug}.com", "industry": industry, "industry_crustdata": crust,
        "employee_range": "10001+", "company_id": 1, "conversion_date": "2026-01-01", "window_start": "2025-01-01",
        "devin_first_mention": None,
        "events": [{"id": f"e{i}", "slug": slug, "cls": c, "source": "jobs", "date": "2025-06-01", "title": c, "quote": None,
                    "url": None, "tier": 1, "days_before_conversion": 200, "meta": {}} for i, c in enumerate(classes)],
        "buying_center": [{"name": f"p{i}", "title": t, "seniority": "Director", "sub_department": sd, "start_date": None,
                           "role": r, "fit": f, "url": None} for i, (t, r, f, sd) in enumerate(rows)],
        "case_study": {"champion_titles": champions, "economic_buyer_titles": ebs, "url": "https://example.com"},
        "narrative": {"why_they_bought": "...", "top_signal_event_ids": [], "buying_center_pattern": pattern,
                      "approach_order": order, "lookalike_hint": ""},
        "credits": 1.0, "errors": [],
    }


@pytest.fixture()
def dirs(tmp_path: Path) -> tuple[Path, Path, Path]:
    cust, deals, out = tmp_path / "customers", tmp_path / "deals", tmp_path / "archetypes"
    cust.mkdir(), deals.mkdir()
    auto = _dossier("zoomcar", "automotive", "Motor Vehicle Manufacturing",
                    ["SVP Cloud Transformation, SRE and Developer Experience"], ["Chief Software Officer"],
                    "Championed by the SVP Cloud Transformation, SRE and Developer Experience. Signed by the Chief Software Officer. "
                    "Procurement and the Director of Functional Safety reviewed and could block.",
                    ["SVP Cloud Platform and SRE", "Chief Software Officer", "Director Functional Safety", "VP Procurement"],
                    [("Chief Information Officer", "economic_buyer", 0.9, "IT Leadership & Management"),
                     ("Director, Vehicle Cybersecurity", "blocker", 0.75, "Cybersecurity & Security Engineering"),
                     ("Director Platform Engineering", "champion", 0.8, "Cloud & DevOps Engineering"),
                     ("Junior Analyst", "champion", 0.2, None)],
                    ["modernization_program", "devex_platform_org", "customer_why_quote", "headcount_flat"])
    bank = _dossier("megabank", "banking", "Banking",
                    ["Head of Developer Experience", "Head of Applied AI"], ["CTO"],
                    "Championed by the Head of Developer Experience. Signed by the CTO. The Director of AI Governance and the "
                    "CISO reviewed; third-party risk blocked for a quarter.",
                    ["Head of Developer Experience", "Director AI Governance", "CTO", "CISO", "Third-party risk"],
                    [("Chief Information Officer", "economic_buyer", 0.9, "IT Leadership & Management"),
                     ("Head of Model Risk", "blocker", 0.8, "Risk & Compliance"),
                     ("VP Engineering Platforms", "champion", 0.85, "Software Engineering")],
                    ["applied_ai_team", "security_backlog", "customer_why_quote"])
    (cust / "zoomcar.json").write_text(json.dumps(auto))
    (cust / "megabank.json").write_text(json.dumps(bank))
    (cust / "customer_graph.json").write_text("{}")  # aggregate file, ignored
    (cust / "broken.json").write_text("{not json")  # a dossier mid-write by another process, ignored
    deal = {"deal_id": "SYN-T-001", "company": "Fictional Motors", "industry_group": "automotive_and_mobility", "closed_at": "2026-02-01",
            "champion_title": "VP Vehicle Software Platform", "economic_buyer_title": "Chief Technology Officer",
            "blocker_titles": ["Head of Functional Safety", "VP Purchasing"], "first_meeting_role": "VP Vehicle Software Platform",
            "meeting_sequence": ["VP Vehicle Software Platform", "Chief Technology Officer", "Head of Functional Safety", "VP Purchasing"],
            "signals_before": ["modernization_program", "new_cto_cio"], "source": "synthetic seed"}
    (deals / "syn_t_001.json").write_text(json.dumps(deal))
    deal2 = {**deal, "deal_id": "SYN-T-002", "company": "Fictional Bank", "industry_group": "financial_services",
             "champion_title": "Head of Engineering Platforms", "economic_buyer_title": "Group CTO",
             "blocker_titles": ["Head of AI Governance", "CISO"], "first_meeting_role": "Head of Engineering Platforms",
             "meeting_sequence": ["Head of Engineering Platforms", "Head of AI Governance", "Group CTO", "CISO"],
             "signals_before": ["applied_ai_team"]}
    (deals / "syn_t_002.json").write_text(json.dumps(deal2))
    return cust, deals, out


def test_build_archetypes_aggregates_evidence_and_seed(dirs):
    cust, deals, out = dirs
    res = A.build_archetypes(cust, deals, out)
    assert set(res) == set(A.GROUPS)
    assert (out / "README.md").exists() and (out / "automotive_and_mobility.yaml").exists()

    auto = yaml.safe_load((out / "automotive_and_mobility.yaml").read_text())
    assert auto["n_customers"] == 1 and auto["n_synthetic_deals"] == 1
    assert auto["examples"] == ["zoomcar"] and auto["synthetic_examples"] == ["SYN-T-001"]
    assert auto["confidence"] == "low"  # 1 + 0.5 weighted sources
    champ = {r["title"]: r for r in auto["champion"]}
    assert "VP/SVP Cloud Platform, SRE and Developer Experience" in champ
    assert champ["VP/SVP Cloud Platform, SRE and Developer Experience"]["basis"] == "evidence"
    assert champ["VP/SVP Cloud Platform, SRE and Developer Experience"]["weight"] == 1.0
    assert champ["Vehicle Software / Software-Defined Vehicle leader"]["basis"] == "seed"
    assert champ["Vehicle Software / Software-Defined Vehicle leader"]["n_synthetic"] == 1
    assert champ["Vehicle Software / Software-Defined Vehicle leader"]["support"] == 0.5
    # fit < 0.7 rows never count
    assert all("Junior" not in r["title"] for r in auto["champion"])
    eb = {r["title"]: r for r in auto["economic_buyer"]}
    assert eb["Chief Software / Digital / Data Officer"]["basis"] == "evidence"
    assert eb["CTO"]["basis"] == "seed"
    bl = {r["title"]: r for r in auto["blocker"]}
    assert bl["Functional safety / homologation"]["basis"] == "evidence+seed"  # narrative + synthetic
    assert bl["CISO / information security"]["basis"] == "evidence"  # buying_center row
    assert auto["approach_order"][0] == "platform / DevEx / SRE leader"
    assert "CTO / CIO / Chief Software Officer" in auto["approach_order"]
    assert auto["approach_order_basis"] == "evidence+seed"
    assert auto["sub_departments"][0]["name"] in {"IT Leadership & Management", "Cloud & DevOps Engineering", "Cybersecurity & Security Engineering"}
    lead = {r["cls"]: r for r in auto["lead_signals"]}
    assert lead["modernization_program"]["n_real"] == 1 and lead["modernization_program"]["n_synthetic"] == 1
    assert "customer_why_quote" not in lead and "headcount_flat" not in lead

    fs = res["financial_services"]
    assert fs["n_customers"] == 1 and fs["examples"] == ["megabank"]
    fs_champ = {r["title"]: r for r in fs["champion"]}
    assert "VP/SVP Cloud Platform, SRE and Developer Experience" in fs_champ  # Head of Developer Experience
    assert "Applied AI / AI CoE lead" in fs_champ
    fs_bl = {r["title"]: r for r in fs["blocker"]}
    assert "AI governance / model risk" in fs_bl and "Third-party / vendor risk" in fs_bl
    assert fs["approach_order"] != auto["approach_order"]  # the whole point: different industries, different paths
    assert "AI governance / model risk" in fs["approach_order"]

    empty = res["government_and_defense"]
    assert empty["n_customers"] == 0 and empty["confidence"] == "low"
    assert empty["approach_order_basis"] == "default"
    assert empty["approach_order"] == A.GROUP_DEFAULTS["government_and_defense"]["approach_order"]


def test_build_archetypes_with_no_sources(tmp_path: Path):
    res = A.build_archetypes(tmp_path / "none", tmp_path / "nodeals", tmp_path / "out")
    assert all(a["n_customers"] == 0 and a["approach_order_basis"] == "default" for a in res.values())
    readme = (tmp_path / "out" / "README.md").read_text()
    assert "automotive_and_mobility" in readme


# ---------------------------------------------------------------------------------------------------------------
# apply_archetype
# ---------------------------------------------------------------------------------------------------------------
def _c(name: str, title: str, seniority: str, sub: str | None = None, domain: str = "ford.com", account: Account = FORD) -> Contact:
    role, fit, _ = score_persona(title, seniority, "Engineering & Technology", sub)
    c = Contact(id=name.lower().replace(" ", "-"), account_domain=domain, name=name, title=title, seniority=seniority,
                department="Engineering & Technology", sub_department=sub, buying_role=role, persona_fit=fit,
                evidence=[Evidence(source="test", tier=2)])
    c.rank_score = rank_contact(c, account)
    return c


def test_apply_archetype_boosts_matching_title_and_records_evidence(dirs):
    cust, deals, out = dirs
    A.build_archetypes(cust, deals, out)
    limaye = _c("Parshuram Limaye", "SVP Cloud Transformation, SRE and Developer Experience", "Vice President", "Cloud & DevOps Engineering")
    qa = _c("Some QA Lead", "Director Quality Engineering", "Director", "Software Engineering")
    cio = _c("Some CIO", "Chief Information Officer", "CXO", "IT Leadership & Management")
    assert limaye.buying_role == "champion" and qa.buying_role == "champion" and cio.buying_role == "economic_buyer"
    limaye.persona_fit = 0.8  # below the cap so the boost is visible in the rank too
    limaye.rank_score = rank_contact(limaye, FORD)
    fit0, rank0, qa_fit0, cio_fit0 = limaye.persona_fit, limaye.rank_score, qa.persona_fit, cio.persona_fit
    out_list = apply_archetype([qa, limaye, cio], FORD, archetypes_dir=out)
    assert limaye.persona_fit == pytest.approx(min(1.0, fit0 * 1.3), abs=1e-3)
    assert limaye.rank_score > rank0
    assert qa.persona_fit == qa_fit0  # no automotive champion pattern matches "Quality Engineering"
    assert cio.persona_fit == pytest.approx(min(1.0, cio_fit0 * (1 + 0.3 * 0.5)), abs=1e-3)  # CIO weight 0.5 (1 of 2 support)
    ev = [e for e in limaye.evidence if e.source == "archetype:automotive_and_mobility"]
    assert len(ev) == 1 and ev[0].tier == 4
    assert "VP/SVP Cloud Platform, SRE and Developer Experience" in (ev[0].quote or "")
    assert "evidence" in (ev[0].quote or "")
    assert not [e for e in qa.evidence if e.source.startswith("archetype:")]
    assert out_list[0].rank_score >= out_list[-1].rank_score  # re-ranked
    assert limaye.persona_fit <= 1.0


def test_apply_archetype_is_capped_and_role_scoped(dirs):
    cust, deals, out = dirs
    A.build_archetypes(cust, deals, out)
    c = _c("Max Fit", "SVP Cloud Platform Engineering and SRE", "Vice President", "Cloud & DevOps Engineering")
    c.persona_fit = 0.95
    apply_archetype([c], FORD, archetypes_dir=out)
    assert c.persona_fit == 1.0
    # a blocker-pattern title on a champion-labelled contact is not boosted by the blocker list
    b = _c("Safety", "Director Functional Safety", "Director", "Software Engineering")
    b.buying_role = "champion"
    f0 = b.persona_fit
    apply_archetype([b], FORD, archetypes_dir=out)
    assert b.persona_fit == f0


def test_apply_archetype_without_file_is_a_noop(tmp_path: Path):
    c = _c("Anyone", "VP Developer Productivity", "Vice President")
    f0 = c.persona_fit
    apply_archetype([c], FORD, archetypes_dir=tmp_path / "missing")
    assert c.persona_fit == f0 and not [e for e in c.evidence if e.source.startswith("archetype:")]


def test_approach_order_for(dirs, tmp_path: Path):
    cust, deals, out = dirs
    A.build_archetypes(cust, deals, out)
    auto = approach_order_for(FORD, archetypes_dir=out)
    bank = approach_order_for(BANK, archetypes_dir=out)
    assert auto and bank and auto != bank
    assert auto[0] == "platform / DevEx / SRE leader"
    assert approach_order_for(Account(domain="x.com", industries=["Utilities"]), archetypes_dir=tmp_path / "missing") == \
        A.GROUP_DEFAULTS["energy_and_utilities"]["approach_order"]


# ---------------------------------------------------------------------------------------------------------------
# customers add (idempotent)
# ---------------------------------------------------------------------------------------------------------------
def test_add_customer_is_idempotent_by_domain(tmp_path: Path):
    p = tmp_path / "customers.yaml"
    p.write_text("# header comment kept\nversion: 1\ncustomers:\n  - slug: itau\n    name: Itau\n    domain: itau.com.br\n"
                 "    industry: banking\n    conversion_date_proxy: '2025-09-01'\n    date_basis: x\n    source_url: y\n    champions: []\n")
    e, created = A.add_customer("https://www.Acme-Motors.com/about", name="Acme Motors", industry="automotive", date="2026-10-01",
                                source="crm:006ABC", path=p)
    assert created and e["domain"] == "acme-motors.com" and e["slug"] == "acmemotors" and e["industry"] == "automotive"
    assert e["conversion_date_proxy"] == "2026-10-01" and e["date_basis"].startswith("closed-won date from CRM")
    e2, created2 = A.add_customer("acme-motors.com", name="Different Name", path=p)
    assert not created2 and e2["slug"] == "acmemotors" and e2["name"] == "Acme Motors"
    data = yaml.safe_load(p.read_text())
    assert [c["domain"] for c in data["customers"]] == ["itau.com.br", "acme-motors.com"]
    assert p.read_text().startswith("# header comment kept")
    # slug collision gets a suffix, bad domain raises
    e3, _ = A.add_customer("acmemotors.io", name="Acme Motors", path=p)
    assert e3["slug"] == "acmemotors2"
    with pytest.raises(ValueError):
        A.add_customer("not a domain", path=p)


def test_cli_customers_add_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from typer.testing import CliRunner

    from ara.cli import app
    p = tmp_path / "customers.yaml"
    monkeypatch.setattr(A, "CUSTOMERS_YAML", p)
    r = CliRunner()
    out1 = r.invoke(app, ["customers", "add", "acme-bank.com", "--name", "Acme Bank", "--industry", "banking", "--date", "2026-10-02"])
    assert out1.exit_code == 0, out1.output
    assert "added" in out1.output
    out2 = r.invoke(app, ["customers", "add", "acme-bank.com", "--name", "Acme Bank"])
    assert out2.exit_code == 0 and "already present" in out2.output
    assert len(yaml.safe_load(p.read_text())["customers"]) == 1


# ---------------------------------------------------------------------------------------------------------------
# webhook
# ---------------------------------------------------------------------------------------------------------------
def test_closed_won_webhook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from fastapi.testclient import TestClient

    import ara.facts.store as store_mod
    from ara import api
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "t.sqlite"))
    p = tmp_path / "customers.yaml"
    monkeypatch.setattr(A, "CUSTOMERS_YAML", p)
    started: list[dict] = []
    monkeypatch.setattr(api, "start_closed_won", lambda entry, force=False: started.append(entry))
    monkeypatch.setattr(api, "CLOSED_WON_JOBS", {})
    client = TestClient(api.app)
    body = {"domain": "acme-ins.com", "name": "Acme Insurance", "industry": "insurance", "closed_at": "2026-10-03", "source": "crm:1", "token": "t0k"}
    monkeypatch.delenv("ARA_WEBHOOK_TOKEN", raising=False)
    assert client.post("/customers/closed-won", json=body).status_code == 503
    monkeypatch.setenv("ARA_WEBHOOK_TOKEN", "s3cret")
    assert client.post("/customers/closed-won", json=body).status_code == 401
    r = client.post("/customers/closed-won", json={**body, "token": "s3cret"})
    assert r.status_code == 202, r.text
    assert r.json()["created"] is True and r.json()["customer"]["slug"] == "acmeinsurance"
    assert started and started[0]["domain"] == "acme-ins.com"
    r2 = client.post("/customers/closed-won", json={**body, "token": "s3cret"})
    assert r2.status_code == 202 and r2.json()["created"] is False
    assert len(yaml.safe_load(p.read_text())["customers"]) == 1


def test_real_fixtures_and_archetypes_are_consistent():
    """The checked-in seed deals carry the fields the spec names and are always labelled synthetic."""
    deals = A.load_deals(A.DEALS_DIR)
    assert len(deals) == 12
    groups = {}
    for d in deals:
        assert d["source"] == "synthetic seed"
        for k in ("deal_id", "company", "industry_group", "closed_at", "champion_title", "economic_buyer_title", "blocker_titles",
                  "first_meeting_role", "meeting_sequence", "signals_before"):
            assert k in d, (d["deal_id"], k)
        groups[d["industry_group"]] = groups.get(d["industry_group"], 0) + 1
    assert groups == {"automotive_and_mobility": 3, "financial_services": 3, "insurance": 2, "healthcare_and_pharma": 2,
                      "industrial_and_aerospace": 2}
