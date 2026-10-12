"""One detector per screener signal. Each answers "did this signal fire at these companies between window_start and
window_end", with hits a rep can read and check.

    detect(signal_key, company, window_start, window_end) -> list[Hit]          one company
    detect_many(signal_key, companies, window_start, window_end, ...) -> {domain: [Hit]}   batched (screener)

Hit = {signal, text, date, url, quote|null, person:{name,title,linkedin,started_on}|null, status, meta}
  status: "new_in_window" | "already_present" | "in_window" (posts, headcount)

Definitions (the backtest's, context/signals/HIERARCHY.md, made window-aware):
  new_leader_champion_role  a current role at the company with seniority CXO / Vice President / Director, department
                            Engineering & Technology (Crustdata normalized title), that started inside the window.
  ai_native_mandate         LinkedIn posts by people (not company pages) whose current employer is the company,
                            posted inside the window, containing "AI-first", "coding agents" or "AI-native". A company
                            is a hit with >= MIN_POSTS (2) such posts: one post is one person's opinion. The quote is
                            cut from the post text by code and kept only if verify_quote() finds it verbatim.
  devex_platform_org /      a CXO / VP / Director whose headline or current title contains a taxonomy keyword
  applied_ai_team           ("Platform Engineering", "Developer Experience", ... / "Applied AI", "AI Engineering", ...).
                            Window rule (explicit):
                              - "new_in_window": the person started the role inside the window. Counts for every window.
                              - "already_present": the person holds the role but started before the window. Counts
                                only for 180d and 365d windows (a standing team is a slow signal; in a week or a month
                                it is not news), and is checked only for companies passed in `present_for` (the
                                screener passes companies already matched by another chosen signal; the tracker passes
                                its one company). Present-only matches rank at half weight.
  efficiency_pressure       total headcount change over the window < -3% (the backtest's hiring_freeze_or_cut proxy).
                            90d/180d/365d read Crustdata's indexed 3m/6m/12m growth (company_search, 0.03 cr). 7d/30d
                            use the weekly headcount series (company_enrich, 2 cr) and only for companies whose
                            indexed 1-month growth is already below -3% (a >3% fall inside a week or a month shows up
                            there). Size gate (the watcher's): engineering headcount / 150 (or total / 2,000 when the
                            by-function count is unknown) must be >= 0.5; a 40-person page of a Fortune company is a
                            mismatch, not pressure.

Dates: LinkedIn role start dates have month precision, so a role counts when its start month overlaps the window
(start_date >= first day of the window_start month). Hits carry the month as YYYY-MM-01.

Cost: see ara.screener.catalog. Every paid call goes through Budget.spend_ok(), which refuses a call that could
take the run past max_credits (raises CreditCap); callers record a "capped" status with partial results.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from ara.adapters.crustdata import and_, eq, gte, in_, literal, lte, or_
from ara.researchers.signals import _contains_keyword, _iso_date, cut_quote, verify_quote
from ara.screener import catalog
from ara.screener.universe import Target

log = logging.getLogger(__name__)

__all__ = ["AI_KEYWORDS", "Budget", "CreditCap", "DEVEX_KEYWORDS", "LEADER_SENIORITY", "MIN_POSTS", "POST_KEYWORDS",
           "detect", "detect_many", "month_floor"]

LEADER_SENIORITY = ["CXO", "Vice President", "Director"]
POST_KEYWORDS = ["AI-first", "coding agents", "AI-native"]
DEVEX_KEYWORDS = ["Developer Experience", "Developer Productivity", "Engineering Effectiveness", "Platform Engineering",
                  "Engineering Productivity", "DevEx", "Developer Platform", "Internal Developer Platform"]
AI_KEYWORDS = ["Applied AI", "AI Engineering", "AI Center of Excellence", "AI CoE", "Enterprise AI", "GenAI Engineering",
               "AI Transformation", "AI Platform"]
HEADLINE_KEYWORDS = {"devex_platform_org": DEVEX_KEYWORDS, "applied_ai_team": AI_KEYWORDS}
MIN_POSTS = 2
DECLINE = -3.0  # percent
SIZE_GATE = 0.5
ID_CHUNK = 50
PAGE = 100
MAX_PAGES = 20
PEOPLE_FIELDS = ["crustdata_person_id", "basic_profile.name", "basic_profile.current_title", "basic_profile.headline",
                 "social_handles.professional_network_identifier", "experience.employment_details.current.crustdata_company_id",
                 "experience.employment_details.current.title", "experience.employment_details.current.start_date",
                 "experience.employment_details.current.seniority_level"]
POST_FIELDS = ["share_url", "date_posted", "text", "actor"]
GROWTH_FIELDS = ["crustdata_company_id", "basic_info.name", "basic_info.professional_network_url", "headcount.total",
                 "headcount.growth_percent.1m", "headcount.growth_percent.3m", "headcount.growth_percent.6m",
                 "headcount.growth_percent.12m", "metadata.growth_calculation_date"]
GROWTH_KEY = {30: "1m", 90: "3m", 180: "6m", 365: "12m"}
CO = "experience.employment_details.current."
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December"]

Hit = dict[str, Any]


class CreditCap(RuntimeError):
    """A paid call would take the run past its max_credits."""


@dataclass
class Budget:
    """Credits a run may still spend, read from the Crustdata client's ledger (X-Credits-Used headers)."""
    cd: Any
    max_credits: float = float("inf")
    start: float = field(default=0.0)
    capped: bool = False

    def __post_init__(self) -> None:
        self.start = float(self.cd.ledger.crustdata_credits)

    @property
    def spent(self) -> float:
        return float(self.cd.ledger.crustdata_credits) - self.start

    def spend_ok(self, worst_case: float) -> None:
        if self.spent + worst_case > self.max_credits + 1e-9:
            self.capped = True
            raise CreditCap(f"spent {self.spent:.2f}, next call up to {worst_case:.2f}, cap {self.max_credits:.2f}")


