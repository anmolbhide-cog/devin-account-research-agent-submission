"""Signal researcher: finds dated, quotable triggers for one account and classifies them against the taxonomy.

Sources (and what each costs): Crustdata job_search (0.03 cr/job), person_search (0.03 cr/profile),
social_post_search (0.5 cr/post), web_search (1 cr/query) + web_fetch (1 cr/page), SEC EDGAR full-text (free),
GitHub (free, via ara.adapters.github_api when present). ara.adapters.web / edgar / github_api are imported
lazily; when they are missing the module falls back to Crustdata web_search/web_fetch and a direct EDGAR call.

Pipeline: candidate (quote cut from source text by code) -> quote verification (normalized substring) ->
strict LLM judge (relevance, use case, strength <= class ceiling) -> confidence (reconcile.confidence, code)
-> dedupe -> cap 12 -> store.put_signals. The model never writes a quote or a confidence; it writes rationale.

Inferred: strength (judge rationale, capped by the taxonomy ceiling). Everything else is lifted from sources.

Ranking (ara.signals.ranking): every kept signal carries deal_evidence computed in code from the customer dossiers and
the backtest, and is ordered by strength x confidence x deal_weight (classes the backtest found more often at customers
are up-weighted; "not predictive" classes are not). pick_pair chooses the lead signal per contact. Signals under
SIGNAL_FLOOR are stored for the brief but never lead a draft.
"""
from __future__ import annotations

import html as _html
import inspect
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from ara.adapters.cache import get_cache
from ara.adapters.crustdata import and_, eq, fuzzy, get_crustdata, gte, in_, literal, or_
from ara.config import settings
from ara.facts import reconcile
from ara.facts.store import get_store
from ara.llm import get_llm, wrap_data
from ara.schemas import Account, Contact, Evidence, Signal, now_iso, stable_id
from ara.signals.ranking import SIGNAL_FLOOR, attach_deal_evidence, clears_floor
from ara.signals.ranking import pick_pair as _rank_pick_pair

log = logging.getLogger(__name__)

__all__ = [
    "SIGNAL_FLOOR",
    "TAXONOMY_PATH",
    "Candidate",
    "SignalClass",
    "clears_floor",
    "cut_quote",
    "find_signals",
    "html_to_text",
    "judge_candidates",
    "load_taxonomy",
    "normalize_text",
    "pick_pair",
    "verify_quote",
]

TAXONOMY_PATH = settings.context_dir / "signals" / "taxonomy.yaml"
VALID_SOURCES = {"jobs", "people", "posts", "web_news", "edgar", "github", "transcripts"}
JOB_WINDOW_DAYS = 90
POST_WINDOW_DAYS = 180
NEWS_WINDOW_DAYS = 180
LEADER_WINDOW_DAYS = 180
EDGAR_WINDOW_DAYS = 365
MAX_SIGNALS = 12
MAX_PER_CLASS = 3
MAX_CANDIDATES_PER_CLASS = 6
MAX_NEWS_FETCHES = 8
MAX_TRANSCRIPT_PAGES = 2
JUDGE_BATCH = 8
MAX_QUOTE_WORDS = 60
COMPETITOR_ACTORS = ["Cursor", "Anthropic", "GitHub"]
EDGAR_KEYWORDS = {
    "efficiency_pressure": ["hiring freeze", "reduction in force", "technology expense"],
    "modernization_program": ["modernization", "mainframe"],
}
JUDGE_SYSTEM = (
    "You are a strict triage judge for a sales research agent selling Devin, an autonomous software engineer "
    "(long-running coding sessions that open PRs: migrations, framework upgrades, test generation, vulnerability "
    "remediation, incident triage, large repo estates). You receive candidate signals about ONE target company. "
    "For each candidate decide relevant_to_devin: does this text, read literally, show a current need or timing "
    "trigger for autonomous coding agents at this company? Generic AI talk, marketing, product features for "
    "customers, HR fluff, or vehicle/hardware AI with no software-engineering implication are NOT relevant. "
    "A wrong include wastes the rep's energy; a wrong reject only loses one signal. Be strict. "
    "strength is 1..ceiling for the class: 1 = weak hint, ceiling = unmistakable, dated, specific. "
    "why is at most 25 words and must point at words in the quote. devin_use_case is one short sentence."
)


# ---------------------------------------------------------------------------------------------- taxonomy
@dataclass
class SignalClass:
    key: str
    label: str
    description: str
    ceiling: int
    kind: str  # need | timing
    sources: list[str]
    keywords: list[str]
    query_templates: list[str] = field(default_factory=list)
    devin_use_case: str = ""
    proof_points: list[str] = field(default_factory=list)


