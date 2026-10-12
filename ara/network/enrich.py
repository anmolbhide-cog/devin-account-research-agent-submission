"""Crustdata enrichment for the relationship map. Port of GTM OS lib/network-enrich.ts.

Sources and costs:
  enrich_next    POST /person/enrich through ara.adapters.crustdata (cached 30 days). 25 URLs per call, 1 credit per
                 MATCHED profile (a not_found row is free). A 2,500-row export is 100 calls and ~2,000 credits, so
                 `prioritize` (company keys: the target account, Devin customers and partners, vendor-cluster
                 companies) is enriched first and `n` caps a round; a rep working one account spends a few credits,
                 not the whole export.
  second_degree  POST /person/search at the target account (0.03 cr per profile, cached). LinkedIn's export has no
                 2nd-degree list, so this is the honest proxy: champion-fit people at the account who share an
                 employer with someone the rep knows there.
The live-photo stage of the original (7 credits per person) is not ported.

Inferred: nothing. Rows that fail (rate limit, transport) are marked status="error" with a tries counter and come
back on the next call until MAX_TRIES, exactly as the original.
"""
from __future__ import annotations

import logging
from typing import Any

from ara.adapters.cache import CacheMiss
from ara.adapters.crustdata import Crustdata, CrustdataError, and_, eq, get_crustdata, in_, or_
from ara.network.connections import (MAX_TRIES, Connection, Enriched, EnrichStats, Job, NetworkMap, School, company_key,
                                     current_company, linkedin_slug)
from ara.schemas import Account, now_iso

__all__ = ["enrich_next", "enrich_stats", "to_enriched", "pending", "second_degree", "matches_account", "BATCH"]

log = logging.getLogger(__name__)
BATCH = 25
ENRICH_FIELDS = ["basic_profile", "professional_network", "experience", "education", "skills", "social_handles"]


# ---------------------------------------------------------------------------------------------------------------
# mapping
# ---------------------------------------------------------------------------------------------------------------
def _domain_of(e: dict[str, Any] | None) -> str | None:
    if not e:
        return None
    if e.get("company_website_domain"):
        return e["company_website_domain"]
    w = (e.get("company_website") or "").lower()
    w = w.replace("https://", "", 1).replace("http://", "", 1)
    if w.startswith("www."):
        w = w[4:]
    import re
    w = re.split(r"[/?#]", w)[0]
    return w or None


def _pic(p: dict[str, Any]) -> str | None:
    bp, pn = p.get("basic_profile") or {}, p.get("professional_network") or {}
    return bp.get("profile_picture_permalink") or pn.get("profile_picture_permalink") or bp.get("profile_picture_url") or pn.get("profile_picture_url") or None


def to_enriched(p: dict[str, Any], status: str = "matched") -> Enriched:
    bp, pn = p.get("basic_profile") or {}, p.get("professional_network") or {}
    emp = (p.get("experience") or {}).get("employment_details") or {}
    cur, past = emp.get("current") or [], emp.get("past") or []

    def job(e: dict[str, Any], current: bool) -> Job:
        return Job(company=e.get("name") or "?", title=e.get("title"), domain=e.get("company_website_domain"),
                   start=e.get("start_date"), end=e.get("end_date"), current=current)

    c0 = cur[0] if cur else None
    return Enriched(
        status=status, pic=_pic(p), headline=bp.get("headline") or pn.get("headline"),
        title=bp.get("current_title") or (c0 or {}).get("title"), location=(bp.get("location") or {}).get("raw"),
        company=(c0 or {}).get("name"), domain=_domain_of(c0), logo=(c0 or {}).get("company_profile_picture_permalink") or None,
        summary=(bp.get("summary") or "")[:600] or None,
        schools=[School(school=s["school"], degree=s.get("degree") or None, field=s.get("field_of_study") or None,
                        start=s.get("start_year"), end=s.get("end_year"), logo=s.get("institute_logo_permalink") or None)
                 for s in ((p.get("education") or {}).get("schools") or []) if s.get("school")],
        jobs=([job(e, True) for e in cur if e.get("name")] + [job(e, False) for e in past if e.get("name")])[:12],
        skills=((p.get("skills") or {}).get("professional_network_skills") or [])[:15],
        followers=pn.get("followers"), at=now_iso())


def _empty(status: str, tries: int | None = None) -> Enriched:
    return Enriched(status=status, at=now_iso(), tries=tries)  # type: ignore[arg-type]