# ------------------------------------------------------------------------------------------- helpers
def month_floor(d: date) -> date:
    return d.replace(day=1)


def _month_name(iso: str | None) -> str:
    try:
        d = date.fromisoformat(str(iso)[:10])
        return f"{MONTHS[d.month - 1]} {d.year}"
    except (TypeError, ValueError):
        return "an unknown month"


def _person(p: dict[str, Any], cur: dict[str, Any]) -> dict[str, Any]:
    bp = p.get("basic_profile") or {}
    url = ((p.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url")
    return {"name": bp.get("name") or "", "title": cur.get("title") or bp.get("current_title") or "",
            "linkedin": url or None, "started_on": _iso_date(cur.get("start_date")),
            "seniority": cur.get("seniority_level") or None, "headline": bp.get("headline") or ""}


def _current_entries(p: dict[str, Any]) -> list[dict[str, Any]]:
    return ((p.get("experience") or {}).get("employment_details") or {}).get("current") or []


def _people_pages(cd: Any, budget: Budget, filt: dict, limit: int = PAGE, max_pages: int = MAX_PAGES) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cursor = None
    for _ in range(max_pages):
        budget.spend_ok(limit * catalog.PERSON_ROW)
        res = cd.person_search(filt, fields=PEOPLE_FIELDS, limit=limit, cursor=cursor)
        out += res.get("profiles") or []
        cursor = res.get("next_cursor")
        if not cursor or not res.get("profiles"):
            break
    return out


def _chunks(targets: list[Target], n: int = ID_CHUNK) -> list[list[Target]]:
    with_id = [t for t in targets if t.company_id]
    return [with_id[i:i + n] for i in range(0, len(with_id), n)]


def _window_filter(start: date, end: date) -> dict:
    return and_(gte(CO + "start_date", month_floor(start).isoformat()), lte(CO + "start_date", end.isoformat()))


def _in_window(started: str | None, start: date, end: date) -> bool:
    if not started:
        return False
    return month_floor(start).isoformat() <= started[:10] <= end.isoformat()


def _match_rows(profiles: list[dict[str, Any]], by_id: dict[int, Target], accept: Callable[[dict, dict], bool]) -> dict[str, list[tuple[dict, dict]]]:
    """(profile, current entry) pairs per domain, one per person per company, for entries `accept` allows."""
    out: dict[str, list[tuple[dict, dict]]] = {}
    seen: set[tuple[str, str]] = set()
    for p in profiles:
        for cur in _current_entries(p):
            try:
                cid = int(cur.get("crustdata_company_id") or 0)
            except (TypeError, ValueError):
                continue
            t = by_id.get(cid)
            if not t or not accept(p, cur):
                continue
            pid = str(p.get("crustdata_person_id") or (p.get("basic_profile") or {}).get("name"))
            if (t.domain, pid) in seen:
                continue
            seen.add((t.domain, pid))
            out.setdefault(t.domain, []).append((p, cur))
    return out


# ------------------------------------------------------------------------------------------- detectors
def _new_leader(targets: list[Target], start: date, end: date, cd: Any, budget: Budget, **_: Any) -> dict[str, list[Hit]]:
    out: dict[str, list[Hit]] = {}
    for chunk in _chunks(targets):
        by_id = {int(t.company_id): t for t in chunk if t.company_id}
        filt = and_(in_(CO + "company_id", list(by_id)), eq("basic_profile.normalized_title.department", "Engineering & Technology"),
                    in_(CO + "seniority_level", LEADER_SENIORITY), _window_filter(start, end))
        log.info("crustdata.person_search new leaders, %d companies", len(by_id))
        rows = _people_pages(cd, budget, filt)
        accept = lambda p, cur: (cur.get("seniority_level") in LEADER_SENIORITY  # noqa: E731
                                 and _in_window(_iso_date(cur.get("start_date")), start, end))
        for dom, pairs in _match_rows(rows, by_id, accept).items():
            hits = []
            for p, cur in pairs:
                person = _person(p, cur)
                hits.append({"signal": "new_leader_champion_role",
                             "text": f"{person['name']} started as {person['title']} in {_month_name(person['started_on'])}.",
                             "date": person["started_on"], "url": person["linkedin"], "quote": None, "person": person,
                             "status": "new_in_window",
                             "meta": {"department": ((p.get("basic_profile") or {}).get("normalized_title") or {}).get("department")
                                      or "Engineering & Technology"}})
            out[dom] = sorted(hits, key=lambda h: h["date"] or "", reverse=True)
    return out


def _headline_kw(person: dict[str, Any], kws: list[str]) -> str | None:
    return _contains_keyword(f"{person['title']} | {person['headline']}", kws)


def _team_leader(signal: str):
    kws = HEADLINE_KEYWORDS[signal]
    what = "a platform / developer experience" if signal == "devex_platform_org" else "an applied AI"

    def kw_filter() -> dict:
        return or_(*[literal("basic_profile.headline", k) for k in kws], *[literal(CO + "title", k) for k in kws])

    def hit(p: dict, cur: dict, status: str) -> Hit | None:
        person = _person(p, cur)
        kw = _headline_kw(person, kws)
        if not kw:
            return None
        quote = person["title"] if kw.lower() in person["title"].lower() else cut_quote(person["headline"], kw)
        src = f"{person['title']} | {person['headline']}"
        if quote and not verify_quote(quote, src):
            quote = None
        when = _month_name(person["started_on"])
        text = (f"{person['name']} started as {person['title']} in {when}, {what} leader role."
                if status == "new_in_window" else
                f"{person['name']} leads {what} team as {person['title']} (in the role since {when}).")
        return {"signal": signal, "text": text, "date": person["started_on"], "url": person["linkedin"], "quote": quote,
                "person": person, "status": status, "meta": {"keyword": kw}}

    def run(targets: list[Target], start: date, end: date, cd: Any, budget: Budget,
            present_for: set[str] | None = None, skip_new: bool = False, **_: Any) -> dict[str, list[Hit]]:
        out: dict[str, list[Hit]] = {}
        for chunk in ([] if skip_new else _chunks(targets)):
            by_id = {int(t.company_id): t for t in chunk if t.company_id}
            filt = and_(in_(CO + "company_id", list(by_id)), in_(CO + "seniority_level", LEADER_SENIORITY), kw_filter(),
                        _window_filter(start, end))
            log.info("crustdata.person_search %s new in window, %d companies", signal, len(by_id))
            rows = _people_pages(cd, budget, filt)
            accept = lambda p, cur: (cur.get("seniority_level") in LEADER_SENIORITY  # noqa: E731
                                     and _in_window(_iso_date(cur.get("start_date")), start, end))
            for dom, pairs in _match_rows(rows, by_id, accept).items():
                hs = [h for h in (hit(p, c, "new_in_window") for p, c in pairs) if h]
                if hs:
                    out[dom] = hs
        days = (end - start).days
        if days >= 180 and present_for:
            for t in targets:
                if t.domain not in present_for or out.get(t.domain) or not t.company_id:
                    continue
                filt = and_(eq(CO + "company_id", int(t.company_id)), in_(CO + "seniority_level", LEADER_SENIORITY), kw_filter())
                log.info("crustdata.person_search %s already present at %s", signal, t.domain)
                budget.spend_ok(3 * catalog.PERSON_ROW)
                res = cd.person_search(filt, fields=PEOPLE_FIELDS, limit=3)
                pairs = _match_rows(res.get("profiles") or [], {int(t.company_id): t},
                                    lambda p, cur: cur.get("seniority_level") in LEADER_SENIORITY).get(t.domain, [])
                hs = []
                for p, c in pairs:
                    started = _iso_date(c.get("start_date"))
                    status = "new_in_window" if _in_window(started, start, end) else "already_present"
                    h = hit(p, c, status)
                    if h:
                        h["meta"]["total_present"] = res.get("total_count")
                        hs.append(h)
                if hs:
                    out[t.domain] = hs
        for dom in out:
            out[dom].sort(key=lambda h: (h["status"] == "new_in_window", h["date"] or ""), reverse=True)
        return out

    return run


def _post_filter(t: Target, start: date, end: date) -> dict:
    return and_(eq("actor.company_name", t.cd_name or t.name), eq("actor.actor_type", "person"),
                gte("date_posted", start.isoformat()), lte("date_posted", end.isoformat()),
                or_(*[literal("text", k) for k in POST_KEYWORDS]))


def post_hits(posts: list[dict[str, Any]], count: int | None) -> list[Hit]:
    """Hits from fetched posts; the quote is cut from the post text and kept only when verify_quote() holds."""
    hits = []
    for p in posts:
        text, url = p.get("text") or "", p.get("share_url") or ""
        kw = _contains_keyword(text, POST_KEYWORDS)
        if not kw or not url:
            continue
        quote = cut_quote(text, kw)
        if not quote or not verify_quote(quote, text):
            continue
        a = p.get("actor") or {}
        who = a.get("name") or "An employee"
        title = a.get("title") or a.get("headline") or ""
        hits.append({"signal": "ai_native_mandate",
                     "text": f"{who}{f' ({title})' if title else ''} posted about {kw}.",
                     "date": _iso_date(p.get("date_posted")), "url": url, "quote": quote,
                     "person": {"name": who, "title": title, "linkedin": a.get("professional_network_url"), "started_on": None},
                     "status": "in_window", "meta": {"keyword": kw, "posts_in_window": count, "actor_type": a.get("actor_type"),
                                                     "headline": a.get("headline") or ""}})
    return hits


def _ai_native(targets: list[Target], start: date, end: date, cd: Any, budget: Budget, quote_posts: int = 1,
               min_posts: int = MIN_POSTS, progress: Callable[[int], None] | None = None, **_: Any) -> dict[str, list[Hit]]:
    counts: dict[str, int] = {}
    for t in targets:
        if not (t.cd_name or t.name):
            continue
        log.info("crustdata.social_post_search count %s", t.domain)
        try:
            res = cd.social_post_search(_post_filter(t, start, end), fields=["share_url"], limit=0)  # free
            counts[t.domain] = int(res.get("total_count") or 0)
        except Exception as e:  # noqa: BLE001
            log.warning("post count %s failed: %s", t.domain, e)
        if progress:
            progress(1)
    out: dict[str, list[Hit]] = {}
    by_dom = {t.domain: t for t in targets}
    order = sorted((d for d, n in counts.items() if n >= min_posts), key=lambda d: -counts[d])
    capped = None
    for dom in order:
        t, n = by_dom[dom], counts[dom]
        hits: list[Hit] = []
        if quote_posts > 0 and capped is None:
            try:
                budget.spend_ok(quote_posts * catalog.POST_ROW)
                log.info("crustdata.social_post_search quote %s", dom)
                res = cd.social_post_search(_post_filter(t, start, end), fields=POST_FIELDS, limit=quote_posts,
                                            sorts=[{"field": "date_posted", "order": "desc"}])
                hits = post_hits(res.get("posts") or [], n)
            except CreditCap as e:
                capped = e
        if not hits:  # count only: still a hit, no quote shown
            hits = [{"signal": "ai_native_mandate", "text": f"{n} employee LinkedIn posts mention AI-first, AI-native or coding agents.",
                     "date": None, "url": None, "quote": None, "person": None, "status": "in_window",
                     "meta": {"posts_in_window": n}}]
        for h in hits:
            h["meta"]["posts_in_window"] = n
        out[dom] = hits
    if capped is not None:
        raise PartialResult(out, capped)
    return out


class PartialResult(CreditCap):
    """CreditCap carrying the hits computed before the cap."""

    def __init__(self, hits: dict[str, list[Hit]], cause: Exception):
        super().__init__(str(cause))
        self.hits = hits


def _size_factor(t: Target, total: float | None) -> float:
    from ara.watcher import scoring
    eng = _watcher_eng().get(t.domain)
    return scoring.size_factor({"eng_now": eng, "now": total})


_ENG: dict[str, int] | None = None


def _watcher_eng() -> dict[str, int]:
    global _ENG
    if _ENG is None:
        try:
            from ara.watcher.store import load_latest
            _ENG = {c["domain"]: (c.get("headcount") or {}).get("eng_now") for c in (load_latest() or {}).get("companies") or []
                    if (c.get("headcount") or {}).get("eng_now") is not None}
        except Exception:  # noqa: BLE001
            _ENG = {}
    return _ENG


def _efficiency(targets: list[Target], start: date, end: date, cd: Any, budget: Budget, **_: Any) -> dict[str, list[Hit]]:
    from ara.watcher.pipeline import _series_change
    days = (end - start).days
    out: dict[str, list[Hit]] = {}
    rows: dict[str, dict[str, Any]] = {}
    for chunk in _chunks(targets):
        by_id = {int(t.company_id): t for t in chunk if t.company_id}
        budget.spend_ok(len(by_id) * catalog.COMPANY_ROW)
        log.info("crustdata.company_search growth, %d companies", len(by_id))
        res = cd.company_search(in_("crustdata_company_id", list(by_id)), fields=GROWTH_FIELDS, limit=len(by_id))
        for r in res.get("companies") or []:
            try:
                t = by_id.get(int(r.get("crustdata_company_id") or 0))
            except (TypeError, ValueError):
                t = None
            if t:
                rows[t.domain] = r
    by_dom = {t.domain: t for t in targets}
    for dom, r in rows.items():
        t = by_dom[dom]
        hc = r.get("headcount") or {}
        gp = hc.get("growth_percent") or {}
        total = hc.get("total")
        as_of = _iso_date((r.get("metadata") or {}).get("growth_calculation_date"))
        url = (r.get("basic_info") or {}).get("professional_network_url") or t.linkedin_url
        f = _size_factor(t, total)
        if f < SIZE_GATE:
            continue
        pct, then, now, a, b = None, None, total, None, as_of
        if days in (90, 180, 365):
            pct = gp.get(GROWTH_KEY[days])
            label = {90: "3 months", 180: "6 months", 365: "12 months"}[days]
        else:
            g1 = gp.get("1m")
            if g1 is None or g1 >= DECLINE:
                continue
            budget.spend_ok(catalog.ENRICH)
            log.info("crustdata.company_enrich weekly series %s", dom)
            data = cd.company_enrich(int(t.company_id), fields=["headcount.timeseries"]) or {}
            ch = _series_change((data.get("headcount") or {}).get("timeseries") or [], days)
            if not ch:
                continue
            then, now, pct, a, b = ch
            label = f"{days} days"
        if pct is None or pct >= DECLINE:
            continue
        span = f" ({a} to {b})" if a and b else ""
        hc_txt = f" to {int(now):,}" if now else ""
        out[dom] = [{"signal": "efficiency_pressure",
                     "text": f"Total headcount fell {abs(float(pct)):.1f}% over the last {label}{hc_txt}{span}.",
                     "date": b or as_of, "url": url, "quote": None, "person": None, "status": "in_window",
                     "meta": {"pct": round(float(pct), 2), "headcount": now, "headcount_then": then, "size_factor": round(f, 2),
                              "source": "crustdata headcount " + ("timeseries (weekly)" if days < 90 else f"growth_percent.{GROWTH_KEY[days]}")}}]
    return out


DETECTORS: dict[str, Callable[..., dict[str, list[Hit]]]] = {
    "new_leader_champion_role": _new_leader,
    "ai_native_mandate": _ai_native,
    "devex_platform_org": _team_leader("devex_platform_org"),
    "applied_ai_team": _team_leader("applied_ai_team"),
    "efficiency_pressure": _efficiency,
}


def detect_many(signal_key: str, companies: list[Target], window_start: date, window_end: date, *, cd: Any = None,
                budget: Budget | None = None, **opts: Any) -> dict[str, list[Hit]]:
    """Run one detector over many companies. Raises CreditCap (or PartialResult with partial hits) at the cap."""
    if signal_key not in DETECTORS:
        raise ValueError(f"unknown signal {signal_key}; one of {list(DETECTORS)}")
    from ara.adapters.crustdata import get_crustdata
    cd = cd or get_crustdata()
    budget = budget or Budget(cd)
    return DETECTORS[signal_key](companies, window_start, window_end, cd, budget, **opts)


def detect(signal_key: str, company: Target | str, window_start: date | str, window_end: date | str | None = None,
           *, cd: Any = None, budget: Budget | None = None, **opts: Any) -> list[Hit]:
    """One company. `company` is a Target or a domain (resolved through the free company_identify)."""
    from ara.screener.universe import resolve_domain
    t = company if isinstance(company, Target) else resolve_domain(company, cd=cd)
    ws = date.fromisoformat(str(window_start)[:10]) if not isinstance(window_start, date) else window_start
    we = (date.today() if window_end is None else
          (date.fromisoformat(str(window_end)[:10]) if not isinstance(window_end, date) else window_end))
    opts.setdefault("present_for", {t.domain})
    try:
        return detect_many(signal_key, [t], ws, we, cd=cd, budget=budget, **opts).get(t.domain, [])
    except PartialResult as e:
        return e.hits.get(t.domain, [])


def window_bounds(window: str, end: date | None = None) -> tuple[date, date]:
    end = end or date.today()
    return end - timedelta(days=catalog.window_days(window)), end
