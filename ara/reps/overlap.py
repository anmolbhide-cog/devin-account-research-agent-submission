"""Shared-background warm paths: people at the account who share a past employer or a school with the rep.

Sources and costs: person_search at the account filtered by past.company_id in the rep's past employer ids
(0.03 cr/profile, limit 20) and a second query with fuzzy education.schools.school for each of the rep's schools
(limit 20). Both Tier 2. Contacts already in the buying map are also checked against their headline ("ex-Acme")
with no extra call. Pass `profiles=` to skip the search entirely (tests, offline).

Scores (computed in code, never by a model): 0.60 shared past employer with overlapping dates, 0.45 shared employer
without overlap (or unknown dates), 0.35 same school. The route text says "both worked at" / "both studied at";
nothing here claims the two people know each other.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from ara.adapters.cache import CacheMiss
from ara.reps.background import Job, RepBackground, School
from ara.researchers.engagers import normalize_company
from ara.schemas import Account, Contact, Evidence, WarmPath, stable_id

log = logging.getLogger(__name__)

__all__ = ["Overlap", "SCORE_EMPLOYER_OVERLAP", "SCORE_EMPLOYER", "SCORE_SCHOOL", "find_overlaps", "overlaps_for_profile",
           "overlaps_for_contact", "shared_background_paths"]

SCORE_EMPLOYER_OVERLAP = 0.60
SCORE_EMPLOYER = 0.45
SCORE_SCHOOL = 0.35

PERSON_FIELDS = ["basic_profile.name", "basic_profile.current_title", "basic_profile.headline",
                 "social_handles.professional_network_identifier",
                 "experience.employment_details.current.title", "experience.employment_details.current.name",
                 "experience.employment_details.current.crustdata_company_id",
                 "experience.employment_details.past.title", "experience.employment_details.past.name",
                 "experience.employment_details.past.crustdata_company_id",
                 "experience.employment_details.past.start_date", "experience.employment_details.past.end_date",
                 "education.schools.school", "education.schools.start_year", "education.schools.end_year"]


@dataclass
class Overlap:
    kind: str  # employer | school
    label: str
    rep_title: str | None
    rep_span: tuple[str | None, str | None]
    other_title: str | None
    other_span: tuple[str | None, str | None]
    dates_overlap: bool | None  # None = unknown

    @property
    def score(self) -> float:
        if self.kind == "school":
            return SCORE_SCHOOL
        return SCORE_EMPLOYER_OVERLAP if self.dates_overlap else SCORE_EMPLOYER


def _norm_school(s: str | None) -> str:
    s = (s or "").lower()
    s = re.sub(r"\b(the|university|of|college|school|institute|technology|at)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _spans_overlap(a: tuple[str | None, str | None], b: tuple[str | None, str | None]) -> bool | None:
    a0, a1 = a
    b0, b1 = b
    if not a0 or not b0:
        return None
    today = date.today().isoformat()
    return max(a0, b0) <= min(a1 or today, b1 or today)


def find_overlaps(bg: RepBackground, past_jobs: list[Job], schools: list[School]) -> list[Overlap]:
    """Pure matcher between the rep's background and another person's past jobs and schools."""
    out: list[Overlap] = []
    rep_past = bg.past_employers()
    by_id = {j.company_id: j for j in rep_past if j.company_id}
    by_name = {normalize_company(j.company): j for j in rep_past if j.company}
    seen: set[str] = set()
    for j in past_jobs:
        rep_job = by_id.get(j.company_id) if j.company_id else None
        if rep_job is None:
            rep_job = by_name.get(normalize_company(j.company)) if j.company else None
        if rep_job is None:
            continue
        key = f"employer:{normalize_company(rep_job.company)}"
        if key in seen:
            continue
        seen.add(key)
        out.append(Overlap("employer", rep_job.company, rep_job.title, (rep_job.start, rep_job.end), j.title,
                           (j.start, j.end), _spans_overlap((rep_job.start, rep_job.end), (j.start, j.end))))
    rep_schools = {_norm_school(s.school): s for s in bg.schools if s.school}
    for s in schools:
        rs = rep_schools.get(_norm_school(s.school))
        if rs is None:
            continue
        key = f"school:{_norm_school(rs.school)}"
        if key in seen:
            continue
        seen.add(key)
        out.append(Overlap("school", rs.school, rs.degree, (rs.start, rs.end), s.degree, (s.start, s.end),
                           _spans_overlap((rs.start, rs.end), (s.start, s.end))))
    return sorted(out, key=lambda o: o.score, reverse=True)


def _profile_jobs(p: dict[str, Any]) -> list[Job]:
    past = (((p.get("experience") or {}).get("employment_details") or {}).get("past")) or []
    out = []
    for j in past:
        if isinstance(j, dict) and (j.get("name") or j.get("crustdata_company_id")):
            out.append(Job(company=j.get("name") or "?", title=j.get("title"), company_id=j.get("crustdata_company_id"),
                           start=(j.get("start_date") or None) and str(j["start_date"])[:10],
                           end=(j.get("end_date") or None) and str(j["end_date"])[:10]))
    return out


def _profile_schools(p: dict[str, Any]) -> list[School]:
    out = []
    for s in ((p.get("education") or {}).get("schools")) or []:
        if isinstance(s, dict) and s.get("school"):
            out.append(School(school=s["school"], degree=s.get("degree"), start=str(s.get("start_year") or "")[:4] or None,
                              end=str(s.get("end_year") or "")[:4] or None))
    return out


def overlaps_for_profile(bg: RepBackground, profile: dict[str, Any]) -> list[Overlap]:
    return find_overlaps(bg, _profile_jobs(profile), _profile_schools(profile))


_EX_RE = re.compile(r"(?:\bex[- ]|\bformerly(?: at)?\s+|\bprev(?:iously)?(?: at)?\s+|\balum(?:ni|nus|na)? of\s+)([A-Z][\w&.'-]*(?:\s+[A-Z][\w&.'-]*){0,2})")


def overlaps_for_contact(bg: RepBackground, c: Contact) -> list[Overlap]:
    """No-call path: 'ex-Acme' style mentions in the headline and evidence quotes."""
    text = " ".join(filter(None, [c.headline or "", *[e.quote or "" for e in c.evidence]]))
    jobs = [Job(company=m.group(1).strip()) for m in _EX_RE.finditer(text)]
    return find_overlaps(bg, jobs, [])


def _url(p: dict) -> str | None:
    return ((p.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url")


def _search_profiles(cd: Any, bg: RepBackground, account: Account) -> list[dict[str, Any]]:
    from ara.adapters.crustdata import CrustdataError, and_, eq, fuzzy, in_, or_
    acct_id = account.crustdata_company_id
    if not acct_id:
        return []
    out: list[dict[str, Any]] = []
    employer_ids = sorted({j.company_id for j in bg.past_employers() if j.company_id})
    queries: list[tuple[str, dict]] = []
    if employer_ids:
        queries.append(("shared_employer", and_(eq("experience.employment_details.current.company_id", acct_id),
                                                in_("experience.employment_details.past.company_id", employer_ids))))
    school_names = [s.school for s in bg.schools if s.school][:5]
    if school_names:
        conds = [fuzzy("education.schools.school", s) for s in school_names]
        queries.append(("shared_school", and_(eq("experience.employment_details.current.company_id", acct_id),
                                              conds[0] if len(conds) == 1 else or_(*conds))))
    for label, filters in queries:
        try:
            r = cd.person_search(filters, fields=PERSON_FIELDS, limit=20)
        except CacheMiss:
            log.warning("offline: no cached person_search for %s", label)
            continue
        except CrustdataError as e:
            log.warning("person_search[%s] rejected: %s", label, str(e)[:200])
            continue
        profiles = r.get("profiles") or []
        log.info("person_search[%s] -> %d (total %s)", label, len(profiles), r.get("total_count"))
        out.extend(profiles)
    return out


def _route(name: str, o: Overlap) -> str:
    verb = "studied at" if o.kind == "school" else "worked at"
    return f"You and {name} both {verb} {o.label}."


def _ask(name: str, o: Overlap, account: Account, bg: RepBackground) -> str:
    first = name.split()[0] if name else "there"
    if o.kind == "school":
        years = f" ({o.other_span[0]}-{o.other_span[1]})" if o.other_span[0] and o.other_span[1] else ""
        return (f"Hi {first}, fellow {o.label} alum here{years}, now on the Cognition side. "
                f"Would you be open to 20 minutes to compare notes on how {account.name or account.domain} is approaching "
                f"AI in engineering, and whether anything we are seeing elsewhere is useful?")
    when = "around the same time" if o.dates_overlap else "at different times"
    return (f"Hi {first}, I noticed we both spent time at {o.label} ({when}; I was {bg.current_title or 'in sales'} "
            f"before Cognition). Would you be open to a short call to compare notes on what {account.name or account.domain} "
            f"is doing on the engineering side, no pitch unless it is relevant?")


def _path(bg: RepBackground, account: Account, name: str, title: str | None, url: str | None, target_id: str | None,
          o: Overlap, source: str, quote: str) -> WarmPath:
    ev = Evidence(source=source, tier=2, url=url, quote=quote[:400], extractor="ara.reps.overlap:shared_background")
    who = f"{name} ({title})" if title else name
    return WarmPath(id=stable_id(account.domain, "shared_background", bg.rep_id, target_id or url or name, o.kind, o.label),
                    account_domain=account.domain, type="shared_background", target_contact_id=target_id,
                    via=f"{who}, shared {o.kind}: {o.label}", via_url=url, route=_route(name, o),
                    suggested_ask=_ask(name, o, account, bg), score=o.score, evidence=[ev])


def shared_background_paths(rep_background: RepBackground | None = None, contacts: list[Contact] | None = None,
                            account: Account | None = None, run_id: str = "", cd: Any = None,
                            profiles: list[dict[str, Any]] | None = None, rep_id: str | None = None) -> list[WarmPath]:
    """WarmPaths of type shared_background for one account. `profiles` short-circuits the Crustdata search.
    Accepts either a RepBackground or a rep_id (warm_paths.find_warm_paths passes rep_id)."""
    bg = rep_background
    if bg is None and rep_id:
        from ara.reps.background import load_background
        bg = load_background(rep_id)
    if bg is None or account is None:
        return []
    contacts = contacts or []
    if bg.placeholder or (not bg.past_employers() and not bg.schools):
        return []
    by_id = {c.id: c for c in contacts}
    by_url = {c.linkedin_url.rstrip("/").lower(): c for c in contacts if c.linkedin_url}
    paths: dict[str, WarmPath] = {}

    if profiles is None:
        if cd is None:
            from ara.adapters.crustdata import get_crustdata
            cd = get_crustdata()
        profiles = _search_profiles(cd, bg, account)
    for p in profiles:
        name = (p.get("basic_profile") or {}).get("name") or "?"
        title = (p.get("basic_profile") or {}).get("current_title")
        url = _url(p)
        pid = str(p.get("crustdata_person_id")) if p.get("crustdata_person_id") is not None else None
        c = by_id.get(pid or "") or (by_url.get(url.rstrip("/").lower()) if url else None)
        target = c.id if c else None
        for o in overlaps_for_profile(bg, p):
            other = f"{o.other_title or 'role'} {o.other_span[0] or '?'} to {o.other_span[1] or 'present'}"
            mine = f"{o.rep_title or 'role'} {o.rep_span[0] or '?'} to {o.rep_span[1] or 'present'}"
            quote = f"{name}: {o.label} ({other}); rep: {o.label} ({mine})"
            wp = _path(bg, account, name, title, url, target, o, "crustdata.person_search", quote)
            if wp.id not in paths or wp.score > paths[wp.id].score:
                paths[wp.id] = wp

    for c in contacts:
        for o in overlaps_for_contact(bg, c):
            quote = f"{c.name}: headline mentions {o.label}; rep worked at {o.label}"
            wp = _path(bg, account, c.name, c.title, c.linkedin_url, c.id, o, "crustdata.person_search:headline", quote)
            if wp.id not in paths:
                paths[wp.id] = wp

    out = sorted(paths.values(), key=lambda w: w.score, reverse=True)
    log.info("%s: %d shared_background paths for rep %s (run %s)", account.domain, len(out), bg.rep_id, run_id)
    return out
