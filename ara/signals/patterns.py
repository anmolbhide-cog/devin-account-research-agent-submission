"""Deal patterns: which combinations of signals, in which order, precede a Devin purchase.

Runs offline over the dated, cited dossiers in context/signals/customers/<slug>.json (customers, built by
customer_graph.py) and context/signals/controls/<slug>.json (industry and size lookalikes at the same date, built by
controls.py). Nothing here calls the network and no model touches a number: every pattern is a rule over event
dates, every statistic is counted.

Features. Each dossier event (class, source, date) maps to one feature key (FEATURE_OF). Hires in the window all
count as "new_leader_champion_role" (any new VP / Director / CXO in engineering) and, where the title says so, also
as new_cto_cio / devex_platform_org / applied_ai_team. Headcount classes fold into headcount_cut / headcount_growth.
Devin mentions, case-study quotes and "flat" headcount rows never count. Post events are capped at POST_CAP per
actor type (company page / employee), by reactions, so dossiers built with 12 quote posts per query (first batch), 6 (second) and 3 (later customers,
controls) are compared on the same footing: the top 3 by reactions of a 12-post fetch are the same posts a 3-post fetch returns.

Window. Only events dated 0..WINDOW_DAYS days before the conversion proxy (the control's paired customer's date)
count. An ordered pattern "A then B" holds when some A event is followed by some B event within GAP_DAYS.

Patterns tested: every single feature (the baseline), every unordered pair, every ordered pair (both directions),
every unordered triple. A pattern is reported when at least MIN_SUPPORT customers show it. Numbers per pattern:
customers_with, controls_with, precision = customers_with / (customers_with + controls_with) under the 1:1 matched
design, recall = customers_with / customers, lift = smoothed P(pattern | customer) / P(pattern | control) (as in
backtest.py), Fisher exact one-sided p, median lead = days between the pattern completing and conversion. Labels:
  strong pattern  p < 0.05, precision >= 0.70, support >= 5
  promising       p < 0.20, precision >= 0.60, support >= 4
  hypothesis      everything else with support >= MIN_SUPPORT
A triple is kept only when its precision beats every one of its pairs; an ordered pair only when the ordering
beats the unordered pair. `firm_only` repeats the counts over customers whose conversion date is not marked
"approximate" in customers.yaml (logo-page customers), as a sensitivity check.

CLI: ara signals patterns  (or .venv/bin/python -m ara.signals.patterns) -> context/signals/PATTERNS.md, patterns.json
"""
from __future__ import annotations

import argparse
import itertools
import json
import logging
import re
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

from ara.config import settings

log = logging.getLogger(__name__)

__all__ = ["FEATURES", "GAP_DAYS", "MIN_SUPPORT", "WINDOW_DAYS", "Company", "Ev", "analyze", "events_by_feature",
           "load_universe", "match_pattern", "pattern_id", "run", "write_outputs"]

SIGNALS_DIR = settings.context_dir / "signals"
CUSTOMERS_DIR = SIGNALS_DIR / "customers"
CONTROLS_DIR = SIGNALS_DIR / "controls"
WINDOW_DAYS = 180
GAP_DAYS = 90
MIN_SUPPORT = 3
POST_CAP = 3
MAX_PATTERNS = 40
MAX_EXAMPLES = 6

