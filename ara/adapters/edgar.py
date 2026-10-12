"""SEC EDGAR adapter. Free, no key. Sources: company_tickers.json (ticker/CIK map), XBRL companyfacts (revenue,
net income), EDGAR full-text search (efts), submissions JSON (latest 10-K), and the 10-K primary document itself.

Cost: zero credits. Rate limit: SEC asks for <= 10 requests/second and a descriptive User-Agent; both enforced here.
Every HTTP call goes through ara.adapters.cache (namespace "edgar"), so ARA_OFFLINE=1 replays from .cache/.

What is inferred: the employee count is regex-extracted from the 10-K text ("approximately N employees"); the
quote and URL are returned so the caller can cite it. Everything else is read straight from structured SEC JSON.
"""
from __future__ import annotations

import html as _html
import logging
import re
import threading
import time
from datetime import date
from typing import Any

import httpx

from ara.adapters.cache import CacheMiss, get_cache

log = logging.getLogger(__name__)

__all__ = [
    "USER_AGENT",
    "business_section",
    "cik_for",
    "company_facts",
    "employee_count_from_10k",
    "extract_employee_count",
    "extract_item1",
    "filing_url",
    "fiscal_year_end",
    "fulltext",
    "hq_mentions",
    "html_to_text",
    "latest_10k",
    "lookup",
    "submissions",
    "tenk_text",
]

USER_AGENT = "ARA research agent bhideanmol@gmail.com"
_HEADERS = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"}
_NS = "edgar"
_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
_EFTS_URL = "https://efts.sec.gov/LATEST/search-index"
_ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{adsh_nodash}/{filename}"

# RevenuesNetOfInterestExpense is how the large banks (JPMorgan, Wells Fargo) report total net revenue in XBRL.
REVENUE_TAGS = ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet", "RevenuesNetOfInterestExpense"]
NET_INCOME_TAGS = ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"]
_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]

_SUFFIXES = {"inc", "inc.", "corp", "corp.", "co", "co.", "company", "corporation", "ltd", "ltd.", "plc", "llc",
             "holdings", "holding", "group", "the", "limited", "sa", "nv", "ag", "se", "lp", "l.p.", "trust", "de"}


class _Limiter:
    def __init__(self, per_second: float):
        self.interval = 1.0 / per_second
        self.last = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            delta = self.last + self.interval - time.time()
            if delta > 0:
                time.sleep(delta)
            self.last = time.time()


_limiter = _Limiter(8.0)  # stay under SEC's 10 req/s
_http: httpx.Client | None = None


def _client() -> httpx.Client:
    global _http
    if _http is None:
        _http = httpx.Client(headers=_HEADERS, timeout=60.0, follow_redirects=True)
    return _http


def _get(url: str, params: dict[str, Any] | None = None, *, ttl_days: int, as_json: bool = True,
         transform: Any = None) -> Any:
    """Cached GET. transform(text) -> value lets us cache a reduced form of large documents."""
    req = {"url": url, "params": params or {}}

    def fetch() -> Any:
        _limiter.wait()
        log.info("edgar GET %s %s", url, params or "")
        for attempt in range(3):
            r = _client().get(url, params=params)
            if r.status_code in (429, 503) or r.status_code >= 500:
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code == 404:
                return None
            r.raise_for_status()
            if transform is not None:
                return transform(r.text)
            return r.json() if as_json else r.text
        raise RuntimeError(f"edgar: gave up on {url} ({r.status_code})")

    try:
        return get_cache().through(_NS, req, fetch, ttl_days=ttl_days)
    except CacheMiss:
        log.warning("edgar offline miss for %s", url)
        return None


# ---------------------------------------------------------------- tickers / CIK
def _norm_tokens(s: str) -> list[str]:
    s = s.lower().replace("&", " and ")
    toks = re.findall(r"[a-z0-9]+", s)
    return [t for t in toks if t not in _SUFFIXES]


def _domain_base(domain_or_name: str) -> str | None:
    s = domain_or_name.strip().lower()
    s = re.sub(r"^https?://", "", s).split("/")[0]
    if "." not in s or " " in s:
        return None
    parts = [p for p in s.split(".") if p and p != "www"]
    if not parts:
        return None
    # ford.com -> ford ; bbc.co.uk -> bbc
    if len(parts) >= 3 and parts[-2] in {"co", "com", "org", "net", "ac", "gov"}:
        return parts[-3]
    return parts[0] if len(parts) == 1 else parts[-2]


