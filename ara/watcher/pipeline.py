"""Efficiency pressure refresh: score the Fortune 1000 universe and persist context/watchlist/latest.json.

Stage 1, every company (indexed Crustdata company_search, 0.03 cr per returned company; the headcount group is
free on this key): `basic_info.primary_domain in [50 domains]` -> headcount.total and growth_percent 3m/6m/12m.
Domains the index does not match go through company_identify (free) and a search by crustdata_company_id.
Cost: ~0.03 cr/company, ~30 credits for the full list.

Stage 2, only the top ~100 by stage-1 pressure:
  - company_enrich by id with headcount.timeseries + headcount.by_function_timeseries (2 cr/company) -> exact
    ~180-day total headcount change and the Engineering + Information Technology function trend
  - news via ara.adapters.web (Parallel / Exa when keyed, else Crustdata web_search 1 cr + web_fetch 1 cr/page):
    the efficiency_pressure query template, results gated on the company name and a pressure keyword, at most two
    pages fetched; the quote is cut from the page by code and kept only if verify_quote() finds it verbatim
  - SEC EDGAR full-text search (free) for RIF / workforce reduction / hiring freeze / restructuring language in
    8-K and 10-Q filings of the last 180 days, quote cut from the filing and verified the same way
  Cost: ~2 cr/company on Crustdata when a Parallel or Exa key is present, ~5 cr/company on the Crustdata fallback.

Every external call goes through ara.adapters.cache, so ARA_OFFLINE=1 replays a refresh with zero network.
The score and tier are computed by ara.watcher.scoring (code). A model writes only `why_now` and `devin_angle`
for warm and hot companies, from the evidence list passed as data; output that introduces a number not in the
evidence, an em dash, or a banned word is replaced with a deterministic template.
Inferred: nothing beyond the 180-day baseline headcount, derived from the reported growth percentage when the
timeseries is not fetched (stage-1-only companies).
"""
from __future__ import annotations

import logging
import math
import os
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel

from ara.config import settings
from ara.schemas import now_iso
from ara.watcher import scoring
from ara.watcher.store import save_latest
from ara.watcher.universe import Company, load_universe

log = logging.getLogger(__name__)

__all__ = ["CompanyState", "credit_budget", "plan_refresh", "refresh", "stage1", "stage2_company"]

STAGE1_CHUNK = 50
IDENTIFY_CHUNK = 20
TOP_K = 100
WORKERS = 4
WINDOW_DAYS = 180
MAX_NEWS_PAGES = 2
STAGE1_FIELDS = ["crustdata_company_id", "basic_info.name", "basic_info.primary_domain", "basic_info.professional_network_url",
                 "headcount.total", "headcount.growth_percent.3m", "headcount.growth_percent.6m", "headcount.growth_percent.12m",
                 "metadata.growth_calculation_date"]
ENRICH_FIELDS = ["headcount.timeseries", "headcount.by_function_timeseries"]
ENG_FUNCTIONS = ("Engineering", "Information Technology")
# Pressure keywords beyond the taxonomy's own; the taxonomy's generic words ("efficiency", "headcount",
# "operating leverage") are not enough on their own to gate a news result.
EXTRA_KEYWORDS = ["job cuts", "cut jobs", "laid off", "lay off", "layoff", "workforce reduction", "eliminate jobs",
                  "cost-cutting", "cost cutting", "voluntary separation", "buyouts"]
WEAK_KEYWORDS = {"efficiency", "headcount", "operating leverage"}
FILING_PHRASES = ["reduction in force", "workforce reduction", "reduction of our workforce", "hiring freeze", "restructuring plan"]
GENERIC_TOKENS = {"general", "american", "united", "first", "international", "national", "bank", "the", "new", "global",
                  "southern", "western", "eastern", "northern", "public", "service", "group", "energy", "health", "us"}
NAME_SUFFIX = re.compile(r"\b(inc\.?|corp\.?|corporation|co\.?|company|holdings?|hldgs\.?|group|plc|ltd\.?|llc|l\.p\.)$", re.IGNORECASE)
_CONTRACT_EXHIBIT = re.compile(r"ex-?10|exhibit-?10|ex-?4\b", re.IGNORECASE)
_URL_DATE = re.compile(r"/(20\d\d)[/-](\d{1,2})[/-](\d{1,2})(?:/|-|$)")