# feature key -> (label, plain words a rep reads)
FEATURES: dict[str, tuple[str, str]] = {
    "new_leader_champion_role": ("New engineering leader", "a new VP, Director or C-level engineering leader started"),
    "new_cto_cio": ("New CTO or CIO", "a new CTO, CIO or chief architect started"),
    "devex_platform_org": ("Platform or developer experience team", "a leader runs platform engineering, developer experience or productivity"),
    "applied_ai_team": ("Applied AI team", "a leader runs an applied AI, AI engineering or AI center of excellence team"),
    "new_blocker_role": ("New security or risk leader", "a new CISO, security, risk or governance leader started"),
    "ai_native_mandate": ("AI-first post", "employees or the company posted about going AI-first, AI-native or using coding agents"),
    "modernization_program": ("Legacy modernization push", "job posts, posts or filings name COBOL, mainframe or a modernization program"),
    "efficiency_pressure": ("Efficiency pressure", "news, posts or filings talk about layoffs, hiring freezes or cost discipline"),
    "headcount_cut": ("Headcount cut", "total or engineering headcount fell more than 3% over the window"),
    "headcount_growth": ("Fast headcount growth", "total or engineering headcount grew more than 8% over the window"),
    "oncall_toil": ("On-call and maintenance load", "job posts describe on-call, incident or alert toil"),
    "repo_estate_multi_scm": ("Large, mixed code estate", "job posts name GitHub Enterprise, Bitbucket, Azure DevOps or a large repo estate"),
    "test_quality_push": ("Testing and quality push", "job posts stress test automation and coverage"),
    "data_platform_migration": ("Data platform migration", "job posts describe a move to Snowflake, Databricks or dbt"),
    "security_backlog": ("Security remediation backlog", "job posts or posts name vulnerability remediation at scale"),
    "earnings_tech_forward": ("Technology in public messaging", "earnings calls, filings or news put technology and productivity up front"),
    "funding_event": ("New funding", "a fundraise closed inside the window"),
    "outsourcing_spend": ("Outsourced engineering spend", "an SI is named as a development vendor"),
    "ai_tooling_in_jobs": ("AI coding tools in job posts", "job posts ask for Cursor, Copilot, Claude Code or coding agents"),
    "regulatory_code_change": ("Regulatory code change", "a dated regulation forces code changes"),
    "version_upgrade_wave": ("Version upgrade wave", "framework or runtime upgrades across many repos"),
}
# dossier class -> feature (None: never counts)
FEATURE_OF: dict[str, str | None] = {
    "hiring_freeze_or_cut": "headcount_cut", "eng_headcount_cut": "headcount_cut",
    "headcount_acceleration": "headcount_growth", "eng_headcount_acceleration": "headcount_growth",
    "headcount_flat": None, "eng_headcount_flat": None,
    "devin_mention": None, "existing_devin_footprint": None, "customer_why_quote": None, "stated_use_case": None,
    "competitor_engagement": None,
}
HIRE_CLASSES = {"new_leader_champion_role", "new_cto_cio", "devex_platform_org", "applied_ai_team"}
# first-person adoption language around a Devin mention: "we rolled out Devin", "our team is using Devin"
ADOPTION_RX = re.compile(r"\b(we|we've|we're|our|rolled? out|adopt\w*|deploy\w*|onboard\w*|using|piloting|pilot|licen[cs]e\w*)\b", re.I)
LABELS = {"strong": "strong pattern", "promising": "promising", "hypothesis": "hypothesis"}


@dataclass
class Ev:
    feature: str
    date: str  # ISO day
    title: str
    url: str | None
    source: str
    cls: str
    days_before: int
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Company:
    slug: str
    name: str
    domain: str
    is_customer: bool
    conversion_date: str
    firm_date: bool
    paired_with: str | None
    industry: str | None
    events: dict[str, list[Ev]]  # feature -> events inside the window, oldest first
    role: str | None = None
    contaminated: bool = False


# ------------------------------------------------------------------------------------------- events -> features
def _features_of(cls: str, source: str) -> list[str]:
    if cls in FEATURE_OF:
        f = FEATURE_OF[cls]
        return [f] if f else []
    if source == "hires" and cls in HIRE_CLASSES:
        return ["new_leader_champion_role"] + ([cls] if cls != "new_leader_champion_role" else [])
    return [cls] if cls in FEATURES else []


MIN_HEADCOUNT_BASE = 20
_HC_RX = re.compile(r"(\d[\d,]*)\s*->\s*(\d[\d,]*)")


