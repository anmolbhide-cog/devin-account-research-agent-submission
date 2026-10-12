"""Signal ranking tied to past Cognition deals, and the per-contact lead-signal choice. Code only; no model calls.

Three inputs, all under context/signals/:
  hierarchy.json   the backtest: per class, lift vs lookalike controls, support, median lead days, label
  weights.yaml     the same numbers in the shape the backtest writes them (fallback when hierarchy.json lacks a class)
  customers/*.json the per-customer dossiers: dated, cited events with the class they were filed under and the number of
                   days before that customer bought

What this module computes:
  deal_weight(cls)         a ranking multiplier from the backtest lift. Classes with lift > 1 are up-weighted, shrunk
                           towards 1 when the support is thin; classes labelled "not predictive" (or never backtested)
                           stay at 1.0. The taxonomy ceiling on strength is untouched: the weight only orders signals.
  deal_evidence_for(cls)   "seen at N of M customers before they bought, about K months ahead" plus up to three dossier
                           events of the same class (one per customer, nearest industry first), each with its date, URL
                           and days-before-buy. This is what a rep shows to prove the pattern.
  rank_signals(...)        strength x confidence x deal_weight, with the honest floor applied by the callers.
  pick_pair(...)           the lead signal for one contact (evidence about them, their team, their persona, then the
                           account) plus one signal of the other kind (need vs timing), never two of the same class.

SIGNAL_FLOOR is the "don't force it" rule: a signal below it is kept in the brief for the record but never reaches a
draft or the plan's why-now list.
"""
from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from statistics import median
from typing import Any

import yaml

from ara.config import settings
from ara.schemas import Contact, DealEvidence, DealExample, Signal

log = logging.getLogger(__name__)

__all__ = [
    "MAX_DEAL_EXAMPLES",
    "PERSONA_CLASSES",
    "SIGNAL_FLOOR",
    "attach_deal_evidence",
    "clears_floor",
    "contact_affinity",
    "deal_evidence_for",
    "deal_weight",
    "lift_table",
    "persona_classes",
    "pick_pair",
    "rank_signals",
]

SIGNALS_DIR = settings.context_dir / "signals"

SIGNAL_FLOOR: dict[str, float] = {"strength": 2, "confidence": 0.6}
"""The bar a signal must clear before it can lead a draft or appear in a plan's why-now list.

strength >= 2 (on the 1-5 taxonomy scale; 1 is "weak hint") and confidence >= 0.6 (the same threshold below which a
fact is never used in a draft, see ara.facts.reconcile). Signals under the floor stay in the brief with their evidence
so the rep can see what was found, but the agent does not build a message on them. An account with nothing above the
floor gets the honest empty state ("no current signal"), never a forced hook."""

MAX_DEAL_EXAMPLES = 3
DEAL_WINDOW_DAYS = 365          # a dossier event counts as "before they bought" inside this window
_SUPPORT_FOR_FULL_WEIGHT = 5    # lift from fewer customers than this is shrunk towards 1.0
_MAX_UPWEIGHT = 0.5             # a class can gain at most +50% from lift
_NOT_PREDICTIVE = {"not predictive", "not_predictive"}

_EXEC_CLASSES = ("earnings_tech_forward", "efficiency_pressure", "ai_native_mandate", "modernization_program")
# title / department keywords -> the classes that persona cares about (the "persona's use case" fallback in pick_pair)
PERSONA_CLASSES: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("machine learning", "genai", "gen ai", "data science", "ai", "ml"),
     ("ai_native_mandate", "applied_ai_team", "ai_tooling_in_jobs", "existing_devin_footprint", "competitor_engagement")),
    (("developer experience", "developer productivity", "devex", "platform", "sre", "reliability", "cloud", "devops", "infrastructure"),
     ("devex_platform_org", "oncall_toil", "version_upgrade_wave", "repo_estate_multi_scm")),
    (("architect", "architecture", "modernization", "mainframe", "legacy"),
     ("modernization_program", "version_upgrade_wave", "earnings_tech_forward")),
    (("quality", "test", "sdet", "qa"), ("test_quality_push",)),
    (("security", "ciso", "appsec", "identity", "access"), ("security_backlog",)),
    (("data engineering", "data platform", "analytics", "warehouse"), ("data_platform_migration",)),
    (("compliance", "regulatory", "risk"), ("regulatory_code_change",)),
    (("procurement", "sourcing", "vendor"), ("outsourcing_spend",)),
    (("chief", "cto", "cio", "svp", "evp", "vice president", "vp"), _EXEC_CLASSES),
]
_STOP = {"and", "the", "of", "for", "at", "in", "on", "to", "with", "senior", "sr", "jr", "lead", "head", "director",
         "manager", "vice", "president", "chief", "officer", "global", "engineering", "technology", "software", "team",
         "group", "services", "service", "enterprise", "staff", "principal", "management", "operations", "it",
         "transformation", "leadership", "experience", "integrated", "solutions", "information", "office", "network",
         "external", "data", "digital", "business", "product", "products", "managing", "general", "strategy", "systems"}