def credit_budget() -> float:
    """Crustdata credits one refresh may spend (ARA_WATCH_CREDIT_BUDGET, default 1200). Stage 2 stops at the cap."""
    try:
        return float(os.getenv("ARA_WATCH_CREDIT_BUDGET") or 1200)
    except ValueError:
        return 1200.0


@dataclass
class CompanyState:
    company: Company
    company_id: int | None = None
    linkedin_url: str | None = None
    now: int | None = None
    d90_pct: float | None = None
    d180_pct: float | None = None
    d365_pct: float | None = None
    then: int | None = None
    as_of: str | None = None
    hc_window: tuple[str, str] | None = None
    eng_now: int | None = None
    eng_then: int | None = None
    eng_d180_pct: float | None = None
    eng_window: tuple[str, str] | None = None
    evidence: list[dict[str, Any]] = field(default_factory=list)
    stage2: bool = False
    errors: list[str] = field(default_factory=list)


# ------------------------------------------------------------------------------------------- helpers
def _f(x: Any) -> float | None:
    try:
        return None if x is None or x == "" else float(x)
    except (TypeError, ValueError):
        return None


def _i(x: Any) -> int | None:
    v = _f(x)
    return None if v is None else int(round(v))


def _gp(gp: dict[str, Any] | None, *keys: str) -> float | None:
    for k in keys:
        v = _f((gp or {}).get(k))
        if v is not None:
            return v
    return None


def short_name(name: str) -> str:
    n = name.strip().rstrip(".,")
    for _ in range(2):
        n = NAME_SUFFIX.sub("", n).strip().rstrip(",")
    return n or name


def _name_tokens(name: str) -> list[str]:
    toks = [t for t in re.findall(r"[a-z0-9&']+", short_name(name).lower()) if t]
    return toks


def mentions_company(text: str, name: str) -> bool:
    """Whole short name, or its first distinctive token (>= 4 chars, not a generic word)."""
    t = (text or "").lower()
    sn = short_name(name).lower()
    if sn and sn in t:
        return True
    toks = _name_tokens(name)
    if toks and len(toks[0]) >= 4 and toks[0] not in GENERIC_TOKENS:
        return re.search(r"(?<![a-z0-9])" + re.escape(toks[0]) + r"(?![a-z0-9])", t) is not None
    return False


def _pct(a: float, b: float) -> float | None:
    return round((b - a) / a * 100, 2) if a else None


def _series_change(series: list[dict[str, Any]], days: int = WINDOW_DAYS) -> tuple[int, int, float | None, str, str] | None:
    """(then, now, pct, then_date, now_date) between the latest point and the point closest to `days` before it."""
    pts = []
    for p in series or []:
        try:
            pts.append((date.fromisoformat(str(p.get("date"))[:10]), float(p.get("employee_count"))))
        except (TypeError, ValueError):
            continue
    pts = sorted(x for x in pts if x[1] > 0)
    if len(pts) < 2:
        return None
    end_d, end_v = pts[-1]
    target = end_d - timedelta(days=days)
    start_d, start_v = min(pts[:-1], key=lambda x: abs((x[0] - target).days))
    if (end_d - start_d).days < days * 2 // 3:  # less than ~4 months of history is not a 180-day trend
        return None
    return int(start_v), int(end_v), _pct(start_v, end_v), start_d.isoformat(), end_d.isoformat()


def _taxonomy_class() -> Any:
    from ara.researchers.signals import load_taxonomy
    return load_taxonomy()["efficiency_pressure"]


def _keywords(sc: Any) -> list[str]:
    strong = [k for k in sc.keywords if k.lower() not in WEAK_KEYWORDS]
    seen: set[str] = set()
    out = []
    for k in strong + EXTRA_KEYWORDS:
        if k.lower() not in seen:
            seen.add(k.lower())
            out.append(k)
    return out


