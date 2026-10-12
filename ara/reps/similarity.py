"""Profile similarity between the rep and each target contact, as warm paths of type "profile_similarity".

Sources and costs: the rep's own background (context/reps/<rep_id>/background.json, already built) and ONE
person_enrich_batch per 25 targets (basic_profile, experience, education, skills; 1 credit per matched profile,
cached 30 days). Contacts' posting themes come from the run (no call). Tier 2 evidence.

Reasons (all computed in code, never by a model) and their weights, combined as a noisy-or (1 - prod(1 - w)):
  employer_overlap  0.55  same employer, dates overlap
  employer          0.30  same employer at different times (or dates unknown)
  alumni            0.05  both are former employees of that employer (same alumni group), added on top
  school_overlap    0.35  same school, overlapping years
  school            0.20  same school, years unknown or apart
  metro             0.10  same current metro
  past_metro        0.04  the rep worked in the target's current metro
  industry          0.04  each shared prior industry, at most two
  theme             0.06  each posting theme in common, at most two
  skill             0.02  each shared listed skill, at most three
A route needs similarity >= MIN_SIMILARITY and at least one employer, school or metro reason; skills and themes
alone never make a route. Route score = SIMILARITY_CAP x similarity x buying-role fit, so a similarity-only route
always scores below a mutual route with engagement evidence (ara.reps.mutuals floors those at 0.56).
Nothing here says the two people know each other: the text says "you both".
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ara.adapters.cache import CacheMiss
from ara.reps.background import RepBackground
from ara.researchers.engagers import normalize_company
from ara.schemas import Account, Contact, Evidence, WarmPath, stable_id

log = logging.getLogger(__name__)

__all__ = [
    "ENRICH_FIELDS",
    "MIN_SIMILARITY",
    "ROLE_FIT",
    "SIMILARITY_CAP",
    "WEIGHTS",
    "Reason",
    "Similarity",
    "compare",
    "enrich_targets",
    "metro_key",
    "pick_targets",
    "profile_url",
    "role_fit",
    "similarity_paths",
]

WEIGHTS = {"employer_overlap": 0.55, "employer": 0.30, "alumni": 0.05, "school_overlap": 0.35, "school": 0.20,
           "metro": 0.10, "past_metro": 0.04, "industry": 0.04, "theme": 0.06, "skill": 0.02}
MATERIAL = {"employer_overlap", "employer", "school_overlap", "school", "metro"}
SIMILARITY_CAP = 0.55
MIN_SIMILARITY = 0.15
ROLE_FIT = {"economic_buyer": 1.0, "champion": 1.0, "technical_evaluator": 0.85, "adjacent": 0.6, "wider_net": 0.5,
            "blocker": 0.4, "unknown": 0.4}
ENRICH_FIELDS = ["basic_profile", "experience", "education", "skills", "social_handles"]

# Metro aliases: any of these words in a location string maps to the metro on the left.
_METROS: dict[str, tuple[str, ...]] = {
    "New York": ("new york", "nyc", "brooklyn", "manhattan", "jersey city", "hoboken"),
    "San Francisco Bay Area": ("san francisco", "bay area", "oakland", "berkeley", "san jose", "palo alto", "mountain view",
                               "sunnyvale", "santa clara", "menlo park", "fremont", "redwood city", "cupertino", "union city"),
    "Seattle": ("seattle", "bellevue", "redmond", "kirkland"),
    "Detroit": ("detroit", "dearborn", "ann arbor", "southfield", "novi", "troy, michigan"),
    "Washington DC": ("washington dc", "washington, district", "district of columbia", "arlington", "mclean", "tysons",
                      "reston", "washington dc-baltimore", "bethesda"),
    "Richmond": ("richmond", "glen allen"),
    "Chicago": ("chicago",), "Boston": ("boston", "cambridge, massachusetts"), "Los Angeles": ("los angeles", "santa monica"),
    "Dallas": ("dallas", "plano", "fort worth"), "Austin": ("austin",), "Atlanta": ("atlanta",), "Charlotte": ("charlotte",),
    "London": ("london",), "Bengaluru": ("bengaluru", "bangalore"), "Chennai": ("chennai",), "Toronto": ("toronto",),
}
_GENERIC_THEME_WORDS = {"ai", "and", "the", "of", "in", "on", "for", "to", "with", "a", "an", "at", "from", "data", "engineering", "technology", "tech", "team", "teams", "leadership", "industry", "role", "roles", "new", "growth", "event", "events", "career"}


@dataclass
class Reason:
    kind: str
    label: str            # "You both ..." completion, e.g. "worked at Amazon at the same time (2024)"
    weight: float
    evidence: str = ""    # plain sentence with the dates behind it
    subject: str = ""     # the shared thing itself: company, school, metro, industry or theme word


@dataclass
class Similarity:
    score: float
    reasons: list[Reason] = field(default_factory=list)

    @property
    def strongest(self) -> Reason | None:
        return self.reasons[0] if self.reasons else None

    @property
    def material(self) -> bool:
        return any(r.kind in MATERIAL for r in self.reasons)


# ---------------------------------------------------------------------------------------------------------------
# pure helpers
# ---------------------------------------------------------------------------------------------------------------
def metro_key(location: str | None) -> str | None:
    s = (location or "").lower()
    if not s.strip():
        return None
    for metro, words in _METROS.items():
        if any(w in s for w in words):
            return metro
    head = re.sub(r"\b(greater|metropolitan|metro|area)\b", " ", s.split(",")[0])
    head = re.sub(r"\s+", " ", head).strip()
    return head.title() or None


def _norm_school(s: str | None) -> str:
    s = (s or "").lower()
    s = re.sub(r"\b(the|university|of|college|school|institute|at)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _year(s: Any) -> int | None:
    m = re.match(r"(\d{4})", str(s or ""))
    return int(m.group(1)) if m else None


def _span_txt(a: str | None, b: str | None) -> str:
    ya, yb = _year(a), _year(b)
    if ya and yb:
        return f"{ya}" if ya == yb else f"{ya} to {yb}"
    if ya:
        return f"{ya} to now" if not b else f"from {ya}"
    return "dates unknown"


def _overlap(a0: str | None, a1: str | None, b0: str | None, b1: str | None) -> bool | None:
    if not a0 or not b0:
        return None
    today = date.today().isoformat()
    return max(str(a0)[:10], str(b0)[:10]) <= min(str(a1 or today)[:10], str(b1 or today)[:10])


def _theme_words(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z\-]{3,}", t.lower()) if w not in _GENERIC_THEME_WORDS}


def _shared_themes(rep: list[str], theirs: list[str]) -> list[tuple[str, str, str]]:
    """(rep theme, their theme, shared word) pairs that share a non-generic content word."""
    out: list[tuple[str, str, str]] = []
    used: set[str] = set()
    for a in rep:
        for b in theirs:
            common = sorted(_theme_words(a) & _theme_words(b), key=len, reverse=True)
            if common and common[0] not in used and b not in {x[1] for x in out}:
                used.add(common[0])
                out.append((a, b, common[0]))
    return out


def _profile_jobs(p: dict[str, Any]) -> list[dict[str, Any]]:
    emp = ((p.get("experience") or {}).get("employment_details")) or {}
    out = []
    for which in ("current", "past"):
        for j in emp.get(which) or []:
            if isinstance(j, dict) and (j.get("name") or j.get("crustdata_company_id")):
                out.append({**j, "_current": which == "current" and not j.get("end_date")})
    return out


def _profile_location(p: dict[str, Any]) -> str | None:
    loc = (p.get("basic_profile") or {}).get("location")
    if isinstance(loc, dict):
        return loc.get("raw") or ", ".join(x for x in (loc.get("city"), loc.get("state"), loc.get("country")) if x) or None
    return loc or None


def profile_url(p: dict[str, Any]) -> str | None:
    return (((p.get("social_handles") or {}).get("professional_network_identifier")) or {}).get("profile_url")


def compare(bg: RepBackground, profile: dict[str, Any], contact: Contact | None = None) -> Similarity:
    """Pure: the rep's background vs one Crustdata person profile (plus the contact's posting themes)."""
    reasons: list[Reason] = []
    jobs = _profile_jobs(profile)
    rep_jobs = [j for j in bg.jobs if j.company and j.company != "?"]
    seen_emp: set[str] = set()
    for rj in rep_jobs:
        key = normalize_company(rj.company)
        if not key or key in seen_emp:
            continue
        hits = [j for j in jobs if (rj.company_id and j.get("crustdata_company_id") == rj.company_id)
                or normalize_company(j.get("name")) == key]
        # The account itself is never a similarity (the target works there); the rep's current employer is not either.
        if not hits or rj.current:
            continue
        seen_emp.add(key)
        j = hits[0]
        ov = _overlap(rj.start, rj.end, j.get("start_date"), j.get("end_date"))
        mine, theirs = _span_txt(rj.start, rj.end), _span_txt(j.get("start_date"), j.get("end_date"))
        ev = f"{rj.company}: you {mine} ({rj.title or 'role'}); them {theirs} ({j.get('title') or 'role'})"
        if ov:
            yrs = sorted({y for y in (_year(rj.start), _year(j.get("start_date"))) if y})
            when = f" ({max(yrs)})" if yrs else ""
            reasons.append(Reason("employer_overlap", f"worked at {rj.company} at the same time{when}", WEIGHTS["employer_overlap"], ev, rj.company))
        else:
            reasons.append(Reason("employer", f"worked at {rj.company} (you {mine}, them {theirs})", WEIGHTS["employer"], ev, rj.company))
        if not j.get("_current"):
            reasons.append(Reason("alumni", f"are {rj.company} alumni", WEIGHTS["alumni"], ev, rj.company))

    schools = ((profile.get("education") or {}).get("schools")) or []
    seen_school: set[str] = set()
    for rs in bg.schools:
        k = _norm_school(rs.school)
        if not k or k in seen_school:
            continue
        hit = next((s for s in schools if isinstance(s, dict) and _norm_school(s.get("school")) == k), None)
        if not hit:
            continue
        seen_school.add(k)
        ov = _overlap(rs.start, rs.end or rs.start, str(hit.get("start_year") or ""), str(hit.get("end_year") or hit.get("start_year") or ""))
        theirs = _span_txt(hit.get("start_year"), hit.get("end_year"))
        ev = f"{rs.school}: you {_span_txt(rs.start, rs.end)}; them {theirs}"
        if ov:
            reasons.append(Reason("school_overlap", f"were at {rs.school} at the same time", WEIGHTS["school_overlap"], ev, rs.school))
        else:
            reasons.append(Reason("school", f"studied at {rs.school}" + (f" (them {theirs})" if theirs != "dates unknown" else ""),
                                  WEIGHTS["school"], ev, rs.school))

    their_loc = _profile_location(profile) or (contact.location if contact else None)
    tm, rm = metro_key(their_loc), metro_key(bg.location)
    if tm and rm and tm == rm:
        reasons.append(Reason("metro", f"are based in {tm}", WEIGHTS["metro"], f"you: {bg.location}; them: {their_loc}", tm))
    elif tm:
        past = next((j for j in bg.jobs if j.location and metro_key(j.location) == tm), None)
        if past:
            reasons.append(Reason("past_metro", f"have worked in {tm}", WEIGHTS["past_metro"],
                                  f"you worked at {past.company} in {past.location}; them: {their_loc}", tm))

    rep_ind = {j.industry for j in bg.jobs if j.industry and not j.current}
    their_ind = {j.get("company_professional_network_industry") for j in jobs if j.get("company_professional_network_industry")}
    for ind in sorted(rep_ind & their_ind)[:2]:
        reasons.append(Reason("industry", f"have worked in {ind.lower()}", WEIGHTS["industry"], f"industry on both work histories: {ind}", ind.lower()))

    themes = list(contact.posting_themes) if contact else []
    for a, b, w in _shared_themes(bg.posting_themes, themes)[:2]:
        reasons.append(Reason("theme", f"post about {w}", WEIGHTS["theme"], f"you post on '{a}'; they post on '{b}'", w))

    their_sk = {s.lower(): s for s in ((profile.get("skills") or {}).get("professional_network_skills") or []) if isinstance(s, str)}
    shared_sk = [s for s in bg.skills if s.lower() in their_sk][:3]
    if shared_sk:
        reasons.append(Reason("skill", f"list {' and '.join(shared_sk) if len(shared_sk) < 3 else ', '.join(shared_sk[:-1]) + ' and ' + shared_sk[-1]} as {'a skill' if len(shared_sk) == 1 else 'skills'}", WEIGHTS["skill"] * len(shared_sk),
                              f"skills on both profiles: {', '.join(shared_sk)}", ", ".join(shared_sk)))

    reasons.sort(key=lambda r: r.weight, reverse=True)
    miss = 1.0
    for r in reasons:
        miss *= 1.0 - r.weight
    return Similarity(round(1.0 - miss, 3), reasons)


def role_fit(c: Contact | None) -> float:
    """Buying-role weight x persona fit (0.5 floor so a strong similarity to an unclear role still shows)."""
    if c is None:
        return 0.4
    return round(ROLE_FIT.get(c.buying_role, 0.4) * (0.5 + 0.5 * max(0.0, min(1.0, c.persona_fit))), 3)


def _opener(first: str, r: Reason, account: Account) -> str:
    acct = account.name or account.domain
    x = r.subject
    lead = {
        "employer_overlap": f"Hi {first}, looks like we overlapped at {x}",
        "employer": f"Hi {first}, we both spent time at {x}",
        "alumni": f"Hi {first}, fellow {x} alum here",
        "school_overlap": f"Hi {first}, we were at {x} at the same time",
        "school": f"Hi {first}, fellow {x} alum here",
        "metro": f"Hi {first}, fellow {x} local here",
        "past_metro": f"Hi {first}, I spent time working in {x} too",
        "industry": f"Hi {first}, we have both worked in {x}",
        "theme": f"Hi {first}, I have been reading your posts about {x}",
        "skill": f"Hi {first}",
    }[r.kind]
    return (f"{lead}, now on the Cognition side. Would you be open to 20 minutes comparing notes on how {acct} "
            f"is using AI in engineering, no pitch unless it is useful?")


# ---------------------------------------------------------------------------------------------------------------
# Crustdata
# ---------------------------------------------------------------------------------------------------------------
def pick_targets(contacts: list[Contact], limit: int = 12) -> list[Contact]:
    """Anchors first, then rank: the people a warm route is worth building for."""
    pool = [c for c in contacts if c.linkedin_url]
    return sorted(pool, key=lambda c: (c.is_anchor, c.rank_score), reverse=True)[:limit]


def _slug(u: str | None) -> str:
    m = re.search(r"linkedin\.com/in/([^/?#]+)", u or "", re.IGNORECASE)
    return m.group(1).lower() if m else ""


def enrich_targets(cd: Any, targets: list[Contact]) -> dict[str, dict[str, Any]]:
    """contact id -> person_data, one cached person_enrich_batch per 25 sorted URLs (1 credit per match)."""
    by_slug = {_slug(c.linkedin_url): c for c in targets if c.linkedin_url}
    urls = sorted(c.linkedin_url for c in targets if c.linkedin_url)
    out: dict[str, dict[str, Any]] = {}
    for i in range(0, len(urls), 25):
        try:
            rows = cd.person_enrich_batch(urls[i:i + 25], fields=ENRICH_FIELDS)
        except CacheMiss:
            log.warning("offline: no cached person_enrich for %d targets", len(urls[i:i + 25]))
            continue
        except Exception as e:  # noqa: BLE001
            log.warning("person_enrich for targets failed: %s", str(e)[:200])
            continue
        for row in rows or []:
            m = (row.get("matches") or [None])[0]
            if not isinstance(m, dict):
                continue
            pdata = m.get("person_data") or m
            c = by_slug.get(_slug(row.get("matched_on"))) or by_slug.get(_slug(profile_url(pdata)))
            if c:
                out[c.id] = pdata
    log.info("enriched %d of %d targets", len(out), len(urls))
    return out


def similarity_paths(account: Account, contacts: list[Contact], bg: RepBackground, profiles: dict[str, dict[str, Any]]
                     ) -> list[WarmPath]:
    """WarmPaths of type profile_similarity. `profiles` maps contact id -> Crustdata person_data."""
    if bg is None or bg.placeholder:
        return []
    by_id = {c.id: c for c in contacts}
    paths: list[WarmPath] = []
    for cid, prof in profiles.items():
        c = by_id.get(cid)
        if c is None:
            continue
        sim = compare(bg, prof, c)
        if sim.score < MIN_SIMILARITY or not sim.material:
            continue
        fit = role_fit(c)
        top = sim.strongest
        assert top is not None
        first = (c.name.split() or ["there"])[0]
        quotes = list(dict.fromkeys(r.evidence for r in sim.reasons if r.evidence))[:4]
        ev = [Evidence(source="crustdata.person_enrich", tier=2, url=c.linkedin_url, quote=q[:400], extractor="ara.reps.similarity")
              for q in quotes]
        listed = "; ".join(f"you both {r.label}" for r in sim.reasons[:4])
        paths.append(WarmPath(
            id=stable_id(account.domain, "profile_similarity", bg.rep_id, c.id), account_domain=account.domain,
            type="profile_similarity", target_contact_id=c.id, via=f"{c.name} ({c.title or 'at ' + (account.name or account.domain)})"[:160],
            via_url=c.linkedin_url,
            route=f"Reach {first} directly and open with what you share: {listed}.",
            suggested_ask=_opener(first, top, account),
            score=round(min(SIMILARITY_CAP, SIMILARITY_CAP * sim.score * fit), 3),
            reasons=[f"You both {r.label}" for r in sim.reasons], similarity=sim.score, evidence=ev))
    paths.sort(key=lambda p: p.score, reverse=True)
    return paths