def _tickers() -> list[dict[str, Any]]:
    data = _get(_TICKERS_URL, ttl_days=14)
    if not data:
        return []
    rows = list(data.values()) if isinstance(data, dict) else list(data)
    return [r for r in rows if isinstance(r, dict) and "cik_str" in r]


def lookup(domain_or_name: str, ticker: str | None = None) -> dict[str, Any] | None:
    """Resolve a domain, company name, or ticker to {"cik", "ticker", "title"} using SEC's ticker file.

    Matching order: exact ticker; exact normalized title; all name tokens contained in the title; domain base
    equal to the title's first token. The ticker file is ordered by market cap, so the first hit wins ties.
    """
    rows = _tickers()
    if not rows:
        return None

    def out(r: dict[str, Any]) -> dict[str, Any]:
        return {"cik": str(r["cik_str"]).zfill(10), "ticker": r.get("ticker"), "title": r.get("title")}

    if ticker:
        t = ticker.strip().upper()
        for r in rows:
            if str(r.get("ticker", "")).upper() == t:
                return out(r)
    q = domain_or_name.strip()
    base = _domain_base(q)
    name_tokens = _norm_tokens(q) if base is None else [base]
    if not name_tokens:
        return None
    # exact normalized title
    for r in rows:
        if _norm_tokens(str(r.get("title", ""))) == name_tokens:
            return out(r)
    # all query tokens in title (name queries only)
    if base is None and len(name_tokens) >= 2:
        for r in rows:
            tt = _norm_tokens(str(r.get("title", "")))
            if all(t in tt for t in name_tokens):
                return out(r)
    # single token / domain base: first title token equals it
    tok = name_tokens[0]
    for r in rows:
        tt = _norm_tokens(str(r.get("title", "")))
        if tt and tt[0] == tok:
            return out(r)
    # a domain that runs the title's words together: jpmorganchase.com -> "JPMORGAN CHASE & CO", bankofamerica.com ->
    # "BANK OF AMERICA CORP". The joined leading tokens must equal the whole base (no prefix matches), base >= 6 chars.
    if len(tok) >= 6:
        for r in rows:
            tt = _norm_tokens(str(r.get("title", "")))
            joined = ""
            for t in tt:
                joined += t
                if joined == tok:
                    return out(r)
                if len(joined) >= len(tok):
                    break
    return None


def cik_for(domain_or_name: str, ticker: str | None = None) -> str | None:
    """10-digit zero-padded CIK for a domain / name / ticker, or None."""
    hit = lookup(domain_or_name, ticker)
    return hit["cik"] if hit else None


