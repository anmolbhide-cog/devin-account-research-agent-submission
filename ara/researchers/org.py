"""Buying-center map for one account: anchors, wider net, inferred reporting lines, posting themes.

Sources: Crustdata person_search (0.03 cr/profile, tier 2) and social_post_list_live (1 cr/post, tier 1 since
they are the person's own posts). One Haiku call per ambiguous batch (persona judge) and one per anchor (themes);
models write role labels and rationale text only, never a confidence.

What is inferred and labelled so:
- buying_role / persona_fit: deterministic from context/personas.yaml; ambiguous fits (0.3-0.6) go to the
  persona judge, whose reason is stored as Evidence(extractor="llm:persona_judge").
- manager_id: wider-net contacts get an INFERRED manager from title overlap and shared sub-department,
  with manager_confidence 0.35-0.85 and a rationale that says so. Never a confirmed reporting line.

Budget: ~8 cr for the searches (<= 300 profiles) plus up to 5 cr per anchor for posts (mode "full" only).
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from ara.adapters.cache import CacheMiss
from ara.adapters.crustdata import Crustdata, and_, eq, fuzzy, get_crustdata, in_, or_
from ara.config import settings
from ara.facts.store import get_store
from ara.llm import get_llm, wrap_data
from ara.schemas import Account, BuyingRole, Contact, Evidence, PersonBackground, PersonRole, PersonSchool, now_iso

__all__ = [
    "map_buying_center", "score_persona", "load_personas", "profile_to_contact", "title_overlap",
    "rank_contact", "pick_anchors", "attach_wider_net", "fetch_anchor_posts", "POST_FIELDS", "off_domain_multiplier",
    "background_from_profile", "backfill_background", "BACKGROUND_FIELDS",
    "apply_archetype", "approach_order_for",
]

log = logging.getLogger(__name__)

F_COMPANY = "experience.employment_details.current.company_id"
F_SENIORITY = "experience.employment_details.current.seniority_level"
F_TITLE = "experience.employment_details.current.title"
F_FUNCTION = "experience.employment_details.current.function_category"
F_DEPT = "basic_profile.normalized_title.department"
F_SUBDEPT = "basic_profile.normalized_title.sub_department"

PERSON_FIELDS = [
    "basic_profile.name", "basic_profile.current_title", "basic_profile.headline", "basic_profile.normalized_title",
    "basic_profile.location.raw", "social_handles.professional_network_identifier",
    "experience.employment_details.current.title", "experience.employment_details.current.seniority_level",
    "experience.employment_details.current.start_date", "experience.employment_details.current.function_category",
    "experience.employment_details.current.name", "experience.employment_details.current.crustdata_company_id",
]
# Background behind the contact (career history, schools, photo). Same person_search call, same 0.03 cr/profile on the
# standard sheet: the past-employment and education groups carry no premium on this key. Keep this list in sync
# with background_from_profile.
BACKGROUND_FIELDS = [
    "basic_profile.profile_picture_permalink",
    "experience.employment_details.current.end_date", "experience.employment_details.current.years_at_company",
    "experience.employment_details.current.company_website", "experience.employment_details.current.location.raw",
    "experience.employment_details.current.company_professional_network_profile_url",
    "experience.employment_details.past.name", "experience.employment_details.past.title",
    "experience.employment_details.past.crustdata_company_id", "experience.employment_details.past.company_website",
    "experience.employment_details.past.company_professional_network_profile_url",
    "experience.employment_details.past.seniority_level", "experience.employment_details.past.location.raw",
    "experience.employment_details.past.start_date", "experience.employment_details.past.end_date",
    "education.schools.school", "education.schools.degree", "education.schools.start_year", "education.schools.end_year",
]
PERSON_FIELDS = PERSON_FIELDS + BACKGROUND_FIELDS
POST_FIELDS = ["share_url", "date_posted", "text", "engagement"]

ENG_DEPT = "Engineering & Technology"
LEADER_SENIORITY = ["CXO", "Vice President", "Director"]
CHAMPION_TITLE_TERMS = ["Developer Experience", "Developer Productivity", "Platform Engineering", "Engineering Effectiveness",
                        "Applied AI", "AI Engineering"]
BLOCKER_TITLE_TERMS = ["AI Governance", "Responsible AI", "Application Security", "Procurement", "Vendor Management"]
ROLE_ORDER: list[BuyingRole] = ["economic_buyer", "champion", "technical_evaluator", "blocker", "adjacent"]

# Words that carry no domain meaning when comparing titles for the wider net.
_TITLE_STOP = {
    "of", "and", "the", "for", "to", "in", "at", "a", "an", "&", "-", "sr", "senior", "jr", "junior", "global", "head",
    "vp", "svp", "evp", "avp", "vice", "president", "director", "manager", "management", "lead", "leader", "chief",
    "officer", "executive", "associate", "principal", "staff", "ii", "iii", "iv", "i", "group", "team", "dir", "mgr",
    "general", "gm", "assistant", "deputy", "regional", "north", "america", "americas", "us", "emea", "apac", "europe",
}

POSTS_PER_ANCHOR = int(os.getenv("ARA_ORG_POSTS_PER_ANCHOR", "5"))
ENRICH_PROFILES = os.getenv("ARA_ORG_ENRICH_PROFILES", "1") == "1"  # photo + headline + summary via person_enrich


# ---------------------------------------------------------------------------------------------------------------
# persona model
# ---------------------------------------------------------------------------------------------------------------
@lru_cache(maxsize=4)
def load_personas(path: str | None = None) -> dict[str, Any]:
    p = Path(path) if path else settings.context_dir / "personas.yaml"
    with open(p) as f:
        data = yaml.safe_load(f)
    for spec in data["roles"].values():
        spec["_compiled"] = [(re.compile(k["pattern"], re.I), float(k["weight"])) for k in spec["title_keywords"]]
    data["_founder_re"] = re.compile(data.get("founder_ceo_pattern", r"\b(founder|ceo)\b"), re.I)
    data["_exclusions"] = [(re.compile(x["pattern"], re.I), float(x["multiplier"])) for x in data.get("exclusions", [])]
    data["_off_domain_subdepts"] = set(data.get("off_domain_sub_departments", []))
    return data


def off_domain_multiplier(title: str | None, sub_department: str | None, personas: dict[str, Any]) -> float:
    """Lowest matching exclusion multiplier (1.0 when the title is in the software/IT domain)."""
    m = 1.0
    for rx, mult in personas.get("_exclusions", []):
        if title and rx.search(title):
            m = min(m, mult)
    if sub_department and sub_department in personas.get("_off_domain_subdepts", set()):
        m = min(m, 0.5)
    return m


def score_persona(title: str | None, seniority: str | None, department: str | None, sub_department: str | None,
                  personas: dict[str, Any] | None = None) -> tuple[BuyingRole, float, str]:
    """Deterministic (role, persona_fit, matched_pattern). persona_fit in [0, 1]. See personas.yaml header for the formula."""
    P = personas or load_personas()
    t_text = (title or "").strip()
    mult = off_domain_multiplier(t_text, sub_department, P)
    best: tuple[BuyingRole, float, str] = ("unknown", 0.0, "")
    for role in ROLE_ORDER:
        spec = P["roles"][role]
        t, pat = 0.0, ""
        for rx, w in spec["_compiled"]:
            if t_text and rx.search(t_text) and w > t:
                t, pat = w, rx.pattern
        sen = spec["seniority"]
        s = 1.0 if seniority in sen.get("preferred", []) else 0.6 if seniority in sen.get("acceptable", []) else 0.3
        d = _subdept_score(spec, department, sub_department, P)
        fit = 0.6 * t + 0.25 * s + 0.15 * d
        if t == 0:
            fit = min(fit, float(P.get("no_title_match_cap", 0.45)))
        fit = round(min(1.0, fit) * mult, 3)
        if fit > best[1] + 1e-9:
            best = (role, fit, pat)
    return best


def _subdept_score(spec: dict, department: str | None, sub_department: str | None, P: dict[str, Any]) -> float:
    if sub_department and sub_department in spec.get("sub_departments", []):
        return 1.0
    if sub_department and sub_department in P.get("_off_domain_subdepts", set()):
        return 0.2
    if department == ENG_DEPT:
        return 0.5
    return 0.4 if not department else 0.2


def _employee_count(account: Account) -> int | None:
    r = account.employee_range or ""
    m = re.search(r"(\d[\d,]*)", r)
    return int(m.group(1).replace(",", "")) if m else None


def seniority_weight(seniority: str | None, title: str | None, account: Account, personas: dict[str, Any] | None = None) -> float:
    """Base weight by seniority level plus the Mural size-band points (points/40)."""
    P = personas or load_personas()
    base = float(P["seniority_weight"].get(seniority or "unknown", P["seniority_weight"]["unknown"]))
    n = _employee_count(account)
    pts = 0.0
    if n is not None:
        is_founder = bool(title and P["_founder_re"].search(title))
        for band in P.get("size_band_points", []):
            lo, hi = band["band"].get("min") or 0, band["band"].get("max")
            if n >= lo and (hi is None or n <= hi):
                for k, v in band["points"].items():
                    if k == "founder_ceo" and is_founder:
                        pts += v
                    elif k == seniority:
                        pts += v
    return round(max(0.05, base + pts / 40.0), 3)


def _days_since(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        d = date.fromisoformat(iso[:10])
    except ValueError:
        return None
    return (date.today() - d).days


def timing_boost(start_date: str | None, personas: dict[str, Any] | None = None) -> float:
    P = personas or load_personas()
    days = _days_since(start_date)
    if days is None:
        return 1.0
    if days <= 180:
        return float(P["timing_boost"]["started_within_days_180"])
    if days <= 365:
        return float(P["timing_boost"]["started_within_days_365"])
    return 1.0


def rank_contact(c: Contact, account: Account, personas: dict[str, Any] | None = None) -> float:
    return round(c.persona_fit * seniority_weight(c.seniority, c.title, account, personas) * timing_boost(c.start_date, personas), 4)


# ---------------------------------------------------------------------------------------------------------------
# Crustdata profile -> Contact
# ---------------------------------------------------------------------------------------------------------------
def _current_job(profile: dict, company_id: int | None) -> dict:
    jobs = (((profile.get("experience") or {}).get("employment_details") or {}).get("current")) or []
    for j in jobs:
        if company_id and j.get("crustdata_company_id") == company_id:
            return j
    return jobs[0] if jobs else {}


def _iso_date(s: str | None) -> str | None:
    return s[:10] if s and re.match(r"\d{4}-\d{2}-\d{2}", s) else None


def _domain_of(website: str | None) -> str | None:
    if not website:
        return None
    w = website.lower().replace("https://", "", 1).replace("http://", "", 1)
    if w.startswith("www."):
        w = w[4:]
    return re.split(r"[/?#]", w)[0] or None


def _role(e: dict, account: Account, current: bool) -> PersonRole | None:
    company = (e.get("name") or "").strip()
    cid = e.get("crustdata_company_id")
    if not company and cid == account.crustdata_company_id:
        company = account.name or account.domain
    if not company and not e.get("title"):
        return None
    return PersonRole(
        company=company or "Unknown company", title=e.get("title") or None, company_id=cid,
        company_url=e.get("company_professional_network_profile_url") or None,
        domain=(e.get("company_website_domain") or None) or _domain_of(e.get("company_website"))
        or (account.domain if cid == account.crustdata_company_id else None),
        seniority=e.get("seniority_level") or None, location=((e.get("location") or {}).get("raw")) or None,
        start=_iso_date(e.get("start_date")), end=None if current else _iso_date(e.get("end_date")), current=current,
        logo_url=e.get("company_profile_picture_permalink") or None,
    )


def background_from_profile(profile: dict, account: Account) -> PersonBackground:
    """Career history from the raw person_search profile. Empty (not None) when the fields were not requested, so a
    contact from an older cache replays with background.filled == False and backfill_background can fill it later."""
    ed = (profile.get("experience") or {}).get("employment_details") or {}
    roles: list[PersonRole] = []
    for e in ed.get("current") or []:
        r = _role(e, account, current=True)
        if r:
            roles.append(r)
    for e in ed.get("past") or []:
        r = _role(e, account, current=False)
        if r:
            roles.append(r)
    # current first, then newest start first; unknown dates sink.
    roles.sort(key=lambda r: (0 if r.current else 1, -(int(r.start[:4]) if r.start and r.start[:4].isdigit() else 0)))
    schools: list[PersonSchool] = []
    for sch in ((profile.get("education") or {}).get("schools") or []):
        name = (sch.get("school") or "").strip()
        if not name:
            continue
        schools.append(PersonSchool(school=name, degree=sch.get("degree") or None, field_of_study=sch.get("field_of_study") or None,
                                    start_year=sch.get("start_year") or None, end_year=sch.get("end_year") or None,
                                    logo_url=sch.get("institute_logo_permalink") or None,
                                    linkedin_id=str(sch["professional_network_id"]) if sch.get("professional_network_id") else None))
    schools.sort(key=lambda x: -(x.end_year or x.start_year or 0))
    job = _current_job(profile, account.crustdata_company_id)
    yac = job.get("years_at_company")
    photo = (profile.get("basic_profile") or {}).get("profile_picture_permalink") or None
    bg = PersonBackground(roles=roles, schools=schools, years_at_company=float(yac) if isinstance(yac, (int, float)) else None,
                          photo_url=photo)
    if bg.filled or photo:
        bg.retrieved_at = now_iso()
    return bg


def backfill_background(cd: Crustdata, account: Account, contacts: list[Contact], force: bool = False) -> int:
    """Fill Contact.background for contacts found before BACKGROUND_FIELDS existed. One person_search per 50 ids
    filtered on crustdata_person_id (0.03 cr/profile). Returns how many contacts were updated."""
    todo = [c for c in contacts if c.id.isdigit() and (force or not c.background.filled)]
    if not todo:
        return 0
    by_id = {c.id: c for c in todo}
    fields = ["crustdata_person_id", "basic_profile.name", "basic_profile.headline"] + BACKGROUND_FIELDS + [
        "experience.employment_details.current.name", "experience.employment_details.current.title",
        "experience.employment_details.current.crustdata_company_id", "experience.employment_details.current.start_date",
        "experience.employment_details.current.seniority_level",
    ]
    ids = sorted(by_id, key=int)
    done = 0
    for i in range(0, len(ids), 50):
        chunk = [int(x) for x in ids[i:i + 50]]
        try:
            r = cd.person_search(in_("crustdata_person_id", chunk), fields=fields, limit=len(chunk))
        except CacheMiss:
            log.warning("offline: no cached background search for %d ids", len(chunk))
            continue
        for p in r.get("profiles") or []:
            c = by_id.get(str(p.get("crustdata_person_id")))
            if not c:
                continue
            c.background = background_from_profile(p, account)
            c.headline = c.headline or ((p.get("basic_profile") or {}).get("headline") or None)
            done += 1
    log.info("%s: background filled for %d/%d contacts", account.domain, done, len(todo))
    return done


def profile_to_contact(profile: dict, account: Account, source_query: str = "person_search") -> Contact | None:
    bp = profile.get("basic_profile") or {}
    name = (bp.get("name") or "").strip()
    pid = profile.get("crustdata_person_id")
    if not name or pid is None:
        return None
    job = _current_job(profile, account.crustdata_company_id)
    nt = bp.get("normalized_title") or {}
    url = ((profile.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url")
    title = job.get("title") or bp.get("current_title")
    start = _iso_date(job.get("start_date"))
    ev = Evidence(
        source="crustdata.person_search", tier=2, url=url,
        quote=f"{title} at {job.get('name') or account.name}" + (f" since {start}" if start else ""),
        observed_at=None, extractor=f"ara.researchers.org:{source_query}",
    )
    c = Contact(
        id=str(pid), account_domain=account.domain, name=name, title=title, linkedin_url=url,
        seniority=job.get("seniority_level") or None, department=nt.get("department") or None,
        sub_department=nt.get("sub_department") or None, function_category=job.get("function_category") or None,
        start_date=start, location=((bp.get("location") or {}).get("raw")) or None, evidence=[ev],
        headline=bp.get("headline") or None, background=background_from_profile(profile, account),
    )
    return c


def _confidence(c: Contact) -> float:
    """Reconcile-style, computed in code: tier-2 structured profile data = 0.85; no start date means the title may be
    stale (x0.85); a model-judged role lowers it a notch (x0.95); a second source on the same person (own posts) +0.05."""
    conf = 0.85
    if not c.start_date:
        conf *= 0.85
    if any(e.extractor == "llm:persona_judge" for e in c.evidence):
        conf *= 0.95
    if any(e.source == "crustdata.social_post_list_live" for e in c.evidence):
        conf = min(0.9, conf + 0.05)
    return round(conf, 3)


# ---------------------------------------------------------------------------------------------------------------
# searches
# ---------------------------------------------------------------------------------------------------------------
def _search_people(cd: Crustdata, filters: dict, cap: int, label: str) -> list[dict]:
    out: list[dict] = []
    cursor: str | None = None
    while len(out) < cap:
        limit = min(100, cap - len(out))
        try:
            r = cd.person_search(filters, fields=PERSON_FIELDS, limit=limit, cursor=cursor)
        except CacheMiss:
            log.warning("offline: no cached person_search for %s", label)
            break
        profiles = r.get("profiles") or []
        out.extend(profiles)
        log.info("person_search[%s] got %d (total %s)", label, len(profiles), r.get("total_count"))
        cursor = r.get("next_cursor")
        if not cursor or not profiles or len(profiles) < limit:
            break
    return out


def _collect_candidates(cd: Crustdata, account: Account) -> dict[str, tuple[dict, str]]:
    cid = account.crustdata_company_id
    co = eq(F_COMPANY, cid)
    queries = [
        ("eng_leaders", and_(co, eq(F_DEPT, ENG_DEPT), in_(F_SENIORITY, LEADER_SENIORITY)), 200),
        ("exec_all_depts", and_(co, in_(F_SENIORITY, ["CXO", "Vice President"])), 60),
        ("champion_titles", and_(co, or_(*[fuzzy(F_TITLE, t) for t in CHAMPION_TITLE_TERMS])), 40),
        ("blocker_titles", and_(co, in_(F_SENIORITY, LEADER_SENIORITY + ["Experienced Manager"]),
                                or_(*[fuzzy(F_TITLE, t) for t in BLOCKER_TITLE_TERMS])), 30),
    ]
    found: dict[str, tuple[dict, str]] = {}
    for label, filters, cap in queries:
        for p in _search_people(cd, filters, cap, label):
            pid = str(p.get("crustdata_person_id"))
            if pid not in found:
                found[pid] = (p, label)
    return found


# ---------------------------------------------------------------------------------------------------------------
# persona judge (ambiguous only)
# ---------------------------------------------------------------------------------------------------------------
class PersonaJudgement(BaseModel):
    contact_id: str
    role: Literal["economic_buyer", "champion", "technical_evaluator", "blocker", "adjacent", "none"]
    reason: str = Field(description="one line, cite the title words that decided it")


class PersonaJudgements(BaseModel):
    items: list[PersonaJudgement]


def _judge_ambiguous(contacts: list[Contact], personas: dict[str, Any]) -> None:
    lo, hi = personas["ambiguous"]["low"], personas["ambiguous"]["high"]
    amb = [c for c in contacts if lo <= c.persona_fit <= hi]
    if not amb or not settings.anthropic_api_key:
        if amb:
            log.warning("persona judge skipped (%d ambiguous, no ANTHROPIC_API_KEY)", len(amb))
        return
    role_desc = "\n".join(
        f"- {r}: {personas['roles'][r]['description']} Cares about: {'; '.join(personas['roles'][r]['cares_about'][:2])}."
        for r in ROLE_ORDER)
    system = ("You classify job titles at one enterprise account into Devin (autonomous software engineer) buying roles. "
              "Pick exactly one role per person from the list, or 'none' if the title is outside engineering, IT, "
              "security, procurement, legal or data. Reason in one short line citing the title words.\n" + role_desc)
    by_id = {c.id: c for c in amb}
    items: list[PersonaJudgement] = []
    for i in range(0, len(amb), 20):
        chunk = amb[i:i + 20]
        rows = [{"contact_id": c.id, "title": c.title, "seniority": c.seniority, "department": c.department,
                 "sub_department": c.sub_department} for c in chunk]
        user = wrap_data("ambiguous_titles", json.dumps(rows, indent=0)) + "\n\nReturn one item per contact_id."
        try:
            out = get_llm().structured(PersonaJudgements, user, system, model=settings.model_fast, effort="low", max_tokens=6000)
        except Exception as e:  # noqa: BLE001
            log.warning("persona judge failed on chunk %d: %s", i // 20, e)
            continue
        if out:
            items.extend(out.items)
    for j in items:
        c = by_id.get(j.contact_id)
        if not c:
            continue
        c.evidence.append(Evidence(source="model:persona_judge", tier=4, quote=j.reason[:300], extractor="llm:persona_judge"))
        if j.role == "none":
            c.buying_role = "unknown"
            c.persona_fit = round(min(c.persona_fit, lo - 0.01), 3)
        elif j.role != c.buying_role:
            # The model re-labels; the number stays deterministic (that role's own score, floored at the ambiguous low).
            role_fit = _fit_for_role(c, j.role, personas)
            c.buying_role = j.role
            c.persona_fit = round(max(lo, role_fit), 3)
    log.info("persona judge labelled %d of %d ambiguous contacts", len(items), len(amb))


def _fit_for_role(c: Contact, role: str, personas: dict[str, Any]) -> float:
    spec = personas["roles"][role]
    t = max([w for rx, w in spec["_compiled"] if c.title and rx.search(c.title)], default=0.0)
    sen = spec["seniority"]
    s = 1.0 if c.seniority in sen.get("preferred", []) else 0.6 if c.seniority in sen.get("acceptable", []) else 0.3
    d = _subdept_score(spec, c.department, c.sub_department, personas)
    fit = 0.6 * t + 0.25 * s + 0.15 * d
    fit = min(fit, personas.get("no_title_match_cap", 0.45)) if t == 0 else min(1.0, fit)
    return fit * off_domain_multiplier(c.title, c.sub_department, personas)


# ---------------------------------------------------------------------------------------------------------------
# industry archetype (lookalike prior from context/archetypes/<group>.yaml)
# ---------------------------------------------------------------------------------------------------------------
ARCHETYPE_BOOST = 0.3
ARCHETYPE_ROLES = ("champion", "economic_buyer", "blocker")


def apply_archetype(contacts: list[Contact], account: Account, archetypes_dir: Path | None = None,
                    personas: dict[str, Any] | None = None) -> list[Contact]:
    """Boost persona_fit by (1 + 0.3 x weight) for titles matching the account's industry archetype patterns in the
    contact's own buying role (champion, economic_buyer, blocker), cap 1.0, re-rank, and record tier-4 evidence
    `archetype:<group>` with the matched pattern. The archetype is a prior learned from customers who already bought
    (ara.signals.archetypes); it never changes a role label, only how high a matching title ranks. Returns the list
    sorted by rank_score (desc). Missing archetype files mean no change."""
    from ara.signals.archetypes import group_for_account, load_archetype
    group = group_for_account(account)
    arch = load_archetype(group, archetypes_dir)
    if not arch:
        contacts.sort(key=lambda c: c.rank_score, reverse=True)
        return contacts
    P = personas or load_personas()
    compiled: dict[str, list[tuple[re.Pattern[str], dict[str, Any]]]] = {}
    for role in ARCHETYPE_ROLES:
        rows = []
        for row in arch.get(role) or []:
            try:
                rows.append((re.compile(str(row.get("pattern") or ""), re.I), row))
            except re.error:
                continue
        compiled[role] = rows
    touched = 0
    for c in contacts:
        if not c.title or c.buying_role not in compiled:
            continue
        best: dict[str, Any] | None = None
        for rx, row in compiled[c.buying_role]:
            if rx.search(c.title) and (best is None or float(row.get("weight") or 0) > float(best.get("weight") or 0)):
                best = row
        if best is None:
            continue
        w = max(0.0, min(1.0, float(best.get("weight") or 0.0)))
        c.persona_fit = round(min(1.0, c.persona_fit * (1.0 + ARCHETYPE_BOOST * w)), 3)
        c.evidence.append(Evidence(
            source=f"archetype:{group}", tier=4,
            quote=f"{c.buying_role} title pattern '{best.get('title')}' /{best.get('pattern')}/ weight {w:.2f} "
                  f"({best.get('basis', 'seed')}; {arch.get('n_customers', 0)} customers, {arch.get('n_synthetic_deals', 0)} synthetic)",
            observed_at=(arch.get("generated_at") or None), extractor="ara.researchers.org:apply_archetype"))
        c.rank_score = rank_contact(c, account, P)
        touched += 1
    contacts.sort(key=lambda c: c.rank_score, reverse=True)
    log.info("%s: archetype %s (%s) boosted %d of %d contacts", account.domain, group, arch.get("confidence"), touched, len(contacts))
    return contacts


def approach_order_for(account: Account, archetypes_dir: Path | None = None) -> list[str]:
    """Who to approach first for a lookalike of this account's industry group (for the drafter and AE outputs).
    Falls back to the group's default order when no archetype file exists."""
    from ara.signals.archetypes import GROUP_DEFAULTS, group_for_account, load_archetype
    group = group_for_account(account)
    arch = load_archetype(group, archetypes_dir)
    order = (arch or {}).get("approach_order") or GROUP_DEFAULTS.get(group, GROUP_DEFAULTS["other"])["approach_order"]
    return [str(x) for x in order]


