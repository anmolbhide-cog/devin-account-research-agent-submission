"""Lookalike archetypes: who you talk to, in what order, differs by industry. This module learns that per industry
group from the customer dossiers (context/signals/customers/<slug>.json, built by customer_graph.py) and from
synthetic seed deals (fixtures/deals/*.json), and writes context/archetypes/<group>.yaml for the org mapper.

Sources (all local files, zero credits):
  dossier.case_study.champion_titles / economic_buyer_titles   tier 1 (the customer's own case study)
  dossier.narrative.buying_center_pattern / approach_order     tier 4 (model narrative over cited events)
  dossier.buying_center rows with fit >= 0.7                   tier 2 (Crustdata snapshot scored by personas.yaml)
  dossier.events[].cls                                         lead signals in the 365 days before conversion
  fixtures/deals/*.json                                        synthetic seed, always labelled, weighted 0.5

What is inferred: every pattern weight is a frequency, normalised to [0, 1] inside its role and group. A group with
fewer than three weighted sources is "low" confidence and its approach order falls back to the per-group default.
Nothing here is a confirmed org chart; it is a prior that `ara.researchers.org.apply_archetype` adds as tier-4 evidence.
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from ara.config import settings

log = logging.getLogger(__name__)

__all__ = [
    "ARCHETYPES_DIR",
    "CUSTOMERS_DIR",
    "CUSTOMERS_YAML",
    "DEALS_DIR",
    "GROUPS",
    "GROUP_DEFAULTS",
    "add_customer",
    "build_archetypes",
    "canonical_step",
    "group_for_account",
    "industry_group",
    "load_archetype",
    "load_deals",
    "load_dossiers",
    "match_title_patterns",
]

ARCHETYPES_DIR = settings.context_dir / "archetypes"
CUSTOMERS_DIR = settings.context_dir / "signals" / "customers"
DEALS_DIR = settings.fixtures_dir / "deals"
CUSTOMERS_YAML = settings.context_dir / "customers.yaml"

SYNTHETIC_WEIGHT = 0.5
MIN_ROW_FIT = 0.7
ROLES = ("champion", "economic_buyer", "blocker")
NON_LEAD_CLASSES = {"customer_why_quote", "stated_use_case", "devin_mention", "headcount_flat", "eng_headcount_flat"}
_NOT_A_BUYER = re.compile(r"assistan(t|ce)|secretary|\bintern\b|student|recruit", re.IGNORECASE)

GROUPS = [
    "automotive_and_mobility", "financial_services", "insurance", "healthcare_and_pharma", "retail_and_consumer",
    "software_and_internet", "it_services_and_consulting", "industrial_and_aerospace", "logistics_and_transport",
    "government_and_defense", "energy_and_utilities", "telecom_and_media", "other",
]

# Ordered: the first group with a keyword hit wins, so the specific groups come before the broad ones
# (insurance before healthcare because "health insurance" is insurance; consumer before hardware; etc).
_KEYWORDS: list[tuple[str, list[str]]] = [
    ("insurance", ["insurance", "insurer", "reinsurance", "actuarial", "insurtech"]),
    ("government_and_defense", ["government", "defense", "defence", "military", "public sector", "federal", "space manufacturing"]),
    ("automotive_and_mobility", ["automotive", "motor vehicle", "car rental", "mobility", "vehicle", "automaker", "auto parts",
                                 "trucks", "ev maker", "electric vehicle", "rideshare", "ride-hailing"]),
    ("financial_services", ["fintech", "bank", "banking", "payments", "financial", "securities", "capital markets", "asset management",
                            "wealth", "investment", "lending", "credit", "crypto", "blockchain", "exchange", "trading"]),
    ("healthcare_and_pharma", ["health", "pharma", "pharmaceutical", "biotech", "medical", "hospital", "life sciences", "clinical"]),
    ("energy_and_utilities", ["energy", "utility", "utilities", "oil", "gas", "power", "renewable", "solar", "electric utility", "mining"]),
    ("telecom_and_media", ["telecom", "telecommunications", "media", "broadcast", "entertainment", "publishing", "wireless", "cable",
                           "streaming", "news"]),
    ("logistics_and_transport", ["logistics", "transport", "transportation", "freight", "shipping", "supply chain", "airline",
                                 "aviation services", "trucking", "rail", "delivery"]),
    ("industrial_and_aerospace", ["aerospace", "aviation", "industrial", "manufacturing", "machinery", "chemicals", "construction",
                                  "engineering services", "equipment", "materials", "automation"]),
    ("it_services_and_consulting", ["it services", "it consulting", "consulting", "professional services", "outsourcing",
                                    "system integrator", "systems integrator", "managed services", "advertising services", "agency",
                                    "staffing", "business services", "legal services"]),
    ("retail_and_consumer", ["retail", "e-commerce", "ecommerce", "commerce", "grocery", "consumer", "apparel", "restaurant",
                             "hospitality", "travel", "marketplace", "food", "beverage", "cosmetics", "beauty"]),
    ("software_and_internet", ["software", "saas", "internet", "technology", "tech", "cloud", "data", "ai ", "artificial intelligence",
                               "infrastructure", "database", "semiconductor", "hardware", "networking", "computer", "platform",
                               "information services", "cybersecurity", "developer tools", "gaming", "legal tech", "compliance saas",
                               "analytics", "it "]),
]

# Per-group priors: description, default approach order (used when no source gives one), and the seed notes that say
# what the automotive and financial-services archetypes are expected to look like before the evidence fills in.
GROUP_DEFAULTS: dict[str, dict[str, Any]] = {
    "automotive_and_mobility": {
        "description": "OEMs, EV makers, mobility and rental. Software sits beside vehicle engineering, so the Devin buyer is the "
                       "cloud/platform/SRE/DevEx leader or the vehicle-software org, signed by the CTO, CIO or Chief Software Officer. "
                       "Functional safety, vehicle cybersecurity and procurement are the gates.",
        "approach_order": ["platform / DevEx / SRE leader", "vehicle software / SDV leader", "CTO / CIO / Chief Software Officer",
                           "functional safety / homologation", "CISO / security / third-party risk", "procurement / sourcing"],
    },
    "financial_services": {
        "description": "Banks, fintech, payments, capital markets. The champion is the head of engineering platforms, developer "
                       "productivity or an Applied AI / AI CoE lead; the signer is a divisional CIO/CTO or Group CTO. AI governance, "
                       "model risk, the CISO, third-party risk and legal sit on the path and must be met early.",
        "approach_order": ["Applied AI / AI CoE lead", "platform / DevEx / SRE leader", "AI governance / model risk",
                           "CTO / CIO / Chief Software Officer", "CISO / security / third-party risk", "legal / compliance / privacy"],
    },
    "insurance": {
        "description": "Carriers, insurtech, health insurers. Platform or claims/policy engineering leaders champion; the CIO or a "
                       "divisional CTO signs; model risk, the CISO and procurement gate.",
        "approach_order": ["platform / DevEx / SRE leader", "VP / Head of Engineering", "CTO / CIO / Chief Software Officer",
                           "AI governance / model risk", "CISO / security / third-party risk", "procurement / sourcing"],
    },
    "healthcare_and_pharma": {
        "description": "Providers, payers' tech arms, pharma and health tech. Digital / data platform leaders champion; the CIO or "
                       "CDO signs; privacy, compliance and validation (GxP) gate.",
        "approach_order": ["platform / DevEx / SRE leader", "digital / transformation leader", "CTO / CIO / Chief Software Officer",
                           "legal / compliance / privacy", "CISO / security / third-party risk", "procurement / sourcing"],
    },
    "retail_and_consumer": {
        "description": "Retail, e-commerce, consumer brands. Engineering leaders champion; the CTO signs; security and procurement gate.",
        "approach_order": ["VP / Head of Engineering", "platform / DevEx / SRE leader", "CTO / CIO / Chief Software Officer",
                           "CISO / security / third-party risk", "procurement / sourcing"],
    },
    "software_and_internet": {
        "description": "Software, internet and infrastructure companies. Bottom-up: engineers and the VP Engineering champion, the CTO "
                       "or CEO signs quickly; security review is the main gate.",
        "approach_order": ["VP / Head of Engineering", "engineers on the pilot team", "CTO / CIO / Chief Software Officer",
                           "CISO / security / third-party risk"],
    },
    "it_services_and_consulting": {
        "description": "SIs, consultancies and agencies. Delivery or practice leaders champion (margin on client work); the CTO/CIO "
                       "signs; client contracts and security gate.",
        "approach_order": ["digital / transformation leader", "VP / Head of Engineering", "CTO / CIO / Chief Software Officer",
                           "CISO / security / third-party risk", "legal / compliance / privacy"],
    },
    "industrial_and_aerospace": {
        "description": "Industrial, aerospace and manufacturing. Digital or software platform leaders champion; the CIO/CDO signs; "
                       "export control, compliance, security and procurement gate.",
        "approach_order": ["platform / DevEx / SRE leader", "digital / transformation leader", "CTO / CIO / Chief Software Officer",
                           "legal / compliance / privacy", "CISO / security / third-party risk", "procurement / sourcing"],
    },
    "logistics_and_transport": {
        "description": "Logistics and transport. Often SI-led; the VP Engineering or IT champion, the CIO signs, security and "
                       "procurement gate.",
        "approach_order": ["VP / Head of Engineering", "CTO / CIO / Chief Software Officer", "CISO / security / third-party risk",
                           "procurement / sourcing"],
    },
    "government_and_defense": {
        "description": "Public sector and defense. Program or mission software leaders champion; the CIO/CTO signs; security "
                       "accreditation and contracting gate.",
        "approach_order": ["platform / DevEx / SRE leader", "CTO / CIO / Chief Software Officer", "CISO / security / third-party risk",
                           "procurement / sourcing"],
    },
    "energy_and_utilities": {
        "description": "Energy and utilities. IT platform or digital leaders champion; the CIO signs; OT security and procurement gate.",
        "approach_order": ["platform / DevEx / SRE leader", "digital / transformation leader", "CTO / CIO / Chief Software Officer",
                           "CISO / security / third-party risk", "procurement / sourcing"],
    },
    "telecom_and_media": {
        "description": "Telecom and media. Platform/DevEx leaders champion; the CTO/CIO signs; security and procurement gate.",
        "approach_order": ["platform / DevEx / SRE leader", "CTO / CIO / Chief Software Officer", "CISO / security / third-party risk",
                           "procurement / sourcing"],
    },
    "other": {
        "description": "No industry match. Generic enterprise order.",
        "approach_order": ["VP / Head of Engineering", "CTO / CIO / Chief Software Officer", "CISO / security / third-party risk",
                           "procurement / sourcing"],
    },
}

# Title pattern library per role: (label, regex). A title can match several; each match counts for that label.
# Labels are the "regex-ish phrases" written to the YAML; the regex is what apply_archetype matches titles against.
TITLE_PATTERNS: dict[str, list[tuple[str, str]]] = {
    "champion": [
        ("VP/SVP Cloud Platform, SRE and Developer Experience",
         r"cloud (transformation|platform|engineering|infrastructure)|site reliability|\bsre\b|developer experience|\bdevex\b|\bdevops\b"),
        ("Vehicle Software / Software-Defined Vehicle leader", r"vehicle software|software[- ]defined vehicle|\bsdv\b|connected (car|vehicle)"),
        ("Head of Engineering Platforms", r"engineering platforms?|platform engineering|platforms? (and|&) (infrastructure|tools)|technology platforms"),
        ("Developer Productivity / Engineering Effectiveness",
         r"developer productivity|engineering (productivity|effectiveness|excellence|enablement|operations)|developer (tools|tooling|platform)"),
        ("Applied AI / AI CoE lead",
         r"applied ai|ai (center|centre) of excellence|\bai coe\b|head of ai|ai engineering|generative ai|\bgenai\b|enterprise ai|ai (platform|enablement|transformation|acceleration)"),
        ("VP / Head of Engineering",
         r"(vp|svp|vice president|head|director)[, ]+(of )?(global )?(software |product )?engineering|engineering (leader|lead|head)|head of (software|technology)"),
        ("CTO as hands-on champion (smaller org)", r"\bcto\b|chief technology officer"),
        ("Engineers on the pilot team", r"(software|frontend|backend|staff|senior|principal|full[- ]stack) (engineer|developer)"),
        ("Modernization / legacy program lead", r"moderni[sz]ation|legacy (systems|platforms?)|mainframe|migration"),
        ("Data platform lead", r"data (platform|engineering|infrastructure)"),
        ("Quality / test engineering lead", r"quality engineering|\bqa\b|test automation|software quality"),
        ("Architecture lead", r"architect"),
    ],
    "economic_buyer": [
        ("CTO", r"chief technology officer|\bcto\b"),
        ("CIO", r"chief information officer|\bcio\b"),
        ("Chief Software / Digital / Data Officer", r"chief (software|digital|data|product and technology) (and \w+ )?officer|\bcdo\b|\bcdio\b|\bcso\b"),
        ("Divisional / Group CTO or CIO", r"(divisional|division|group|business unit|\bbu\b|regional|global)[\w ,]*\b(cto|cio)\b|\b(cto|cio)\b[\w ,]*(division|group|business unit)"),
        ("SVP/EVP Engineering or Technology", r"(svp|evp|senior vice president|executive vice president)[\w ,]*(engineering|technology|\bit\b|digital|software)"),
        ("VP Engineering (signs in smaller orgs)", r"(vp|vice president)[, ]+(of )?(software )?engineering"),
        ("CEO / founder", r"\bceo\b|founder|chief executive"),
        ("Chief AI Officer", r"chief ai officer|chief artificial intelligence|\bcaio\b"),
        ("Chief Architect", r"chief (software |enterprise |technology )?architect"),
    ],
    "blocker": [
        ("CISO / information security", r"\bciso\b|information security|cyber ?security|security"),
        ("AI governance / model risk", r"ai governance|responsible ai|model risk|ai (risk|ethics|policy|compliance|assurance|safety)|trustworthy ai"),
        ("Third-party / vendor risk", r"third[- ]party risk|vendor risk|vendor management|supplier (risk|management)"),
        ("Legal / general counsel / compliance", r"legal|counsel|compliance|regulatory affairs"),
        ("Procurement / sourcing", r"procurement|sourcing|purchasing"),
        ("Functional safety / homologation", r"functional safety|iso ?26262|system safety|homologation|product safety"),
        ("Data privacy / protection", r"privacy|data protection|\bdpo\b"),
        ("Enterprise architecture review", r"architecture (review|board|governance)|enterprise architect"),
        ("Regulatory / validation (GxP, export control)", r"\bgxp\b|validation|quality assurance|regulatory|export control"),
    ],
}

# Canonical approach steps, first match wins. Checked in this order so "AI Governance" is not read as Applied AI and
# "Chief Information Security Officer" is not read as CIO.
STEP_LIBRARY: list[tuple[str, str]] = [
    ("AI governance / model risk", r"ai governance|responsible ai|model risk|ai (risk|ethics|policy|compliance|assurance)|" +
                                   r"technology risk|tech risk|risk (and|&) control|chief risk|\bcro\b"),
    ("CISO / security / third-party risk", r"\bciso\b|security|third[- ]party|\btprm\b|vendor risk|cyber"),
    ("legal / compliance / privacy", r"legal|counsel|compliance|privacy|data protection"),
    ("procurement / sourcing", r"procurement|sourcing|purchasing|contracting"),
    ("functional safety / homologation", r"functional safety|iso ?26262|homologation|safety"),
    ("regulatory / validation (GxP, export control)", r"validation|\bgxp\b|export control|regulatory"),
    ("Applied AI / AI CoE lead", r"applied ai|ai coe|cent(er|re) of excellence|head of ai|ai engineering|genai|generative ai|enterprise ai|ai transformation|ai platform"),
    ("vehicle software / SDV leader", r"vehicle software|software[- ]defined vehicle|\bsdv\b|vehicle"),
    ("platform / DevEx / SRE leader", r"platform|devex|developer experience|developer productivity|\bsre\b|site reliability|devops|cloud|" +
                                      r"engineering (effectiveness|excellence|enablement)|infrastructure"),
    ("CTO / CIO / Chief Software Officer", r"\bcto\b|\bcio\b|\bcdo\b|chief (technology|information|software|digital|data|product and technology)|chief architect"),
    ("CEO / founder", r"\bceo\b|founder|chief executive"),
    ("architecture / technical evaluation", r"architect|technical evaluation|evaluator"),
    ("systems integrator partner", r"systems? integrator|\bsi\b partner|integrator partner|account team"),
    ("IT applications / enterprise systems leader", r"enterprise applications|it applications|enterprise systems|business systems|\berp\b"),
    ("engineers on the pilot team", r"engineers?\b[\w /]*(pilot|team)|pilot (team|group)|(staff|senior|principal|software|frontend|backend|founding) " +
                                    r"engineers?|developers|member of technical staff|on-call"),
    ("VP / Head of Engineering", r"(vp|svp|vice president|head|director)[^,]*engineering|engineering (leader|lead|manager|head)|head of (software|technology)"),
    ("data / analytics leader", r"\bdata\b|analytics"),
    ("QA / quality leader", r"\bqa\b|quality|test"),
    ("digital / transformation leader", r"digital|transformation|innovation|delivery|practice"),
    ("customer support / solutions lead", r"support|customer success|solutions|implementation"),
    ("business sponsor", r"business|product|operations|finance|\bcoo\b|\bcfo\b|general manager|\bgm\b"),
]
_STEP_RX = [(label, re.compile(rx, re.IGNORECASE)) for label, rx in STEP_LIBRARY]
_TITLE_RX = {role: [(label, re.compile(rx, re.IGNORECASE), rx) for label, rx in pats] for role, pats in TITLE_PATTERNS.items()}
_ROLE_WORDS = {
    "champion": re.compile(r"champion|sponsor(ed)? internally|drove|led the (pilot|adoption|evaluation)|advocat|grassroots|hands-on", re.IGNORECASE),
    "economic_buyer": re.compile(r"economic buyer|signed|signer|signs|budget|approved|sponsor(?! internally)|decision[- ]maker|owner of", re.IGNORECASE),
    "blocker": re.compile(r"block|gate|slow|veto|review(ed)? by|compliance|risk|security|procurement|legal|governance", re.IGNORECASE),
}


# ---------------------------------------------------------------------------------------------------------------
# industry -> group
# ---------------------------------------------------------------------------------------------------------------
def industry_group(industry: str | None, industry_crustdata: str | None = None) -> str:
    """Map free-text industry labels (customers.yaml industry + Crustdata industry) to one of GROUPS."""
    for label in (industry, industry_crustdata):  # the curated label wins; the Crustdata taxonomy is the fallback
        text = f" {(label or '').lower().strip()} "
        if not text.strip():
            continue
        for group, kws in _KEYWORDS:
            if any(kw in text for kw in kws):
                return group
    return "other"


def group_for_account(account: Any) -> str:
    """Group for an ara.schemas.Account (uses industries, then the resolver description as a weak fallback)."""
    inds = " ; ".join(getattr(account, "industries", None) or [])
    g = industry_group(inds)
    if g == "other" and getattr(account, "description", None):
        g = industry_group((account.description or "")[:300])
    return g


# ---------------------------------------------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------------------------------------------
def match_title_patterns(role: str, title: str | None) -> list[tuple[str, str]]:
    """[(label, regex)] of the role's library patterns that match the title."""
    if not title:
        return []
    return [(label, rx) for label, crx, rx in _TITLE_RX.get(role, []) if crx.search(title)]