def _slug(u: str | None) -> str:
    return linkedin_slug(u) or ""


def _enrich_batch(cd: Crustdata, urls: list[str]) -> dict[str, Enriched]:
    by_slug: dict[str, Enriched] = {}
    rows = cd.person_enrich_batch(urls, fields=ENRICH_FIELDS)
    for row in rows or []:
        matches = row.get("matches") or []
        p = (matches[0] or {}).get("person_data") if matches else None
        key = _slug(row.get("matched_on")) or _slug(((p or {}).get("social_handles") or {}).get("professional_network_identifier", {}).get("profile_url"))
        if not key:
            continue
        status = row.get("match_status")
        if p and status != "not_found":
            by_slug[key] = to_enriched(p, "redacted" if status == "redacted" else "matched")
        else:
            by_slug[key] = _empty("redacted" if status == "redacted" else "not_found")
    return by_slug


# ---------------------------------------------------------------------------------------------------------------
# pending logic
# ---------------------------------------------------------------------------------------------------------------
def _failed(c: Connection) -> bool:
    return bool(c.enriched and c.enriched.status == "error" and (c.enriched.tries or 1) < MAX_TRIES)


def pending(c: Connection) -> bool:
    return c.degree == 1 and (c.enriched is None or _failed(c))


def enrich_stats(m: NetworkMap) -> tuple[int, int]:
    first = [c for c in m.connections if c.degree == 1]
    return sum(1 for c in first if not pending(c)), len(first)


def enrich_next(m: NetworkMap, n: int = 100, prioritize: list[str] | None = None) -> dict[str, Any]:
    """Enrich up to `n` more 1st-degree rows: never-tried first, then rate-limited ones (up to MAX_TRIES).
    `prioritize` is a list of company keys (see connections.company_key) enriched before everyone else, so a rep
    can enrich just the people at one account for a handful of credits (1 credit per matched profile).
    Mutates and returns {updated: [ids], credits, throttled, done, total}; the caller saves the map."""
    cd = get_crustdata()
    todo = [c for c in m.connections if c.degree == 1 and c.enriched is None] + [c for c in m.connections if c.degree == 1 and _failed(c)]
    if prioritize:
        # ordered: the first key (the account itself) outranks the rest (customers, partners, vendor clusters)
        rank: dict[str, int] = {}
        for k in prioritize:
            ck = company_key(k)
            if ck and ck not in rank:
                rank[ck] = len(rank)
        todo.sort(key=lambda c: rank.get(company_key(current_company(c)), len(rank)))
    todo = todo[:n]
    updated: list[str] = []
    credits0 = cd.ledger.crustdata_credits
    throttled = False
    with_url = [c for c in todo if c.url]
    for c in todo:
        if not c.url:
            c.enriched = _empty("not_found")
            updated.append(c.id)
    for i in range(0, len(with_url), BATCH):
        batch = with_url[i:i + BATCH]
        try:
            res = _enrich_batch(cd, [c.url for c in batch if c.url])
        except (CrustdataError, CacheMiss) as e:
            log.warning("network enrich: %s", str(e)[:160])
            for c in batch:
                c.enriched = _empty("error", tries=((c.enriched.tries if c.enriched else 0) or 0) + 1)
                updated.append(c.id)
            throttled = True
            break
        for c in batch:
            c.enriched = res.get(_slug(c.url)) or _empty("not_found")
            updated.append(c.id)
    credits = round(cd.ledger.crustdata_credits - credits0, 2)
    done, total = enrich_stats(m)
    m.enrich = EnrichStats(done=done, total=total, credits=round(m.enrich.credits + credits, 2), at=now_iso())
    log.info("network enrich: %d rows, %.1f credits, throttled=%s (%d/%d)", len(updated), credits, throttled, done, total)
    return {"updated": updated, "credits": credits, "throttled": throttled, "done": done, "total": total}


# ---------------------------------------------------------------------------------------------------------------
# 2nd degree (account scoped)
# ---------------------------------------------------------------------------------------------------------------
def matches_account(c: Connection, account: Account) -> bool:
    """Current employer is the account: company_key match on name/aliases/domain stem, or domain match when enriched."""
    names = {company_key(account.name), company_key(account.domain.split(".")[0])} | {company_key(a) for a in account.aliases}
    names.discard("")
    k = company_key(current_company(c))
    if k and any(k == x or k.startswith(x + " ") or x.startswith(k + " ") for x in names):
        return True
    if c.enriched and c.enriched.domain and c.enriched.domain.lower().removeprefix("www.") == account.domain.lower():
        return True
    return False