# ---------------------------------------------------------------------------------------------------------------
# anchors and wider net
# ---------------------------------------------------------------------------------------------------------------
def pick_anchors(contacts: list[Contact], lo: int = 8, hi: int = 12) -> list[Contact]:
    """Top hi by rank_score with persona_fit >= 0.6, backfilled to lo from fit >= 0.4; at least two buying roles."""
    ranked = sorted(contacts, key=lambda c: c.rank_score, reverse=True)
    anchors: list[Contact] = []
    # One reserved slot per core role so the map is never twelve champions: best economic buyer, blocker, evaluator.
    for role in ("economic_buyer", "champion", "blocker", "technical_evaluator"):
        best = next((c for c in ranked if c.buying_role == role and c.persona_fit >= 0.6), None)
        if best and best not in anchors:
            anchors.append(best)
    for c in ranked:
        if len(anchors) >= hi:
            break
        if c not in anchors and c.persona_fit >= 0.6:
            anchors.append(c)
    anchors.sort(key=lambda c: c.rank_score, reverse=True)
    if len(anchors) < lo:
        for c in ranked:
            if c not in anchors and c.persona_fit >= 0.4:
                anchors.append(c)
            if len(anchors) >= lo:
                break
    roles = {c.buying_role for c in anchors}
    if len(roles) < 2 and anchors:
        alt = next((c for c in ranked if c.buying_role not in roles and c.persona_fit >= 0.4), None)
        if alt:
            anchors = anchors[:-1] + [alt] if len(anchors) >= hi else anchors + [alt]
    for c in anchors:
        c.is_anchor = True
    return anchors