def load_taxonomy(path: Path | None = None) -> dict[str, SignalClass]:
    """Load and validate context/signals/taxonomy.yaml. Raises ValueError on a malformed class."""
    p = Path(path or TAXONOMY_PATH)
    raw = yaml.safe_load(p.read_text())
    out: dict[str, SignalClass] = {}
    for c in raw.get("classes", []):
        for req in ("key", "label", "description", "ceiling", "kind", "sources", "keywords"):
            if req not in c:
                raise ValueError(f"taxonomy class {c.get('key', '?')} missing {req}")
        if not 1 <= int(c["ceiling"]) <= 5:
            raise ValueError(f"taxonomy class {c['key']} ceiling out of range")
        if c["kind"] not in ("need", "timing"):
            raise ValueError(f"taxonomy class {c['key']} kind must be need|timing")
        bad = set(c["sources"]) - VALID_SOURCES
        if bad:
            raise ValueError(f"taxonomy class {c['key']} has unknown sources {sorted(bad)}")
        if c["key"] in out:
            raise ValueError(f"duplicate taxonomy key {c['key']}")
        out[c["key"]] = SignalClass(
            key=c["key"], label=c["label"], description=c["description"], ceiling=int(c["ceiling"]), kind=c["kind"],
            sources=list(c["sources"]), keywords=[str(k) for k in c["keywords"]],
            query_templates=list(c.get("query_templates") or []), devin_use_case=c.get("devin_use_case", "") or "",
            proof_points=list(c.get("proof_points") or []),
        )
    if not out:
        raise ValueError("taxonomy has no classes")
    return out


# ---------------------------------------------------------------------------------------------- text helpers
_WS = re.compile(r"\s+")
_TRANS = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " "})


def normalize_text(s: str) -> str:
    """Lowercase, unify curly quotes/dashes, collapse whitespace. Applied symmetrically to quote and source."""
    return _WS.sub(" ", (s or "").translate(_TRANS).lower()).strip()


def verify_quote(quote: str, source_text: str) -> bool:
    q = normalize_text(quote)
    return bool(q) and q in normalize_text(source_text)


def html_to_text(raw: str) -> str:
    if not raw:
        return ""
    if "<" not in raw or ">" not in raw:
        return raw
    s = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", raw)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>|</tr>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = _html.unescape(s)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()


_SENT_END = re.compile(r"(?<=[.!?])\s+|\n+")


def cut_quote(text: str, keyword: str, max_words: int = MAX_QUOTE_WORDS) -> str | None:
    """Return an exact substring of `text` (<= max_words words) around the first match of `keyword`.

    Prefers the containing sentence; if that is too long, takes a word window centred on the keyword.
    Never rewrites characters, so verify_quote(cut_quote(t, k), t) is always True when a match exists.
    """
    if not text or not keyword:
        return None
    m0 = _kw_regex(keyword).search(text)
    if not m0:
        return None
    i, kw = m0.start(), m0.group(0)
    # sentence boundaries around the hit
    start = 0
    for m in _SENT_END.finditer(text, 0, i):
        start = m.end()
    end_m = _SENT_END.search(text, i + len(kw))
    end = end_m.start() if end_m else len(text)
    sent = text[start:end].strip()
    if not sent:
        return None
    toks = list(re.finditer(r"\S+", sent))
    if len(toks) <= max_words:
        return sent
    rel = i - start
    k = next((n for n, t in enumerate(toks) if t.end() > rel), 0)
    before = min(k, 12)
    a = k - before
    b = min(len(toks), a + max_words)
    a = max(0, b - max_words)
    return sent[toks[a].start():toks[b - 1].end()]