# ---------------------------------------------------------------- XBRL company facts
def _annual_latest(units: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Latest full-year value: fp == FY, annual form, ~12-month duration. Ties broken by filed date."""
    best: dict[str, Any] | None = None
    for u in units:
        if u.get("fp") != "FY" or not str(u.get("form", "")).startswith(("10-K", "20-F", "40-F")):
            continue
        try:
            start = date.fromisoformat(u["start"])
            end = date.fromisoformat(u["end"])
        except (KeyError, ValueError, TypeError):
            continue
        if not 340 <= (end - start).days <= 380:
            continue
        key = (u["end"], u.get("filed", ""))
        if best is None or key > (best["end"], best.get("filed", "")):
            best = u
    return best


def _annual_prior(units: list[dict[str, Any]], latest_end: str) -> dict[str, Any] | None:
    """The full-year value for the fiscal year before `latest_end` (same tag), latest filing of it wins."""
    try:
        want = str(int(latest_end[:4]) - 1)
    except (TypeError, ValueError):
        return None
    best: dict[str, Any] | None = None
    for u in units:
        if u.get("fp") != "FY" or not str(u.get("form", "")).startswith(("10-K", "20-F", "40-F")):
            continue
        try:
            start = date.fromisoformat(u["start"])
            end = date.fromisoformat(u["end"])
        except (KeyError, ValueError, TypeError):
            continue
        if not 340 <= (end - start).days <= 380 or u["end"][:4] != want:
            continue
        if best is None or u.get("filed", "") > best.get("filed", ""):
            best = u
    return best


def filing_url(cik: str, accn: str | None) -> str | None:
    """The EDGAR folder of one filing (index of its documents), the link a rep can open to see the 10-K itself."""
    if not accn:
        return None
    return _archive_url(str(cik).zfill(10), accn, None)


def fiscal_year_end(sub: dict[str, Any] | None) -> dict[str, Any] | None:
    """{"month", "day", "label"} from the submissions record's fiscalYearEnd ("1231" -> December 31), or None."""
    raw = str((sub or {}).get("fiscalYearEnd") or "").strip()
    if not re.fullmatch(r"\d{4}", raw):
        return None
    month, day = int(raw[:2]), int(raw[2:])
    if not 1 <= month <= 12 or not 1 <= day <= 31:
        return None
    return {"month": month, "day": day, "label": f"{_MONTHS[month - 1]} {day}", "month_name": _MONTHS[month - 1]}


def company_facts(cik: str) -> dict[str, Any]:
    """Latest annual revenue and net income from XBRL companyfacts, each with the prior fiscal year for direction.

    Returns {"cik", "entity_name", "revenue": {...}|None, "net_income": {...}|None, "url"} where each metric is
    {"value", "unit", "tag", "fiscal_year", "fiscal_period", "period_start", "period_end", "filed", "form", "accn",
     "filing_url", "prior": {"value", "fiscal_year", "period_end", "filed", "accn"} | None}.
    """
    cik10 = str(cik).zfill(10)
    url = _FACTS_URL.format(cik=cik10)
    data = _get(url, ttl_days=7)
    out: dict[str, Any] = {"cik": cik10, "entity_name": None, "revenue": None, "net_income": None, "url": url}
    if not data:
        return out
    out["entity_name"] = data.get("entityName")
    gaap = (data.get("facts") or {}).get("us-gaap") or {}

    def pick(tags: list[str]) -> dict[str, Any] | None:
        # latest period end across the candidate tags (companies switch tags between years); among tags for that same
        # year the broadest measure wins (a bank's RevenueFromContractWithCustomer is fee income only, its Revenues is
        # total net revenue), so the larger absolute value is taken and the tag is recorded in the result
        best: dict[str, Any] | None = None
        for tag in tags:
            usd = ((gaap.get(tag) or {}).get("units") or {}).get("USD") or []
            hit = _annual_latest(usd)
            if not hit:
                continue
            newer = best is None or hit["end"] > best["period_end"]
            broader = best is not None and hit["end"] == best["period_end"] and abs(hit["val"]) > abs(best["value"])
            if newer or broader:
                prior = _annual_prior(usd, hit["end"])
                best = {"value": hit["val"], "unit": "USD", "tag": tag, "fiscal_year": hit.get("fy"),
                        "fiscal_period": hit.get("fp"), "period_start": hit.get("start"), "period_end": hit.get("end"),
                        "filed": hit.get("filed"), "form": hit.get("form"), "accn": hit.get("accn"),
                        "filing_url": filing_url(cik10, hit.get("accn")),
                        "prior": ({"value": prior["val"], "fiscal_year": prior.get("fy"), "period_end": prior.get("end"),
                                   "filed": prior.get("filed"), "accn": prior.get("accn")} if prior else None)}
        return best

    out["revenue"] = pick(REVENUE_TAGS)
    out["net_income"] = pick(NET_INCOME_TAGS)
    return out


# ---------------------------------------------------------------- full-text search
def _archive_url(cik10: str, adsh: str, filename: str | None) -> str:
    cik_int = str(int(cik10))
    nodash = adsh.replace("-", "")
    return _ARCHIVE_URL.format(cik_int=cik_int, adsh_nodash=nodash, filename=filename or "")


def fulltext(query: str, cik: str, forms: list[str] | None = None, start: str = "2024-01-01",
             end: str | None = None) -> list[dict[str, Any]]:
    """EDGAR full-text search hits for one filer: [{adsh, form, file_date, display_names, url, period_ending}]."""
    forms = forms or ["10-K", "8-K"]
    cik10 = str(cik).zfill(10)
    params = {"q": query, "ciks": cik10, "forms": ",".join(forms), "dateRange": "custom", "startdt": start,
              "enddt": end or date.today().isoformat()}
    data = _get(_EFTS_URL, params, ttl_days=7)
    hits = ((data or {}).get("hits") or {}).get("hits") or []
    out: list[dict[str, Any]] = []
    for h in hits:
        src = h.get("_source") or {}
        _id = str(h.get("_id", ""))
        adsh, _, fname = _id.partition(":")
        adsh = src.get("adsh") or adsh
        out.append({
            "adsh": adsh,
            "form": src.get("form") or src.get("root_forms", [None])[0],
            "file_date": src.get("file_date"),
            "period_ending": src.get("period_ending"),
            "display_names": src.get("display_names") or [],
            "url": _archive_url(cik10, adsh, fname) if adsh else None,
        })
    return out


# ---------------------------------------------------------------- 10-K document
def submissions(cik: str) -> dict[str, Any] | None:
    """EDGAR submissions JSON (addresses, recent filings)."""
    return _get(_SUBMISSIONS_URL.format(cik=str(cik).zfill(10)), ttl_days=7)


def latest_10k(cik: str) -> dict[str, Any] | None:
    """{accession, filed, report_date, primary_document, url} for the most recent 10-K (or 20-F/40-F)."""
    sub = submissions(cik)
    if not sub:
        return None
    rec = (sub.get("filings") or {}).get("recent") or {}
    forms = rec.get("form") or []
    for i, form in enumerate(forms):
        if form in ("10-K", "20-F", "40-F"):
            adsh = rec["accessionNumber"][i]
            doc = rec["primaryDocument"][i]
            return {"accession": adsh, "form": form, "filed": rec["filingDate"][i], "report_date": rec["reportDate"][i],
                    "primary_document": doc, "url": _archive_url(str(cik).zfill(10), adsh, doc)}
    return None


def html_to_text(raw: str) -> str:
    t = re.sub(r"(?is)<(script|style|head)[^>]*>.*?</\1>", " ", raw)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    t = _html.unescape(t)
    return re.sub(r"\s+", " ", t).strip()


_NUM = r"(\d{1,3}(?:,\d{3})+|\d{3,7}|\d+(?:\.\d+)?\s*million)"  # 171,000 | 171000 | 2.1 million (Walmart's associates)
_QUAL = r"(?:approximately|about|roughly|around|over|nearly|more than|a total of|in excess of)?\s*"
_EMP_PATTERNS = [
    re.compile(_QUAL + _NUM + r"\s+(?:full[- ]time\s+|regular\s+|total\s+|global\s+|permanent\s+)?"
               r"(?:employees|team members|associates|colleagues|people worldwide|people globally)", re.IGNORECASE),
    re.compile(r"employ(?:ed|s|ing)\s+" + _QUAL + _NUM + r"\s+(?:people|persons|individuals|employees|associates|full[- ]time)", re.IGNORECASE),
    re.compile(r"(?:headcount|workforce|employee base)\s+(?:of|was|totaled|totalled|numbered)\s+" + _QUAL + _NUM, re.IGNORECASE),
]


def _count_of(s: str) -> int:
    s = s.lower().replace(",", "").strip()
    if s.endswith("million"):
        return round(float(s[: -len("million")].strip()) * 1_000_000)
    return int(s)


def extract_employee_count(text: str) -> tuple[int | None, str]:
    """(count, quote) from 10-K prose. First credible match wins; the quote is the surrounding sentence (<= 60 words)."""
    best: tuple[int, int, str] | None = None  # (position, count, quote)
    for pat in _EMP_PATTERNS:
        for m in pat.finditer(text):
            n = _count_of(m.group(1))
            if n < 10 or n > 5_000_000:
                continue
            # skip tables of numbers (year-ish values or many digits around)
            ctx = text[max(0, m.start() - 20):m.end() + 20]
            if re.search(r"\b(19|20)\d{2}\b", m.group(1)):
                continue
            if sum(ch.isdigit() for ch in ctx) > len(m.group(1)) + 12:
                continue
            if best is None or m.start() < best[0]:
                s = text.rfind(". ", max(0, m.start() - 300), m.start())
                s = s + 2 if s != -1 else max(0, m.start() - 200)
                e = text.find(". ", m.end(), m.end() + 300)
                e = e + 1 if e != -1 else min(len(text), m.end() + 200)
                words = text[s:e].strip().split()
                quote = " ".join(words[:60])
                best = (m.start(), n, quote)
            break  # first match per pattern is enough
    if best is None:
        return None, ""
    return best[1], best[2]


def tenk_text(cik: str) -> tuple[str | None, str | None]:
    """(text, url): the latest 10-K primary document as reduced text (first 600k chars, where Item 1 lives).
    One cache entry shared by every reader of the document, so the second caller never refetches."""
    meta = latest_10k(cik)
    if not meta:
        return None, None
    url = meta["url"]
    # cache the reduced text, not the 5 MB HTML; keep only the first part where Item 1 lives
    text = _get(url, ttl_days=90, transform=lambda raw: html_to_text(raw)[:600_000])
    return (text or None), url


def employee_count_from_10k(cik: str) -> tuple[int | None, str, str | None]:
    """(count, quote, url) from the latest 10-K primary document. Count is None if no sentence matched."""
    text, url = tenk_text(cik)
    if not text:
        return None, "", url
    n, quote = extract_employee_count(text)
    return n, quote, url


_ITEM1 = re.compile(r"\bitem\s*1\s*[.:\-]?\s*business\b", re.IGNORECASE)
_ITEM1_END = re.compile(r"\bitem\s*1a\s*[.:\-]?\s*risk\s+factors\b|\bitem\s*2\s*[.:\-]?\s*properties\b", re.IGNORECASE)


def _is_heading(text: str, m: re.Match[str]) -> bool:
    """A real section heading, not a quoted cross-reference ("see “Item 1A. Risk Factors” above")."""
    before = text[max(0, m.start() - 3):m.start()]
    after = text[m.end():m.end() + 40]
    if re.search(r"[“\"‘']\s*$", before) or re.match(r"^\s*[”\"’']", after):
        return False
    return not re.search(r"\b(above|below|of this report)\b", after, re.IGNORECASE)


def extract_item1(text: str, max_chars: int = 40_000) -> str | None:
    """Item 1 (Business) of a 10-K as plain text, or None. The table of contents and cross-references ("see Item 1.
    Business above") also match the heading, so the section is the first heading whose body runs at least 2,000
    characters before the next Item 1A / Item 2 heading. Long sections are cut at `max_chars`."""
    for m in _ITEM1.finditer(text):
        if not _is_heading(text, m):
            continue
        start = m.end()
        end = min(len(text), start + max_chars)
        for e in _ITEM1_END.finditer(text, start):
            if _is_heading(text, e):
                end = e.start()
                break
        body = text[start:end].strip(" .:-")
        if len(body) >= 2000 and not re.match(r"^\s*\d{1,3}\b", body):  # a TOC entry is followed by a page number
            return body[:max_chars]
    return None


_HQ_RE = re.compile(r"[^.]{0,160}\b(?:headquarter(?:s|ed)?|principal executive offices?|corporate offices? (?:is|are) located)\b[^.]{0,200}\.",
                    re.IGNORECASE)


def hq_mentions(text: str | None, limit: int = 3) -> list[str]:
    """Sentences of a 10-K that say where the company is headquartered (for the HQ review step), at most `limit`."""
    if not text:
        return []
    out: list[str] = []
    for m in _HQ_RE.finditer(text):
        s = " ".join(m.group(0).split())
        if len(s) < 30 or re.search(r"\b(19|20)\d{2}\b.*\b(19|20)\d{2}\b.*\b(19|20)\d{2}\b", s):  # skip tables of years
            continue
        if s not in out:
            out.append(s[:400])
        if len(out) >= limit:
            break
    return out


def business_section(cik: str) -> tuple[str | None, str | None]:
    """(Item 1 text, 10-K url) for a filer; (None, url) when the document has no recognisable Item 1."""
    text, url = tenk_text(cik)
    if not text:
        return None, url
    return extract_item1(text), url