def _headcount_base_ok(title: str) -> bool:
    """A headcount change counts only when the starting count is at least MIN_HEADCOUNT_BASE people."""
    m = _HC_RX.search(title)
    if not m:
        return True
    try:
        return int(m.group(1).replace(",", "")) >= MIN_HEADCOUNT_BASE
    except ValueError:
        return True


def _cap_posts(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the POST_CAP most-reacted post events per actor type; everything else passes through."""
    groups: dict[str, list[dict[str, Any]]] = {}
    out = []
    for e in events:
        if e.get("source") == "posts":
            key = "company" if str(e.get("title", "")).startswith("company page") else "employee"
            groups.setdefault(key, []).append(e)
        else:
            out.append(e)
    for rows in groups.values():
        rows.sort(key=lambda e: -float((e.get("meta") or {}).get("reactions") or 0))
        out += rows[:POST_CAP]
    return out


def events_by_feature(raw_events: list[dict[str, Any]], conversion: str, window_days: int = WINDOW_DAYS) -> dict[str, list[Ev]]:
    """Map dossier events to features inside the window. `days_before` is recomputed from `conversion`."""
    conv = date.fromisoformat(conversion[:10])
    out: dict[str, list[Ev]] = {}
    for e in _cap_posts(raw_events):
        d = e.get("date")
        if not d:
            continue
        if e.get("source") == "headcount" and not _headcount_base_ok(str(e.get("title") or "")):
            continue  # "Engineering headcount 1 -> 8 (+700%)" is a page with no data, not growth
        try:
            days = (conv - date.fromisoformat(str(d)[:10])).days
        except ValueError:
            continue
        if days < 0 or days > window_days:
            continue
        for f in _features_of(str(e.get("cls")), str(e.get("source"))):
            out.setdefault(f, []).append(Ev(feature=f, date=str(d)[:10], title=str(e.get("title") or "")[:200], url=e.get("url"),
                                            source=str(e.get("source")), cls=str(e.get("cls")), days_before=days, meta=e.get("meta") or {}))
    for rows in out.values():
        rows.sort(key=lambda x: x.date)
    return out


# ------------------------------------------------------------------------------------------- universe
def _load_json(p: Path) -> dict[str, Any] | None:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_universe(customers_dir: Path = CUSTOMERS_DIR, controls_dir: Path = CONTROLS_DIR, customers_yaml: Path | None = None,
                  window_days: int = WINDOW_DAYS) -> tuple[list[Company], list[dict[str, Any]]]:
    """Customers and controls as Company rows. Returns (companies, excluded) where excluded lists dossiers that were
    dropped and why (a control that mentions Devin may be a customer; an empty dossier has nothing to compare)."""
    meta: dict[str, dict[str, Any]] = {}
    yp = customers_yaml or settings.context_dir / "customers.yaml"
    try:
        for c in (yaml.safe_load(yp.read_text()) or {}).get("customers") or []:
            meta[c["slug"]] = c
    except (OSError, ValueError, KeyError):
        pass
    companies: list[Company] = []
    excluded: list[dict[str, Any]] = []
    for p in sorted(Path(customers_dir).glob("*.json")):
        if p.name == "customer_graph.json":
            continue
        d = _load_json(p)
        if not d or not d.get("conversion_date"):
            excluded.append({"slug": p.stem, "is_customer": True, "reason": "unreadable dossier"})
            continue
        if d.get("errors") and not d.get("company_id"):
            excluded.append({"slug": p.stem, "is_customer": True, "reason": "company not resolved"})
            continue
        m = meta.get(d["slug"], {})
        basis = str(m.get("date_basis") or "")
        companies.append(Company(slug=d["slug"], name=d["name"], domain=d["domain"], is_customer=True, conversion_date=d["conversion_date"][:10],
                                 firm_date="approximate" not in basis.lower(), paired_with=None, industry=d.get("industry_crustdata") or d.get("industry"),
                                 events=events_by_feature(d.get("events") or [], d["conversion_date"], window_days), role=m.get("role")))
    for p in sorted(Path(controls_dir).glob("*.json")) if Path(controls_dir).is_dir() else []:
        d = _load_json(p)
        if not d or not d.get("conversion_date"):
            continue
        if not d.get("company_id"):
            excluded.append({"slug": p.stem, "is_customer": False, "reason": "company not resolved"})
            continue
        # a control whose own people said they adopted Devin before the paired customer's date may itself be a customer
        # and is excluded; a passing mention (a list of AI tools, a person named Devin) or one after that date is kept
        # and listed under the caveats
        mentions = [e for e in d.get("events") or [] if e.get("cls") in ("devin_mention", "existing_devin_footprint")
                    and e.get("date") and str(e["date"])[:10] <= d["conversion_date"][:10]]
        adopting = [e for e in mentions if ADOPTION_RX.search(f"{e.get('title') or ''} {e.get('quote') or ''}")]
        c = Company(slug=d["slug"], name=d["name"], domain=d["domain"], is_customer=False, conversion_date=d["conversion_date"][:10],
                    firm_date=True, paired_with=d.get("paired_with"), industry=d.get("industry_crustdata") or d.get("industry"),
                    events=events_by_feature(d.get("events") or [], d["conversion_date"], window_days), contaminated=bool(adopting))
        if c.contaminated:
            excluded.append({"slug": c.slug, "is_customer": False, "reason": "its own people describe adopting Devin inside the window (may be a customer)",
                             "urls": [e.get("url") for e in adopting if e.get("url")][:3]})
            continue
        if mentions:
            excluded.append({"slug": c.slug, "is_customer": False, "kept": True, "reason": "a passing Devin / Cognition mention inside the window; kept as a control",
                             "urls": [e.get("url") for e in mentions if e.get("url")][:3]})
        companies.append(c)
    return companies, excluded


# ------------------------------------------------------------------------------------------- matching (shared with the screen)
def pattern_id(features: list[str], ordered: bool) -> str:
    return ("then:" if ordered else "and:") + "+".join(features)


def match_pattern(events: dict[str, list[Ev]], features: list[str], ordered: bool, gap_days: int = GAP_DAYS) -> list[Ev] | None:
    """The events that satisfy the pattern (one per feature, in feature order), or None. Unordered: the first event
    of each feature. Ordered (two features): the earliest B that follows some A by 0..gap_days, with that A."""
    rows = [events.get(f) or [] for f in features]
    if any(not r for r in rows):
        return None
    if not ordered:
        return [r[0] for r in rows]
    a_rows, b_rows = rows[0], rows[1]
    best: tuple[Ev, Ev] | None = None
    for b in b_rows:
        bd = date.fromisoformat(b.date)
        for a in a_rows:
            delta = (bd - date.fromisoformat(a.date)).days
            if 0 <= delta <= gap_days and a is not b:
                if best is None or b.date < best[1].date:
                    best = (a, b)
                break
    return list(best) if best else None


def completion_lead(matched: list[Ev]) -> int:
    """Days between the pattern completing (its latest event) and conversion."""
    return min(e.days_before for e in matched)


# ------------------------------------------------------------------------------------------- statistics
def _fisher(a: int, b: int, c: int, d: int) -> float:
    try:
        from scipy.stats import fisher_exact
        return float(fisher_exact([[a, b], [c, d]], alternative="greater")[1])
    except Exception:  # noqa: BLE001
        return 1.0


def _lift(hc: int, nc: int, hk: int, nk: int) -> float | None:
    if not nc or not nk:
        return None
    return ((hc + 0.5) / (nc + 1)) / ((hk + 0.5) / (nk + 1))


def _label(p: float, precision: float, support: int) -> str:
    if p < 0.05 and precision >= 0.70 and support >= 5:
        return LABELS["strong"]
    if p < 0.20 and precision >= 0.60 and support >= 4:
        return LABELS["promising"]
    return LABELS["hypothesis"]


def _plain(features: list[str], ordered: bool, gap_days: int) -> tuple[str, str]:
    labels = [FEATURES[f][0] for f in features]
    if ordered:
        name = f"{labels[0]}, then {labels[1].lower()} within {gap_days} days"
        plain = f"{FEATURES[features[0]][1].capitalize()}, and within {gap_days} days {FEATURES[features[1]][1]}."
    else:
        name = " + ".join(labels)
        plain = "All of these inside the same six months: " + "; ".join(FEATURES[f][1] for f in features) + "."
    return name, plain


def _evaluate(companies: list[Company], features: list[str], ordered: bool, gap_days: int, window_days: int) -> dict[str, Any]:
    cust = [c for c in companies if c.is_customer]
    ctrl = [c for c in companies if not c.is_customer]
    hits_c: list[tuple[Company, list[Ev]]] = []
    hits_k = 0
    for c in cust:
        m = match_pattern(c.events, features, ordered, gap_days)
        if m:
            hits_c.append((c, m))
    for c in ctrl:
        if match_pattern(c.events, features, ordered, gap_days):
            hits_k += 1
    hc, nc, nk = len(hits_c), len(cust), len(ctrl)
    # precision, lift and the test use only customers that have a matched control (1:1 design); recall uses every customer
    paired = {c.paired_with for c in ctrl}
    np_ = sum(1 for c in cust if c.slug in paired) or nc
    hp = sum(1 for c, _ in hits_c if c.slug in paired) if paired else hc
    precision = hp / (hp + hits_k) if (hp + hits_k) else 0.0
    p = _fisher(hp, np_ - hp, hits_k, nk - hits_k) if np_ and nk else 1.0
    leads = [completion_lead(m) for _, m in hits_c]
    firm_c = [x for x in hits_c if x[0].firm_date and x[0].slug in paired]
    n_firm = sum(1 for c in cust if c.firm_date and c.slug in paired)
    # controls paired with firm-dated customers
    firm_slugs = {c.slug for c in cust if c.firm_date}
    firm_k = sum(1 for c in ctrl if (c.paired_with in firm_slugs) and match_pattern(c.events, features, ordered, gap_days))
    n_firm_k = sum(1 for c in ctrl if c.paired_with in firm_slugs)
    name, plain = _plain(features, ordered, gap_days)
    examples = sorted(hits_c, key=lambda x: (not x[0].firm_date, -completion_lead(x[1]), x[0].slug))[:MAX_EXAMPLES]
    return {
        "id": pattern_id(features, ordered), "name": name, "plain": plain, "features": list(features), "ordered": ordered,
        "window_days": window_days, "gap_days": gap_days if ordered else None,
        "customers_with": hc, "controls_with": hits_k, "customers": nc, "controls": nk,
        "paired_customers_with": hp, "paired_customers": np_,
        "precision": round(precision, 3), "recall": round(hc / nc, 3) if nc else 0.0,
        "lift": (round(_lift(hp, np_, hits_k, nk), 3) if _lift(hp, np_, hits_k, nk) is not None else None),
        "fisher_p": round(p, 4), "median_lead_days": (int(statistics.median(leads)) if leads else None),
        "label": _label(p, precision, hc),
        "firm_only": {"customers_with": len(firm_c), "customers": n_firm, "controls_with": firm_k, "controls": n_firm_k,
                      "precision": round(len(firm_c) / (len(firm_c) + firm_k), 3) if (len(firm_c) + firm_k) else 0.0},
        "customer_slugs": [c.slug for c, _ in hits_c],
        "examples": [{"customer": c.name, "slug": c.slug, "domain": c.domain, "conversion_date": c.conversion_date, "firm_date": c.firm_date,
                      "lead_days": completion_lead(m),
                      "events": [{"feature": e.feature, "label": FEATURES[e.feature][0], "date": e.date, "title": e.title, "url": e.url,
                                  "source": e.source} for e in m]} for c, m in examples],
    }


def analyze(companies: list[Company], window_days: int = WINDOW_DAYS, gap_days: int = GAP_DAYS, min_support: int = MIN_SUPPORT,
            max_patterns: int = MAX_PATTERNS) -> dict[str, Any]:
    """All singles (baseline) and the ranked, de-duplicated pairs, ordered pairs and triples."""
    cust = [c for c in companies if c.is_customer]
    singles = {f: _evaluate(companies, [f], False, gap_days, window_days) for f in FEATURES}
    usable = [f for f, s in singles.items() if s["customers_with"] >= max(2, min_support - 1)]
    results: dict[str, dict[str, Any]] = {}
    for a, b in itertools.combinations(usable, 2):
        r = _evaluate(companies, [a, b], False, gap_days, window_days)
        if r["customers_with"] >= min_support:
            results[r["id"]] = r
        for x, y in ((a, b), (b, a)):
            o = _evaluate(companies, [x, y], True, gap_days, window_days)
            if o["customers_with"] >= min_support and o["precision"] > r["precision"]:
                results[o["id"]] = o
    pair_prec = {tuple(sorted(r["features"])): r["precision"] for r in results.values() if not r["ordered"]}
    for a, b, c in itertools.combinations(usable, 3):
        best_pair = max(pair_prec.get(tuple(sorted(p)), 0.0) for p in ((a, b), (a, c), (b, c)))
        r = _evaluate(companies, [a, b, c], False, gap_days, window_days)
        if r["customers_with"] >= min_support and r["precision"] > best_pair:
            results[r["id"]] = r
    # how sure we are first (a 100% precision resting on one paired customer must not outrank a 70% seen at thirty),
    # then precision, then recall
    tier = {LABELS["strong"]: 0, LABELS["promising"]: 1, LABELS["hypothesis"]: 2}
    ranked = sorted(results.values(), key=lambda r: (tier[r["label"]], -r["precision"], -r["recall"], r["fisher_p"], r["id"]))
    for i, r in enumerate(ranked, 1):
        r["rank"] = i
    return {
        "generated_at": datetime.now().replace(microsecond=0).isoformat(),
        "window_days": window_days, "gap_days": gap_days, "min_support": min_support, "post_cap": POST_CAP,
        "universe": {
            "customers": len(cust), "controls": len(companies) - len(cust),
            "customers_firm_date": sum(1 for c in cust if c.firm_date),
            "customers_list": [{"slug": c.slug, "name": c.name, "domain": c.domain, "conversion_date": c.conversion_date, "firm_date": c.firm_date,
                                "role": c.role, "industry": c.industry, "features": sorted(c.events)} for c in cust],
            "controls_list": [{"slug": c.slug, "name": c.name, "domain": c.domain, "conversion_date": c.conversion_date, "paired_with": c.paired_with,
                               "industry": c.industry, "features": sorted(c.events)} for c in companies if not c.is_customer],
        },
        "features": {k: {"label": v[0], "plain": v[1]} for k, v in FEATURES.items()},
        "singles": sorted(singles.values(), key=lambda r: (-r["precision"], -r["recall"])),
        "patterns": ranked[:max_patterns],
        "n_tested": 1 + len(results),
    }


# ------------------------------------------------------------------------------------------- outputs
def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{round(100 * x)}%"


def _md(doc: dict[str, Any], excluded: list[dict[str, Any]]) -> str:
    u = doc["universe"]
    L = ["# Deal patterns (combinations that precede a Devin purchase)", "",
         f"Generated {doc['generated_at']} | customers {u['customers']} ({u['customers_firm_date']} with a firm date) | controls {u['controls']} | "
         f"window {doc['window_days']} days before the conversion proxy | ordered patterns allow {doc['gap_days']} days between the two events | "
         f"support >= {doc['min_support']} customers", "",
         "Built offline from the dated, cited dossiers in `customers/` and `controls/` by `ara/signals/patterns.py`. Precision = "
         "P(customer | pattern) under the 1:1 industry-and-size matched design; recall = share of customers showing the pattern; lift and "
         "Fisher p as in HIERARCHY.md. `firm` repeats precision over customers whose conversion date is not approximate (logo-page dates).",
         "", "## How to read the labels", "",
         "- **strong pattern**: Fisher p < 0.05, precision >= 70%, at least 5 customers. Lead with it.",
         "- **promising**: p < 0.20, precision >= 60%, at least 4 customers. Worth tracking; the gap could still be chance.",
         "- **hypothesis**: everything else that at least 3 customers showed. A story, not evidence.",
         "", f"With {u['customers']} customers and {u['controls']} controls most combinations cannot reach p < 0.05; the table reports them anyway, "
         "with their uncertainty, rather than hiding them.", "",
         "## Ranked patterns", "",
         "Ranked by label (how sure we are), then precision, then recall. `paired` = customers with a matched control that show the pattern: "
         "precision, lift and p rest on those and on the controls; `customers` and recall count every customer. `firm` = precision over "
         "firm-dated paired customers (paired customers with / controls with).", "",
         "| # | pattern | customers | paired | controls | precision | firm | recall | lift | Fisher p | median lead (days) | label |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in doc["patterns"]:
        L.append(f"| {r['rank']} | {r['name']} | {r['customers_with']}/{r['customers']} | {r['paired_customers_with']}/{r['paired_customers']} | "
                 f"{r['controls_with']}/{r['controls']} | {_pct(r['precision'])} | "
                 f"{_pct(r['firm_only']['precision'])} ({r['firm_only']['customers_with']}/{r['firm_only']['controls_with']}) | {_pct(r['recall'])} | "
                 f"{r['lift'] if r['lift'] is not None else 'n/a'} | {r['fisher_p']:.3f} | {r['median_lead_days'] if r['median_lead_days'] is not None else 'n/a'} | {r['label']} |")
    if not doc["patterns"]:
        L.append("| - | none reached the support floor | | | | | | | | | | |")
    L += ["", "## The strongest patterns, with the dated events", ""]
    for r in doc["patterns"][:8]:
        L += [f"### {r['rank']}. {r['name']}", "", r["plain"], "",
              f"{r['customers_with']} of {r['customers']} customers ({r['paired_customers_with']} of the {r['paired_customers']} with a matched control) and "
              f"{r['controls_with']} of {r['controls']} controls; precision {_pct(r['precision'])}, recall {_pct(r['recall'])}, Fisher p {r['fisher_p']:.3f}; "
              f"label **{r['label']}**. Customers: " + ", ".join(r["customer_slugs"]) + ".", ""]
        for ex in r["examples"][:4]:
            L.append(f"- **{ex['customer']}** (conversion {ex['conversion_date']}{'' if ex['firm_date'] else ', approximate'}; pattern complete {ex['lead_days']} days before)")
            for e in ex["events"]:
                link = f" [{e['source']}]({e['url']})" if e.get("url") else f" ({e['source']})"
                L.append(f"  - {e['date']} {e['label']}: {e['title'].replace('|', '/')}{link}")
        L.append("")
    L += ["## Single signals (baseline)", "", "| feature | customers | controls | precision | recall | lift | Fisher p | median lead (days) |",
          "|---|---|---|---|---|---|---|---|"]
    for r in doc["singles"]:
        L.append(f"| {FEATURES[r['features'][0]][0]} (`{r['features'][0]}`) | {r['customers_with']}/{r['customers']} | {r['controls_with']}/{r['controls']} | "
                 f"{_pct(r['precision'])} | {_pct(r['recall'])} | {r['lift'] if r['lift'] is not None else 'n/a'} | {r['fisher_p']:.3f} | "
                 f"{r['median_lead_days'] if r['median_lead_days'] is not None else 'n/a'} |")
    L += ["", "## Caveats", "",
          "- Conversion dates are proxies (case-study or announcement dates), so a lead time of 30 days may be 6 months of real sales cycle.",
          "- Customers were found through public case studies and announcements; companies that buy quietly are missing, which biases toward firms that talk about AI.",
          f"- Post-derived features are capped at {doc['post_cap']} most-reacted posts per actor type, because the first dossier batch fetched 12 quote posts and later ones 6.",
          "- Controls share the customer's Crustdata industry and employee range at the same date, but not its geography or ownership.",
          f"- Only {u['controls']} customers have a matched control (credit budget), so precision, lift and p rest on {u['controls']} pairs; the other "
          "customers add recall and examples, not evidence against lookalikes. Build more controls with `ara signals controls` to tighten this.",
          "- Features are the dossier builders' keyword classifications. An 'AI-first post' can be a job post or an employee's hackathon post, "
          f"not only a CTO mandate; a headcount change needs at least {MIN_HEADCOUNT_BASE} people at the start to count. Read the examples, not just the numbers.",
          f"- {doc['n_tested']} patterns were tested; with that many comparisons a p of 0.05 will appear by chance about {max(1, round(doc['n_tested'] * 0.05))} times.",
          "", "## Universe", "", "| slug | customer | conversion | firm date | paired with | industry | features in window |", "|---|---|---|---|---|---|---|"]
    for c in u["customers_list"] + u["controls_list"]:
        L.append(f"| {c['slug']} | {'yes' if 'paired_with' not in c else 'control'} | {c['conversion_date']} | {'yes' if c.get('firm_date', True) else 'no'} | "
                 f"{c.get('paired_with') or '-'} | {c.get('industry') or '-'} | {', '.join(c['features']) or '-'} |")
    dropped = [x for x in excluded if not x.get("kept")]
    kept = [x for x in excluded if x.get("kept")]
    if dropped:
        L += ["", "## Excluded", ""] + [f"- {x['slug']} ({'customer' if x['is_customer'] else 'control'}): {x['reason']}" + (" " + " ".join(x.get("urls") or [])) for x in dropped]
    if kept:
        L += ["", "## Kept with a note", ""] + [f"- {x['slug']} (control): {x['reason']}" + (" " + " ".join(x.get("urls") or [])) for x in kept]
    return "\n".join(L) + "\n"


def write_outputs(doc: dict[str, Any], excluded: list[dict[str, Any]], out_dir: Path = SIGNALS_DIR) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = dict(doc)
    doc["excluded"] = excluded
    jp, mp = out_dir / "patterns.json", out_dir / "PATTERNS.md"
    jp.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    mp.write_text(_md(doc, excluded), encoding="utf-8")
    return mp, jp


def run(customers_dir: Path = CUSTOMERS_DIR, controls_dir: Path = CONTROLS_DIR, out_dir: Path = SIGNALS_DIR, customers_yaml: Path | None = None,
        window_days: int = WINDOW_DAYS, gap_days: int = GAP_DAYS, min_support: int = MIN_SUPPORT) -> dict[str, Any]:
    companies, excluded = load_universe(customers_dir, controls_dir, customers_yaml, window_days)
    doc = analyze(companies, window_days, gap_days, min_support)
    write_outputs(doc, excluded, out_dir)
    doc["excluded"] = excluded
    return doc


def load_patterns(path: Path | None = None) -> dict[str, Any]:
    p = Path(path or SIGNALS_DIR / "patterns.json")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"generated_at": None, "universe": {"customers": 0, "controls": 0}, "patterns": [], "singles": [], "features": {}}


def main() -> None:
    ap = argparse.ArgumentParser(description="Deal patterns over the customer and control dossiers (offline).")
    ap.add_argument("--window", type=int, default=WINDOW_DAYS)
    ap.add_argument("--gap", type=int, default=GAP_DAYS)
    ap.add_argument("--min-support", type=int, default=MIN_SUPPORT)
    ap.add_argument("--out", type=Path, default=SIGNALS_DIR)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    doc = run(out_dir=a.out, window_days=a.window, gap_days=a.gap, min_support=a.min_support)
    print((a.out / "PATTERNS.md").read_text())
    print(f"{doc['universe']['customers']} customers, {doc['universe']['controls']} controls, {len(doc['patterns'])} patterns -> {a.out / 'PATTERNS.md'}")


if __name__ == "__main__":
    main()