def _iso_date(s: str | None) -> str | None:
    if not s:
        return None
    s = str(s)
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%d %b %Y"):
        try:
            return datetime.strptime(s.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _days_ago(n: int) -> str:
    return (date.today() - timedelta(days=n)).isoformat()


def _kw_regex(keyword: str) -> re.Pattern[str]:
    k = re.escape(keyword)
    lead = r"(?<![A-Za-z0-9])" if keyword[:1].isalnum() else ""
    trail = r"(?![A-Za-z0-9])" if keyword[-1:].isalnum() else ""
    return re.compile(lead + k + trail, re.IGNORECASE)


def _contains_keyword(text: str, keywords: list[str]) -> str | None:
    """First keyword present in text as a whole token (so 'Devin' does not match 'Devinder', 'SAS' not 'Kansas')."""
    if not text:
        return None
    for k in keywords:
        if k and _kw_regex(k).search(text):
            return k
    return None


# ---------------------------------------------------------------------------------------------- candidates
@dataclass
class Candidate:
    cls: str
    source: str  # Evidence.source
    tier: int
    url: str
    quote: str
    source_text: str
    published_at: str | None = None
    headline: str = ""  # deterministic one-liner prefix for the claim
    contact_id: str | None = None
    actor_name: str | None = None
    actor_url: str | None = None
    keyword: str | None = None
    quote_verified: bool = False
    # filled by judge
    relevant: bool | None = None
    why: str = ""
    devin_use_case: str = ""
    strength: int = 0

    def verify(self) -> bool:
        self.quote_verified = verify_quote(self.quote, self.source_text)
        return self.quote_verified


class _Ctx:
    """Per-run shared state: account, contact lookup, lazy adapters, fetch caps."""

    def __init__(self, account: Account, contacts: list[Contact], mode: str):
        self.account = account
        self.mode = mode
        self.cd = get_crustdata()
        self.company_id = account.crustdata_company_id
        self.name = account.name or account.domain
        self.contacts_by_url = {_norm_url(c.linkedin_url): c for c in contacts if c.linkedin_url}
        self.contacts_by_name = {c.name.strip().lower(): c for c in contacts if c.name}
        self.news_fetch_budget = MAX_NEWS_FETCHES
        self.transcript_pages: list[tuple[str, str, str | None]] = []  # (url, text, published)
        self.errors: list[str] = []

    def contact_for(self, url: str | None, name: str | None) -> str | None:
        c = self.contacts_by_url.get(_norm_url(url)) if url else None
        if c is None and name:
            c = self.contacts_by_name.get(name.strip().lower())
        return c.id if c else None

    # ---- lazy adapters with Crustdata fallback ----
    def web_search(self, query: str, *, news: bool, after_days: int) -> list[dict]:
        after = _days_ago(after_days)
        try:
            from ara.adapters import web as _web  # type: ignore
            fn = _web.search
            kwargs: dict[str, Any] = {}
            params = inspect.signature(fn).parameters
            if "after" in params:
                kwargs["after"] = after
            if "news" in params:
                kwargs["news"] = news
            elif "sources" in params:
                kwargs["sources"] = ["news" if news else "web"]
            log.info("web.search %r news=%s after=%s", query, news, after)
            res = fn(query, **kwargs)
            return [_as_dict(r) for r in (res or [])]
        except ImportError:
            pass
        except Exception as e:  # noqa: BLE001
            log.warning("web.search failed (%s); falling back to Crustdata", e)
        log.info("crustdata.web_search %r sources=%s", query, "news" if news else "web")
        try:
            out = self.cd.web_search(query, sources=["news" if news else "web"])
        except Exception as e:  # noqa: BLE001
            self.errors.append(f"web_search: {e}")
            return []
        rows = []
        for r in out.get("results", []) if isinstance(out, dict) else []:
            pub = _iso_date((r.get("snippet") or "")[:20]) or _iso_date(r.get("date") or r.get("published_at"))
            rows.append({"url": r.get("url"), "title": r.get("title"), "snippet": r.get("snippet"), "published_at": pub})
        return rows

    def web_fetch(self, urls: list[str]) -> list[dict]:
        urls = [u for u in urls if u]
        if not urls:
            return []
        try:
            from ara.adapters import web as _web  # type: ignore
            fn = _web.fetch
            log.info("web.fetch %d urls", len(urls))
            pages = [_as_dict(p) for p in (fn(urls) or [])]
            return [{"url": p.get("url"), "title": p.get("title"), "content": html_to_text(p.get("content") or p.get("text") or ""),
                     "published_at": _iso_date(p.get("published_at") or p.get("date"))} for p in pages]
        except ImportError:
            pass
        except Exception as e:  # noqa: BLE001
            log.warning("web.fetch failed (%s); falling back to Crustdata", e)
        log.info("crustdata.web_fetch %d urls", len(urls))
        try:
            pages = self.cd.web_fetch(urls)
        except Exception as e:  # noqa: BLE001
            self.errors.append(f"web_fetch: {e}")
            return []
        return [{"url": p.get("url"), "title": p.get("title"), "content": html_to_text(p.get("content") or ""),
                 "published_at": None} for p in pages if isinstance(p, dict) and p.get("content")]


def _as_dict(r: Any) -> dict:
    if isinstance(r, dict):
        return r
    if hasattr(r, "model_dump"):
        return r.model_dump()
    return {k: getattr(r, k) for k in ("url", "title", "snippet", "content", "text", "published_at", "date") if hasattr(r, k)}


def _norm_url(u: str | None) -> str:
    return (u or "").strip().lower().rstrip("/").replace("http://", "https://").replace("www.", "")


# ---------------------------------------------------------------------------------------------- source searchers
def _search_jobs(ctx: _Ctx, sc: SignalClass) -> list[Candidate]:
    if not ctx.company_id:
        return []
    out: list[Candidate] = []
    seen: set[str] = set()
    groups = [sc.keywords[i:i + 5] for i in range(0, len(sc.keywords), 5)][:2]
    for group in groups:
        filt = and_(eq("company.basic_info.company_id", ctx.company_id), gte("metadata.date_added", _days_ago(JOB_WINDOW_DAYS)),
                    or_(*[literal("content.description", k) for k in group]))
        log.info("crustdata.job_search cls=%s keywords=%s", sc.key, group)
        try:
            res = ctx.cd.job_search(filt, fields=["job_details.title", "job_details.url", "content.description", "metadata.date_added"],
                                    limit=10, sorts=[{"field": "metadata.date_added", "order": "desc"}])
        except Exception as e:  # noqa: BLE001
            ctx.errors.append(f"job_search {sc.key}: {e}")
            continue
        for j in res.get("job_listings", []) or []:
            jd, url = j.get("job_details") or {}, (j.get("job_details") or {}).get("url") or ""
            desc = (j.get("content") or {}).get("description") or ""
            if not url or url in seen or not desc:
                continue
            kw = _contains_keyword(desc, group)
            if not kw:
                continue
            quote = cut_quote(desc, kw)
            if not quote:
                continue
            seen.add(url)
            out.append(Candidate(cls=sc.key, source="crustdata.job_search", tier=1, url=url, quote=quote, source_text=desc,
                                 published_at=_iso_date((j.get("metadata") or {}).get("date_added")),
                                 headline=f"Job post '{jd.get('title', '')}' mentions {kw}", keyword=kw))
    return out


_PEOPLE_FIELDS = ["basic_profile.name", "basic_profile.current_title", "basic_profile.headline",
                  "social_handles.professional_network_identifier", "experience.employment_details.current.title",
                  "experience.employment_details.current.start_date", "experience.employment_details.current.seniority_level"]


def _person_rows(res: dict) -> list[dict]:
    rows = []
    for p in res.get("profiles", []) or []:
        bp = p.get("basic_profile") or {}
        cur = ((p.get("experience") or {}).get("employment_details") or {}).get("current") or []
        cur = cur[0] if cur else {}
        url = ((p.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url")
        rows.append({"id": str(p.get("crustdata_person_id") or ""), "name": bp.get("name") or "", "title": bp.get("current_title") or cur.get("title") or "",
                     "headline": bp.get("headline") or "", "url": url or "", "start": _iso_date(cur.get("start_date")),
                     "seniority": cur.get("seniority_level") or ""})
    return rows


def _search_people(ctx: _Ctx, sc: SignalClass) -> list[Candidate]:
    if not ctx.company_id:
        return []
    base = [eq("experience.employment_details.current.company_id", ctx.company_id)]
    if sc.key == "new_leader_champion_role":
        filt = and_(*base, eq("basic_profile.normalized_title.department", "Engineering & Technology"),
                    in_("experience.employment_details.current.seniority_level", ["CXO", "Vice President", "Director"]),
                    gte("experience.employment_details.current.start_date", _days_ago(LEADER_WINDOW_DAYS)))
    else:
        filt = and_(*base, in_("experience.employment_details.current.seniority_level", ["CXO", "Vice President", "Director", "Experienced Manager"]),
                    or_(*[fuzzy("basic_profile.headline", k) for k in sc.keywords[:6]]))
    log.info("crustdata.person_search cls=%s", sc.key)
    try:
        res = ctx.cd.person_search(filt, fields=_PEOPLE_FIELDS, limit=10)
    except Exception as e:  # noqa: BLE001
        ctx.errors.append(f"person_search {sc.key}: {e}")
        return []
    out: list[Candidate] = []
    for r in sorted(_person_rows(res), key=lambda r: r["start"] or "", reverse=True):
        text = f"{r['title']} | {r['headline']}"
        kw = _contains_keyword(text, sc.keywords)
        if not kw or not r["url"]:
            continue
        quote = r["title"] if kw.lower() in r["title"].lower() else cut_quote(r["headline"], kw)
        if not quote:
            continue
        cid = ctx.contact_for(r["url"], r["name"]) or (r["id"] or None)
        started = f" (started {r['start']})" if r["start"] else ""
        out.append(Candidate(cls=sc.key, source="crustdata.person_search", tier=2, url=r["url"], quote=quote, source_text=text,
                             published_at=r["start"], headline=f"{r['name']} is {r['title']}{started}", contact_id=cid,
                             actor_name=r["name"], actor_url=r["url"], keyword=kw))
    return out


_POST_FIELDS = ["share_url", "date_posted", "text", "actor", "engagement"]


def _post_candidates(ctx: _Ctx, sc: SignalClass, posts: list[dict], keywords: list[str], label: str) -> list[Candidate]:
    out = []
    for p in posts:
        text, url = p.get("text") or "", p.get("share_url") or ""
        if not text or not url:
            continue
        kw = _contains_keyword(text, keywords)
        quote = cut_quote(text, kw) if kw else None
        if not quote:
            continue
        actor = p.get("actor") or {}
        aname, aurl = actor.get("name") or "", actor.get("professional_network_url") or ""
        title = actor.get("title") or ""
        out.append(Candidate(cls=sc.key, source="crustdata.social_post_search", tier=1, url=url, quote=quote, source_text=text,
                             published_at=_iso_date(p.get("date_posted")), headline=f"{label}: {aname} ({title}) posted about {kw}",
                             contact_id=ctx.contact_for(aurl, aname), actor_name=aname, actor_url=aurl, keyword=kw))
    return out


def _search_posts(ctx: _Ctx, sc: SignalClass) -> list[Candidate]:
    since = _days_ago(POST_WINDOW_DAYS)
    kws = sc.keywords[:6]
    filt = and_(eq("actor.company_name", ctx.name), gte("date_posted", since), or_(*[literal("text", k) for k in kws]))
    log.info("crustdata.social_post_search cls=%s", sc.key)
    out: list[Candidate] = []
    try:
        res = ctx.cd.social_post_search(filt, fields=_POST_FIELDS, limit=5,
                                        sorts=[{"field": "date_posted", "order": "desc"}])
        out += _post_candidates(ctx, sc, res.get("posts", []) or [], kws, "Employee post")
    except Exception as e:  # noqa: BLE001
        ctx.errors.append(f"social_post_search {sc.key}: {e}")
    if sc.key == "competitor_engagement":
        filt2 = and_(eq("reactors.company", ctx.name), in_("actor.company_name", COMPETITOR_ACTORS), gte("date_posted", since))
        log.info("crustdata.social_post_search cls=%s reactors.company=%s", sc.key, ctx.name)
        try:
            res = ctx.cd.social_post_search(filt2, fields=_POST_FIELDS + ["reactors"], limit=5,
                                            sorts=[{"field": "date_posted", "order": "desc"}])
            for p in res.get("posts", []) or []:
                text, url = p.get("text") or "", p.get("share_url") or ""
                if not text or not url:
                    continue
                reactors = [r.get("reactor") or {} for r in p.get("reactors", []) or []]
                ours = [r for r in reactors if ctx.name.lower() in (r.get("company") or "").lower()]
                if not ours:
                    continue
                actor = (p.get("actor") or {}).get("company_name") or (p.get("actor") or {}).get("name") or "competitor"
                quote = cut_quote(text, text.split()[0]) if text.split() else None
                if not quote:
                    continue
                r0 = ours[0]
                out.append(Candidate(cls=sc.key, source="crustdata.social_post_search", tier=2, url=url, quote=quote, source_text=text,
                                     published_at=_iso_date(p.get("date_posted")),
                                     headline=f"{r0.get('name', '')} ({r0.get('title') or r0.get('headline', '')}) reacted to a {actor} post",
                                     contact_id=ctx.contact_for(r0.get("professional_network_url"), r0.get("name")),
                                     actor_name=r0.get("name"), actor_url=r0.get("professional_network_url"), keyword=actor))
        except Exception as e:  # noqa: BLE001
            ctx.errors.append(f"social_post_search reactors {sc.key}: {e}")
    return out


def _search_news(ctx: _Ctx, sc: SignalClass) -> list[Candidate]:
    out: list[Candidate] = []
    for tpl in sc.query_templates[:1]:
        q = tpl.format(company=ctx.name)
        rows = ctx.web_search(q, news=True, after_days=NEWS_WINDOW_DAYS)
        picks = []
        for r in rows:
            blob = f"{r.get('title') or ''} {r.get('snippet') or ''}"
            if ctx.name.split()[0].lower() not in blob.lower():
                continue
            kw = _contains_keyword(blob, sc.keywords)
            if kw and r.get("url"):
                picks.append((r, kw))
            if len(picks) >= 2:
                break
        if not picks or ctx.news_fetch_budget <= 0:
            continue
        take = picks[:max(0, min(2, ctx.news_fetch_budget))]
        ctx.news_fetch_budget -= len(take)
        pages = {p["url"]: p for p in ctx.web_fetch([r["url"] for r, _ in take]) if p.get("url")}
        for r, kw in take:
            page = pages.get(r["url"]) or next((p for p in pages.values() if _norm_url(p.get("url")) == _norm_url(r["url"])), None)
            if not page or not page.get("content"):
                continue
            text = page["content"]
            kw2 = _contains_keyword(text, sc.keywords) or kw
            quote = cut_quote(text, kw2)
            if not quote:
                continue
            out.append(Candidate(cls=sc.key, source=f"web:{_domain_of(r['url'])}", tier=3, url=r["url"], quote=quote, source_text=text,
                                 published_at=r.get("published_at") or page.get("published_at"),
                                 headline=f"News: {r.get('title') or page.get('title') or r['url']}", keyword=kw2))
    return out


def _domain_of(url: str) -> str:
    m = re.match(r"https?://([^/]+)", url or "")
    return (m.group(1) if m else url or "").replace("www.", "")


# ---- EDGAR (free) ----
_EDGAR_HEADERS = {"User-Agent": "ARA account research (bhideanmol@gmail.com)", "Accept-Encoding": "gzip, deflate"}


def _edgar_fulltext_fallback(cik: str, phrase: str, start: str, end: str) -> list[dict]:
    """Direct efts.sec.gov full-text search, cached. Returns [{adsh, cik, file_date, form, display_name, url}]."""
    import httpx

    cik10 = str(cik).lstrip("0").zfill(10)
    req = {"q": f'"{phrase}"', "ciks": cik10, "dateRange": "custom", "startdt": start, "enddt": end, "forms": "10-K,10-Q,8-K"}

    def fetch() -> Any:
        r = httpx.get("https://efts.sec.gov/LATEST/search-index", params=req, headers=_EDGAR_HEADERS, timeout=30)
        r.raise_for_status()
        return r.json()

    data = get_cache().through("edgar.fulltext", req, fetch, ttl_days=7)
    hits = []
    for h in (data.get("hits") or {}).get("hits", []) or []:
        src = h.get("_source") or {}
        adsh, fname = (h.get("_id") or ":").split(":", 1)
        cik_int = str(int(cik10))
        hits.append({"adsh": adsh, "cik": cik10, "file_date": src.get("file_date"), "form": src.get("form"),
                     "display_name": (src.get("display_names") or [""])[0],
                     "url": f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{adsh.replace('-', '')}/{fname}"})
    return hits


def _edgar_fetch_text(url: str) -> str:
    import httpx

    def fetch() -> Any:
        r = httpx.get(url, headers=_EDGAR_HEADERS, timeout=60, follow_redirects=True)
        r.raise_for_status()
        return {"content": r.text[:4_000_000]}

    data = get_cache().through("edgar.fetch", {"url": url}, fetch, ttl_days=90)
    return html_to_text(data.get("content") or "")


def _resolve_cik(ctx: _Ctx) -> str | None:
    a = ctx.account
    if a.cik:
        return str(a.cik)
    try:
        from ara.adapters import edgar as _edgar  # type: ignore
        for name in ("cik_for_ticker", "ticker_to_cik", "lookup_cik", "resolve_cik"):
            fn = getattr(_edgar, name, None)
            if fn and a.ticker:
                c = fn(a.ticker)
                if c:
                    return str(c)
    except ImportError:
        pass
    except Exception as e:  # noqa: BLE001
        log.warning("edgar cik lookup failed: %s", e)
    if not a.ticker:
        return None
    import httpx

    def fetch() -> Any:
        r = httpx.get("https://www.sec.gov/files/company_tickers.json", headers=_EDGAR_HEADERS, timeout=30)
        r.raise_for_status()
        return r.json()

    try:
        data = get_cache().through("edgar.tickers", {"all": 1}, fetch, ttl_days=30)
    except Exception as e:  # noqa: BLE001
        ctx.errors.append(f"edgar tickers: {e}")
        return None
    for row in (data or {}).values():
        if str(row.get("ticker", "")).upper() == a.ticker.upper():
            return str(row.get("cik_str")).zfill(10)
    return None


def _search_edgar(ctx: _Ctx, sc: SignalClass) -> list[Candidate]:
    a = ctx.account
    if not (a.is_public or a.cik or a.ticker):
        return []
    cik = _resolve_cik(ctx)
    if not cik:
        return []
    phrases = EDGAR_KEYWORDS.get(sc.key) or sc.keywords[:3]
    start, end = _days_ago(EDGAR_WINDOW_DAYS), date.today().isoformat()
    out: list[Candidate] = []
    seen_urls: set[str] = set()
    for phrase in phrases:
        hits: list[dict] = []
        try:
            try:
                from ara.adapters import edgar as _edgar  # type: ignore
                fn = next((getattr(_edgar, n) for n in ("fulltext_search", "full_text_search", "fulltext", "search_fulltext") if hasattr(_edgar, n)), None)
                if fn is None:
                    raise ImportError
                log.info("edgar.fulltext cik=%s phrase=%r", cik, phrase)
                raw = fn(phrase, cik=cik, start=start, end=end) if "cik" in inspect.signature(fn).parameters else fn(phrase, cik, start, end)
                hits = [_as_dict(h) for h in (raw or [])]
            except ImportError:
                log.info("edgar.fulltext(fallback) cik=%s phrase=%r", cik, phrase)
                hits = _edgar_fulltext_fallback(cik, phrase, start, end)
        except Exception as e:  # noqa: BLE001
            ctx.errors.append(f"edgar {phrase}: {e}")
            continue
        for h in hits[:2]:
            url = h.get("url") or h.get("doc_url") or ""
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            try:
                text = _edgar_fetch_text(url)
            except Exception as e:  # noqa: BLE001
                ctx.errors.append(f"edgar fetch {url}: {e}")
                continue
            quote = cut_quote(text, phrase)
            if not quote:
                continue
            out.append(Candidate(cls=sc.key, source=f"sec.{h.get('form') or 'filing'}", tier=1, url=url, quote=quote, source_text=text,
                                 published_at=_iso_date(h.get("file_date")), headline=f"SEC {h.get('form') or 'filing'} mentions '{phrase}'",
                                 keyword=phrase))
    return out


# ---- GitHub (free, adapter owned by module A) ----
def _search_github(ctx: _Ctx, sc: SignalClass) -> list[Candidate]:
    org = ctx.account.github_org
    if not org:
        return []
    try:
        from ara.adapters import github_api as _gh  # type: ignore
    except ImportError:
        return []
    out: list[Candidate] = []
    try:
        fn = getattr(_gh, "recent_pr_titles", None)
        if fn:
            log.info("github.recent_pr_titles org=%s", org)
            for pr in fn(org) or []:
                d = _as_dict(pr) if not isinstance(pr, str) else {"title": pr}
                title, url = d.get("title") or "", d.get("url") or d.get("html_url") or f"https://github.com/{org}"
                kw = _contains_keyword(title, sc.keywords)
                if kw:
                    out.append(Candidate(cls=sc.key, source="github.pr", tier=1, url=url, quote=title, source_text=title,
                                         published_at=_iso_date(d.get("created_at") or d.get("merged_at")),
                                         headline=f"PR '{title}' in {d.get('repo') or org}", keyword=kw))
    except Exception as e:  # noqa: BLE001
        ctx.errors.append(f"github prs: {e}")
    try:
        fn = getattr(_gh, "config_files", None)
        if fn:
            log.info("github.config_files org=%s", org)
            for cf in fn(org) or []:
                d = _as_dict(cf) if not isinstance(cf, str) else {"path": cf}
                path = d.get("path") or d.get("name") or ""
                kw = _contains_keyword(path, sc.keywords)
                if kw:
                    url = d.get("url") or d.get("html_url") or f"https://github.com/{org}"
                    out.append(Candidate(cls=sc.key, source="github.repo", tier=1, url=url, quote=path, source_text=path,
                                         headline=f"Repo config file {path}", keyword=kw))
    except Exception as e:  # noqa: BLE001
        ctx.errors.append(f"github config: {e}")
    return out[:MAX_CANDIDATES_PER_CLASS]


# ---- transcripts (shared fetch, then per-class scan) ----
def _load_transcripts(ctx: _Ctx) -> None:
    year = date.today().year
    rows = ctx.web_search(f"{ctx.name} earnings call transcript {year}", news=False, after_days=NEWS_WINDOW_DAYS)
    first = ctx.name.split()[0].lower()
    ranked: list[tuple[int, str]] = []
    for r in rows:
        u, t = r.get("url") or "", (r.get("title") or "").lower()
        if not u or first not in t or not ("transcript" in t or "earnings call" in t):
            continue
        pri = 0 if "transcript" in t else 1
        if any(h in u for h in ("fool.com", "investing.com", "q4cdn", "shareholder.", "ir.", "investors.")):
            pri -= 2
        ranked.append((pri, u))
    urls = [u for _, u in sorted(ranked, key=lambda x: x[0])][:MAX_TRANSCRIPT_PAGES]
    if not urls:
        log.info("transcripts: no transcript page found for %s", ctx.name)
        return
    for p in ctx.web_fetch(urls):
        if p.get("content") and len(p["content"]) > 2000:
            ctx.transcript_pages.append((p["url"], p["content"], p.get("published_at") or _iso_date(p.get("title") or "")))


def _scan_transcripts(ctx: _Ctx, sc: SignalClass) -> list[Candidate]:
    out: list[Candidate] = []
    for url, text, pub in ctx.transcript_pages:
        n = 0
        for kw in sc.keywords:
            quote = cut_quote(text, kw)
            if not quote or len(quote.split()) < 8:
                continue
            m = re.search(r"/(\d{4})/(\d{2})/(\d{2})/", url)
            published = pub or (f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None)
            out.append(Candidate(cls=sc.key, source=f"transcript:{_domain_of(url)}", tier=1, url=url, quote=quote, source_text=text,
                                 published_at=published, headline=f"Earnings call transcript mentions '{kw}'", keyword=kw))
            n += 1
            if n >= 3:
                break
    return out


SEARCHERS: dict[str, Callable[[_Ctx, SignalClass], list[Candidate]]] = {
    "jobs": _search_jobs, "people": _search_people, "posts": _search_posts, "web_news": _search_news,
    "edgar": _search_edgar, "github": _search_github, "transcripts": _scan_transcripts,
}
WATCH_SOURCES = {"jobs", "people", "posts"}


# ---------------------------------------------------------------------------------------------- judge
class _JudgeItem(BaseModel):
    idx: int = Field(description="candidate index as given")
    relevant_to_devin: bool
    why: str = Field(description="<= 25 words, grounded in the quote")
    devin_use_case: str = ""
    strength: int = Field(ge=1, le=5)


class _JudgeBatch(BaseModel):
    items: list[_JudgeItem]


def judge_candidates(cands: list[Candidate], taxonomy: dict[str, SignalClass], account: Account, *, fast: bool = False) -> list[Candidate]:
    """Strict LLM judge in batches of <= JUDGE_BATCH. Sets relevant/why/devin_use_case/strength (capped at ceiling).
    Candidates the judge rejects or does not return are marked relevant=False."""
    if not cands:
        return cands
    llm = get_llm()
    model = settings.model_fast if fast else settings.model_reason
    effort = "low" if fast else "medium"
    for i in range(0, len(cands), JUDGE_BATCH):
        batch = cands[i:i + JUDGE_BATCH]
        parts = [f"Target company: {account.name or account.domain} ({account.domain}); industries: {', '.join(account.industries) or 'unknown'}.", ""]
        for n, c in enumerate(batch):
            sc = taxonomy[c.cls]
            parts.append(f"Candidate {n}: class={sc.key} ({sc.label}); ceiling={sc.ceiling}; class description: {sc.description}")
            parts.append(f"Source: {c.source} (tier {c.tier}); published: {c.published_at or 'unknown'}; context: {c.headline}")
            parts.append(wrap_data(f"candidate_{n}_quote", c.quote, limit=2000))
            parts.append("")
        parts.append("Return one item per candidate index, in order. Be strict.")
        log.info("llm.judge model=%s batch=%d", model, len(batch))
        try:
            res = llm.structured(_JudgeBatch, "\n".join(parts), JUDGE_SYSTEM, model=model, effort=effort, max_tokens=3000)
        except Exception as e:  # noqa: BLE001
            log.warning("judge failed: %s", e)
            res = None
        got = {it.idx: it for it in (res.items if res else [])}
        for n, c in enumerate(batch):
            it = got.get(n)
            if it is None:
                c.relevant = False
                continue
            c.relevant = bool(it.relevant_to_devin)
            c.why = " ".join(it.why.split()[:25])
            c.devin_use_case = it.devin_use_case.strip()
            c.strength = max(1, min(taxonomy[c.cls].ceiling, int(it.strength)))
    return cands


# ---------------------------------------------------------------------------------------------- assembly
def _to_signal(c: Candidate, sc: SignalClass, account: Account, run_id: str) -> Signal:
    # a person's current title is true as of retrieval; its start date is tenure, not staleness
    observed = now_iso()[:10] if c.source == "crustdata.person_search" else c.published_at
    ev = Evidence(source=c.source, tier=c.tier, url=c.url, quote=c.quote, observed_at=observed,
                  retrieved_at=now_iso(), extractor=f"ara.researchers.signals:{c.cls}:{c.keyword or ''}")
    conf = reconcile.confidence([ev], n_agree=1, n_conflict=0)
    claim = f"{sc.label}: {c.headline}".strip()
    if c.why:
        claim = f"{claim}. {c.why}"
    return Signal(id=stable_id(account.domain, c.cls, c.url, normalize_text(c.quote)[:80]), account_domain=account.domain, cls=c.cls,
                  claim=claim, quote=c.quote, url=c.url, published_at=c.published_at, contact_id=c.contact_id,
                  devin_use_case=c.devin_use_case or sc.devin_use_case or None, proof_point=(sc.proof_points[0] if sc.proof_points else None),
                  strength=c.strength or 1, confidence=conf, evidence=[ev], quote_verified=c.quote_verified)


def _dedupe(cands: list[Candidate]) -> list[Candidate]:
    out: list[Candidate] = []
    seen_urls: set[tuple[str, str]] = set()
    for c in cands:
        key = (c.cls, _norm_url(c.url))
        if key in seen_urls:
            continue
        nq = normalize_text(c.quote)
        if any(o.cls == c.cls and SequenceMatcher(None, nq, normalize_text(o.quote)).ratio() > 0.85 for o in out):
            continue
        seen_urls.add(key)
        out.append(c)
    return out


def _newest_first(c: Candidate) -> str:
    return c.published_at or "0000"


def find_signals(account: Account, contacts: list[Contact], run_id: str, mode: str = "full") -> list[Signal]:
    """Search every taxonomy class across its sources, verify quotes, judge, score, persist, return.

    mode "watch": jobs + people + posts only, Haiku triage. Returns [] (and logs) when nothing survives.
    """
    taxonomy = load_taxonomy()
    ctx = _Ctx(account, contacts, mode)
    cd = ctx.cd
    credits0 = cd.ledger.crustdata_credits
    allowed = WATCH_SOURCES if mode == "watch" else VALID_SOURCES

    tasks: list[tuple[str, SignalClass]] = []
    for sc in taxonomy.values():
        for src in sc.sources:
            if src in allowed and src != "transcripts":
                tasks.append((src, sc))
    transcript_classes = [sc for sc in taxonomy.values() if "transcripts" in sc.sources and "transcripts" in allowed]

    cands: list[Candidate] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(SEARCHERS[src], ctx, sc): (src, sc.key) for src, sc in tasks}
        if transcript_classes:
            futs[pool.submit(_load_transcripts, ctx)] = ("transcripts", "*")
        for f in as_completed(futs):
            src, key = futs[f]
            try:
                r = f.result()
                if isinstance(r, list):
                    cands.extend(r)
            except Exception as e:  # noqa: BLE001
                log.warning("searcher %s/%s failed: %s", src, key, e)
                ctx.errors.append(f"{src}/{key}: {e}")
    for sc in transcript_classes:
        cands.extend(_scan_transcripts(ctx, sc))
    if "jobs" in allowed:  # Sumble job posts (descriptions saved by ara.researchers.sumble; no extra calls here)
        try:
            from ara.researchers.sumble import job_candidates
            cands.extend(job_candidates(account, taxonomy))
        except Exception as e:  # noqa: BLE001
            ctx.errors.append(f"sumble jobs: {e}")

    # verify quotes (code), drop unverified
    verified = [c for c in cands if c.verify()]
    log.info("signals: %d candidates, %d quote-verified", len(cands), len(verified))
    breakdown: dict[str, int] = {}
    for c in verified:
        breakdown[c.source.split(":")[0]] = breakdown.get(c.source.split(":")[0], 0) + 1
    log.info("signals: verified by source %s", breakdown)
    verified = _dedupe(verified)
    # bound judge cost: newest MAX_CANDIDATES_PER_CLASS per (class, source family) so people/posts/filings
    # are not crowded out by a flood of recent job posts
    by_key: dict[tuple[str, str], list[Candidate]] = {}
    for c in sorted(verified, key=_newest_first, reverse=True):
        key = (c.cls, c.source.split(":")[0])
        by_key.setdefault(key, [])
        if len(by_key[key]) < MAX_CANDIDATES_PER_CLASS:
            by_key[key].append(c)
    pool_c = [c for lst in by_key.values() for c in lst]

    judged = judge_candidates(pool_c, taxonomy, account, fast=(mode == "watch"))
    kept = [c for c in judged if c.relevant]
    signals = [_to_signal(c, taxonomy[c.cls], account, run_id) for c in kept]
    # deal context and ordering: strength x confidence x deal_weight (backtest lift), newest first on ties
    signals = attach_deal_evidence(signals, account.industries[0] if account.industries else None)
    final: list[Signal] = []
    per_cls: dict[str, int] = {}
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    for s in signals:
        if s.id in seen_ids or _norm_url(s.url) in seen_urls or per_cls.get(s.cls, 0) >= MAX_PER_CLASS:
            continue
        nq = normalize_text(s.quote)
        if any(SequenceMatcher(None, nq, normalize_text(f.quote)).ratio() > 0.85 for f in final):
            continue
        seen_ids.add(s.id)
        seen_urls.add(_norm_url(s.url))
        per_cls[s.cls] = per_cls.get(s.cls, 0) + 1
        final.append(s)
        if len(final) >= MAX_SIGNALS:
            break
    spent = cd.ledger.crustdata_credits - credits0
    log.info("signals: %d kept of %d judged; crustdata credits this call %.2f; llm usd %.4f; errors %d",
             len(final), len(judged), spent, get_llm().ledger.anthropic_usd, len(ctx.errors))
    for e in ctx.errors:
        log.warning("signals error: %s", e)
    if not final:
        log.info("no current signal found")
        return []
    above = sum(1 for s in final if clears_floor(s))
    log.info("signals: %d of %d clear the draft floor (strength >= %s, confidence >= %s)", above, len(final),
             SIGNAL_FLOOR["strength"], SIGNAL_FLOOR["confidence"])
    get_store().put_signals(run_id, final)
    return final


def pick_pair(signals: list[Signal], contact: Contact | None = None) -> list[Signal]:
    """[lead, other]: the lead signal for this contact plus one of the other kind (need vs timing), never two of the
    same class. Only quote-verified signals above SIGNAL_FLOOR qualify. The lead prefers evidence about the contact,
    then their team, then their persona's classes, then the account's best signal by strength x confidence x deal
    weight (see ara.signals.ranking.pick_pair)."""
    tax = load_taxonomy()
    return _rank_pick_pair(signals, contact, kinds={k: v.kind for k, v in tax.items()})