def canonical_step(text: str | None) -> str | None:
    """Map a free-text approach step ('DevOps/SRE lead', 'General Counsel') to a canonical step label."""
    if not text or not str(text).strip():
        return None
    t = str(text).strip()
    for label, rx in _STEP_RX:
        if rx.search(t):
            return label
    return re.sub(r"\s+", " ", t)[:60]


def _norm_title_pattern(title: str) -> tuple[str, str]:
    """Fallback for an evidence title the library does not know: label = the title, regex = its content words."""
    words = [w for w in re.findall(r"[a-z0-9+#/]+", title.lower())
             if w not in {"of", "and", "the", "for", "to", "in", "at", "a", "an", "&", "sr", "senior", "jr", "global", "head", "vp",
                          "svp", "evp", "vice", "president", "director", "manager", "lead", "chief", "officer"}]
    rx = r".*".join(re.escape(w) for w in words) if words else re.escape(title.lower())
    return title.strip()[:80], rx


def _safe_json(p: Path) -> dict[str, Any] | None:
    try:
        d = json.loads(p.read_text())
    except (OSError, json.JSONDecodeError) as e:  # a dossier being written by another process
        log.warning("skipping %s: %s", p.name, e)
        return None
    return d if isinstance(d, dict) else None


def load_dossiers(customers_dir: Path) -> list[dict[str, Any]]:
    """Every per-customer dossier under customers_dir (partial or in-progress files are skipped, never fatal)."""
    out = []
    for p in sorted(Path(customers_dir).glob("*.json")):
        if p.name.startswith("_") or p.name == "customer_graph.json":
            continue
        d = _safe_json(p)
        if d and d.get("slug") and "events" in d:
            out.append(d)
    return out