# ------------------------------------------------------------------------------------------- stage 1
def _apply_search_row(st: CompanyState, row: dict[str, Any]) -> None:
    bi = row.get("basic_info") or {}
    hc = row.get("headcount") or {}
    gp = hc.get("growth_percent") or {}
    st.company_id = _i(row.get("crustdata_company_id") or bi.get("crustdata_company_id"))
    st.linkedin_url = bi.get("professional_network_url") or None
    st.now = _i(hc.get("total"))
    st.d90_pct = _gp(gp, "3m", "qoq")
    st.d180_pct = _gp(gp, "6m", "six_months")
    st.d365_pct = _gp(gp, "12m", "yoy")
    st.as_of = str((row.get("metadata") or {}).get("growth_calculation_date") or "")[:10] or None
    if st.now is not None and st.d180_pct is not None and st.d180_pct > -100:
        st.then = int(round(st.now / (1 + st.d180_pct / 100)))


def _best(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return max(rows, key=lambda r: _f((r.get("headcount") or {}).get("total")) or 0)


def _pick_match(domain: str, matches: list[dict[str, Any]]) -> int | None:
    """Identify's best match: highest confidence, preferring the one whose primary_domain is the domain itself
    (amazon.com also matches AWS; walmart.com also matches Walmart Global Tech)."""
    best: tuple[float, int, int] | None = None
    for m in matches or []:
        cdata = (m or {}).get("company_data") or {}
        cid = _i(cdata.get("crustdata_company_id"))
        if not cid:
            continue
        own = str((cdata.get("basic_info") or {}).get("primary_domain") or "").lower().removeprefix("www.") == domain
        key = (_f(m.get("confidence_score")) or 0.0, 1 if own else 0, cid)
        if best is None or key[:2] > best[:2]:
            best = key
    return best[2] if best else None


def stage1(companies: list[Company], cd: Any = None) -> dict[str, CompanyState]:
    """Headcount now and ~180 days ago for every company. Unmatched companies keep None fields.

    Resolution: company_identify by domain (free, 20 per call) -> company_search by crustdata_company_id (exact,
    one row per company). Domains identify cannot resolve fall back to `primary_domain in [...]` sorted by headcount,
    keeping the largest company per domain (a bare primary_domain search alone picks up product pages and
    subsidiaries that share the parent's domain)."""
    from ara.adapters.crustdata import get_crustdata, in_
    cd = cd or get_crustdata()
    states = {c.domain: CompanyState(company=c) for c in companies}
    domains = [c.domain for c in companies]
    ids: dict[int, str] = {}
    for i in range(0, len(domains), IDENTIFY_CHUNK):
        chunk = domains[i:i + IDENTIFY_CHUNK]
        try:
            log.info("crustdata.company_identify %d domains", len(chunk))
            rows = cd.identify_by("domains", chunk)
        except Exception as e:  # noqa: BLE001
            log.warning("stage1 identify failed: %s", e)
            continue
        for row in rows or []:
            dom = str(row.get("matched_on") or "").lower().removeprefix("www.")
            if dom in states:
                cid = _pick_match(dom, row.get("matches") or [])
                if cid and cid not in ids:
                    ids[cid] = dom
    id_list = list(ids)
    for i in range(0, len(id_list), STAGE1_CHUNK):
        chunk_ids = id_list[i:i + STAGE1_CHUNK]
        try:
            log.info("crustdata.company_search crustdata_company_id in [%d ids]", len(chunk_ids))
            res = cd.company_search(in_("crustdata_company_id", chunk_ids), fields=STAGE1_FIELDS, limit=len(chunk_ids))
        except Exception as e:  # noqa: BLE001
            log.warning("stage1 id search failed: %s", e)
            continue
        for row in (res or {}).get("companies") or []:
            dom = ids.get(_i(row.get("crustdata_company_id")) or -1)
            if dom:
                _apply_search_row(states[dom], row)
    missing = [d for d in domains if states[d].company_id is None]
    for i in range(0, len(missing), STAGE1_CHUNK):
        chunk = missing[i:i + STAGE1_CHUNK]
        try:
            log.info("crustdata.company_search primary_domain in [%d domains]", len(chunk))
            res = cd.company_search(in_("basic_info.primary_domain", chunk), fields=STAGE1_FIELDS, limit=100,
                                    sorts=[{"field": "headcount.total", "order": "desc"}])
        except Exception as e:  # noqa: BLE001
            log.warning("stage1 domain search failed for chunk %d: %s", i, e)
            continue
        by_dom: dict[str, list[dict[str, Any]]] = {}
        for row in (res or {}).get("companies") or []:
            d = str((row.get("basic_info") or {}).get("primary_domain") or "").lower().removeprefix("www.")
            by_dom.setdefault(d, []).append(row)
        for d in chunk:
            if by_dom.get(d):
                _apply_search_row(states[d], _best(by_dom[d]))
    for st in states.values():
        _headcount_evidence(st)
    return states


def _headcount_evidence(st: CompanyState) -> None:
    st.evidence = [e for e in st.evidence if e.get("kind") != "headcount"]
    if st.now is None or st.d180_pct is None:
        return
    if st.hc_window:
        text = (f"Total headcount {st.then:,} -> {st.now:,} ({st.d180_pct:+.1f}%) between {st.hc_window[0]} and "
                f"{st.hc_window[1]} (Crustdata headcount timeseries)")
        d = st.hc_window[1]
    else:
        text = f"Total headcount {st.now:,}, {st.d180_pct:+.1f}% over 6 months (Crustdata, computed {st.as_of or 'recently'})"
        d = st.as_of
    st.evidence.append({"kind": "headcount", "text": text, "quote": None, "url": st.linkedin_url, "date": d})
    if st.eng_now is not None and st.eng_d180_pct is not None and st.eng_window:
        st.evidence.append({"kind": "headcount", "quote": None, "url": st.linkedin_url, "date": st.eng_window[1],
                            "text": (f"Engineering and IT headcount {st.eng_then:,} -> {st.eng_now:,} ({st.eng_d180_pct:+.1f}%) "
                                     f"between {st.eng_window[0]} and {st.eng_window[1]} (Crustdata by-function timeseries)")})


# ------------------------------------------------------------------------------------------- stage 2
def _enrich(st: CompanyState, cd: Any) -> None:
    if not st.company_id:
        return
    log.info("crustdata.company_enrich %s (%s)", st.company.domain, st.company_id)
    data = cd.company_enrich(st.company_id, fields=ENRICH_FIELDS) or {}
    hc = data.get("headcount") or {}
    ch = _series_change(hc.get("timeseries") or [])
    if ch:
        st.then, st.now, st.d180_pct, a, b = ch
        st.hc_window = (a, b)
    func = ((hc.get("by_function_timeseries") or {}).get("CURRENT_FUNCTION") or {})
    if isinstance(func, dict):
        merged: dict[str, float] = {}
        found = False
        for fname in ENG_FUNCTIONS:
            for p in func.get(fname) or []:
                d = str(p.get("date") or "")[:10]
                v = _f(p.get("employee_count"))
                if d and v is not None:
                    merged[d] = merged.get(d, 0.0) + v
                    found = True
        if found:
            ech = _series_change([{"date": d, "employee_count": v} for d, v in merged.items()])
            if ech:
                st.eng_then, st.eng_now, st.eng_d180_pct, a, b = ech
                st.eng_window = (a, b)
            else:
                last = max(merged)
                st.eng_now = int(merged[last])


def _date_for(url: str, published: str | None) -> str | None:
    from ara.researchers.signals import _iso_date
    d = _iso_date(published) if published else None
    if d:
        return d
    m = _URL_DATE.search(url or "")
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None
    return None


_NAV = re.compile(r"\]\(|https?://|\|\s*\||(?:^|\s)[#*]{1,3}\s|\*\s*\[")
# a quote that denies the pressure ("has not announced a single layoff", "no plans for a hiring freeze") is not
# evidence of it, however verbatim
_DENIAL = re.compile(r"\b(?:not|no|never|denie[sd]|deny|without|rul(?:ed|es) out|won't|isn't|hasn't|haven't|didn't|doesn't)\b", re.I)
# after the keyword only a forward-looking denial counts: "layoffs are not planned", not "layoffs were not disclosed"
_DENIAL_AFTER = re.compile(r"\b(?:(?:are|is|will)\s+not|not\s+(?:planned|expected|happening|on the table)|ruled out)\b", re.I)
SKIP_NEWS_DOMAINS = ("tiktok.com", "youtube.com", "facebook.com", "instagram.com", "x.com", "twitter.com", "pinterest.com",
                     "linkedin.com", "glassdoor.com", "indeed.com", "thelayoff.com")


def denies(quote: str, kw: str) -> bool:
    """True when a negation sits in the six words before the keyword (or right after it, "layoffs are not planned")."""
    i = quote.lower().find(kw.lower())
    if i < 0:
        return bool(_DENIAL.search(quote))
    before = " ".join(quote[:i].split()[-6:])
    after = " ".join(quote[i + len(kw):].split()[:4])
    return bool(_DENIAL.search(before) or _DENIAL_AFTER.search(after))


def best_quote(text: str, keywords: list[str], company_name: str, max_scan: int = 40) -> tuple[str, str] | None:
    """(quote, keyword): the first prose sentence around a pressure keyword, preferring one that names the company.

    Walks every keyword hit (not only the first, which is often a headline or nav link), cuts the sentence with
    signals.cut_quote on the remaining text, and skips markdown/nav fragments and very short cuts. Every returned
    quote is an exact substring of `text`, so verify_quote() holds."""
    from ara.researchers.signals import _kw_regex, cut_quote
    fallback: tuple[str, str] | None = None
    hits: list[tuple[int, str]] = []
    for kw in keywords:
        hits += [(m.start(), kw) for m in _kw_regex(kw).finditer(text or "")][:max_scan]
    for pos, kw in sorted(hits)[:max_scan]:
        # restart the cut a sentence before the hit so cut_quote returns the containing sentence
        start = max((text.rfind(ch, 0, pos) for ch in (". ", "\n", "! ", "? ")), default=-1) + 1
        q = cut_quote(text[start:], kw)
        if not q or _NAV.search(q) or len(q.split()) < 8 or denies(q, kw):
            continue
        if mentions_company(q, company_name):
            return q, kw
        fallback = fallback or (q, kw)
    return fallback


def _news(st: CompanyState, sc: Any) -> list[dict[str, Any]]:
    from ara.adapters import web
    from ara.researchers.signals import _contains_keyword, verify_quote
    name = short_name(st.company.name)
    kws = _keywords(sc)
    tpl = (sc.query_templates or ["{company} layoffs hiring freeze"])[0]
    query = re.sub(r"\b20\d\d\b", str(date.today().year), tpl.format(company=name))
    after = (date.today() - timedelta(days=WINDOW_DAYS)).isoformat()
    results = web.search(query, after=after, news=True, limit=8)
    picks = []
    for r in results:
        blob = f"{r.title} {r.snippet}"
        if not r.url or not mentions_company(blob, st.company.name) or not _contains_keyword(blob, kws):
            continue
        host = web.domain_of(r.url)
        if any(host == d or host.endswith("." + d) for d in SKIP_NEWS_DOMAINS):
            continue
        picks.append(r)
        if len(picks) >= MAX_NEWS_PAGES:
            break
    if not picks:
        return []
    pages = {p.url: p for p in web.fetch([r.url for r in picks])}
    out = []
    for r in picks:
        page = pages.get(r.url) or next((p for u, p in pages.items() if u.rstrip("/") == r.url.rstrip("/")), None)
        if not page or not page.text or not mentions_company(page.text, st.company.name):
            continue
        picked = best_quote(page.text, kws, st.company.name)
        if not picked or not verify_quote(picked[0], page.text):
            continue
        quote, kw = picked
        d = _date_for(r.url, r.published_at)
        age = scoring.days_old(d)
        if d is None or age is None or age < 0 or age > WINDOW_DAYS:
            continue  # undated or outside the window: not evidence of pressure *now*
        title = (r.title or page.title or r.url).strip()
        out.append({"kind": "news", "text": f"News: {title}", "quote": quote, "url": r.url, "date": d, "keyword": kw})
    return out


def _filing(st: CompanyState) -> list[dict[str, Any]]:
    from ara.adapters import edgar
    from ara.researchers.signals import _edgar_fetch_text, verify_quote
    cik = edgar.cik_for(st.company.name, st.company.ticker or None)
    if not cik:
        return []
    start = (date.today() - timedelta(days=WINDOW_DAYS)).isoformat()
    for phrase in FILING_PHRASES:
        hits = edgar.fulltext(f'"{phrase}"', cik, forms=["8-K", "10-Q"], start=start)
        for h in hits[:3]:
            url = h.get("url")
            if not url or _CONTRACT_EXHIBIT.search(url.rsplit("/", 1)[-1]):
                continue  # employment agreements define "reduction in force" for severance; that is not a cut
            text = _edgar_fetch_text(url)
            picked = best_quote(text, [phrase], st.company.name)
            quote = picked[0] if picked else None
            if quote and verify_quote(quote, text):
                form = h.get("form") or "filing"
                return [{"kind": "filing", "text": f"SEC {form} filed {h.get('file_date')} mentions '{phrase}'", "quote": quote,
                         "url": url, "date": str(h.get("file_date") or "")[:10] or None, "keyword": phrase}]
    return []


def stage2_company(st: CompanyState, sc: Any, cd: Any = None) -> CompanyState:
    """Enrich + news + filings for one company. Each source fails independently."""
    from ara.adapters.crustdata import get_crustdata
    cd = cd or get_crustdata()
    st.stage2 = True
    try:
        _enrich(st, cd)
    except Exception as e:  # noqa: BLE001
        st.errors.append(f"enrich: {str(e)[:200]}")
    _headcount_evidence(st)
    for label, src in (("news", lambda: _news(st, sc)), ("filing", lambda: _filing(st))):
        try:
            st.evidence.extend(src())
        except Exception as e:  # noqa: BLE001
            st.errors.append(f"{label}: {str(e)[:200]}")
    return st


# ------------------------------------------------------------------------------------------- text
class WhyNowText(BaseModel):
    why_now: str
    devin_angle: str


WRITER_SYSTEM = (
    "You write two short lines for a sales rep about why a company may want Devin (an autonomous AI software engineer) now.\n"
    "Devin's pitch for efficiency pressure: hold or raise engineering output with flat engineering headcount.\n"
    "Rules: why_now is ONE sentence (max 30 words) stating the strongest efficiency-pressure evidence, citing only facts and "
    "numbers that appear in the evidence. devin_angle is ONE sentence (max 30 words) tying that pressure to Devin's use case. "
    "Never invent numbers, dates, names or events. No em dashes. No hype words. Say 'headcount fell', not 'layoffs', unless "
    "the evidence quotes layoffs."
)
_NUM = re.compile(r"\d[\d,.]*")


def _banned_words() -> list[str]:
    p = settings.context_dir / "positioning" / "banned_words.txt"
    if not p.exists():
        return []
    return [ln.strip().lower() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("—", ", ").replace("–", "-")).strip()


def _grounded(text: str, evidence_blob: str, banned: list[str]) -> bool:
    if not text or "—" in text:
        return False
    nums_ok = {n.replace(",", "").rstrip(".") for n in _NUM.findall(evidence_blob)}
    for n in _NUM.findall(text):
        if n.replace(",", "").rstrip(".") not in nums_ok:
            return False
    low = text.lower()
    return not any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low) for w in banned)