def _content_words(title: str | None) -> set[str]:
    words = re.findall(r"[a-z0-9][a-z0-9+/#]*", (title or "").lower())
    return {w for w in words if w not in _TITLE_STOP and len(w) > 1}


def title_overlap(a: str | None, b: str | None) -> float:
    """Jaccard similarity on content words (seniority and stop words removed)."""
    wa, wb = _content_words(a), _content_words(b)
    if not wa or not wb:
        return 0.0
    return round(len(wa & wb) / len(wa | wb), 3)


def attach_wider_net(cd: Crustdata, account: Account, anchors: list[Contact], existing: dict[str, Contact],
                     personas: dict[str, Any], per_anchor: int = 3) -> list[Contact]:
    """One level down from each anchor, same sub-department or function. Manager link is INFERRED and labelled."""
    step = personas["seniority_step_down"]
    co = eq(F_COMPANY, account.crustdata_company_id)
    new: list[Contact] = []
    for a in anchors:
        down = step.get(a.seniority or "", [])
        if not down:
            continue
        scope = []
        if a.sub_department:
            scope.append(eq(F_SUBDEPT, a.sub_department))
        if a.function_category:
            scope.append(eq(F_FUNCTION, a.function_category))
        scope_f = or_(*scope) if len(scope) > 1 else (scope[0] if scope else eq(F_DEPT, ENG_DEPT))
        profiles = _search_people(cd, and_(co, in_(F_SENIORITY, down), scope_f), 8, f"wider_net:{a.name}")
        cands: list[tuple[float, Contact]] = []
        for p in profiles:
            c = profile_to_contact(p, account, "wider_net")
            if not c or c.id == a.id or (c.id in existing and existing[c.id].is_anchor):
                continue
            ov = title_overlap(a.title, c.title)
            if ov == 0.0 and not (a.sub_department and c.sub_department == a.sub_department):
                continue  # nothing links them but seniority; not worth an inferred line
            cands.append((ov, c))
        cands.sort(key=lambda x: (x[0], seniority_weight(x[1].seniority, x[1].title, account, personas)), reverse=True)
        for overlap, c in cands[:per_anchor]:
            same_sub = bool(a.sub_department and c.sub_department == a.sub_department)
            conf = round(0.35 + 0.4 * overlap + (0.1 if same_sub else 0.0), 3)
            rationale = (f"INFERRED from title and sub-department only, not a confirmed reporting line: '{c.title}' shares "
                         f"{len(_content_words(a.title) & _content_words(c.title))} content word(s) with anchor "
                         f"'{a.title}' (Jaccard {overlap:.2f}); seniority one level below ({c.seniority} vs {a.seniority}); "
                         f"{'same' if same_sub else 'different'} sub-department.")
            target = existing.get(c.id)
            if target is not None:
                if not target.manager_id or conf > target.manager_confidence:
                    target.manager_id, target.manager_confidence, target.manager_rationale = a.id, conf, rationale
                continue
            c.buying_role = "wider_net"
            role, fit, _ = score_persona(c.title, c.seniority, c.department, c.sub_department, personas)
            c.persona_fit = fit
            c.manager_id, c.manager_confidence, c.manager_rationale = a.id, conf, rationale
            c.rank_score = round(rank_contact(c, account, personas) * 0.5, 4)  # reports rank below their anchor
            existing[c.id] = c
            new.append(c)
    return new