# ---------------------------------------------------------------------------------------------- backtest table
def _load_json(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        log.warning("cannot read %s: %s", p, e)
        return None


@lru_cache(maxsize=4)
def lift_table(signals_dir: str | None = None) -> dict[str, dict[str, Any]]:
    """class -> {lift, support, median_lead_days, label} from hierarchy.json (ranked + not_predictive), then weights.yaml
    for any class hierarchy.json does not name. Cached; pass a different dir to reload (tests)."""
    base = Path(signals_dir) if signals_dir else SIGNALS_DIR
    out: dict[str, dict[str, Any]] = {}
    h = _load_json(base / "hierarchy.json") or {}
    for row in list(h.get("ranked") or []) + list(h.get("not_predictive") or []):
        cls = row.get("class")
        if not cls:
            continue
        out[cls] = {"lift": row.get("lift"), "support": row.get("support") or 0, "median_lead_days": row.get("median_lead_days"),
                    "label": (row.get("label") or "").lower() or None}
    try:
        w = yaml.safe_load((base / "weights.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        w = {}
    for cls, row in (w.get("weights") or {}).items():
        if cls in out or not isinstance(row, dict):
            continue
        lift = row.get("lift")
        out[cls] = {"lift": lift, "support": row.get("support") or 0, "median_lead_days": row.get("median_lead_days"),
                    "label": "not predictive" if lift is not None and lift <= 1 else None}
    return out


def deal_weight(cls: str, table: dict[str, dict[str, Any]] | None = None) -> float:
    """1.0 + up to +50% for classes the backtest found more often at customers than at lookalikes.

    weight = 1 + 0.5 * min(lift - 1, 1) * min(1, support / 5). A class with lift <= 1, labelled not predictive, or
    never backtested stays at 1.0, so unproven classes are never up-weighted; a class seen at one customer only
    (support 1) gets a fifth of its lift credit. The taxonomy ceiling on strength is not touched."""
    row = (table if table is not None else lift_table()).get(cls)
    if not row:
        return 1.0
    lift = row.get("lift")
    if lift is None or lift <= 1 or (row.get("label") or "") in _NOT_PREDICTIVE:
        return 1.0
    shrink = min(1.0, float(row.get("support") or 0) / _SUPPORT_FOR_FULL_WEIGHT)
    return round(1.0 + _MAX_UPWEIGHT * min(float(lift) - 1.0, 1.0) * shrink, 3)


# ---------------------------------------------------------------------------------------------- dossiers
@lru_cache(maxsize=4)
def _dossiers(signals_dir: str | None = None) -> tuple[dict[str, Any], ...]:
    base = (Path(signals_dir) if signals_dir else SIGNALS_DIR) / "customers"
    out = []
    for p in sorted(base.glob("*.json")) if base.is_dir() else []:
        if p.name == "customer_graph.json":
            continue
        d = _load_json(p)
        if isinstance(d, dict) and d.get("slug") and isinstance(d.get("events"), list):
            out.append(d)
    return tuple(out)


@lru_cache(maxsize=4)
def _taxonomy_meta(signals_dir: str | None = None) -> dict[str, dict[str, Any]]:
    base = Path(signals_dir) if signals_dir else SIGNALS_DIR
    try:
        raw = yaml.safe_load((base / "taxonomy.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return {c["key"]: {"kind": c.get("kind", "need"), "proof_points": list(c.get("proof_points") or []),
                       "keywords": [str(k) for k in (c.get("keywords") or [])]}
            for c in raw.get("classes") or [] if c.get("key")}


def _industry_tokens(s: str | None) -> set[str]:
    return {t for t in re.split(r"[^a-z]+", (s or "").lower()) if len(t) > 3 and t not in ("services", "technology")}


def _qualifying(ev: dict[str, Any], cls: str) -> bool:
    if ev.get("cls") != cls or not ev.get("url"):
        return False
    d = ev.get("days_before_conversion")
    return isinstance(d, (int, float)) and 0 <= d <= DEAL_WINDOW_DAYS


def _has_keyword(text: str, keywords: list[str]) -> bool:
    for k in keywords:
        if k and re.search(r"(?<![A-Za-z0-9])" + re.escape(k) + r"(?![A-Za-z0-9])", text, re.IGNORECASE):
            return True
    return False


_SOURCE_RANK = {"hires": 0, "posts": 0, "news": 1, "edgar": 1, "filings": 1, "case_study": 1, "jobs": 2}


def _example_quality(e: dict[str, Any], keywords: list[str]) -> tuple[int, int, int, int]:
    """Lower is better: a class keyword visible in the quote or title, then a hire or the customer's own post over a
    news item over a job ad, then company on the record (tier), then the event closest to the buy."""
    text = f"{e.get('title') or ''} {e.get('quote') or ''}"
    return (0 if _has_keyword(text, keywords) else 1, _SOURCE_RANK.get(str(e.get("source") or ""), 2),
            int(e.get("tier") or 4), int(e["days_before_conversion"]))


def deal_evidence_for(cls: str, account_industry: str | None = None, signals_dir: str | None = None) -> DealEvidence:
    """Past-deal context for one class: counts over every dossier, lift and lead time from the backtest, and up to
    MAX_DEAL_EXAMPLES cited events (one per customer; customers in the account's industry first, then the class's
    named proof-point customers, then the clearest event, then the most recent deal)."""
    table = lift_table(signals_dir)
    row = table.get(cls) or {}
    meta = _taxonomy_meta(signals_dir).get(cls) or {}
    proof = set(meta.get("proof_points") or [])
    keywords = list(meta.get("keywords") or [])
    want = _industry_tokens(account_industry)
    dossiers = _dossiers(signals_dir)
    picks: list[tuple[tuple[int, int, int, int, int], dict[str, Any], dict[str, Any]]] = []
    leads: list[int] = []
    for d in dossiers:
        evs = [e for e in d.get("events") or [] if _qualifying(e, cls)]
        if not evs:
            continue
        leads.append(max(int(e["days_before_conversion"]) for e in evs))
        best = min(evs, key=lambda e: _example_quality(e, keywords))
        q = _example_quality(best, keywords)
        same_industry = 0 if want and (want & _industry_tokens(d.get("industry")) or want & _industry_tokens(d.get("industry_crustdata"))) else 1
        picks.append(((same_industry, 0 if d["slug"] in proof else 1, q[0], q[1], -_date_num(d.get("conversion_date"))), d, best))
    picks.sort(key=lambda t: t[0])
    examples = [DealExample(customer=d.get("name") or d["slug"], event_date=e.get("date"), days_before_buy=int(e["days_before_conversion"]),
                            title=(e.get("title") or "").strip() or cls.replace("_", " "), url=e.get("url"),
                            quote=(e.get("quote") or None)) for _, d, e in picks[:MAX_DEAL_EXAMPLES]]
    med = row.get("median_lead_days")
    if med is None and leads:
        med = int(median(leads))
    return DealEvidence(cls=cls, seen_in=len(leads), of=len(dossiers), lift=row.get("lift"), median_lead_days=med,
                        label=row.get("label"), examples=examples)


def _date_num(s: str | None) -> int:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(s or ""))
    return int(m.group(1) + m.group(2) + m.group(3)) if m else 0


# ---------------------------------------------------------------------------------------------- ranking
def clears_floor(s: Signal) -> bool:
    """True when the signal may lead a draft or a why-now list (see SIGNAL_FLOOR)."""
    return s.strength >= SIGNAL_FLOOR["strength"] and s.confidence >= SIGNAL_FLOOR["confidence"]


def attach_deal_evidence(signals: list[Signal], account_industry: str | None = None, signals_dir: str | None = None) -> list[Signal]:
    """Fill deal_evidence, deal_weight and rank_score on every signal (in place) and return them best first."""
    cache: dict[str, DealEvidence] = {}
    table = lift_table(signals_dir)
    for s in signals:
        if s.cls not in cache:
            cache[s.cls] = deal_evidence_for(s.cls, account_industry, signals_dir)
        s.deal_evidence = cache[s.cls]
        s.deal_weight = deal_weight(s.cls, table)
        s.rank_score = round(s.strength * s.confidence * s.deal_weight, 4)
    return rank_signals(signals)


def rank_signals(signals: list[Signal]) -> list[Signal]:
    """Best first by strength x confidence x deal weight; newer wins ties."""
    def key(s: Signal) -> tuple[float, str]:
        score = s.rank_score or round(s.strength * s.confidence * (s.deal_weight or deal_weight(s.cls)), 4)
        return (score, s.published_at or "")
    return sorted(signals, key=key, reverse=True)


# ---------------------------------------------------------------------------------------------- per-contact lead
def _tokens(s: str | None) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", (s or "").lower()) if t]


def _words(*parts: str | None) -> set[str]:
    out: set[str] = set()
    for p in parts:
        for t in _tokens(p):
            if len(t) >= 4 and t not in _STOP:
                out.add(t)
    return out


def _bigrams(*parts: str | None) -> set[str]:
    """Adjacent word pairs with no stop word, e.g. 'cloud transformation', 'developer experience', 'ai engineering'."""
    out: set[str] = set()
    for p in parts:
        toks = _tokens(p)
        for a, b in zip(toks, toks[1:]):
            if a not in _STOP and b not in _STOP and (len(a) >= 2 and len(b) >= 3):
                out.add(f"{a} {b}")
    return out


def team_match(contact: Contact, text: str) -> set[str]:
    """Title / sub-department phrases found in the evidence: a two-word phrase, or two distinct specific words."""
    norm = " " + " ".join(_tokens(text)) + " "
    hits = {bg for bg in _bigrams(contact.title, contact.sub_department) if f" {bg} " in norm}
    if hits:
        return hits
    singles = _words(contact.title, contact.sub_department) & _words(text)
    return singles if len(singles) >= 2 else set()


def persona_classes(contact: Contact) -> set[str]:
    """Classes the contact's title and sub-department say they own (PERSONA_CLASSES). An executive title with no
    functional match falls back to the classes an executive reads (earnings, efficiency, AI mandate, modernization)."""
    hay = " ".join(x for x in (contact.title, contact.sub_department) if x).lower()

    def has(keys: tuple[str, ...]) -> bool:
        return any(re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", hay) for k in keys)

    out: set[str] = set()
    exec_keys: tuple[str, ...] = ()
    for keys, classes in PERSONA_CLASSES:
        if classes == _EXEC_CLASSES:
            exec_keys = keys
            continue
        if has(keys):
            out.update(classes)
    if not out and has(exec_keys):
        out.update(_EXEC_CLASSES)
    return out


AFFINITY_TIERS = ("person", "team", "persona", "account")


def contact_affinity(s: Signal, contact: Contact | None) -> tuple[str, int]:
    """(reason, tier) for how personal a signal is to this contact; lower tier wins before any score:
    person  0  the signal is about them (contact_id match, or their full name in the evidence)
    team    1  their team, sub-department or title words appear in the claim or quote
    persona 2  the class is one their persona owns (PERSONA_CLASSES)
    account 3  everything else"""
    if contact is None:
        return "account", 3
    text = f"{s.claim} {s.quote}"
    low = text.lower()
    name = (contact.name or "").strip()
    if (s.contact_id and s.contact_id == contact.id) or (len(name.split()) >= 2 and name.lower() in low):
        return "person", 0
    if team_match(contact, text):
        return "team", 1
    if s.cls in persona_classes(contact):
        return "persona", 2
    return "account", 3


def pick_pair(signals: list[Signal], contact: Contact | None = None, kinds: dict[str, str] | None = None) -> list[Signal]:
    """[lead, other] for one contact. Only quote-verified signals above SIGNAL_FLOOR are considered.

    Order: contact affinity tier first (about them, then their team, then their persona's classes, then the account),
    then strength x confidence x deal_weight, then recency. The lead is the first; the second is the best signal of the
    other kind (need vs timing) in a different class, when one exists."""
    kinds = kinds or {k: v["kind"] for k, v in _taxonomy_meta().items()}
    eligible = [s for s in signals if s.quote_verified and clears_floor(s)]
    if not eligible:
        return []

    def key(s: Signal) -> tuple[int, float, str]:
        base = s.strength * s.confidence * (s.deal_weight if s.deal_weight else deal_weight(s.cls))
        return (-contact_affinity(s, contact)[1], base, s.published_at or "")

    ranked = sorted(eligible, key=key, reverse=True)
    lead = ranked[0]
    other_kind = "timing" if kinds.get(lead.cls, "need") == "need" else "need"
    second = next((s for s in ranked if kinds.get(s.cls, "need") == other_kind and s.cls != lead.cls), None)
    return [lead] + ([second] if second is not None else [])