def template_text(st: CompanyState, sc_use_case: str = "") -> tuple[str, str]:
    name = short_name(st.company.name)
    bits = []
    if st.d180_pct is not None and st.d180_pct < 0:
        bits.append(f"headcount fell {abs(st.d180_pct):.1f}% over the last ~180 days")
    if st.eng_d180_pct is not None and st.eng_d180_pct < 0:
        win = f" ({st.eng_window[0]} to {st.eng_window[1]})" if st.eng_window else ""
        bits.append(f"engineering and IT headcount fell {abs(st.eng_d180_pct):.1f}%{win}")
    news = [e for e in st.evidence if e.get("kind") in ("news", "filing")]
    if news:
        e = news[0]
        bits.append(f"a {e['date']} {'filing' if e['kind'] == 'filing' else 'news report'} mentions {e.get('keyword') or 'cost pressure'}")
    if bits:
        why = f"{name}: " + "; ".join(bits) + "."
        angle = (f"With engineering capacity under pressure, Devin lets {name} hold or raise engineering output on flat "
                 "headcount by taking routine tickets, migrations and test work off the backlog.")
    else:
        why = f"No efficiency pressure signal for {name} in the last 180 days."
        angle = sc_use_case.split(";")[0].strip().rstrip(".") + "." if sc_use_case else \
            "Devin holds or raises engineering output with flat headcount."
    return why, angle