def load_deals(deals_dir: Path) -> list[dict[str, Any]]:
    out = []
    for p in sorted(Path(deals_dir).glob("*.json")) if Path(deals_dir).is_dir() else []:
        d = _safe_json(p)
        if not d or not d.get("deal_id"):
            continue
        d.setdefault("source", "synthetic seed")
        if d.get("industry_group") not in GROUPS:
            d["industry_group"] = industry_group(d.get("industry") or d.get("industry_group"))
        out.append(d)
    return out


# ---------------------------------------------------------------------------------------------------------------
# aggregation
# ---------------------------------------------------------------------------------------------------------------
class _Acc:
    """Per-group accumulator. Weighted support per (role, label) with the contributing sources kept apart."""

    def __init__(self, group: str):
        self.group = group
        self.real: list[str] = []
        self.synthetic: list[str] = []
        self.patterns: dict[str, dict[str, dict[str, Any]]] = {r: {} for r in ROLES}
        self.subdepts: Counter[str] = Counter()
        self.signals_real: Counter[str] = Counter()
        self.signals_synth: Counter[str] = Counter()
        self.orders: list[tuple[tuple[str, ...], float, str]] = []  # (steps, weight, source id)

    def add_pattern(self, role: str, label: str, rx: str, source: str, synthetic: bool, basis: str) -> None:
        slot = self.patterns[role].setdefault(label, {"pattern": rx, "real": set(), "synthetic": set(), "basis": set()})
        (slot["synthetic"] if synthetic else slot["real"]).add(source)
        slot["basis"].add(basis)

    def add_titles(self, role: str, titles: list[str] | None, source: str, synthetic: bool, basis: str, fallback: bool) -> None:
        for t in titles or []:
            if not t or not str(t).strip() or _NOT_A_BUYER.search(str(t)):
                continue
            hits = match_title_patterns(role, str(t))
            if not hits and fallback:
                hits = [_norm_title_pattern(str(t))]
            for label, rx in hits:
                self.add_pattern(role, label, rx, source, synthetic, basis)

    def add_narrative_text(self, text: str | None, source: str) -> None:
        """Mine 'who championed, who signed, who blocked' prose: a sentence mentioning a role word lends its title
        matches to that role."""
        if not text:
            return
        for sent in re.split(r"(?<=[.;])\s+", text):
            roles = [r for r, rx in _ROLE_WORDS.items() if rx.search(sent)]
            for role in roles:
                for label, rx in match_title_patterns(role, sent):
                    self.add_pattern(role, label, rx, source, False, "narrative")