# ---------------------------------------------------------------------------------------------------------------
# posts and themes
# ---------------------------------------------------------------------------------------------------------------
def fetch_anchor_posts(cd: Crustdata, linkedin_url: str, limit: int = POSTS_PER_ANCHOR) -> list[dict]:
    """Own posts without reactors (1 cr/post). Cached 14 days; the warm-path module re-fetches with reactors separately."""
    try:
        r = cd.social_post_list_live(linkedin_url, limit=limit, fields=POST_FIELDS)
    except CacheMiss:
        log.warning("offline: no cached posts for %s", linkedin_url)
        return []
    posts = r.get("posts") or [] if isinstance(r, dict) else []
    log.info("social_post_list_live %s -> %d posts", linkedin_url, len(posts))
    return posts


class Themes(BaseModel):
    themes: list[str] = Field(description="3 to 5 short themes (2-6 words each) describing what this person posts about")


def _themes(posts: list[dict], name: str) -> list[str]:
    texts = [p.get("text") or "" for p in posts if p.get("text")]
    if not texts or not settings.anthropic_api_key or sum(len(t) for t in texts) < 200:
        return []  # link-only posts carry no themes
    data = "\n\n---\n\n".join(t[:1500] for t in texts[:6])
    user = (wrap_data(f"posts_by_{name}", data) +
            "\n\nSummarize the recurring topics of these posts as 3 to 5 short themes. Themes only, no names, no em dashes.")
    try:
        out = get_llm().structured(Themes, user, "You summarize LinkedIn posting themes for a sales researcher.",
                                   model=settings.model_fast, effort="low", max_tokens=600)
    except Exception as e:  # noqa: BLE001
        log.warning("themes failed for %s: %s", name, e)
        return []
    bad = re.compile(r"unable|insufficient|cannot|not enough|no (visible )?content|without visible|unclear", re.I)
    return [t.strip().replace("\u2014", "-")[:80] for t in (out.themes if out else []) if not bad.search(t)][:5]