def write_text(st: CompanyState, tier: str, sc_use_case: str = "") -> tuple[str, str]:
    why, angle = template_text(st, sc_use_case)
    if tier not in ("hot", "warm"):
        return why, angle
    lines = [f"Company: {st.company.name} ({st.company.industry})"]
    lines += [f"- [{e['kind']}] {e['date']}: {e['text']}" + (f" | quote: \"{e['quote']}\"" if e.get("quote") else "")
              for e in st.evidence]
    blob = "\n".join(lines)
    try:
        from ara.llm import get_llm, wrap_data
        user = (wrap_data("evidence", blob) + f"\n\nDevin use case for this signal class: {sc_use_case}\n"
                "Write why_now and devin_angle.")
        out = get_llm().structured(WhyNowText, user, WRITER_SYSTEM, model=settings.model_fast, effort="low", max_tokens=600)
    except Exception as e:  # noqa: BLE001  (no key, offline cache miss, API error)
        log.info("why_now writer unavailable for %s: %s", st.company.domain, str(e)[:120])
        return why, angle
    if out is None:
        return why, angle
    banned = _banned_words()
    grounded_blob = blob + " 180 30"
    w, a = _clean(out.why_now), _clean(out.devin_angle)
    return (w if _grounded(w, grounded_blob, banned) else why), (a if _grounded(a, grounded_blob, banned) else angle)


