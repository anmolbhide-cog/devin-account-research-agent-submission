"""HIERARCHY.md -> hierarchy.json conversion and control pairing. Offline: company rows come from a temp cache file."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from ara.signals import hierarchy_json as H

MD = """# Signal hierarchy (backtest)

Generated 2026-10-08T19:11:48 | customers 3 | controls 3 | window 180 days before conversion proxy | Crustdata credits this run: 42.11

## Ranked (lift > 1)

| rank | feature | class | p_customer | p_control | lift | support | fisher p | median lead (days) | label |
|---|---|---|---|---|---|---|---|---|---|
| 1 | hiring_freeze_or_cut | efficiency_pressure | 0.07 | 0.00 | 3.00 | 1 | 0.500 | n/a | hypothesis |
| 2 | new_leader_champion_role | new_leader_champion_role | 0.64 | 0.43 | 1.46 | 15 | 0.225 | 123 | weak |

## Not predictive (lift <= 1 or no data)

| feature | class | p_customer | p_control | lift | support | fisher p | label |
|---|---|---|---|---|---|---|---|
| headcount_acceleration | - | 0.43 | 0.43 | 1.00 | 12 | 0.648 | not predictive |

## Feature definitions

- `new_leader_champion_role` (class `new_leader_champion_role`): VP/Director/CXO in Engineering & Technology started inside the window
- `headcount_acceleration`: total headcount grew more than 5% over the 180 days before conversion

## Companies