def _weighted(acc: _Acc, role: str) -> list[dict[str, Any]]:
    rows = []
    for label, s in acc.patterns[role].items():
        n_real, n_syn = len(s["real"]), len(s["synthetic"])
        support = n_real + SYNTHETIC_WEIGHT * n_syn
        basis = "evidence+seed" if n_real and n_syn else ("evidence" if n_real else "seed")
        rows.append({"title": label, "pattern": s["pattern"], "support": round(support, 2), "weight": 0.0, "n_real": n_real,
                     "n_synthetic": n_syn, "basis": basis, "evidence_kinds": sorted(s["basis"]),
                     "examples": sorted(s["real"])[:6] + [f"synthetic:{x}" for x in sorted(s["synthetic"])[:4]]})
    mx = max((r["support"] for r in rows), default=0.0)
    for r in rows:
        r["weight"] = round(r["support"] / mx, 2) if mx else 0.0
    rows.sort(key=lambda r: (-r["support"], r["basis"] != "evidence", r["title"]))
    return rows


def _approach_order(acc: _Acc) -> tuple[list[str], str, str, list[dict[str, Any]]]:
    """(order, basis, method, detail). Mode of the canonical step tuples when sources agree with weight >= 2; otherwise
    a consensus order: steps present in >= 25% of the total weight, or shared by at least two synthetic deals (seed
    steps, labelled), sorted by weighted mean relative position. No sources at all: the per-group default."""
    default = GROUP_DEFAULTS.get(acc.group, GROUP_DEFAULTS["other"])["approach_order"]
    if not acc.orders:
        return list(default), "default", "no source gave an approach order", []
    tuples: Counter[tuple[str, ...]] = Counter()
    for steps, w, _ in acc.orders:
        tuples[steps] += w
    top, top_w = tuples.most_common(1)[0]
    n_real = sum(1 for _, w, _ in acc.orders if w >= 1.0)
    n_syn = len(acc.orders) - n_real
    basis = "evidence+seed" if n_real and n_syn else ("evidence" if n_real else "seed")
    total = sum(w for _, w, _ in acc.orders)
    real_p: dict[str, float] = defaultdict(float)
    syn_n: Counter[str] = Counter()
    pos: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for steps, w, _ in acc.orders:
        for i, s in enumerate(steps):
            (real_p.__setitem__(s, real_p[s] + w) if w >= 1.0 else syn_n.__setitem__(s, syn_n[s] + 1))
            pos[s].append((i / (len(steps) - 1) if len(steps) > 1 else 0.0, w))
    detail = []
    for s, plist in pos.items():
        presence = real_p[s] + SYNTHETIC_WEIGHT * syn_n[s]
        mean_pos = sum(p * w for p, w in plist) / sum(w for _, w in plist)
        detail.append({"step": s, "n_real": int(real_p[s]), "n_synthetic": syn_n[s], "presence": round(presence / total, 2),
                       "mean_position": round(mean_pos, 2), "basis": "evidence" if real_p[s] and not syn_n[s] else
                       "seed" if syn_n[s] and not real_p[s] else "evidence+seed"})
    detail.sort(key=lambda d: (d["mean_position"], -d["presence"]))
    if top_w >= 2.0:
        order = list(top)
        method = f"mode of {len(acc.orders)} approach orders (weight {top_w:g})"
    else:
        order = [d["step"] for d in detail if d["presence"] >= 0.25 or d["n_synthetic"] >= 2][:7]
        method = f"consensus of {len(acc.orders)} approach orders (weighted mean position; steps in >= 25% of weight or >= 2 seed deals)"
    if not order:
        return list(default), "default", "sources too thin; default order", detail
    return order, basis, method, detail