# ------------------------------------------------------------------------------------------- orchestration
def _row(st: CompanyState, use_case: str) -> dict[str, Any]:
    hc = {"now": st.now, "d180_pct": None if st.d180_pct is None else round(st.d180_pct, 1),
          "eng_now": st.eng_now, "eng_d180_pct": None if st.eng_d180_pct is None else round(st.eng_d180_pct, 1)}
    s, parts = scoring.score(hc, st.evidence, eng_as_of=st.eng_window[1] if st.eng_window else None)
    t = scoring.tier(s)
    why, angle = write_text(st, t, use_case) if st.stage2 else template_text(st, use_case)
    c = st.company
    return {"fortune_rank": c.rank, "name": c.name, "domain": c.domain, "industry": c.industry, "score": s, "tier": t,
            "headcount": hc,
            "evidence": [{k: e.get(k) for k in ("kind", "text", "quote", "url", "date")} for e in st.evidence],
            "why_now": why, "devin_angle": angle, "researched": False,
            "_detail": {"crustdata_company_id": st.company_id, "score_parts": parts, "stage2": st.stage2,
                        "d90_pct": st.d90_pct, "d365_pct": st.d365_pct, "as_of": st.as_of, "errors": st.errors}}


def _web_provider() -> str:
    if settings.parallel_api_key:
        return "parallel"
    if settings.exa_api_key:
        return "exa"
    return "crustdata"