SEARCH_FIELDS = ["basic_profile.name", "basic_profile.current_title", "basic_profile.headline", "basic_profile.profile_picture_permalink",
                 "basic_profile.location.raw", "basic_profile.normalized_title", "social_handles.professional_network_identifier",
                 "experience.employment_details.current.name", "experience.employment_details.current.title",
                 "experience.employment_details.current.seniority_level", "experience.employment_details.current.company_website",
                 "experience.employment_details.current.crustdata_company_id", "education.schools.school"]


def second_degree(m: NetworkMap, icp_text: str | None, account: Account, limit: int = 40, min_fit: float = 0.5) -> dict[str, Any]:
    """Champion-fit people at the account (persona model, no model call) reachable through the rep's connections
    there. Adds degree-2 rows with `via` = the ids of the rep's connections at the account. Needs
    account.crustdata_company_id. Returns {added: [ids], credits, seeds: [ids]}."""
    from ara.researchers.org import score_persona
    seeds = [c for c in m.connections if c.degree == 1 and matches_account(c, account)]
    if not seeds or not account.crustdata_company_id:
        return {"added": [], "credits": 0.0, "seeds": [c.id for c in seeds]}
    cd = get_crustdata()
    credits0 = cd.ledger.crustdata_credits
    filters = and_(eq("experience.employment_details.current.company_id", account.crustdata_company_id),
                   or_(in_("experience.employment_details.current.seniority_level", ["CXO", "Vice President", "Director"]),
                       eq("basic_profile.normalized_title.department", "Engineering & Technology")))
    try:
        r = cd.person_search(filters, fields=SEARCH_FIELDS, limit=max(1, min(100, limit * 2)))
    except (CrustdataError, CacheMiss) as e:
        log.warning("network second_degree: %s", str(e)[:160])
        return {"added": [], "credits": 0.0, "seeds": [c.id for c in seeds]}
    known = {_slug(c.url) for c in m.connections if c.url}
    added: list[str] = []
    via = [c.id for c in seeds]
    rows: list[tuple[float, Connection]] = []
    for p in r.get("profiles") or []:
        url = ((p.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url")
        s = _slug(url)
        if not s or s in known:
            continue
        known.add(s)
        bp = p.get("basic_profile") or {}
        cur = ((p.get("experience") or {}).get("employment_details") or {}).get("current") or []
        c0 = cur[0] if cur else {}
        nt = bp.get("normalized_title") or {}
        title = bp.get("current_title") or c0.get("title")
        _, fit, _ = score_persona(title, c0.get("seniority_level"), nt.get("department"), nt.get("sub_department"))
        if fit < min_fit:
            continue
        name = bp.get("name") or "?"
        parts = name.split(" ")
        rows.append((fit, Connection(
            id=f"in/{s}", name=name, first=parts[0], last=" ".join(parts[1:]), url=f"https://www.linkedin.com/in/{s}/",
            company=c0.get("name") or account.name, position=title, degree=2, via=via,
            enriched=Enriched(status="matched", pic=bp.get("profile_picture_permalink") or None, headline=bp.get("headline"), title=title,
                              location=(bp.get("location") or {}).get("raw"), company=c0.get("name") or account.name, domain=_domain_of(c0) or account.domain,
                              schools=[School(school=x["school"]) for x in ((p.get("education") or {}).get("schools") or []) if x.get("school")],
                              jobs=[Job(company=c0.get("name") or account.name or "?", title=title, domain=_domain_of(c0), current=True)]))))
    rows.sort(key=lambda x: -x[0])
    keep = [c for _, c in rows[:limit]]
    m.connections = [c for c in m.connections if not (c.degree == 2 and any(v in via for v in c.via))] + keep
    added = [c.id for c in keep]
    credits = round(cd.ledger.crustdata_credits - credits0, 2)
    m.second.at, m.second.question, m.second.count = now_iso(), icp_text or f"champion-fit people at {account.name or account.domain}", len(added)
    log.info("network second_degree %s: %d seeds -> %d added (%.2f credits)", account.domain, len(seeds), len(added), credits)
    return {"added": added, "credits": credits, "seeds": via}