def _confidence(n_real: int, n_syn: int) -> tuple[str, float]:
    sources = n_real + SYNTHETIC_WEIGHT * n_syn
    return ("low" if sources < 3 else "medium" if sources <= 5 else "high"), sources


def build_archetypes(customers_dir: Path | None = None, deals_dir: Path | None = None, out_dir: Path | None = None) -> dict[str, Any]:
    """Aggregate dossiers + synthetic deals into context/archetypes/<group>.yaml and README.md. Returns {group: archetype}."""
    customers_dir = Path(customers_dir or CUSTOMERS_DIR)
    deals_dir = Path(deals_dir or DEALS_DIR)
    out_dir = Path(out_dir or ARCHETYPES_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    dossiers = load_dossiers(customers_dir)
    deals = load_deals(deals_dir)
    accs: dict[str, _Acc] = {g: _Acc(g) for g in GROUPS}

    for d in dossiers:
        g = industry_group(d.get("industry"), d.get("industry_crustdata"))
        acc = accs[g]
        slug = d["slug"]
        acc.real.append(slug)
        cs = d.get("case_study") or {}
        acc.add_titles("champion", cs.get("champion_titles"), slug, False, "case_study", fallback=True)
        acc.add_titles("economic_buyer", cs.get("economic_buyer_titles"), slug, False, "case_study", fallback=True)
        nar = d.get("narrative") or {}
        acc.add_narrative_text(nar.get("buying_center_pattern"), slug)
        steps = tuple(dict.fromkeys(s for s in (canonical_step(x) for x in nar.get("approach_order") or []) if s))
        if steps:
            acc.orders.append((steps, 1.0, slug))
        for row in d.get("buying_center") or []:
            role = row.get("role")
            if role in ROLES and float(row.get("fit") or 0) >= MIN_ROW_FIT:
                acc.add_titles(role, [row.get("title") or ""], slug, False, "buying_center", fallback=False)
                if row.get("sub_department"):
                    acc.subdepts[row["sub_department"]] += 1
        for cls in {e.get("cls") for e in d.get("events") or [] if e.get("cls")} - NON_LEAD_CLASSES:
            acc.signals_real[cls] += 1

    for deal in deals:
        acc = accs[deal["industry_group"]]
        did = deal["deal_id"]
        acc.synthetic.append(did)
        acc.add_titles("champion", [deal.get("champion_title") or ""], did, True, "synthetic", fallback=True)
        acc.add_titles("economic_buyer", [deal.get("economic_buyer_title") or ""], did, True, "synthetic", fallback=True)
        acc.add_titles("blocker", deal.get("blocker_titles") or [], did, True, "synthetic", fallback=True)
        seq = [deal.get("first_meeting_role")] + list(deal.get("meeting_sequence") or [])
        steps = tuple(dict.fromkeys(s for s in (canonical_step(x) for x in seq) if s))
        if steps:
            acc.orders.append((steps, SYNTHETIC_WEIGHT, did))
        for cls in set(deal.get("signals_before") or []):
            acc.signals_synth[cls] += 1

    now = datetime.now(UTC).replace(microsecond=0).isoformat()
    result: dict[str, Any] = {}
    for g in GROUPS:
        acc = accs[g]
        n_real, n_syn = len(acc.real), len(acc.synthetic)
        conf, sources = _confidence(n_real, n_syn)
        order, order_basis, order_method, order_detail = _approach_order(acc)
        sig = {}
        for cls in set(acc.signals_real) | set(acc.signals_synth):
            sig[cls] = acc.signals_real[cls] + SYNTHETIC_WEIGHT * acc.signals_synth[cls]
        lead = [{"cls": c, "n_real": acc.signals_real[c], "n_synthetic": acc.signals_synth[c], "support": round(w, 2),
                 "share_of_customers": round(acc.signals_real[c] / n_real, 2) if n_real else None}
                for c, w in sorted(sig.items(), key=lambda kv: (-kv[1], kv[0]))[:10]]
        arch = {
            "group": g,
            "description": GROUP_DEFAULTS.get(g, GROUP_DEFAULTS["other"])["description"],
            "generated_at": now,
            "n_customers": n_real,
            "n_synthetic_deals": n_syn,
            "weighted_sources": round(sources, 1),
            "confidence": conf,
            "confidence_rule": "weighted sources = real customers + 0.5 x synthetic deals; low < 3, medium 3-5, high > 5",
            "examples": sorted(acc.real),
            "synthetic_examples": sorted(acc.synthetic),
            "champion": _weighted(acc, "champion"),
            "economic_buyer": _weighted(acc, "economic_buyer"),
            "blocker": _weighted(acc, "blocker"),
            "sub_departments": [{"name": k, "n": v} for k, v in acc.subdepts.most_common(8)],
            "approach_order": order,
            "approach_order_basis": order_basis,
            "approach_order_method": order_method,
            "approach_order_detail": order_detail,
            "approach_order_default": GROUP_DEFAULTS.get(g, GROUP_DEFAULTS["other"])["approach_order"],
            "lead_signals": lead,
            "notes": [
                ("basis per row: evidence = real customer dossiers only; seed = synthetic deals only (fixtures/deals, always "
                 "labelled); evidence+seed = both."),
                ("weight = support / max support within the role (0..1). apply_archetype multiplies persona_fit by 1 + 0.3 x "
                 "weight for a matching title in the same buying role, capped at 1.0, and records tier-4 evidence archetype:<group>."),
                ("evidence_kinds: case_study (tier 1, customer's own page), buying_center (tier 2, Crustdata snapshot, fit >= 0.7), "
                 "narrative (tier 4, model prose over cited events), synthetic (seed)."),
            ],
        }
        result[g] = arch
        (out_dir / f"{g}.yaml").write_text(yaml.safe_dump(arch, sort_keys=False, allow_unicode=True, width=120))
    (out_dir / "README.md").write_text(render_readme(result, len(dossiers), len(deals)))
    log.info("archetypes: %d dossiers, %d synthetic deals -> %s", len(dossiers), len(deals), out_dir)
    return result


def render_readme(result: dict[str, Any], n_dossiers: int, n_deals: int) -> str:
    lines = [
        "# Industry archetypes (who to talk to, in what order)", "",
        (f"Generated by `ara/signals/archetypes.py` from {n_dossiers} customer dossiers (`context/signals/customers/`) and "
         f"{n_deals} synthetic seed deals (`fixtures/deals/`, weighted 0.5 and always labelled). A Fortune 100 car company and a "
         "Fortune 100 bank do not buy through the same people; these tables are the prior the org mapper applies to a lookalike "
         "account (`ara.researchers.org.apply_archetype`). Confidence: weighted sources < 3 low, 3-5 medium, > 5 high."), "",
        "| Group | Real | Synthetic | Confidence | Approach order (basis) | Top champion titles | Economic buyer | Blockers |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for g in GROUPS:
        a = result[g]
        champ = "; ".join(f"{r['title']} ({r['basis'][0]})" for r in a["champion"][:3]) or "-"
        eb = "; ".join(r["title"] for r in a["economic_buyer"][:2]) or "-"
        bl = "; ".join(r["title"] for r in a["blocker"][:3]) or "-"
        order = " -> ".join(a["approach_order"]) + f" ({a['approach_order_basis']})"
        lines.append(f"| {g} | {a['n_customers']} | {a['n_synthetic_deals']} | {a['confidence']} | {order} | {champ} | {eb} | {bl} |")
    lines += ["", ("Legend: (e) evidence from real dossiers, (s) synthetic seed only, (e+s) both. Per-group detail with pattern "
                   "regexes, weights, typical sub-departments and lead signals is in `<group>.yaml`."), "", "## Examples", ""]
    for g in GROUPS:
        a = result[g]
        if a["examples"] or a["synthetic_examples"]:
            lines.append(f"- **{g}**: real {', '.join(a['examples']) or 'none'}; synthetic {', '.join(a['synthetic_examples']) or 'none'}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------------------------------------------
# reading back
# ---------------------------------------------------------------------------------------------------------------
_CACHE: dict[tuple[str, float], dict[str, Any]] = {}


def load_archetype(group: str, archetypes_dir: Path | None = None) -> dict[str, Any] | None:
    p = Path(archetypes_dir or ARCHETYPES_DIR) / f"{group}.yaml"
    if not p.is_file():
        return None
    key = (str(p), p.stat().st_mtime)
    if key not in _CACHE:
        try:
            _CACHE[key] = yaml.safe_load(p.read_text()) or {}
        except yaml.YAMLError as e:
            log.warning("bad archetype yaml %s: %s", p, e)
            return None
    return _CACHE[key]


# ---------------------------------------------------------------------------------------------------------------
# customers.yaml (the one-line edit that starts the loop)
# ---------------------------------------------------------------------------------------------------------------
def _slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower()) or "customer"


def _norm_domain(domain: str) -> str:
    d = domain.strip().lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").split("/")[0]
    if not d or "." not in d:
        raise ValueError(f"not a domain: {domain!r}")
    return d


def add_customer(domain: str, name: str | None = None, industry: str | None = None, date: str | None = None,
                 source: str | None = None, path: Path | None = None, slug: str | None = None,
                 date_basis: str | None = None, role: str | None = None) -> tuple[dict[str, Any], bool]:
    """Append a closed-won customer to customers.yaml, idempotent by domain. Returns (entry, created).
    An existing entry is left untouched (its proxy date and source are the record), so re-posting a webhook is safe."""
    path = Path(path or CUSTOMERS_YAML)
    domain = _norm_domain(domain)
    text = path.read_text() if path.exists() else "version: 1\ncustomers: []\n"
    data = yaml.safe_load(text) or {}
    custs: list[dict[str, Any]] = data.get("customers") or []
    for c in custs:
        if _norm_domain(str(c.get("domain", "x.invalid"))) == domain:
            return c, False
    name = name or domain.split(".")[0].capitalize()
    slug = slug or _slugify(name)
    taken = {c.get("slug") for c in custs}
    base, i = slug, 2
    while slug in taken:
        slug, i = f"{base}{i}", i + 1
    entry = {
        "slug": slug, "name": name, "domain": domain, "industry": industry or "unknown",
        "conversion_date_proxy": (date or datetime.now(UTC).date().isoformat())[:10],
        "date_basis": date_basis or ("closed-won date from CRM" if source and "crm" in source.lower() else "closed-won date as entered"),
        "source_url": source or "manual", "champions": [],
    }
    if role:
        entry["role"] = role  # e.g. channel_partner: an SI that uses Devin and resells it
    custs.append(entry)
    data["customers"] = custs
    data.setdefault("version", 1)
    header = "".join(line for line in text.splitlines(keepends=True)[:12] if line.startswith("#"))
    body = yaml.safe_dump({"version": data["version"]}, sort_keys=False) + yaml.safe_dump({"customers": custs}, sort_keys=False,
                                                                                            allow_unicode=True, width=120)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + body)
    log.info("customers.yaml: added %s (%s)", domain, slug)
    return entry, True