| slug | customer | conversion proxy | id | features present | error |
|---|---|---|---|---|---|
| rvtech | yes | 2026-03-01 | 631519 | new_leader_champion_role, applied_ai_team |  |
| ctrl:tatamotors.com | control | 2026-03-01 | 5038 | headcount_acceleration |  |
| comarch | yes | 2026-03-01 | 822049 | - |  |
| ctrl:airbnb.com | control | 2026-03-01 | 631480 | - |  |
| bilt | yes | 2024-12-01 | 633062 | headcount_acceleration |  |
| ctrl:arihantcapital.com | control | 2024-12-01 | 339 | - |  |
"""


def test_parse_markdown_tables_and_meta():
    doc = H.parse_markdown(MD)
    assert doc["generated_at"] == "2026-10-08T19:11:48"
    assert doc["meta"] == {"customers": 3, "controls": 3, "window_days": 180, "credits": 42.11, "note": None}
    r1, r2 = doc["ranked"]
    assert r1["rank"] == 1 and r1["feature"] == "hiring_freeze_or_cut" and r1["class"] == "efficiency_pressure"
    assert r1["lift"] == 3.0 and r1["support"] == 1 and r1["fisher_p"] == 0.5 and r1["median_lead_days"] is None
    assert r2["median_lead_days"] == 123 and r2["definition"].startswith("VP/Director/CXO")
    (np,) = doc["not_predictive"]
    assert np["class"] is None and np["label"] == "not predictive" and np["median_lead_days"] is None
    assert np["definition"].startswith("total headcount grew")
    c = {x["slug"]: x for x in doc["companies"]}
    assert len(c) == 6 and c["rvtech"]["crustdata_id"] == 631519 and c["rvtech"]["is_customer"]
    assert c["rvtech"]["features_present"] == ["new_leader_champion_role", "applied_ai_team"]
    assert c["comarch"]["features_present"] == [] and c["comarch"]["error"] is None
    assert c["ctrl:airbnb.com"]["domain"] == "airbnb.com" and not c["ctrl:airbnb.com"]["is_customer"]


def test_controls_pair_with_preceding_customer_of_same_date():
    c = {x["slug"]: x for x in H.parse_markdown(MD)["companies"]}
    # Two customers share 2026-03-01: each control pairs with the customer listed just before it.
    assert c["ctrl:tatamotors.com"]["paired_with"] == "rvtech"
    assert c["ctrl:airbnb.com"]["paired_with"] == "comarch"
    assert c["ctrl:arihantcapital.com"]["paired_with"] == "bilt"
    assert all(c[s]["paired_with"] is None for s in ("rvtech", "comarch", "bilt"))


def test_pairing_falls_back_to_any_customer_with_the_date():
    rows = [{"slug": "a", "is_customer": True, "conversion_date": "2025-01-01"},
            {"slug": "b", "is_customer": True, "conversion_date": "2025-02-01"},
            {"slug": "ctrl:x.com", "is_customer": False, "conversion_date": "2025-01-01"},
            {"slug": "ctrl:y.com", "is_customer": False, "conversion_date": "2030-01-01"}]
    out = {r["slug"]: r for r in H.pair_controls(rows)}
    assert out["ctrl:x.com"]["paired_with"] == "a" and out["ctrl:y.com"]["paired_with"] is None


def _cache(tmp: Path, ids: list[int]) -> None:
    companies = {str(i): {"crustdata_company_id": i,
                          "basic_info": {"name": f"Co {i}", "primary_domain": f"co{i}.com", "logo_permalink": f"https://x/{i}.jpg",
                                         "professional_network_url": f"https://www.linkedin.com/company/{i}"},
                          "headcount": {"total": 100 + i}, "locations": {"country": "India"},
                          "taxonomy": {"professional_network_industry": "Banking"}} for i in ids}
    (tmp / H.CACHE_NAME).write_text(json.dumps({"fetches": [], "companies": companies}))


def test_from_markdown_attaches_company_display_data_without_fetching(tmp_path):
    _cache(tmp_path, [631519, 5038, 822049, 631480, 633062])  # 339 deliberately missing
    doc = H.from_markdown(MD, tmp_path, fetch=False)
    c = {x["slug"]: x for x in doc["companies"]}
    t = c["ctrl:tatamotors.com"]
    assert t["name"] == "Co 5038" and t["domain"] == "tatamotors.com" and t["logo_url"] == "https://x/5038.jpg"
    assert t["industry"] == "Banking" and t["country"] == "India" and t["headcount"] == 5138
    assert t["linkedin_url"].endswith("/5038") and t["paired_with"] == "rvtech"
    assert c["rvtech"]["domain"] == "rivian.com"  # customers keep the console's customers.yaml domain
    assert doc["meta"]["unresolved"] == ["ctrl:arihantcapital.com"] and doc["meta"]["company_info_credits"] == 0
    assert set(doc) == {"generated_at", "meta", "ranked", "not_predictive", "companies"}
    assert set(t) == {"slug", "is_customer", "paired_with", "conversion_date", "crustdata_id", "name", "domain", "logo_url",
                      "industry", "country", "headcount", "linkedin_url", "features_present", "error"}


def test_from_stats_matches_markdown_shape(tmp_path):
    from ara.signals.backtest import FEATURES, CompanyRow
    _cache(tmp_path, [1, 2])
    rows = [CompanyRow(slug="cust", name="Cust", domain="cust.com", company_id=1, is_customer=True, conversion_date=date(2025, 1, 1),
                       features={"funding_event": True}),
            CompanyRow(slug="ctrl:k.com", name="K", domain="k.com", company_id=2, is_customer=False, conversion_date=date(2025, 1, 1),
                       paired_with="cust")]
    stats = {"funding_event": {"class": None, "p_customer": 1.0, "p_control": 0.0, "lift": 3.0, "support": 1, "p_value": 0.5,
                               "median_lead_days": 10},
             "headcount_acceleration": {"class": None, "p_customer": 0.0, "p_control": 0.0, "lift": 1.0, "support": 0,
                                        "p_value": 1.0, "median_lead_days": None}}
    doc = H.from_stats(stats, rows, 1.234, None, 180, FEATURES, tmp_path, fetch=False)
    assert doc["meta"]["customers"] == 1 and doc["meta"]["controls"] == 1 and doc["meta"]["credits"] == 1.23
    assert [r["feature"] for r in doc["ranked"]] == ["funding_event"] and doc["ranked"][0]["label"] == "hypothesis"
    assert doc["not_predictive"][0]["feature"] == "headcount_acceleration"
    k = doc["companies"][1]
    assert k["paired_with"] == "cust" and k["name"] == "Co 2" and k["domain"] == "k.com"
    assert doc["companies"][0]["features_present"] == ["funding_event"]
