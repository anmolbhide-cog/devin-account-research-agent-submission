"""Signals tied to past deals: the floor, the deal weight from backtest lift, deal_evidence from the dossiers, and the
per-contact lead-signal choice. Offline; reads context/signals/ as shipped plus a tiny synthetic signals dir."""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from ara.schemas import Contact, DealEvidence, Evidence, Signal
from ara.signals import ranking as R

ROOT = Path(__file__).resolve().parent.parent


def _sig(cls: str, strength: int, conf: float, *, n: int = 0, verified: bool = True, contact_id: str | None = None,
         claim: str = "c", quote: str = "q", published: str | None = None) -> Signal:
    ev = Evidence(source="crustdata.job_search", tier=1, url=f"https://x/{cls}/{n}", quote=quote)
    return Signal(id=f"{cls}-{n}", account_domain="ford.com", cls=cls, claim=claim, quote=quote, url=ev.url, strength=strength,
                  confidence=conf, evidence=[ev], quote_verified=verified, contact_id=contact_id, published_at=published)


# ---------------------------------------------------------------- the floor

def test_floor_constant_and_clears_floor():
    assert R.SIGNAL_FLOOR == {"strength": 2, "confidence": 0.6}
    assert "SIGNAL_FLOOR" in R.__doc__ and "never reaches a draft" in " ".join(R.__doc__.split())
    src = (ROOT / "ara" / "signals" / "ranking.py").read_text()
    assert 'SIGNAL_FLOOR: dict[str, float] = {"strength": 2, "confidence": 0.6}\n"""The bar a signal must clear' in src
    assert R.clears_floor(_sig("modernization_program", 2, 0.6))
    assert not R.clears_floor(_sig("modernization_program", 1, 0.99))
    assert not R.clears_floor(_sig("modernization_program", 5, 0.59))


def test_pick_pair_never_returns_a_signal_under_the_floor():
    weak = [_sig("modernization_program", 1, 0.95), _sig("devex_platform_org", 4, 0.5)]
    assert R.pick_pair(weak) == []
    assert R.pick_pair(weak, Contact(id="p1", account_domain="ford.com", name="Pat Doe")) == []
    mixed = weak + [_sig("ai_native_mandate", 3, 0.9, n=1)]
    assert [s.cls for s in R.pick_pair(mixed)] == ["ai_native_mandate"]


# ---------------------------------------------------------------- deal weight

def test_deal_weight_from_lift_table():
    table = {
        "strong": {"lift": 2.0, "support": 10, "label": "strong"},
        "weak": {"lift": 1.4, "support": 17, "label": "weak"},
        "thin": {"lift": 3.0, "support": 1, "label": "hypothesis"},
        "flat": {"lift": 1.0, "support": 12, "label": "not predictive"},
        "neg": {"lift": 0.78, "support": 7, "label": "not predictive"},
        "labelled": {"lift": 1.5, "support": 9, "label": "not predictive"},
    }
    assert R.deal_weight("strong", table) == 1.5           # lift capped at +100% -> +50%
    assert R.deal_weight("weak", table) == 1.2             # 1 + 0.5 * 0.4
    assert R.deal_weight("thin", table) == 1.1             # shrunk: support 1 of 5
    assert R.deal_weight("flat", table) == 1.0
    assert R.deal_weight("neg", table) == 1.0
    assert R.deal_weight("labelled", table) == 1.0         # the label wins even with lift > 1
    assert R.deal_weight("unknown_class", table) == 1.0


def test_shipped_hierarchy_up_weights_predictive_classes_only():
    table = R.lift_table()
    assert table["new_leader_champion_role"]["lift"] > 1 and R.deal_weight("new_leader_champion_role") > 1.0
    assert R.deal_weight("ai_native_mandate") > 1.0
    assert R.deal_weight("modernization_program") == 1.0   # backtested as not predictive
    assert R.deal_weight("funding_event") == 1.0
    assert R.deal_weight("oncall_toil") == 1.0             # never backtested


def test_rank_uses_deal_weight_but_keeps_strength_ceiling():
    a = _sig("modernization_program", 4, 0.9)              # 3.6 x 1.0
    b = _sig("ai_native_mandate", 3, 0.95, n=1)            # 2.85 x 1.2 = 3.42
    c = _sig("new_leader_champion_role", 3, 0.99, n=2)     # 2.97 x 1.23 = 3.65
    ranked = R.attach_deal_evidence([a, b, c], "Automotive")
    assert [s.cls for s in ranked] == ["new_leader_champion_role", "modernization_program", "ai_native_mandate"]
    assert all(1 <= s.strength <= 5 for s in ranked)
    assert c.rank_score > a.rank_score > b.rank_score and a.deal_weight == 1.0


