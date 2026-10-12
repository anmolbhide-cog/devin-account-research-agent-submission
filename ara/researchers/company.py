"""Company researcher: the PRD company question set as reconciled Facts.

Sources and tiers: SEC XBRL / 10-K / ticker file (Tier 1, free), GitHub org (Tier 1, free), Crustdata
company_enrich + job_search (Tier 2; 2-4 credits for enrich, ~1.5 for jobs), company's own pages (Tier 1),
third-party news and transcripts via web.search/fetch (Tier 3; 1 Crustdata credit per query/page when no
Parallel/Exa key), forums (Tier 4).

Modes: "watch" = Crustdata + EDGAR only (no web fetches, no LLM); anything else = full.
What is inferred: engineering leaders are filtered by title keywords; earnings themes, engineering-culture notes,
the description and the summary are written by a model from the cited data only (quotes are verified verbatim
against the fetched page or dropped). Confidence is always computed by ara.facts.reconcile, never by a model.
Time-sensitive numbers carry their observation date in as_of and the rationale states their age.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, Field

from ara.adapters import edgar, github_api, web
from ara.adapters.cache import CacheMiss
from ara.adapters.crustdata import CrustdataError, and_, eq, fuzzy, get_crustdata, gte
from ara.config import settings
from ara.facts.reconcile import reconcile
from ara.facts.store import get_store
from ara.llm import get_llm, wrap_data
from ara.resolver import ENRICH_FIELDS
from ara.schemas import Account, Evidence, Fact, now_iso

log = logging.getLogger(__name__)

__all__ = ["business_model_rule", "headcount_fact", "headcount_series", "ownership_from", "quote_of", "research_company",
           "series_growth", "verify_quote"]

SRC_ENRICH = "crustdata.company_enrich"
SRC_JOBS = "crustdata.job_search"
SRC_XBRL = "sec.xbrl"
SRC_10K = "sec.10-K"
SRC_TICKERS = "sec.tickers"
SRC_SUBMISSIONS = "sec.submissions"
SRC_GITHUB = "github.org"

_ENG_TITLE = re.compile(r"\b(cto|cio|cdo|chief (technology|information|digital|data|ai|software|product|platform) "
                        r"officer|engineering|software|technology|technical|platform|developer|devops|sre|cloud|"
                        r"architect|data|ai|machine learning|digital|infrastructure|it\b)", re.IGNORECASE)
_VENDORS = ["Infosys", "Accenture", "Cognizant", "TCS", "Tata Consultancy", "Wipro", "Capgemini"]
_FORUM_DOMAINS = ("reddit.com", "glassdoor.com", "news.ycombinator.com", "teamblind.com", "quora.com")
_NAME_SUFFIXES = {"inc", "corp", "co", "company", "corporation", "ltd", "plc", "llc", "holdings", "group", "the", "limited"}


# ------------------------------------------------------------------ small helpers
def quote_of(text: Any, n: int = 60) -> str | None:
    if text in (None, ""):
        return None
    words = re.sub(r"\s+", " ", str(text)).strip().split(" ")
    return " ".join(words[:n])


def _norm_text(s: str) -> str:
    s = s.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("—", " ").replace("–", " ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def verify_quote(quote: str, text: str) -> bool:
    """Case/whitespace/punctuation-insensitive verbatim check."""
    q = _norm_text(quote)
    return bool(q) and len(q) >= 12 and q in _norm_text(text)


def _no_dashes(s: str) -> str:
    return s.replace("—", ", ").replace("–", "-").replace(" ,", ",")


def _week_floor(d: date) -> str:
    return (d - timedelta(days=d.weekday())).isoformat()


def _days_ago(n: int) -> str:
    """ISO date n days back, floored to Monday so cache keys stay stable for a week."""
    return _week_floor(date.today() - timedelta(days=n))


def _ev(source: str, tier: int, url: str | None = None, quote: Any = None, observed_at: str | None = None,
        extractor: str | None = None) -> Evidence:
    return Evidence(source=source, tier=tier, url=url, quote=quote_of(quote), observed_at=observed_at, extractor=extractor)


def _web_tier(url: str, account: Account) -> int:
    d = web.domain_of(url)
    if d == account.domain or d.endswith("." + account.domain):
        return 1
    if any(d == f or d.endswith("." + f) for f in _FORUM_DOMAINS):
        return 4
    return 3


def _norm_name(s: str) -> str:
    toks = [t for t in re.findall(r"[a-z0-9]+", s.lower().replace("&", " and ")) if t not in _NAME_SUFFIXES]
    return " ".join(toks)


def _add(facts: list[Fact], f: Fact | None, note: str | None = None) -> Fact | None:
    if f is None:
        return None
    if note:
        f.rationale = (f.rationale + " " + note).strip()
    facts.append(f)
    return f


# ------------------------------------------------------------------ source bundles
def _enrich(account: Account) -> dict[str, Any]:
    if not account.crustdata_company_id:
        return {}
    try:
        return get_crustdata().company_enrich(account.crustdata_company_id, ENRICH_FIELDS) or {}
    except (CrustdataError, CacheMiss) as e:
        log.warning("company_enrich failed: %s", str(e)[:200])
        return {}


def _sec(account: Account) -> dict[str, Any]:
    out: dict[str, Any] = {"facts": None, "tenk": None, "employees": (None, "", None), "submissions": None, "ticker": None}
    if not account.cik:
        return out
    try:
        out["facts"] = edgar.company_facts(account.cik)
        out["tenk"] = edgar.latest_10k(account.cik)
        out["submissions"] = edgar.submissions(account.cik)
        out["employees"] = edgar.employee_count_from_10k(account.cik)
        out["ticker"] = edgar.lookup(account.domain, ticker=account.ticker)
    except Exception as e:  # noqa: BLE001
        log.warning("edgar bundle failed for cik %s: %s", account.cik, str(e)[:200])
    return out


# ------------------------------------------------------------------ individual facts
def headcount_fact(entity_id: str, crust_total: int | None, crust_date: str | None, linkedin_url: str | None,
                   tenk: dict[str, Any] | None) -> Fact | None:
    """Crustdata (LinkedIn-derived, fresh) vs 10-K (official, FY-end). Fresh wins; 15% tolerance.
    tenk = {"count", "quote", "url", "report_date", "filed"}"""
    cands: list[tuple[Any, Evidence]] = []
    if crust_total:
        cands.append((int(crust_total), _ev(SRC_ENRICH, 2, linkedin_url, f"headcount.total = {crust_total}", crust_date)))
    if tenk and tenk.get("count"):
        cands.append((int(tenk["count"]), _ev(SRC_10K, 1, tenk.get("url"), tenk.get("quote"), tenk.get("filed") or tenk.get("report_date"))))
    f = reconcile(entity_id, "company.headcount.total", cands, unit="employees", tolerance=0.15, prefer_fresh_over_tier1=True)
    if f is None:
        return None
    notes = []
    if tenk and tenk.get("count"):
        notes.append(f"10-K figure {int(tenk['count']):,} is official (FY-end {tenk.get('report_date')}, filed {tenk.get('filed')}).")
    if crust_total:
        notes.append(f"Crustdata figure {int(crust_total):,} is LinkedIn-derived as of {crust_date}.")
    f.rationale = (f.rationale + " " + " ".join(notes)).strip()
    return f


def _latest_point(series: list[dict[str, Any]] | None) -> tuple[int | None, str | None]:
    if not series:
        return None, None
    pts = [p for p in series if p.get("employee_count") is not None and p.get("date")]
    if not pts:
        return None, None
    last = max(pts, key=lambda p: str(p["date"]))
    return int(last["employee_count"]), str(last["date"])[:10]


def _month_key(d: str) -> str:
    return str(d)[:7]


def _months_before(key: str, n: int) -> str:
    """'2026-09' minus n months -> 'YYYY-MM'."""
    y, m = int(key[:4]), int(key[5:7])
    idx = y * 12 + (m - 1) - n
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def series_growth(points: list[dict[str, Any]], months: int, key: str = "total") -> float | None:
    """Percent change of `key` between the last point that has it and the point `months` earlier: the nearest point
    within two months before or one month after that month (Crustdata's function series start mid-window). None when
    the series does not reach back far enough."""
    pts = [p for p in points if p.get(key) is not None and p.get("date")]
    if len(pts) < 2:
        return None
    last = pts[-1]
    target = _months_before(_month_key(last["date"]), months)
    floor, ceil = _months_before(target, 2), _months_before(target, -1)
    earlier = [p for p in pts if floor <= _month_key(p["date"]) <= ceil and _month_key(p["date"]) < _month_key(last["date"])]
    if not earlier:
        return None
    target_idx = int(target[:4]) * 12 + int(target[5:7])
    then = min(earlier, key=lambda p: abs(int(_month_key(p["date"])[:4]) * 12 + int(_month_key(p["date"])[5:7]) - target_idx))
    try:
        a, b = float(then[key]), float(last[key])
    except (TypeError, ValueError):
        return None
    if a <= 0:
        return None
    return round((b - a) / a * 100.0, 1)


def headcount_series(hc: dict[str, Any] | None, months: int = 24) -> dict[str, Any] | None:
    """Monthly headcount for the last `months` months from Crustdata's weekly `headcount.timeseries` (the last
    observation in each month) with the Engineering function series (`by_function_timeseries.CURRENT_FUNCTION`,
    monthly) joined by month where it exists. Pure. Returns None with fewer than two monthly points.

    {"cadence": "monthly", "months", "points": [{"date", "total", "engineering"|None}], "as_of", "engineering_as_of",
     "growth_6m_pct", "growth_12m_pct", "engineering_growth_12m_pct", "functions": [...], "raw_points": n}"""
    hc = hc or {}
    raw = [p for p in (hc.get("timeseries") or []) if isinstance(p, dict) and p.get("employee_count") is not None and p.get("date")]
    by_month: dict[str, tuple[str, int]] = {}
    for p in raw:
        d = str(p["date"])[:10]
        k = d[:7]
        if k not in by_month or d > by_month[k][0]:
            by_month[k] = (d, int(p["employee_count"]))
    if len(by_month) < 2:
        return None
    bf = (hc.get("by_function_timeseries") or {}).get("CURRENT_FUNCTION") or {}
    eng_keys = sorted(k for k in bf if re.search(r"engineer", k, re.IGNORECASE))
    eng_by_month: dict[str, int] = {}
    for k in eng_keys:
        for p in bf.get(k) or []:
            if not isinstance(p, dict) or p.get("employee_count") is None or not p.get("date"):
                continue
            mk = str(p["date"])[:7]
            eng_by_month[mk] = eng_by_month.get(mk, 0) + int(p["employee_count"])
    keys = sorted(by_month)
    start = _months_before(keys[-1], months - 1)
    keys = [k for k in keys if k >= start]
    points = [{"date": by_month[k][0], "total": by_month[k][1], "engineering": eng_by_month.get(k)} for k in keys]
    eng_pts = [p for p in points if p["engineering"] is not None]
    return {
        "cadence": "monthly", "months": months, "points": points,
        "as_of": points[-1]["date"], "engineering_as_of": eng_pts[-1]["date"] if eng_pts else None,
        "growth_6m_pct": series_growth(points, 6), "growth_12m_pct": series_growth(points, 12),
        "engineering_growth_12m_pct": series_growth(points, 12, "engineering"),
        "functions": eng_keys, "raw_points": len(raw),
        "raw_window": [str(min(p["date"] for p in raw))[:10], str(max(p["date"] for p in raw))[:10]],
    }


def _current_at_company(person: dict[str, Any], account: Account) -> bool:
    cur = ((person.get("experience") or {}).get("employment_details") or {}).get("current") or []
    base = account.domain.split(".")[0].lower()
    name_n = _norm_name(account.name or "")
    for job in cur:
        en = (job.get("employer_name") or "").lower()
        if account.linkedin_id and str(job.get("employer_linkedin_id") or "") == str(account.linkedin_id):
            return True
        if en and (base in en or (name_n and _norm_name(en) == name_n)):
            return True
    if not cur:
        headline = ((person.get("basic_profile") or {}).get("headline") or "").lower()
        return bool(headline) and base in headline
    return False


class _Theme(BaseModel):
    theme: str = Field(description="3-10 word label for a theme management discussed")
    quote: str = Field(description="verbatim sentence or fragment (<= 40 words) copied exactly from the data")
    url: str = Field(description="url of the data block the quote came from")


class _Themes(BaseModel):
    themes: list[_Theme] = Field(default_factory=list, description="3-5 themes; empty if the data is not a transcript")


class _CultureNote(BaseModel):
    observation: str = Field(description="one sentence about how this company's engineering org works")
    quote: str = Field(description="verbatim fragment (<= 40 words) copied exactly from the data")
    url: str


class _CultureNotes(BaseModel):
    notes: list[_CultureNote] = Field(default_factory=list, description="2-4 notes; empty if nothing is about engineering")


class _Description(BaseModel):
    description: str = Field(description="two plain sentences: what they make or do, and who they sell to")


class _Summary(BaseModel):
    paragraphs: list[str] = Field(description="exactly two paragraphs, plain prose, no bullet points")
    fact_fields_used: list[str] = Field(description="the fact field names the paragraphs rely on")


class _Segment(BaseModel):
    name: str = Field(description="the segment or customer group as the company names it")
    who: str = Field(description="who buys in this segment, at most twelve plain words")


class _SellsTo(BaseModel):
    segments: list[_Segment] = Field(default_factory=list, description="2-6 customer segments or business segments; empty if the data does not say")
    summary: str = Field(default="", description="one plain sentence: who the company sells to")
    how: str = Field(default="", description="how they sell, at most twelve plain words (dealers, direct sales force, online, branches, partners); empty if the data does not say")
    where: str = Field(default="", description="where the customers are, at most twelve plain words (countries or regions named in the data); empty if the data does not say")
    quote: str = Field(default="", description="verbatim fragment (<= 40 words) copied exactly from the data that supports the summary")


class _HQPick(BaseModel):
    city: str = Field(default="", description="the headquarters city as the sources spell it; empty if the data does not say")
    state: str = Field(default="", description="state, province or region spelled out (a US state code like MI becomes Michigan); empty if none applies")
    country: str = Field(default="", description="country spelled out; a US state code means United States")
    conflict: bool = Field(default=False, description="true when two strong sources name different cities and nothing in the data settles it")
    rationale: str = Field(default="", description="one or two plain sentences saying which source says what")


class _ModelPick(BaseModel):
    business_model: str = Field(description="one of: b2b, b2c, both, marketplace, public_sector")
    why: str = Field(description="one short clause citing the data")


class _OneLiner(BaseModel):
    one_liner: str = Field(description="one plain sentence, at most 35 words")
    fact_ids_used: list[str] = Field(default_factory=list, description="ids of the facts the sentence relies on")


# ------------------------------------------------------------------ business model rule
# SIC prior by 4-digit code range: (lo, hi, model). "both" means the industry sells to consumers and businesses alike.
_SIC_PRIOR: list[tuple[int, int, str]] = [
    (100, 1799, "b2b"),        # agriculture, mining, construction
    (2000, 2199, "b2c"),       # food, beverages, tobacco
    (2200, 2399, "b2c"),       # textiles, apparel
    (2400, 2999, "b2b"),       # lumber, paper, printing, chemicals, petroleum
    (2834, 2836, "b2c"),       # pharmaceutical preparations, biologicals
    (3000, 3629, "b2b"),       # rubber, metals, machinery, electrical equipment
    (3630, 3639, "b2c"),       # household appliances
    (3640, 3650, "b2b"),
    (3651, 3651, "b2c"),       # household audio and video
    (3652, 3710, "b2b"),
    (3711, 3711, "both"),      # motor vehicles and car bodies
    (3712, 3750, "b2b"),
    (3751, 3751, "b2c"),       # motorcycles, bicycles
    (3752, 3899, "b2b"),
    (3900, 3999, "b2c"),       # jewellery, toys, sporting goods
    (4000, 4799, "both"),      # transportation
    (4800, 4899, "both"),      # communications
    (4900, 4999, "both"),      # utilities
    (5000, 5199, "b2b"),       # wholesale
    (5200, 5999, "b2c"),       # retail
    (6000, 6799, "both"),      # finance, insurance, real estate
    (7000, 7099, "b2c"),       # hotels
    (7200, 7299, "b2c"),       # personal services
    (7300, 7399, "b2b"),       # business services, software
    (7500, 7599, "both"),      # auto repair, services
    (7800, 7999, "b2c"),       # entertainment, recreation
    (8000, 8099, "b2c"),       # health services
    (8100, 8199, "b2b"),       # legal
    (8200, 8299, "b2c"),       # education
    (8300, 8999, "b2b"),       # engineering, accounting, management services
    (9100, 9999, "public_sector"),
]
_KEYWORDS: dict[str, list[str]] = {
    "b2c": ["consumer", "consumers", "shoppers", "families", "households", "patients", "subscribers", "retail customers",
            "individuals", "everyday people", "everyone", "guests", "travelers", "travellers", "riders", "fans", "players",
            "students", "homeowners", "drivers", "personal"],
    "b2b": ["businesses", "enterprise", "enterprises", "organizations", "organisations", "clients", "b2b", "merchants",
            "brands", "companies", "developers", "professionals", "manufacturers", "retailers", "operators", "fleet",
            "fleets", "dealers", "commercial", "saas", "institutions", "employers", "small businesses", "industries",
            "oems", "suppliers", "corporate"],
    "marketplace": ["marketplace", "buyers and sellers", "two-sided", "hosts and guests", "riders and drivers",
                    "platform that connects", "connects buyers", "sellers and buyers"],
    "public_sector": ["government", "governments", "federal", "public sector", "agencies", "defense", "defence",
                      "municipal", "state and local", "military", "veterans", "taxpayers", "citizens"],
}
_MODEL_WORDS = {"b2b": "B2B", "b2c": "B2C", "both": "B2B and B2C", "marketplace": "Marketplace", "public_sector": "Public sector"}


def business_model_rule(sic: str | int | None, text: str) -> tuple[str | None, dict[str, Any]]:
    """(model, detail) by rule: a SIC prior plus keyword counts over the description, taxonomy and segment text.
    model is None when nothing matched. detail = {scores, prior, matched, tie}; tie is True when b2b and b2c score the
    same (non-zero), which is the one case the caller may hand to a model."""
    scores = {k: 0 for k in ("b2b", "b2c", "marketplace", "public_sector")}
    prior = None
    try:
        code = int(str(sic).strip()[:4]) if sic not in (None, "") else None
    except ValueError:
        code = None
    if code is not None:
        for lo, hi, model in _SIC_PRIOR:  # later, narrower rows override earlier ranges
            if lo <= code <= hi:
                prior = model
    if prior == "both":
        scores["b2b"] += 1
        scores["b2c"] += 1
    elif prior:
        scores[prior] += 2
    low = " " + re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()) + " "
    matched: dict[str, list[str]] = {}
    for model, words in _KEYWORDS.items():
        hits = [w for w in words if f" {w} " in low]
        if hits:
            matched[model] = hits
            scores[model] += min(4, len(hits))
    detail: dict[str, Any] = {"scores": scores, "prior": prior, "matched": matched, "tie": False}
    if not any(scores.values()):
        return None, detail
    b2b, b2c = scores["b2b"], scores["b2c"]
    if scores["public_sector"] >= 2 and scores["public_sector"] >= max(b2b, b2c, scores["marketplace"]):
        return "public_sector", detail
    if scores["marketplace"] >= 2 and scores["marketplace"] >= max(b2b, b2c):
        return "marketplace", detail
    if b2b and b2c and b2b == b2c:
        detail["tie"] = True
        return "both", detail
    if b2b and b2c and abs(b2b - b2c) == 1:
        return "both", detail
    return ("b2b" if b2b > b2c else "b2c"), detail


_PARENT_RE = re.compile(r"\b(?:wholly[- ]owned )?subsidiary of (?:the )?([A-Z][\w&'\-]*(?: [A-Z][\w&'\-]*){0,3})"
                        r"|\bowned by (?:the )?([A-Z][\w&'\-]*(?: [A-Z][\w&'\-]*){0,3})"
                        r"|\ba(?:n)? ([A-Z][\w&'\-]*(?: [A-Z][\w&'\-]*){0,2}) company\b")
_PARENT_STOP = {"global", "public", "private", "fortune", "technology", "software", "leading", "american", "international",
                "great", "family", "new", "fast-growing", "growing", "remote-first", "values-driven", "delaware"}


def ownership_from(company_type: str | None, ticker: str | None, exchange: str | None, description: str | None) -> dict[str, Any]:
    """{kind, ticker, exchange, parent} from the LinkedIn company type, the SEC ticker file and the description.
    kind: public | private | subsidiary | nonprofit | government | education | unknown."""
    parent = None
    for m in _PARENT_RE.finditer(description or ""):
        cand = next((g for g in m.groups() if g), None)
        if cand and cand.split()[0].lower() not in _PARENT_STOP and len(cand) <= 60:
            parent = cand.strip(" .,")
            break
    ct = (company_type or "").lower()
    if ticker:
        kind = "public"
    elif parent:
        kind = "subsidiary"
    elif "public" in ct:
        kind = "public"
    elif "nonprofit" in ct or "non-profit" in ct:
        kind = "nonprofit"
    elif "government" in ct:
        kind = "government"
    elif "educational" in ct:
        kind = "education"
    elif "privately" in ct or "partnership" in ct or "self-employed" in ct or "sole" in ct:
        kind = "private"
    else:
        kind = "unknown"
    return {"kind": kind, "ticker": ticker, "exchange": exchange, "parent": parent}


def _dedupe_locations(raw: list[str]) -> list[tuple[str, int]]:
    """Job-posting locations grouped by city and region ("Dearborn, MI, US" -> "Dearborn, MI"), most postings first."""
    counts: dict[str, int] = {}
    for r in raw:
        parts = [p.strip() for p in (r or "").split(",") if p.strip()]
        if not parts:
            continue
        if len(parts) >= 3 and len(parts[-1]) <= 3:  # trailing country code
            parts = parts[:-1]
        if parts[0].lower() in ("remote", "united states", "usa", "us") and len(parts) == 1:
            key = parts[0].title() if parts[0].lower() == "remote" else "United States"
        else:
            key = ", ".join(parts[:2])
        counts[key] = counts.get(key, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


_COUNTRY_HINT = re.compile(r"^(?:[A-Z][a-z]+(?: [A-Z][a-z]+)*)$")  # "United States", "India": no comma, no "Area"


def _llm_extract(schema: type, label: str, pages: list[web.WebPage], instruction: str, model: str | None = None) -> Any:
    blocks = "\n\n".join(wrap_data(f"{label}:{p.url}", f"URL: {p.url}\nTITLE: {p.title}\n{p.text}", limit=25000) for p in pages)
    try:
        return get_llm().structured(schema, blocks, instruction, model=model or settings.model_fast)
    except Exception as e:  # noqa: BLE001
        log.warning("llm extraction (%s) failed: %s", label, str(e)[:200])
        return None


# ------------------------------------------------------------------ main
def _series_source(account: Account, hc: dict[str, Any]) -> dict[str, Any]:
    """The headcount group with its time series. The profile enrich (ENRICH_FIELDS) already carries
    headcount.timeseries and by_function_timeseries, so this is normally free; only a response without a series makes
    one more company_enrich call for the two series fields (2 credits, the same body the watcher uses, so cached)."""
    if hc.get("timeseries") or not account.crustdata_company_id:
        return hc
    try:
        extra = get_crustdata().company_enrich(account.crustdata_company_id, ["headcount.timeseries", "headcount.by_function_timeseries"]) or {}
    except (CrustdataError, CacheMiss, AttributeError) as e:
        log.warning("headcount series enrich failed: %s", str(e)[:160])
        return hc
    ehc = extra.get("headcount") or {}
    if not ehc.get("timeseries"):
        return hc
    return {**hc, "timeseries": ehc.get("timeseries"), "by_function_timeseries": ehc.get("by_function_timeseries") or hc.get("by_function_timeseries")}


def research_company(account: Account, run_id: str, mode: str = "full", persist: bool = True) -> list[Fact]:
    """Build the company fact set, persist with store.put_facts(run_id, ...) unless persist is False, return it."""
    full = mode != "watch"
    cd = get_crustdata()
    credits_before = cd.ledger.crustdata_credits
    llm_before = get_llm().ledger.anthropic_usd
    eid = account.domain
    name = account.name or eid
    facts: list[Fact] = []

    enr = _enrich(account)
    bi = enr.get("basic_info") or {}
    hc = _series_source(account, enr.get("headcount") or {})
    sec = _sec(account)
    xb = sec.get("facts") or {}
    tenk = sec.get("tenk") or {}
    emp_n, emp_quote, emp_url = sec.get("employees") or (None, "", None)
    sub = sec.get("submissions") or {}
    gh = None
    if full and account.github_org:
        try:
            gh = github_api.org_profile(account.github_org)
        except Exception as e:  # noqa: BLE001
            log.warning("github org_profile failed: %s", str(e)[:160])
    hc_total, hc_date = _latest_point(hc.get("timeseries"))
    if hc_total is None and hc.get("total"):
        hc_total, hc_date = int(hc["total"]), now_iso()[:10]
    enr_date = now_iso()  # Crustdata profile fields are observed at retrieval; full timestamp so freshness is 1.0 today
    li = account.linkedin_url

    # legal name
    cands: list[tuple[Any, Evidence]] = []
    sec_name = xb.get("entity_name") or (sec.get("ticker") or {}).get("title")
    cd_name = bi.get("name")
    # The LinkedIn name is usually the brand ("Capital One") and the SEC name the legal entity ("CAPITAL ONE FINANCIAL
    # CORP"): when every brand token is in the legal name the two agree on the legal name, not conflict.
    brand_in_legal = bool(cd_name and sec_name and set(_norm_name(cd_name).split()) <= set(_norm_name(sec_name).split()))
    if sec_name:
        v = cd_name if cd_name and _norm_name(cd_name) == _norm_name(sec_name) else sec_name
        cands.append((v, _ev(SRC_XBRL if xb.get("entity_name") else SRC_TICKERS, 1, xb.get("url") or edgar._TICKERS_URL,
                             f"SEC entity name: {sec_name}", enr_date)))
    if cd_name:
        cands.append((v if (sec_name and brand_in_legal) else cd_name, _ev(SRC_ENRICH, 2, li, f"basic_info.name = {cd_name}", enr_date)))
    _add(facts, reconcile(eid, "company.legal_name", cands),
         note=f"LinkedIn shows the brand name {cd_name}." if brand_in_legal and _norm_name(cd_name) != _norm_name(sec_name) else None)

    # hq
    cands = []
    loc = enr.get("locations") or {}
    cd_hq = loc.get("headquarters") or ", ".join(x for x in (loc.get("city"), loc.get("state"), loc.get("country")) if x) or None
    if cd_hq:
        cands.append((cd_hq, _ev(SRC_ENRICH, 2, li, f"locations.headquarters = {cd_hq}", enr_date)))
    addr = (sub.get("addresses") or {}).get("business") or {}
    if addr.get("city"):
        sec_hq = ", ".join(x for x in (addr.get("city", "").title(), addr.get("stateOrCountry")) if x)
        same_city = bool(cd_hq) and re.sub(r"[^a-z]", "", addr["city"].lower()) in re.sub(r"[^a-z]", "", cd_hq.lower())  # "MCLEAN" vs "Mc Lean"
        v = cd_hq if same_city else sec_hq
        cands.append((v, _ev(SRC_SUBMISSIONS, 1, edgar._SUBMISSIONS_URL.format(cik=account.cik), f"business address: {sec_hq}", enr_date)))
    _add(facts, reconcile(eid, "company.hq", cands))

    # founded
    if bi.get("year_founded"):
        _add(facts, reconcile(eid, "company.founded", [(int(bi["year_founded"]), _ev(SRC_ENRICH, 2, li, f"year_founded = {bi['year_founded']}", enr_date))], unit="year"))

    # public / ticker
    cands = []
    markets = list(bi.get("markets") or [])
    if bi.get("company_type") or markets:
        cands.append((bool(bi.get("company_type") == "Public Company" or markets),
                      _ev(SRC_ENRICH, 2, li, f"company_type = {bi.get('company_type')}; markets = {markets}", enr_date)))
    tick = sec.get("ticker") or {}
    if tick.get("ticker"):
        cands.append((True, _ev(SRC_TICKERS, 1, edgar._TICKERS_URL, f"SEC ticker file: {tick.get('title')} ({tick['ticker']})", enr_date)))
    _add(facts, reconcile(eid, "company.is_public", cands))
    if tick.get("ticker"):
        _add(facts, reconcile(eid, "company.ticker", [(tick["ticker"], _ev(SRC_TICKERS, 1, edgar._TICKERS_URL, f"{tick.get('title')} ({tick['ticker']}), CIK {tick.get('cik')}", enr_date))],
                              unit=markets[0] if markets else None))

    # description
    desc = bi.get("description") or account.description
    tax = enr.get("taxonomy") or {}
    if desc:
        ev = _ev(SRC_ENRICH, 2, li, desc, enr_date)
        value = quote_of(desc, 120)
        if full:
            data = wrap_data("company_profile", f"NAME: {name}\nINDUSTRIES: {', '.join(bi.get('industries') or account.industries)}\n"
                             f"NAICS: {(tax.get('primary_naics_detail') or {}).get('industry')}\nCATEGORIES: {', '.join((tax.get('categories') or [])[:12])}\n"
                             f"DESCRIPTION: {desc}")
            try:
                d = get_llm().structured(_Description, data, "Write two plain sentences describing what the company makes or does and who it sells to. "
                                         "Use only the data. No marketing language, no em dashes.", model=settings.model_fast)
            except Exception as e:  # noqa: BLE001
                log.warning("description llm failed: %s", str(e)[:160])
                d = None
            if d and d.description.strip():
                value = _no_dashes(d.description.strip())
                ev.extractor = "llm:company.description:v1"
        _add(facts, reconcile(eid, "company.description", [(value, ev)]),
             note="Model-written from the Crustdata description and taxonomy." if ev.extractor else "Crustdata description, first 120 words.")

    # headcount
    tenk_emp = {"count": emp_n, "quote": emp_quote, "url": emp_url, "report_date": tenk.get("report_date"), "filed": tenk.get("filed")} if emp_n else None
    _add(facts, headcount_fact(eid, hc_total, hc_date, li, tenk_emp))
    if emp_n:
        # the official figure on its own, so the card can show "187,181 on LinkedIn / 171,000 in the 10-K" side by side
        _add(facts, reconcile(eid, "company.headcount.sec_reported", [(int(emp_n), _ev(SRC_10K, 1, emp_url, emp_quote, tenk.get("filed") or tenk.get("report_date")))],
                              unit="employees, as reported in the latest 10-K"),
             note=f"Official count at fiscal year end {tenk.get('report_date')}, filed {tenk.get('filed')}. company.headcount.total is the "
                  f"LinkedIn-derived figure (fresher, counts profiles not payroll).")
    series = headcount_series(hc)
    if series:
        pts = series["points"]
        q = (f"headcount.timeseries: {series['raw_points']} weekly points {series['raw_window'][0]} to {series['raw_window'][1]}; "
             f"by_function_timeseries {', '.join(series['functions']) or 'none'}: engineering to {series['engineering_as_of'] or 'n/a'}")
        f = _add(facts, reconcile(eid, "company.headcount.series", [(series, _ev(SRC_ENRICH, 2, li, q, series["as_of"], "rule:headcount.series:v1"))],
                                  unit=f"people per month, last {series['months']} months, LinkedIn-derived"),
                 note=f"Monthly points are the last weekly observation in each month ({len(pts)} months); engineering is the sum of the "
                      f"'{', '.join(series['functions']) or 'Engineering'}' function series, which Crustdata publishes monthly and with a lag.")
        if f:
            f.as_of = series["as_of"]
    gp = hc.get("growth_percent") or {}
    for key, field, window, skey in (("six_months", "company.headcount.growth_6m", "6 months", "growth_6m_pct"),
                                     ("yoy", "company.headcount.growth_12m", "12 months", "growth_12m_pct")):
        if gp.get(key) is not None:
            _add(facts, reconcile(eid, field, [(round(float(gp[key]), 1), _ev(SRC_ENRICH, 2, li, f"headcount.growth_percent.{key} = {gp[key]}", hc_date))],
                                  unit=f"percent over {window}, LinkedIn-derived headcount"),
                 note=f"Growth absolute: {(hc.get('growth_absolute') or {}).get(key)} over {window}; as of {hc_date}.")
        elif series and series.get(skey) is not None:
            _add(facts, reconcile(eid, field, [(series[skey], _ev(SRC_ENRICH, 2, li, f"computed from headcount.timeseries over {window} to {series['as_of']}",
                                                                 series["as_of"], "rule:headcount.series_growth:v1"))],
                                  unit=f"percent over {window}, LinkedIn-derived headcount"),
                 note=f"Crustdata did not report this growth figure; computed from the monthly series (last point {series['as_of']}).")
    bf = ((hc.get("by_function_timeseries") or {}).get("CURRENT_FUNCTION") or {})
    eng_keys = [k for k in bf if re.search(r"engineer", k, re.IGNORECASE)]
    eng_total, eng_date, parts = 0, None, []
    for k in eng_keys:
        n, d = _latest_point(bf.get(k))
        if n is not None:
            eng_total += n
            eng_date = max(eng_date or "", d or "")
            parts.append(f"{k}={n:,}")
    role_abs = hc.get("by_role_absolute") or {}
    role_eng = sum(int(v) for k, v in role_abs.items() if re.search(r"engineer", k, re.IGNORECASE) and v)
    cands = []
    if eng_total:
        cands.append((eng_total, _ev(SRC_ENRICH, 2, li, "by_function_timeseries: " + "; ".join(parts), eng_date)))
    if role_eng:
        cands.append((role_eng, _ev(SRC_ENRICH, 2, li, f"by_role_absolute engineering functions = {role_eng:,} (current snapshot)", hc_date)))
    if cands:
        _add(facts, reconcile(eid, "company.headcount.engineering", cands, unit="people in engineering functions, LinkedIn-derived", tolerance=0.15),
             note=f"Functions counted: {', '.join(eng_keys) or 'Engineering'}. Monthly series last point {eng_date}: {eng_total:,}; "
                  f"current snapshot (as of {hc_date}): {role_eng:,}. Same source, so no independent agreement credit.")

    # fiscal year end (budget timing), from the SEC filer record
    fye = edgar.fiscal_year_end(sub)
    if fye and account.cik:
        _add(facts, reconcile(eid, "company.fiscal_year_end", [(fye, _ev(SRC_SUBMISSIONS, 1, edgar._SUBMISSIONS_URL.format(cik=account.cik),
                                                                        f"fiscalYearEnd = {sub.get('fiscalYearEnd')}", enr_date))]),
             note="From the SEC filer record. Budgets for the next fiscal year are usually settled in the quarter before this date.")

    # revenue / net income / funding. Each XBRL figure cites the filing it came from (the 10-K folder on EDGAR) and
    # carries the prior fiscal year as its own fact so the card can say which way the number moved.
    rev = xb.get("revenue")
    est = (enr.get("revenue") or {}).get("estimated") or {}
    for metric, field in (("revenue", "company.revenue"), ("net_income", "company.net_income")):
        m = xb.get(metric)
        if not m or m.get("value") is None:
            continue
        url = m.get("filing_url") or xb.get("url")
        f = _add(facts, reconcile(eid, field, [(float(m["value"]), _ev(SRC_XBRL, 1, url,
                 f"{m['tag']} FY{m.get('fiscal_year')} ({m.get('period_start')} to {m.get('period_end')}) = {m['value']:,} USD, {m.get('form') or '10-K'} filed {m.get('filed')}",
                 m.get("filed")))], unit="USD"),
                 note=f"Fiscal year ending {m.get('period_end')}; annual figure from XBRL tag {m['tag']} in the {m.get('form') or '10-K'} filed {m.get('filed')}.")
        if f:
            f.as_of = m.get("period_end") or f.as_of
        pr = m.get("prior") or {}
        if f and pr.get("value") is not None:
            pf = _add(facts, reconcile(eid, field + ".prior_year", [(float(pr["value"]), _ev(SRC_XBRL, 1, edgar.filing_url(account.cik, pr.get("accn")) or url,
                      f"{m['tag']} FY{pr.get('fiscal_year')} (to {pr.get('period_end')}) = {pr['value']:,} USD, filed {pr.get('filed')}", pr.get("filed")))], unit="USD"),
                      note=f"The fiscal year before {m.get('period_end')}, for direction; same XBRL tag {m['tag']}.")
            if pf:
                pf.as_of = pr.get("period_end") or pf.as_of
    if not (rev and rev.get("value") is not None) and (est.get("lower_bound_usd") or est.get("upper_bound_usd")):
        v = f"{int(est.get('lower_bound_usd') or 0):,}-{int(est.get('upper_bound_usd') or 0):,}"
        _add(facts, reconcile(eid, "company.revenue", [(v, _ev(SRC_ENRICH, 2, li, f"revenue.estimated = {v} USD", enr_date))], unit="USD range"),
             note="Crustdata estimate, not reported revenue (no SEC filing for this company).")
    fund = enr.get("funding") or {}
    if not account.is_public and fund:
        if fund.get("last_round_type") or fund.get("last_round_amount_usd"):
            v = {"type": fund.get("last_round_type"), "amount_usd": fund.get("last_round_amount_usd"), "date": fund.get("last_fundraise_date"),
                 "investors": list(fund.get("investors") or [])[:5]}
            _add(facts, reconcile(eid, "company.funding.last_round", [(v, _ev(SRC_ENRICH, 2, li, f"last round {v['type']} {v['amount_usd']} USD on {v['date']}", fund.get("last_fundraise_date")))]),
                 note="Funding data lags announcements by weeks; check the date.")
        if fund.get("total_investment_usd"):
            _add(facts, reconcile(eid, "company.funding.total", [(float(fund["total_investment_usd"]), _ev(SRC_ENRICH, 2, li, f"total_investment_usd = {fund['total_investment_usd']}", fund.get("last_fundraise_date")))], unit="USD"))

    # tech
    tech = enr.get("technographics") or {}
    tech_date = (tech.get("updated_at") or enr_date)[:10]
    techs = tech.get("technologies") or []
    cd_langs = [t["name"] for t in sorted(techs, key=lambda t: -(t.get("posting_count") or 0))
                if any((c.get("category_slug") == "languages") for c in (t.get("categories") or []))][:15]
    gh_langs = [l for l, _ in (gh or {}).get("top_languages") or []]
    merged = list(dict.fromkeys(gh_langs + cd_langs))
    cands = []
    if gh_langs:
        cands.append((merged, _ev(SRC_GITHUB, 1, (gh or {}).get("html_url"), f"primary languages over {gh['repos_sampled']} public repos: {dict(gh['top_languages'])}", (gh or {}).get("last_pushed_at"))))
    if cd_langs:
        cands.append((merged, _ev(SRC_ENRICH, 2, li, f"technographics languages (job postings): {', '.join(cd_langs)}", tech_date)))
    _add(facts, reconcile(eid, "company.tech.languages", cands),
         note=f"GitHub: {gh_langs or 'none'}; technographics: {cd_langs or 'none'}. Same merged list attributed to both sources.")
    if tech.get("top_technologies"):
        _add(facts, reconcile(eid, "company.tech.stack", [(list(tech["top_technologies"])[:25], _ev(SRC_ENRICH, 2, li, ", ".join(tech["top_technologies"][:25]), tech_date))]),
             note=f"{tech.get('total_technologies')} technologies detected, mostly from job postings; updated {tech_date}.")
    if gh:
        v = {"org": gh["login"], "url": gh["html_url"], "public_repos": gh["public_repos"], "last_pushed_at": gh["last_pushed_at"],
             "pushed_90d": gh["pushed_90d"], "archived_share": gh["archived_share"], "fork_share": gh["fork_share"]}
        _add(facts, reconcile(eid, "company.github", [(v, _ev(SRC_GITHUB, 1, gh["html_url"], f"{gh['public_repos']} public repos, last push {gh['last_pushed_at']}", gh["last_pushed_at"]))]))

    # engineering leaders (names/titles from the enrich people group)
    people = enr.get("people") or {}
    leaders: list[dict[str, Any]] = []
    seen_ids: set[Any] = set()
    for group in ("cxos", "decision_makers", "founders"):
        for p in people.get(group) or []:
            pid = p.get("crustdata_person_id")
            bp = p.get("basic_profile") or {}
            title = bp.get("current_title") or bp.get("headline") or ""
            if pid in seen_ids or not bp.get("name") or not _ENG_TITLE.search(title) or not _current_at_company(p, account):
                continue
            seen_ids.add(pid)
            leaders.append({"name": bp["name"], "title": title, "linkedin_url": ((p.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url"), "group": group})
            if len(leaders) >= 15:
                break
    if leaders:
        _add(facts, reconcile(eid, "company.engineering_leaders", [(leaders, _ev(SRC_ENRICH, 2, li, "; ".join(f"{l['name']}: {l['title']}" for l in leaders[:5]), enr_date))]),
             note="Filtered from people.cxos/decision_makers by engineering/technology title keywords and current employer.")

    # open engineering roles, 60 days
    job_rows: list[dict[str, Any]] = []
    if account.crustdata_company_id:
        cutoff = _days_ago(60)
        try:
            js = cd.job_search(and_(eq("company.basic_info.company_id", account.crustdata_company_id), gte("metadata.date_added", cutoff),
                                    fuzzy("job_details.title", "engineer")),
                               fields=["job_details.title", "job_details.url", "location.raw", "metadata.date_added"], limit=50,
                               sorts=[{"field": "metadata.date_added", "order": "desc"}])
        except (CrustdataError, CacheMiss) as e:
            log.warning("job_search failed: %s", str(e)[:160])
            js = {}
        rows = js.get("job_listings") or []
        job_rows = rows
        total = js.get("total_count") if js.get("total_count") is not None else len(rows)
        if rows or total:
            examples = [{"title": (r.get("job_details") or {}).get("title"), "url": (r.get("job_details") or {}).get("url"),
                         "date_added": ((r.get("metadata") or {}).get("date_added") or "")[:10], "location": (r.get("location") or {}).get("raw")} for r in rows[:3]]
            newest = ((rows[0].get("metadata") or {}).get("date_added") or "")[:10] if rows else None
            hiring = enr.get("hiring") or {}
            ev = _ev(SRC_JOBS, 2, examples[0]["url"] if examples else None, "; ".join(e["title"] or "" for e in examples), newest)
            _add(facts, reconcile(eid, "company.open_engineering_roles_60d", [(int(total), ev)], unit=f"postings added since {cutoff}, title matching 'engineer'"),
                 note=f"Examples: {'; '.join(e['title'] or '' for e in examples)}. Indexed postings, not necessarily still open; "
                      f"Crustdata hiring.openings_count (all functions, current) = {hiring.get('openings_count')}.")
            _add(facts, reconcile(eid, "company.open_engineering_roles_60d.examples", [(examples, ev)]))

    # news 180d
    cutoff180 = _days_ago(180)
    items: list[dict[str, Any]] = []
    cands = []
    news = enr.get("news") or []
    if isinstance(news, dict):
        news = news.get("articles") or []
    cd_news = [{"title": a.get("article_title"), "url": a.get("article_url"), "date": a.get("article_publish_date"), "publisher": a.get("article_publisher_name")}
               for a in news if a.get("article_url") and (a.get("article_publish_date") or "") >= cutoff180]
    cd_news.sort(key=lambda a: a["date"] or "", reverse=True)
    if cd_news:
        items.extend(cd_news[:15])
        cands.append((None, _ev(SRC_ENRICH, 3, li, "; ".join(a["title"] or "" for a in cd_news[:3]), cd_news[0]["date"])))
    if full:
        web_news = web.search(name, news=True, after=cutoff180, limit=8)
        known = {a["url"] for a in items}
        for r in web_news:
            if r.url in known:
                continue
            items.append({"title": r.title, "url": r.url, "date": r.published_at, "publisher": web.domain_of(r.url)})
            cands.append((None, _ev(f"web:{web.domain_of(r.url)}", _web_tier(r.url, account), r.url, r.title, r.published_at)))
    if items:
        _add(facts, reconcile(eid, "company.news_180d", [(items, e) for _, e in cands[:12]]),
             note=f"{len(cd_news)} Crustdata-indexed articles since {cutoff180}" + (f", {len(items) - len(cd_news[:15])} from web news search" if full else "") + ". Web-search dates may be missing.")

    # competitors
    comp = enr.get("competitors") or {}
    doms = list(dict.fromkeys(web.domain_of(u) for u in (comp.get("all_domains") or []) if web.domain_of(u)))
    doms = [d for d in doms if d != account.domain][:10]
    if doms:
        _add(facts, reconcile(eid, "company.competitors", [(doms, _ev(SRC_ENRICH, 2, li, ", ".join(doms), enr_date))]),
             note="Crustdata competitor set (web similarity); can include dealers and finance arms for large companies.")

    # ---- company card: who they sell to (full mode, model-extracted from the 10-K or the about page), then industry,
    # ownership, business model and engineering locations by rule over data already paid for (the business-model rule
    # reads the sells_to text too, so it runs after it).
    if full:
        _sells_to(account, facts, eid, name, li, enr, enr_date)
        _hq_review(account, facts, eid, name, li, enr, sec, enr_date)
    _card_facts(account, facts, eid, name, li, enr_date, enr, sec, job_rows, full)

    # ---- full-mode web + LLM facts
    if full:
        _earnings_themes(account, facts, eid, name)
        _engineering_culture(account, facts, eid, name)
        _outsourcing_vendors(account, facts, eid, name)
        _summary(account, facts, eid, name)
        _one_liner(account, facts, eid, name)

    if persist:
        get_store().put_facts(run_id, facts)
    log.info("research_company %s mode=%s: %d facts; crustdata credits this call %.1f (ledger %.1f, cache hits %d); anthropic $%.4f",
             eid, mode, len(facts), cd.ledger.crustdata_credits - credits_before, cd.ledger.crustdata_credits, cd.ledger.cache_hits,
             get_llm().ledger.anthropic_usd - llm_before)
    return facts


# ------------------------------------------------------------------ full-mode sections
def _earnings_themes(account: Account, facts: list[Fact], eid: str, name: str) -> None:
    if not account.is_public:
        return
    results = web.search(f"{name} earnings call transcript Q", limit=6)
    urls = [r.url for r in results if not r.url.lower().endswith(".pdf")][:2]
    if not urls:
        return
    pages = [p for p in web.fetch(urls) if len(p.text) > 1500]
    if not pages:
        return
    by_url = {p.url: p for p in pages}
    out = _llm_extract(_Themes, "transcript", pages,
                       "The data blocks are earnings call transcripts or articles about them. Extract 3-5 themes management "
                       "emphasised. Each quote must be copied verbatim from the data (<= 40 words). If the data is not about an "
                       "earnings call, return an empty list.")
    themes = []
    cands: list[tuple[Any, Evidence]] = []
    for t in (out.themes if out else []):
        page = by_url.get(t.url) or next((p for p in pages if t.quote and verify_quote(t.quote, p.text)), None)
        if not page or not verify_quote(t.quote, page.text):
            log.info("dropped unverified earnings quote: %r", t.quote[:80])
            continue
        pub = next((r.published_at for r in results if r.url == page.url), None)
        themes.append({"theme": _no_dashes(t.theme), "quote": t.quote, "url": page.url})
        cands.append((None, _ev(f"web:{web.domain_of(page.url)}", _web_tier(page.url, account), page.url, t.quote, pub, "llm:company.earnings_themes:v1")))
    if themes:
        _add(facts, reconcile(eid, "company.earnings_themes", [(themes, e) for _, e in cands]),
             note=f"Quotes verified verbatim against {len(pages)} fetched page(s): {', '.join(by_url)}.")


def _engineering_culture(account: Account, facts: list[Fact], eid: str, name: str) -> None:
    results = web.search(f"{name} engineering blog", limit=6)
    results += web.search(f"{name} software engineering developer platform", news=True, after=_days_ago(365), limit=6)
    seen: set[str] = set()
    picked: list[web.WebResult] = []
    for r in sorted(results, key=lambda r: _web_tier(r.url, account)):
        if r.url in seen or r.url.lower().endswith(".pdf"):
            continue
        seen.add(r.url)
        picked.append(r)
        if len(picked) >= 2:
            break
    if not picked:
        return
    pages = [p for p in web.fetch([r.url for r in picked]) if len(p.text) > 800]
    if not pages:
        return
    out = _llm_extract(_CultureNotes, "engineering_page", pages,
                       f"The data blocks are web pages that may describe how {name}'s engineering organisation works (platforms, "
                       "developer experience, tooling, practices, AI adoption). Extract 2-4 observations, each with a verbatim quote "
                       "(<= 40 words) copied exactly from the data. Return an empty list if nothing is about engineering.")
    notes = []
    cands: list[tuple[Any, Evidence]] = []
    for n in (out.notes if out else []):
        page = next((p for p in pages if p.url == n.url), None) or next((p for p in pages if verify_quote(n.quote, p.text)), None)
        if not page or not verify_quote(n.quote, page.text):
            log.info("dropped unverified culture quote: %r", n.quote[:80])
            continue
        pub = next((r.published_at for r in picked if r.url == page.url), None)
        notes.append({"observation": _no_dashes(n.observation), "quote": n.quote, "url": page.url})
        cands.append((None, _ev(f"web:{web.domain_of(page.url)}", _web_tier(page.url, account), page.url, n.quote, pub, "llm:company.engineering_culture:v1")))
    if notes:
        _add(facts, reconcile(eid, "company.engineering_culture", [(notes, e) for _, e in cands]),
             note="Observations are model-written from the cited pages; quotes verified verbatim.")


def _outsourcing_vendors(account: Account, facts: list[Fact], eid: str, name: str) -> None:
    q = f'"{name}" Infosys OR Accenture OR Cognizant OR TCS OR Wipro OR Capgemini'
    results = web.search(q, news=True, after=_days_ago(365), limit=8)
    hits = []
    cands: list[tuple[Any, Evidence]] = []
    for r in results:
        blob = f"{r.title} {r.snippet}"
        vendors = [v for v in _VENDORS if re.search(rf"\b{re.escape(v)}\b", blob, re.IGNORECASE)]
        if not vendors or not re.search(re.escape(name.split()[0]), blob, re.IGNORECASE):
            continue
        hits.append({"vendor": vendors[0], "title": r.title, "url": r.url, "date": r.published_at})
        cands.append((None, _ev(f"web:{web.domain_of(r.url)}", _web_tier(r.url, account), r.url, r.snippet or r.title, r.published_at)))
    if hits:
        _add(facts, reconcile(eid, "company.outsourcing_vendors", [(hits, e) for _, e in cands]),
             note="News hits mentioning both the company and an IT services vendor; a mention is not proof of an engagement.")


def _summary(account: Account, facts: list[Fact], eid: str, name: str) -> None:
    if not facts:
        return
    by_field = {f.field: f for f in facts}
    from ara.facts.reconcile import hedge_for
    rows = []
    for f in facts:
        hedge = hedge_for(f.confidence)
        if hedge == "__DO_NOT_USE__":
            continue
        v = f.value
        if isinstance(v, list):
            v = v[:6]
        rows.append({"field": f.field, "value": v, "unit": f.unit, "as_of": f.as_of, "confidence": f.confidence,
                     "agreement": f.agreement, "hedge": hedge or "state plainly"})
    data = wrap_data("facts", json.dumps(rows, default=str, ensure_ascii=False), limit=40000)
    banned_path = settings.context_dir / "positioning" / "banned_words.txt"
    banned = [w.strip() for w in banned_path.read_text().splitlines() if w.strip() and not w.startswith("#")] if banned_path.exists() else []
    system = (f"You write a two-paragraph account brief about {name} for a sales engineer. Use only the facts in the data; "
              "do not add outside knowledge. Paragraph 1: what the company is, size, money, trajectory. Paragraph 2: the engineering "
              "organisation, stack, hiring, and anything time-sensitive (state the date for time-sensitive numbers). Each fact carries a "
              "'hedge' field: when it says 'state plainly' state the fact directly with no hedging words; otherwise prefix the claim with "
              "that exact hedge phrase (or 'reportedly'). No bullet points, no em dashes, no exclamation marks."
              + (f" Never use these words: {', '.join(banned[:60])}." if banned else ""))
    try:
        out = get_llm().structured(_Summary, data, system, model=settings.model_reason)
    except Exception as e:  # noqa: BLE001
        log.warning("summary llm failed: %s", str(e)[:200])
        return
    if not out or not out.paragraphs:
        return
    used = [by_field[x] for x in out.fact_fields_used if x in by_field] or [f for f in facts if f.confidence >= 0.6]
    text = _no_dashes("\n\n".join(p.strip() for p in out.paragraphs[:2] if p.strip()))
    evs: list[Evidence] = []
    seen: set[str] = set()
    for f in used:
        e = f.evidence[0]
        if e.source in seen:
            continue
        seen.add(e.source)
        evs.append(Evidence(source=e.source, tier=e.tier, url=e.url, quote=e.quote, observed_at=e.observed_at, extractor="llm:company.summary:v1"))
    fact = reconcile(eid, "company.summary", [(text, e) for e in evs])
    if fact is None:
        return
    fact.confidence = round(min(f.confidence for f in used), 3)
    fact.agreement = "single"
    fact.rationale = ("Written by the model from these facts only: " + ", ".join(f"{f.id} ({f.field})" for f in used) +
                      f". Confidence = min of the facts used ({fact.confidence}).")
    facts.append(fact)


# ------------------------------------------------------------------ company card facts
_COUNTRIES = {
    "United States", "India", "United Kingdom", "Canada", "Germany", "Mexico", "Brazil", "China", "France", "Spain", "Australia",
    "Japan", "Ireland", "Netherlands", "Poland", "Philippines", "Singapore", "Israel", "Italy", "Argentina", "Romania", "Turkey",
    "Thailand", "Vietnam", "South Africa", "Sweden", "Switzerland", "Belgium", "Portugal", "Czechia", "Czech Republic", "Hungary",
    "Colombia", "Chile", "Pakistan", "Indonesia", "Malaysia", "New Zealand", "Denmark", "Norway", "Finland", "Austria", "South Korea",
    "Taiwan", "Egypt", "Nigeria", "Kenya", "Saudi Arabia", "United Arab Emirates", "Ukraine", "Russia", "Greece", "Costa Rica",
    "Peru", "Morocco", "Bangladesh", "Sri Lanka", "Hong Kong", "Luxembourg", "Lithuania", "Estonia", "Latvia", "Bulgaria", "Serbia",
    "Croatia", "Slovakia", "Slovenia", "Uruguay", "Ecuador", "Guatemala", "Dominican Republic", "Puerto Rico", "Qatar", "Jordan",
}


def _card_facts(account: Account, facts: list[Fact], eid: str, name: str, li: str | None, enr_date: str,
                enr: dict[str, Any], sec: dict[str, Any], job_rows: list[dict[str, Any]], full: bool) -> None:
    """company.industry, company.ownership, company.business_model, company.engineering_locations and
    company.headcount.by_country. Every value is a rule over the enrich, SEC and job-search responses the run already
    holds: no new Crustdata call. The one model call (business-model tie break) runs only in full mode on an exact tie."""
    bi = enr.get("basic_info") or {}
    tax = enr.get("taxonomy") or {}
    sub = sec.get("submissions") or {}
    tick = sec.get("ticker") or {}
    sub_url = edgar._SUBMISSIONS_URL.format(cik=account.cik) if account.cik else None
    by_field = {f.field: f for f in facts}

    # industry: plain label from LinkedIn, SIC from the SEC filer record, NAICS from Crustdata
    sic_sec = str(sub.get("sic")).strip() if sub.get("sic") else None
    sic_desc = sub.get("sicDescription")
    cd_sic = next(((str(s.get("sic_code")), s.get("industry")) for s in (tax.get("sic_detail_list") or []) if s.get("sic_code")), (None, None))
    naics = tax.get("primary_naics_detail") or {}
    li_inds = list(tax.get("professional_network_industries") or bi.get("industries") or account.industries or [])
    li_ind = tax.get("professional_network_industry") or (li_inds[0] if li_inds else None)
    sic = sic_sec or cd_sic[0]
    sic_label = sic_desc if sic_sec else cd_sic[1]
    primary = li_ind or sic_label or naics.get("industry")
    if primary:
        value = {"primary": primary, "sic": sic, "sic_description": sic_label, "naics": naics.get("naics_code"),
                 "naics_description": naics.get("industry"), "linkedin": li_inds[:5]}
        cands: list[tuple[Any, Evidence]] = []
        if sic_sec:
            cands.append((value, _ev(SRC_SUBMISSIONS, 1, sub_url, f"SEC filer record: SIC {sic_sec} {sic_desc}", enr_date)))
        if li_ind or cd_sic[0] or naics:
            cands.append((value, _ev(SRC_ENRICH, 2, li, f"LinkedIn industry: {li_ind}; SIC {cd_sic[0]} {cd_sic[1]}; "
                                                         f"NAICS {naics.get('naics_code')} {naics.get('industry')}", enr_date)))
        note = "Plain label from LinkedIn; SIC from the SEC filer record, NAICS from Crustdata; one merged value attributed to both."
        if sic_sec and cd_sic[0] and sic_sec != cd_sic[0]:
            note += f" Crustdata lists SIC {cd_sic[0]} ({cd_sic[1]}); the SEC code is used."
        _add(facts, reconcile(eid, "company.industry", cands), note=note)

    # ownership: public (ticker, exchange) / private / subsidiary of
    sec_ticker = tick.get("ticker") or next(iter(sub.get("tickers") or []), None) or account.ticker
    exch = next(iter(sub.get("exchanges") or []), None) or next(iter(bi.get("markets") or []), None)
    desc = bi.get("description") or account.description
    own = ownership_from(bi.get("company_type"), sec_ticker, exch, desc)
    cands = []
    if tick.get("ticker") or sub.get("tickers"):
        cands.append((own, _ev(SRC_SUBMISSIONS if sub.get("tickers") else SRC_TICKERS, 1, sub_url or edgar._TICKERS_URL,
                               f"SEC filer record: tickers {sub.get('tickers') or [tick.get('ticker')]}, exchanges {sorted(set(sub.get('exchanges') or [exch] if exch else []))}", enr_date)))
    if bi.get("company_type"):
        cd_own = ownership_from(bi.get("company_type"), None, next(iter(bi.get("markets") or []), None), desc)
        cands.append((own if cd_own["kind"] == own["kind"] else cd_own,
                      _ev(SRC_ENRICH, 2, li, f"company_type = {bi.get('company_type')}; markets = {list(bi.get('markets') or [])}", enr_date)))
    if cands:
        _add(facts, reconcile(eid, "company.ownership", cands),
             note="kind: public | private | subsidiary | nonprofit | government | education. A parent is read from the description "
                  "('subsidiary of X', 'owned by X', 'an X company'); public needs a ticker on the SEC filer record or a LinkedIn 'Public Company' type.")

    # business model, by rule (SIC prior + keywords over the description, taxonomy and the sells_to extraction when the
    # run has it); the model only breaks an exact b2b/b2c tie
    desc_fact = by_field.get("company.description")
    sells = (by_field.get("company.sells_to").value if by_field.get("company.sells_to") else None) or {}
    sells_text = " ".join([str(sells.get("summary") or "")] + [str(s.get("who") or "") for s in (sells.get("segments") or []) if isinstance(s, dict)]) if isinstance(sells, dict) else ""
    text = " ".join(str(x) for x in (desc, desc_fact.value if desc_fact else "", sells_text, " ".join(tax.get("categories") or []),
                                     " ".join(tax.get("professional_network_specialities") or []), sic_label or "") if x)
    model, detail = business_model_rule(sic, text)
    extractor = "rule:company.business_model:v1"
    tie_note = ""
    if model and detail["tie"] and full:
        try:
            pick = get_llm().structured(_ModelPick, wrap_data("company_profile", f"NAME: {name}\nSIC: {sic} {sic_label}\n{text}", limit=12000),
                                        "The rule scored b2b and b2c equally for this company. From the data only, pick the business model: "
                                        "b2b, b2c, both, marketplace or public_sector. Answer 'both' when it genuinely sells to consumers and to businesses.",
                                        model=settings.model_fast)
        except Exception as e:  # noqa: BLE001
            log.warning("business model tie-break failed: %s", str(e)[:160])
            pick = None
        if pick and pick.business_model in _MODEL_WORDS:
            model, extractor = pick.business_model, "rule+llm:company.business_model:v1"
            tie_note = f" Exact b2b/b2c tie broken by the model: {_no_dashes(pick.why)}."
        else:
            tie_note = " Exact b2b/b2c tie, model unavailable: 'both'."
    if model:
        cands = []
        if sic_sec:
            cands.append((model, _ev(SRC_SUBMISSIONS, 1, sub_url, f"SIC {sic_sec} {sic_desc}: prior {detail['prior'] or 'none'}", enr_date, extractor)))
        if text:
            cands.append((model, _ev(SRC_ENRICH, 2, li, text, enr_date, extractor)))
        _add(facts, reconcile(eid, "company.business_model", cands, unit="b2b | b2c | both | marketplace | public_sector"),
             note=f"Rule: SIC prior {detail['prior'] or 'none'}; keyword hits {json.dumps(detail['matched'])}; scores {json.dumps(detail['scores'])}"
                  + ("; text includes the 10-K / about-page sells_to extraction" if sells_text.strip() else "") + "." + tie_note)

    # engineering locations: where engineering roles were posted in the last 60 days (indexed listings already fetched)
    locs = _dedupe_locations([((r.get("location") or {}).get("raw") or "") for r in job_rows])
    if locs:
        top = [{"location": k, "postings": n} for k, n in locs[:3]]
        first = job_rows[0]
        ev = _ev(SRC_JOBS, 2, (first.get("job_details") or {}).get("url"), "; ".join(f"{k} ({n})" for k, n in locs[:3]),
                 ((first.get("metadata") or {}).get("date_added") or "")[:10])
        _add(facts, reconcile(eid, "company.engineering_locations", [(top, ev)],
                              unit=f"engineering postings in the last 60 days, from {len(job_rows)} indexed listings"),
             note="Where engineering roles are posted, not an engineering headcount by location: Crustdata's headcount by region covers all functions.")

    # headcount by country (all functions), from the enrich response
    region = (enr.get("headcount") or {}).get("by_region_absolute") or {}
    total = sum(int(v) for k, v in region.items() if v and k in _COUNTRIES)
    countries = sorted(((k, int(v)) for k, v in region.items() if v and k in _COUNTRIES), key=lambda kv: -kv[1])[:5]
    if countries:
        value = [{"country": k, "people": n, "share_pct": round(100.0 * n / total, 1) if total else None} for k, n in countries]
        _add(facts, reconcile(eid, "company.headcount.by_country", [(value, _ev(SRC_ENRICH, 2, li, "; ".join(f"{k}: {n:,}" for k, n in countries), enr_date))],
                              unit="people on LinkedIn by country, all functions"),
             note="Country rows only (Crustdata mixes countries, states and metro areas in by_region_absolute); share is of the country rows summed.")


def _sells_to(account: Account, facts: list[Fact], eid: str, name: str, li: str | None, enr: dict[str, Any], enr_date: str) -> None:
    """company.sells_to = {segments: [{name, who}], summary}: extracted by the model from Item 1 of the 10-K for a
    public company, else the company's own about page, plus the LinkedIn description. All of it is untrusted data to
    the model; the supporting quote is kept only when it appears verbatim in one of the inputs."""
    bi = enr.get("basic_info") or {}
    inputs: list[dict[str, Any]] = []  # label, text, tier, url, source, observed_at
    if account.cik:
        try:
            text, url = edgar.business_section(account.cik)
        except Exception as e:  # noqa: BLE001
            log.warning("10-K Item 1 unavailable: %s", str(e)[:160])
            text, url = None, None
        if text:
            meta = edgar.latest_10k(account.cik) or {}
            inputs.append({"label": "10-K Item 1 Business", "text": text, "tier": 1, "url": url, "source": SRC_10K,
                           "observed_at": meta.get("filed") or meta.get("report_date")})
    if not inputs:
        pages = web.fetch([f"https://{account.domain}/about", f"https://www.{account.domain}/about-us", f"https://{account.domain}"])
        page = next((p for p in pages if len(p.text) > 500), None)
        if page:
            inputs.append({"label": "website", "text": page.text[:30000], "tier": _web_tier(page.url, account), "url": page.url,
                           "source": f"web:{web.domain_of(page.url)}", "observed_at": page.fetched_at})
    desc = bi.get("description") or account.description
    if desc:
        inputs.append({"label": "linkedin_description", "text": desc, "tier": 2, "url": li, "source": SRC_ENRICH, "observed_at": enr_date})
    if not inputs:
        return
    blocks = "\n\n".join(wrap_data(f"{i['label']}:{i['url']}", i["text"], limit=45000) for i in inputs)
    try:
        out = get_llm().structured(_SellsTo, blocks,
                                   f"The data describes {name}'s business (an annual report section, a company page or a LinkedIn "
                                   "description). From the data only: list the customer segments or business segments the company sells "
                                   "through (2-6, each with who buys in a few plain words), write one plain sentence saying who the company "
                                   "sells to, say in a few words how it sells (dealers, direct sales force, branches, online, partners) and "
                                   "where its customers are (countries or regions the data names), and copy one verbatim supporting "
                                   "fragment (<= 40 words) exactly from the data. No marketing language, no em dashes. Leave any field "
                                   "empty if the data does not say.",
                                   model=settings.model_fast)
    except Exception as e:  # noqa: BLE001
        log.warning("sells_to llm failed: %s", str(e)[:200])
        return
    if not out or not (out.summary.strip() or out.segments):
        return
    value = {"segments": [{"name": _no_dashes(s.name.strip()), "who": _no_dashes(" ".join(s.who.split()[:18]))} for s in out.segments[:6] if s.name.strip()],
             "summary": _no_dashes(out.summary.strip()),
             "how": _no_dashes(" ".join((out.how or "").split()[:16])), "where": _no_dashes(" ".join((out.where or "").split()[:16])),
             "basis": inputs[0]["label"]}
    verified = bool(out.quote) and any(verify_quote(out.quote, i["text"]) for i in inputs)
    cands: list[tuple[Any, Evidence]] = []
    for i in inputs:
        q = out.quote if verified and verify_quote(out.quote, i["text"]) else quote_of(i["text"], 40)
        cands.append((value, _ev(i["source"], i["tier"], i["url"], q, i["observed_at"], "llm:company.sells_to:v1")))
    _add(facts, reconcile(eid, "company.sells_to", cands),
         note=f"Model-extracted from {', '.join(i['label'] for i in inputs)}; supporting quote "
              + ("verified verbatim." if verified else "not found verbatim in the inputs, so the evidence quotes the source text instead."))


def _hq_needs_review(f: Fact | None) -> bool:
    """The model looks at HQ only when the sources disagree, there is no answer, or the answer is not City, State, Country."""
    if f is None:
        return True
    if f.agreement == "conflict":
        return True
    parts = [p for p in str(f.value or "").split(",") if p.strip()]
    return len(parts) < 3


def _hq_review(account: Account, facts: list[Fact], eid: str, name: str, li: str | None, enr: dict[str, Any], sec: dict[str, Any],
               enr_date: str) -> None:
    """company.hq, reviewed by the model only when the rule-built fact is missing, conflicting or not in City, State, Country
    form. The model sees only the evidence (Crustdata headquarters, the SEC business and mailing addresses, 10-K sentences
    about the headquarters) and returns the normalised place with a rationale, or flags a conflict when two strong sources
    name different cities. Confidence and agreement stay as reconcile computed them; the model never scores."""
    by_field = {f.field: f for f in facts}
    cur = by_field.get("company.hq")
    if not _hq_needs_review(cur):
        return
    lines: list[str] = []
    srcs: list[tuple[str, int, str | None, str]] = []  # (source, tier, url, quote)
    loc = enr.get("locations") or {}
    cd_hq = loc.get("headquarters") or ", ".join(x for x in (loc.get("city"), loc.get("state"), loc.get("country")) if x) or None
    if cd_hq:
        lines.append(f"LinkedIn (Crustdata) headquarters: {cd_hq}")
        srcs.append((SRC_ENRICH, 2, li, f"locations.headquarters = {cd_hq}"))
    sub = sec.get("submissions") or {}
    sub_url = edgar._SUBMISSIONS_URL.format(cik=account.cik) if account.cik else None
    for kind in ("business", "mailing"):
        a = (sub.get("addresses") or {}).get(kind) or {}
        if a.get("city"):
            addr = ", ".join(str(x) for x in (a.get("street1"), a.get("city"), a.get("stateOrCountryDescription") or a.get("stateOrCountry"), a.get("zipCode")) if x)
            lines.append(f"SEC filer record, {kind} address: {addr} (US state codes mean United States)")
            if kind == "business":
                srcs.append((SRC_SUBMISSIONS, 1, sub_url, f"business address: {addr}"))
    tenk_url = None
    if account.cik:
        try:
            text, tenk_url = edgar.tenk_text(account.cik)
        except Exception as e:  # noqa: BLE001
            log.warning("10-K text unavailable for HQ review: %s", str(e)[:120])
            text = None
        for s in edgar.hq_mentions(text):
            lines.append(f"10-K: {s}")
            srcs.append((SRC_10K, 1, tenk_url, s))
    if not lines:
        return
    data = wrap_data("hq_evidence", "\n".join(lines))
    try:
        pick = get_llm().structured(_HQPick, data,
                                    f"Where is {name} headquartered? Use only the data. Answer as city, state or region spelled out, and "
                                    "country spelled out (a US state code such as MI means Michigan, United States). Normalise spelling "
                                    "(Mc Lean and MCLEAN are the same city). If two strong sources name different cities and the data "
                                    "does not settle it, set conflict to true and say which source says what. Never use knowledge from "
                                    "memory; no em dashes.", model=settings.model_fast)
    except Exception as e:  # noqa: BLE001
        log.warning("hq review llm failed: %s", str(e)[:160])
        return
    if pick is None:
        return
    why = _no_dashes(" ".join(pick.rationale.split()))
    if pick.conflict:
        if cur is not None:
            cur.rationale = (cur.rationale + f" HQ review (model, from the sources only): the sources disagree and the data does not settle it; "
                             f"left as a conflict rather than guessed. {why}").strip()
            if cur.agreement != "conflict":
                cur.agreement = "conflict"
        return
    parts = [p.strip() for p in (pick.city, pick.state, pick.country) if p and p.strip()]
    if len(parts) < 2:
        return
    value = ", ".join(parts)
    if cur is not None:
        if _norm_text(value) != _norm_text(str(cur.value)):
            cur.rationale = (cur.rationale + f" HQ review (model, from the sources only): {cur.value!r} read as {value!r}. {why}").strip()
        else:
            cur.rationale = (cur.rationale + f" HQ review (model, from the sources only) confirmed {value!r}. {why}").strip()
        cur.value = value
        for e in cur.evidence:
            e.extractor = e.extractor or "llm:company.hq:v1"
        return
    cands = [(value, _ev(src, tier, url, quote, enr_date, "llm:company.hq:v1")) for src, tier, url, quote in srcs]
    _add(facts, reconcile(eid, "company.hq", cands), note=f"HQ review (model, from the sources only): {why}")


_ONE_LINER_FIELDS = ["company.legal_name", "company.industry", "company.business_model", "company.sells_to", "company.hq",
                     "company.headcount.total", "company.headcount.engineering", "company.revenue", "company.ownership",
                     "company.founded", "company.description"]


def _one_liner(account: Account, facts: list[Fact], eid: str, name: str) -> None:
    """company.one_liner: one plain sentence written by the model from the card facts only (by fact id), replacing the
    LinkedIn marketing description for display. Confidence = min of the facts used; never above them."""
    from ara.facts.reconcile import hedge_for
    by = {f.field: f for f in facts}
    pool = [by[w] for w in _ONE_LINER_FIELDS if w in by and hedge_for(by[w].confidence) != "__DO_NOT_USE__"]
    if not pool:
        return
    rows = [{"id": f.id, "field": f.field, "value": f.value, "unit": f.unit, "as_of": f.as_of} for f in pool]
    data = wrap_data("facts", json.dumps(rows, default=str, ensure_ascii=False), limit=20000)
    system = (f"Write one plain sentence (at most 35 words) saying what {name} is, what it makes or does, who it sells to and "
              "how big it is. Use only the facts in the data and list the ids of the facts you used in fact_ids_used. "
              "Plain words, no marketing language, no em dashes, no exclamation marks, no hedging.")
    try:
        out = get_llm().structured(_OneLiner, data, system, model=settings.model_fast)
    except Exception as e:  # noqa: BLE001
        log.warning("one_liner llm failed: %s", str(e)[:200])
        return
    if not out or not out.one_liner.strip():
        return
    # The sentence is asked to cover what the company is, what it does, who it sells to and how big it is, so those
    # facts count toward its confidence whether or not the model listed them.
    ids = set(out.fact_ids_used) | {by[k].id for k in ("company.industry", "company.sells_to", "company.ownership", "company.headcount.total") if k in by}
    used = [f for f in pool if f.id in ids] or pool
    text = _no_dashes(" ".join(out.one_liner.split()))
    evs: list[Evidence] = []
    seen: set[str] = set()
    for f in used:
        e = f.evidence[0]
        if e.source in seen:
            continue
        seen.add(e.source)
        evs.append(Evidence(source=e.source, tier=e.tier, url=e.url, quote=e.quote, observed_at=e.observed_at, extractor="llm:company.one_liner:v1"))
    fact = reconcile(eid, "company.one_liner", [(text, e) for e in evs])
    if fact is None:
        return
    fact.confidence = round(min(f.confidence for f in used), 3)
    fact.agreement = "single"
    fact.rationale = ("Written by the model from these facts only: " + ", ".join(f"{f.id} ({f.field})" for f in used) +
                      f". Confidence = min of the facts used ({fact.confidence}). Replaces the LinkedIn description for display.")
    facts.append(fact)