def _first_words(text: str | None, n: int = 40) -> str | None:
    if not text:
        return None
    words = text.split()
    return " ".join(words[:n]) + (" ..." if len(words) > n else "")


def _attach_posts(cd: Crustdata, anchors: list[Contact]) -> None:
    for a in anchors:
        if not a.linkedin_url:
            continue
        posts = fetch_anchor_posts(cd, a.linkedin_url)
        if not posts:
            continue
        dates = sorted((p.get("date_posted") or "")[:10] for p in posts if p.get("date_posted"))
        a.last_post_at = dates[-1] if dates else None
        tot_r = sum((p.get("engagement") or {}).get("total_reactions", 0) or 0 for p in posts)
        tot_c = sum((p.get("engagement") or {}).get("total_comments", 0) or 0 for p in posts)
        a.engagement_summary = f"{len(posts)} recent posts; {tot_r} reactions, {tot_c} comments" + (f"; last {a.last_post_at}" if a.last_post_at else "")
        for p in posts:
            a.evidence.append(Evidence(source="crustdata.social_post_list_live", tier=1, url=p.get("share_url"),
                                       quote=_first_words(p.get("text")), observed_at=(p.get("date_posted") or None),
                                       extractor="ara.researchers.org:_attach_posts"))
        a.posting_themes = _themes(posts, a.name)
        if a.posting_themes:
            a.evidence.append(Evidence(source="model:posting_themes", tier=4, quote="; ".join(a.posting_themes),
                                       extractor="llm:posting_themes"))