# ---------------------------------------------------------------- deal evidence

def test_deal_evidence_from_synthetic_dossiers(tmp_path: Path):
    sd = tmp_path / "signals"
    (sd / "customers").mkdir(parents=True)
    (sd / "hierarchy.json").write_text(json.dumps({
        "ranked": [{"feature": "ai_native_mandate", "class": "ai_native_mandate", "lift": 1.4, "support": 2, "median_lead_days": 102, "label": "weak"}],
        "not_predictive": [{"feature": "modernization_program", "class": "modernization_program", "lift": 0.78, "support": 7, "label": "not predictive"}],
    }))
    (sd / "weights.yaml").write_text(yaml.safe_dump({"weights": {}}))
    (sd / "taxonomy.yaml").write_text(yaml.safe_dump({"classes": [
        {"key": "ai_native_mandate", "label": "x", "description": "x", "ceiling": 5, "kind": "need", "sources": ["posts"],
         "keywords": ["AI-native", "coding agents"], "proof_points": ["acme"]},
        {"key": "modernization_program", "label": "x", "description": "x", "ceiling": 5, "kind": "need", "sources": ["jobs"], "keywords": ["COBOL"]},
    ]}))

    def dossier(slug: str, name: str, industry: str, conv: str, events: list[dict]) -> None:
        (sd / "customers" / f"{slug}.json").write_text(json.dumps({"slug": slug, "name": name, "industry": industry, "conversion_date": conv, "events": events}))

    dossier("acme", "Acme Bank", "banking", "2025-09-01", [
        {"cls": "ai_native_mandate", "source": "posts", "date": "2025-05-22", "title": "employee post by A (CTO)", "quote": "we are going AI-native", "url": "https://li/1", "tier": 1, "days_before_conversion": 102},
        {"cls": "ai_native_mandate", "source": "jobs", "date": "2025-01-01", "title": "Job post", "quote": "coding agents", "url": "https://li/2", "tier": 1, "days_before_conversion": 243},
        {"cls": "modernization_program", "source": "posts", "date": "2025-08-01", "title": "post", "quote": "COBOL", "url": "https://li/3", "tier": 1, "days_before_conversion": 31},
    ])
    dossier("zed", "Zed Motors", "automotive", "2026-01-01", [
        {"cls": "ai_native_mandate", "source": "posts", "date": "2025-12-01", "title": "company page post", "quote": "coding agents everywhere", "url": "https://li/4", "tier": 1, "days_before_conversion": 31},
        {"cls": "ai_native_mandate", "source": "posts", "date": "2024-01-01", "title": "too old", "quote": "AI-native", "url": "https://li/5", "tier": 1, "days_before_conversion": 731},
    ])
    dossier("nil", "Nil Co", "retail", "2026-02-01", [
        {"cls": "ai_native_mandate", "source": "posts", "date": "2026-01-20", "title": "no url", "quote": "AI-native", "url": None, "tier": 1, "days_before_conversion": 12},
    ])
    dossier("after", "After Inc", "retail", "2026-02-01", [
        {"cls": "ai_native_mandate", "source": "posts", "date": "2026-03-01", "title": "after the buy", "quote": "AI-native", "url": "https://li/6", "tier": 1, "days_before_conversion": -28},
    ])
    (sd / "customers" / "customer_graph.json").write_text("{}")
    R.lift_table.cache_clear(); R._dossiers.cache_clear(); R._taxonomy_meta.cache_clear()

    de = R.deal_evidence_for("ai_native_mandate", "Automotive", signals_dir=str(sd))
    assert isinstance(de, DealEvidence)
    assert (de.seen_in, de.of) == (2, 4)                   # Nil (no url) and After (after the buy) do not count
    assert de.lift == 1.4 and de.median_lead_days == 102 and de.label == "weak"
    assert [e.customer for e in de.examples] == ["Zed Motors", "Acme Bank"]   # same industry first, then the proof-point customer
    zed, acme = de.examples
    assert zed.days_before_buy == 31 and zed.url == "https://li/4" and zed.event_date == "2025-12-01"
    assert acme.days_before_buy == 102 and acme.title.startswith("employee post")  # the post beats the job ad
    # a class with no backtest row and no hierarchy lead time computes the lead time from the dossiers
    de2 = R.deal_evidence_for("modernization_program", None, signals_dir=str(sd))
    assert (de2.seen_in, de2.of, de2.lift, de2.median_lead_days) == (1, 4, 0.78, 31)
    assert R.deal_evidence_for("oncall_toil", None, signals_dir=str(sd)).examples == []
    R.lift_table.cache_clear(); R._dossiers.cache_clear(); R._taxonomy_meta.cache_clear()