def plan_refresh(limit: int | None = None, top_k: int = TOP_K) -> dict[str, Any]:
    """What a refresh would call and an estimated Crustdata credit cost. Spends nothing, calls nothing."""
    companies = load_universe(limit=limit)
    n, k = len(companies), min(top_k, len(companies))
    provider = _web_provider()
    web_cr = 0.0 if provider != "crustdata" else k * (1 + MAX_NEWS_PAGES)
    calls = [
        {"stage": 1, "endpoint": "/company/identify by domain", "calls": math.ceil(n / IDENTIFY_CHUNK), "unit": "free",
         "est_credits": 0},
        {"stage": 1, "endpoint": "/company/search by crustdata_company_id (headcount + 3/6/12m growth)",
         "calls": math.ceil(n / STAGE1_CHUNK), "unit": "0.03 cr per returned company", "est_credits": round(n * 0.03, 2)},
        {"stage": 1, "endpoint": "/company/search by primary_domain (domains identify missed)", "calls": f"0-{math.ceil(n / STAGE1_CHUNK)}",
         "unit": "0.03 cr per returned company, <= 100 per call", "est_credits": round(min(n * 0.1, 100) * 0.03 * 2, 2)},
        {"stage": 2, "endpoint": "/company/enrich (headcount timeseries + by function)", "calls": k, "unit": "2 cr per company",
         "est_credits": 2.0 * k},
        {"stage": 2, "endpoint": f"web search + fetch via {provider}", "calls": f"{k} searches, <= {k * MAX_NEWS_PAGES} fetches",
         "unit": "Crustdata 1 cr each" if provider == "crustdata" else f"billed to the {provider} key, 0 Crustdata credits",
         "est_credits": web_cr},
        {"stage": 2, "endpoint": "SEC EDGAR full-text search + filing fetch", "calls": f"<= {k * len(FILING_PHRASES)}",
         "unit": "free", "est_credits": 0},
        {"stage": 2, "endpoint": f"Claude {settings.model_fast} why_now/devin_angle (warm + hot only)", "calls": f"<= {k}",
         "unit": "Anthropic tokens", "est_credits": 0},
    ]
    est = round(sum(float(c["est_credits"]) for c in calls), 1)
    return {"universe": "fortune1000", "companies": n, "stage2_companies": k, "web_provider": provider,
            "calls": calls, "est_credits": est, "est_credits_per_company": round(est / n, 3) if n else 0,
            "credit_budget": credit_budget(),
            "note": "Estimate is an upper bound for uncached calls; cached responses cost nothing."}