# ---------------------------------------------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------------------------------------------
def map_buying_center(account: Account, run_id: str, mode: str = "full") -> list[Contact]:
    """Anchors (is_anchor) + wider-net reports for the account. Persists via store.put_contacts and returns the list.
    mode "watch" skips the posts step (no live credits)."""
    cd = get_crustdata()
    personas = load_personas()
    if not account.crustdata_company_id:
        ident = cd.identify(domain=account.domain)
        try:
            cdata = ident[0]["matches"][0]["company_data"]
            account.crustdata_company_id = cdata["crustdata_company_id"]
            account.name = account.name or cdata["basic_info"]["name"]
            account.employee_range = account.employee_range or cdata["basic_info"].get("employee_count_range")
        except (KeyError, IndexError, TypeError) as e:
            raise ValueError(f"cannot resolve crustdata_company_id for {account.domain}: {e}") from e
    credits0 = cd.ledger.crustdata_credits

    # Step 1: candidates
    raw = _collect_candidates(cd, account)
    contacts: dict[str, Contact] = {}
    for pid, (profile, label) in raw.items():
        c = profile_to_contact(profile, account, label)
        if not c:
            continue
        # Step 2: deterministic persona scoring
        role, fit, pat = score_persona(c.title, c.seniority, c.department, c.sub_department, personas)
        c.buying_role, c.persona_fit = role, fit
        if pat:
            c.evidence[0].quote = (c.evidence[0].quote or "") + f" | persona keyword: /{pat}/"
        contacts[pid] = c
    log.info("%s: %d unique candidates from %d profiles", account.domain, len(contacts), len(raw))

    _judge_ambiguous(list(contacts.values()), personas)
    min_fit = float(personas.get("min_fit_to_keep", 0.3))
    kept = {k: c for k, c in contacts.items() if c.persona_fit >= min_fit and c.buying_role != "unknown"}
    for c in kept.values():
        c.rank_score = rank_contact(c, account, personas)
    # Step 2b: industry archetype prior (who bought before in this industry group), tier-4 evidence, before anchors
    try:
        apply_archetype(list(kept.values()), account, personas=personas)
    except Exception as e:  # noqa: BLE001 - a bad archetype file must never break the org map
        log.warning("%s: apply_archetype skipped: %s", account.domain, e)

    # Step 3: anchors
    anchors = pick_anchors(list(kept.values()))
    log.info("%s: %d anchors across roles %s", account.domain, len(anchors), sorted({a.buying_role for a in anchors}))

    # Step 4: wider net
    attach_wider_net(cd, account, anchors, kept, personas)

    # Step 4b: the reporting tree over anchors and wider net (ara.researchers.hierarchy), from titles, departments and
    # start dates only at this point; the engagement signal joins once colleague edges exist (`ara hierarchy <domain>`,
    # GET /accounts/<domain>/org-chart). Every line stays labelled inferred with its confidence.
    try:
        from ara.researchers.hierarchy import apply_hierarchy
        apply_hierarchy(list(kept.values()), [], account)
    except Exception as e:  # noqa: BLE001 - the chart must never break the buying map
        log.warning("%s: hierarchy inference skipped: %s", account.domain, e)

    # Step 5: posts and themes (full mode only)
    if mode == "full":
        _attach_posts(cd, anchors)

    # Step 5b: photo, headline, summary, followers for every kept contact (person_enrich, 1 credit each, cached 30 days)
    if mode == "full" and ENRICH_PROFILES:
        from ara.researchers.profiles import enrich_contact_profiles
        enrich_contact_profiles(cd, list(kept.values()))

    # Step 6: confidence (code), persist
    out = sorted(kept.values(), key=lambda c: (c.is_anchor, c.rank_score), reverse=True)
    for c in out:
        c.confidence = _confidence(c)
    get_store().put_contacts(run_id, out)
    log.info("%s: persisted %d contacts (run %s); crustdata credits this call: %.2f", account.domain, len(out), run_id,
             cd.ledger.crustdata_credits - credits0)
    return out