def test_attach_deal_evidence_on_shipped_context_and_old_runs_load():
    sigs = [Signal(**s) for s in json.loads((ROOT / "samples" / "ford.com" / "signals.json").read_text())]
    assert all(s.deal_weight == 1.0 and s.rank_score == 0.0 for s in sigs) or any(s.deal_evidence for s in sigs)
    ranked = R.attach_deal_evidence(sigs, "Automotive")
    assert len(ranked) == len(sigs)
    for s in ranked:
        de = s.deal_evidence
        assert de is not None and de.cls == s.cls and de.of >= 40 and 0 <= de.seen_in <= de.of
        assert len(de.examples) <= R.MAX_DEAL_EXAMPLES
        assert len({e.customer for e in de.examples}) == len(de.examples)        # one event per customer
        assert all(e.url and e.days_before_buy is not None and 0 <= e.days_before_buy <= R.DEAL_WINDOW_DAYS for e in de.examples)
        assert abs(s.rank_score - round(s.strength * s.confidence * s.deal_weight, 4)) < 1e-6
    scores = [s.rank_score for s in ranked]
    assert scores == sorted(scores, reverse=True)
    # round-trips through the schema with the new fields, and a signal dict without them still loads
    again = Signal.model_validate(ranked[0].model_dump())
    assert again.deal_evidence == ranked[0].deal_evidence
    legacy = {k: v for k, v in ranked[0].model_dump().items() if k not in ("deal_evidence", "deal_weight", "rank_score")}
    assert Signal.model_validate(legacy).deal_evidence is None


# ---------------------------------------------------------------- per-contact lead

def test_pick_pair_prefers_person_then_team_then_persona_then_account():
    sigs = [
        _sig("modernization_program", 5, 0.95, n=0, claim="Job post mentions mainframe: COSMOS replaces six legacy mainframe applications"),
        _sig("devex_platform_org", 4, 0.8, n=1, contact_id="p-lim", claim="Parshuram Limaye is SVP Cloud Transformation, SRE and Developer Experience"),
        _sig("ai_native_mandate", 3, 0.9, n=2, claim="Employee post: engineers posted about coding agents"),
        _sig("oncall_toil", 3, 0.8, n=3, claim="Job post 'SRE' mentions PagerDuty for the cloud platform team"),
    ]
    limaye = Contact(id="p-lim", account_domain="ford.com", name="Parshuram Limaye", title="SVP Cloud Transformation, SRE and Developer Experience")
    hadi = Contact(id="p-hadi", account_domain="ford.com", name="Hadi Saab", title="Sr. Director, Enterprise AI Transformation",
                   sub_department="Machine Learning & AI Engineering")
    sre = Contact(id="p-sre", account_domain="ford.com", name="Sam Lee", title="Director, Cloud Platform Engineering")
    cto = Contact(id="p-cto", account_domain="ford.com", name="Cenk Ceyhan", title="Chief Technology Officer")
    nobody = Contact(id="p-x", account_domain="ford.com", name="Alex Roe", title="Procurement Analyst")
    assert R.contact_affinity(sigs[1], limaye) == ("person", 0)
    assert R.pick_pair(sigs, limaye)[0].cls == "devex_platform_org"           # about them
    assert R.pick_pair(sigs, sre)[0].cls == "oncall_toil"                     # names their team ("cloud platform")
    assert R.pick_pair(sigs, hadi)[0].cls == "ai_native_mandate"              # their persona's class beats the account's best
    assert R.pick_pair(sigs, cto)[0].cls == "modernization_program"           # an executive reads the account's strongest program
    pair = R.pick_pair(sigs, nobody)
    assert pair[0].cls == "modernization_program" and len(pair) == 2 and pair[1].cls == "devex_platform_org"  # need + timing
    assert R.pick_pair(sigs)[0].cls == "modernization_program"
    assert len({s.cls for s in pair}) == len(pair)


def test_persona_keywords_are_whole_words():
    c = Contact(id="x", account_domain="a.com", name="Rajeev Joshi", title="Senior Director of Software Engineering", sub_department="IT Leadership & Management")
    assert R.persona_classes(c) == set()          # "director" must not match the "cto" key
    assert "security_backlog" in R.persona_classes(Contact(id="y", account_domain="a.com", name="A B", title="VP, Identity and Access Management"))
    assert "data_platform_migration" in R.persona_classes(Contact(id="z", account_domain="a.com", name="A B", title="VP Software Engineering", sub_department="Data Engineering & Analytics"))