def refresh(limit: int | None = None, top_k: int = TOP_K, write: bool = True,
            progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Run stage 1 + stage 2, score, and (by default) write latest.json and a dated snapshot. Returns the document."""
    from ara.adapters.crustdata import get_crustdata
    say = progress or (lambda m: log.info("%s", m))
    cd = get_crustdata()
    start_credits = cd.ledger.crustdata_credits
    budget = credit_budget()
    sc = _taxonomy_class()
    companies = load_universe(limit=limit)
    say(f"stage 1: {len(companies)} companies")
    states = stage1(companies, cd)
    ranked = sorted(states.values(), key=lambda s: scoring.pressure(s.d180_pct, s.d90_pct), reverse=True)
    top = [s for s in ranked if s.company_id][:top_k]
    say(f"stage 1 done: {sum(1 for s in states.values() if s.company_id)} matched, "
        f"{cd.ledger.crustdata_credits - start_credits:.2f} credits; stage 2: {len(top)} companies")

    stopped = False

    def run_one(st: CompanyState) -> None:
        nonlocal stopped
        if cd.ledger.crustdata_credits - start_credits > budget - 6:
            stopped = True
            return
        stage2_company(st, sc, cd)
        say(f"  {st.company.domain}: d180 {st.d180_pct}, eng {st.eng_d180_pct}, "
            f"{sum(1 for e in st.evidence if e['kind'] != 'headcount')} corroborating")

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(run_one, top))
    rows = [_row(s, sc.devin_use_case) for s in states.values()]
    rows.sort(key=lambda r: (-r["score"], r["fortune_rank"]))
    spent = round(cd.ledger.crustdata_credits - start_credits, 2)
    doc = {"refreshed_at": now_iso(), "universe": "fortune1000", "count": len(rows), "credits_used": spent,
           "companies": rows,
           "run": {"limit": limit, "top_k": top_k, "universe_size": len(companies),
                   "matched": sum(1 for s in states.values() if s.company_id),
                   "stage2": sum(1 for s in states.values() if s.stage2), "budget": budget, "budget_stopped": stopped,
                   "credits_per_company": round(spent / len(companies), 3) if companies else 0,
                   "web_provider": _web_provider(), "cache_hits": cd.ledger.cache_hits,
                   "tiers": {t: sum(1 for r in rows if r["tier"] == t) for t in ("hot", "warm", "watch")}}}
    if write:
        save_latest(doc)
    say(f"done: {len(rows)} companies, {spent} credits")
    return doc
