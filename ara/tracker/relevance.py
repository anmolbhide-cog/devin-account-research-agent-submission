"""Which updates about a tracked company are relevant enough to show a rep. Rules in code; the plain-English twin
is context/tracker/RELEVANCE.md (keep the two in step; RULES_VERSION names the pair).

Input: candidate updates (ara.tracker.updates), each {signal, label, kind, title, detail, date, source{kind,url,quote},
people[], meta{}} where kind is leader | post | headcount | news | filing | job.
Output: (shown, suppressed). shown items gain relevance{score, reasons[]} and `new`; suppressed items are
{title, reason} so a rep can see what was filtered and why.

Score = base + boosts (0-100, capped):
  base        the five backtested signals, in their backtested form (leader / employee post / headcount):
              30 x catalog.signal_weight() (the hierarchy lift, shrunk when support is thin): new leader 44,
              AI-first 42, efficiency 40, platform/devex 38, applied AI 36.
              Anything else (other taxonomy classes, and job posts / news / filings for the five classes):
              6 x the class ceiling (ceiling 5 -> 30, 4 -> 24, 3 -> 18).
  seniority   C-level +20, VP / head of +12, Director +5 (people-based updates)
  function    engineering, AI or platform words in the person's title +8
  recency     +10 x (1 - age / window days); headcount age counts from 45 days after its date (series lag)
  quote       verified verbatim quote from a first-party source (employee post, SEC filing) +10; company job
              post +5 (boilerplate-heavy); tier-1 news outlet +6; other news +2
  corroborate another candidate of the same signal from a different source or person +10
  magnitude   efficiency: headcount down >= 10% +10, >= 5% +5; AI-first: >= 3 distinct employees posting +10
Suppressed (never shown, listed with the reason):
  outside the window (or undated text; leaders get 31 days of slack for month-precise start dates, headcount
  45 days for the series lag) | job post for a non-engineering role (the title must name an engineering, data,
  AI, platform or IT role) | more than one job post per signal (the rest count under the top one) | no verbatim quote, or the quote is not on the page (text sources) |
  not engineering-related (a sales or finance VP) | below Director for a leader signal | already in the role before
  the window (not new) | duplicate of an update already shown (same person or same URL) | generic marketing post
  (a company page, a webinar or hiring blast) | a denial ("no layoffs planned") | a single individual contributor's
  post for the AI-first signal, unless several employees post or the author is a leader | score below THRESHOLD.
Models may write prose titles only; never scores. (Titles here are templates.)
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from ara.screener import catalog

__all__ = ["RULES_VERSION", "THRESHOLD", "evaluate", "seniority_of"]

RULES_VERSION = "2026-10-10.1"
THRESHOLD = 50
LEADER_SIGNALS = {"new_leader_champion_role", "devex_platform_org", "applied_ai_team"}
TEXT_KINDS = {"post", "news", "filing", "job"}
FIRST_PARTY = {"post", "job", "filing"}
TIER1_NEWS = ("reuters.com", "bloomberg.com", "wsj.com", "ft.com", "cnbc.com", "nytimes.com", "apnews.com",
              "businesswire.com", "prnewswire.com", "globenewswire.com", "techcrunch.com", "theinformation.com",
              "axios.com", "fortune.com", "forbes.com", "barrons.com", "marketwatch.com", "geekwire.com", "sec.gov")
SENIORITY_PTS = {"CXO": 20, "Vice President": 12, "Director": 5}
# Allowed slack past the window start: leader start dates are month-precise (a role that started in the window's
# first month is dated the 1st); Crustdata's weekly headcount series lags by up to ~6 weeks, so a change measured on
# the latest available week is dated that week.
LAG_DAYS = {"leader": 31, "headcount": 45}
# Kinds that match the backtested definition of the five signals and get the lift-based base. Other evidence for
# the same class (job posts, news, filings) gets the taxonomy ceiling base, like any other class.
BACKTESTED_KIND = {"new_leader_champion_role": "leader", "devex_platform_org": "leader", "applied_ai_team": "leader",
                   "ai_native_mandate": "post", "efficiency_pressure": "headcount"}
ENG_WORDS = re.compile(r"\b(engineer\w*|software|technolog\w*|technical|platform\w*|developer\w*|devops|sre|reliability|"
                       r"infrastructure|architect\w*|cloud|data|ai|a\.i\.|artificial intelligence|machine learning|ml|"
                       r"genai|it|information|digital|security|cyber\w*|cto|cio|cdo|caio|product development|r&d|"
                       r"automation|quality|systems?)\b", re.I)
NON_ENG_WORDS = re.compile(r"\b(sales|marketing|finance|financial|accounting|legal|counsel|hr|human resources|people|"
                           r"talent|recruit\w*|supply chain|procurement|merchandising|communications|brand|retail|"
                           r"store|real estate|tax|treasury|investor relations|customer success|partner\w*|"
                           r"business operations|analyst|commercial|go-to-market|gtm)\b", re.I)
MARKETING = re.compile(r"(register (now|here|today)|webinar|join us (at|for|on)|sign up|link in (bio|comments)|"
                       r"#hiring|we'?re hiring|download (the|our) (report|guide|ebook)|learn more at|save the date|"
                       r"limited seats|book a demo)", re.I)


def seniority_of(title: str | None, crustdata_level: str | None = None) -> str | None:
    """CXO | Vice President | Director | None (below Director). Title words win over a missing level."""
    t = (title or "").lower()
    if re.search(r"\b(chief|cto|cio|cdo|caio|ciso|cxo|ceo|coo|cfo|president)\b", t) and "vice president" not in t:
        return "CXO"
    if re.search(r"\b(vice president|vp|svp|evp|avp|head of)\b", t):
        return "Vice President"
    if re.search(r"\bdirector\b", t):
        return "Director"
    if crustdata_level in SENIORITY_PTS:
        return crustdata_level
    return None


def _age(d: str | None, end: date) -> int | None:
    try:
        return (end - date.fromisoformat(str(d)[:10])).days
    except (TypeError, ValueError):
        return None


def _base(signal: str, kind: str | None = None) -> float:
    if signal in catalog.SIGNALS and (kind is None or BACKTESTED_KIND.get(signal) == kind):
        return 30 * catalog.signal_weight(signal)
    try:
        from ara.researchers.signals import load_taxonomy
        return 6.0 * load_taxonomy()[signal].ceiling
    except Exception:  # noqa: BLE001
        return 18.0


def _host(url: str | None) -> str:
    from ara.adapters.web import domain_of
    return domain_of(url or "")


def _person_key(c: dict[str, Any]) -> str | None:
    for p in c.get("people") or []:
        if p.get("linkedin") or p.get("name"):
            return (p.get("linkedin") or p.get("name") or "").lower().rstrip("/")
    return None


def _suppress_reason(c: dict[str, Any], start: date, end: date, window_days: int) -> str | None:
    kind, signal, meta = c.get("kind"), c.get("signal"), c.get("meta") or {}
    src = c.get("source") or {}
    a = _age(c.get("date"), end)
    if a is None:
        if kind in TEXT_KINDS and not (kind == "post" and meta.get("count_only")):
            return "undated, so it cannot be placed inside the window"
    elif a < 0 or a > window_days + LAG_DAYS.get(kind, 0):
        return f"outside the {window_days}-day window (dated {c.get('date')})"
    if kind in TEXT_KINDS:
        if meta.get("count_only"):
            pass
        elif not src.get("quote"):
            return "no verbatim quote from the source"
        elif meta.get("quote_verified") is False:
            return "quote not found verbatim on the source page"
    if meta.get("denial"):
        return "a denial, not evidence (for example 'no layoffs planned')"
    if kind == "leader":
        person = (c.get("people") or [{}])[0]
        title = f"{person.get('title') or ''}"
        if meta.get("status") == "already_present":
            return "in the role before this window started; not new"
        if seniority_of(title, person.get("seniority")) is None:
            return "below Director; leader signals need a Director, VP or C-level"
        if NON_ENG_WORDS.search(title) and not ENG_WORDS.search(title):
            return "not an engineering role (for example a sales or finance leader)"
    if kind == "job":
        jt = meta.get("job_title") or ""
        if not ENG_WORDS.search(jt) or (NON_ENG_WORDS.search(jt) and not re.search(r"engineer|developer|software", jt, re.I)):
            return "job post for a non-engineering role"
    if kind == "post":
        text = f"{src.get('quote') or ''} {meta.get('text') or ''}"
        if meta.get("actor_type") == "company" or MARKETING.search(text):
            return "generic marketing post (a company page, an event or a hiring blast)"
        if signal == "ai_native_mandate" and not meta.get("count_only"):
            authors = int(meta.get("distinct_authors") or 1)
            person = (c.get("people") or [{}])[0]
            leader = seniority_of(person.get("title")) is not None
            if authors < 2 and int(meta.get("posts_in_window") or 1) < 3 and not leader:
                return "a single individual contributor's post; needs several employees posting or a leader"
    return None


def _score(c: dict[str, Any], all_cands: list[dict[str, Any]], end: date, window_days: int) -> tuple[float, list[str]]:
    kind, signal, meta, src = c.get("kind"), c.get("signal"), c.get("meta") or {}, c.get("source") or {}
    base = _base(signal, kind)
    reasons = [f"base {base:.0f}: {c.get('label') or signal}"]
    score = base
    person = (c.get("people") or [{}])[0] if c.get("people") else {}
    if person:
        lvl = seniority_of(person.get("title"), person.get("seniority"))
        if lvl:
            score += SENIORITY_PTS[lvl]
            reasons.append(f"+{SENIORITY_PTS[lvl]} seniority ({lvl})")
        if ENG_WORDS.search(person.get("title") or ""):
            score += 8
            reasons.append("+8 engineering / AI / platform role")
    a = _age(c.get("date"), end)
    if a is not None and a >= 0:
        if kind == "headcount":  # the latest week of a lagged series is as fresh as headcount data gets
            a = max(0, a - LAG_DAYS["headcount"])
        r = 10 * max(0.0, 1 - a / max(1, window_days))
        if r >= 0.5:
            score += r
            reasons.append(f"+{r:.0f} recency ({a} days ago)")
    if src.get("quote") and meta.get("quote_verified") is not False:
        if kind == "job":  # first-party, but job descriptions are boilerplate-heavy
            score += 5
            reasons.append("+5 verified quote, company job post")
        elif kind in FIRST_PARTY:
            score += 10
            reasons.append("+10 verified quote, first-party source")
        elif kind == "news":
            host = _host(src.get("url"))
            if any(host == d or host.endswith("." + d) for d in TIER1_NEWS):
                score += 6
                reasons.append(f"+6 verified quote, tier-1 outlet ({host})")
            else:
                score += 2
                reasons.append("+2 verified quote, other outlet")
    me_src, me_person = (src.get("url") or ""), _person_key(c)
    def other_source(o: dict[str, Any]) -> bool:
        o_src, o_person = ((o.get("source") or {}).get("url") or ""), _person_key(o)
        if me_person and o_person:
            return o_person != me_person
        return o_src != me_src

    if any(o is not c and o.get("signal") == signal and not o.get("_suppressed") and other_source(o) for o in all_cands):
        score += 10
        reasons.append("+10 corroborated by a second source or person")
    if signal == "efficiency_pressure" and kind == "headcount":
        pct = abs(float(meta.get("pct") or 0))
        if pct >= 10:
            score += 10
            reasons.append(f"+10 headcount down {pct:.1f}%")
        elif pct >= 5:
            score += 5
            reasons.append(f"+5 headcount down {pct:.1f}%")
    if signal == "ai_native_mandate" and int(meta.get("distinct_authors") or 0) >= 3:
        score += 10
        reasons.append(f"+10 {meta['distinct_authors']} different employees posting")
    return min(100.0, score), reasons


def evaluate(cands: list[dict[str, Any]], start: date, end: date, previous_ids: set[str] | None = None,
             threshold: int = THRESHOLD) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Score and filter candidates. Returns (shown sorted by score, suppressed [{title, reason, signal}])."""
    previous_ids = previous_ids or set()
    window_days = (end - start).days
    suppressed: list[dict[str, Any]] = []
    for c in cands:
        reason = _suppress_reason(c, start, end, window_days)
        if reason:
            c["_suppressed"] = reason
    live = [c for c in cands if not c.get("_suppressed")]
    for c in live:
        s, reasons = _score(c, live, end, window_days)
        c["relevance"] = {"score": int(round(s)), "reasons": reasons}
    live.sort(key=lambda c: (-c["relevance"]["score"], c.get("date") or ""))
    shown: list[dict[str, Any]] = []
    seen_people: set[str] = set()
    seen_urls: set[str] = set()
    job_shown: dict[str, dict[str, Any]] = {}
    for c in live:
        pk, url = _person_key(c), ((c.get("source") or {}).get("url") or "").lower().rstrip("/")
        if (pk and pk in seen_people and c.get("kind") == "leader") or (url and url in seen_urls):
            c["_suppressed"] = "duplicate of an update already shown (same person or same link)"
            continue
        if c["relevance"]["score"] < threshold:
            c["_suppressed"] = f"relevance {c['relevance']['score']} is below the threshold {threshold}"
            continue
        if c.get("kind") == "job" and c.get("signal") in job_shown:
            top = job_shown[c["signal"]]
            top["_more"] = top.get("_more", 0) + 1
            c["_suppressed"] = f"one job-post update per signal; counted under '{top.get('title')}'"
            continue
        if pk and c.get("kind") == "leader":
            seen_people.add(pk)
        if url:
            seen_urls.add(url)
        if c.get("kind") == "job":
            job_shown[c["signal"]] = c
        c["new"] = c["id"] not in previous_ids
        shown.append(c)
    for c in shown:
        more = c.pop("_more", 0)
        if more:
            c["detail"] = f"{c.get('detail') or ''} {more} more job post{'s' if more > 1 else ''} for this signal in the window.".strip()
    for c in cands:
        if c.get("_suppressed"):
            suppressed.append({"title": c.get("title"), "reason": c["_suppressed"], "signal": c.get("signal"),
                               "date": c.get("date")})
    for c in cands:
        c.pop("_suppressed", None)
    return shown, suppressed
