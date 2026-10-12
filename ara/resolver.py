"""Account resolution: a domain, URL, or company name -> Account.

Sources: Crustdata identify (free) + one company_enrich (2 credits, 4 with technographics; shared with the
company researcher through the cache), SEC ticker file (free), GitHub org lookup (free), one web search for the
GitHub org (1 Crustdata credit when no Parallel/Exa key).

What is inferred: github_org (a github.com URL whose org slug resembles the company, verified against the GitHub
org's homepage/name), and the pick among multiple name matches (domain contains the query token, else largest
headcount). resolution_confidence: 0.95 domain match with confidence 1.0; 0.7 name match; 0.4 web guess only.
"""
from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urlparse

from ara.adapters import edgar, github_api, web
from ara.adapters.cache import CacheMiss
from ara.adapters.crustdata import CrustdataError, get_crustdata
from ara.facts.store import get_store
from ara.schemas import Account

log = logging.getLogger(__name__)

__all__ = ["ENRICH_FIELDS", "RESERVED_GITHUB_PATHS", "guess_github_org", "normalize_domain", "resolve"]

# One enrich call shared by resolver and researcher (identical body => one cache entry => paid once).
ENRICH_FIELDS = ["basic_info", "revenue", "headcount", "funding", "hiring", "technographics", "competitors",
                 "news", "people", "locations", "taxonomy"]

RESERVED_GITHUB_PATHS = {
    "orgs", "topics", "search", "features", "marketplace", "login", "join", "about", "blog", "explore", "sponsors",
    "settings", "apps", "collections", "trending", "site", "contact", "pricing", "readme", "events", "enterprise",
    "security", "team", "customer-stories", "mobile", "new", "notifications", "pulls", "issues", "codespaces",
    "copilot", "signup", "github", "resources", "solutions", "education", "premium-support", "advisories",
}
_NAME_SUFFIXES = {"inc", "corp", "co", "company", "corporation", "ltd", "plc", "llc", "holdings", "group", "the",
                  "limited", "motor", "motors", "technologies", "technology", "labs", "software", "systems"}


def normalize_domain(query: str) -> str | None:
    """'https://www.Ford.com/about' -> 'ford.com'. Returns None when the query is not a domain or URL."""
    q = query.strip().lower()
    if not q or " " in q:
        return None
    if "://" in q:
        host = urlparse(q).netloc
    else:
        host = q.split("/")[0]
    host = host.split("@")[-1].split(":")[0]
    host = host.removeprefix("www.")
    if "." not in host or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host):
        return None
    return host


def _tokens(s: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", (s or "").lower()) if t not in _NAME_SUFFIXES]


def _range_upper(rng: str | None) -> int:
    if not rng:
        return 0
    nums = [int(x) for x in re.findall(r"\d+", rng.replace(",", ""))]
    if not nums:
        return 0
    return nums[-1] * (10 if rng.strip().endswith("+") else 1)


def _pick_match(matches: list[dict[str, Any]], query: str) -> tuple[dict[str, Any] | None, str]:
    """Among several identify matches choose the one whose domain contains the query token, else largest headcount."""
    if not matches:
        return None, ""
    if len(matches) == 1:
        return matches[0], ""
    qtoks = _tokens(query) or [query.lower()]
    for m in matches:
        dom = ((m.get("company_data") or {}).get("basic_info") or {}).get("primary_domain") or ""
        if any(t in dom.lower() for t in qtoks):
            return m, f"{len(matches)} name matches; chose the one whose domain ({dom}) contains the query token."
    best = max(matches, key=lambda m: _range_upper(((m.get("company_data") or {}).get("basic_info") or {}).get("employee_count_range")))
    bi = (best.get("company_data") or {}).get("basic_info") or {}
    return best, f"{len(matches)} name matches, none with the query in its domain; chose the largest headcount ({bi.get('employee_count_range')})."


def _identify(domain: str | None, name: str | None) -> list[dict[str, Any]]:
    cd = get_crustdata()
    try:
        out = cd.identify(domain=domain) if domain else cd.identify(name=name)
    except (CrustdataError, CacheMiss) as e:
        log.warning("identify failed for %s: %s", domain or name, str(e)[:160])
        return []
    matches: list[dict[str, Any]] = []
    for row in out or []:
        for m in row.get("matches") or []:
            if (m.get("company_data") or {}).get("crustdata_company_id"):
                matches.append(m)
    return matches


def _resembles(org: str, name: str, domain: str) -> bool:
    o = re.sub(r"[^a-z0-9]", "", org.lower())
    base = domain.split(".")[0]
    if len(base) >= 3 and (base in o or o in base):
        return True
    toks = [t for t in _tokens(name) if len(t) >= 3]
    return bool(toks) and (all(t in o for t in toks) or (len(toks) >= 1 and toks[0] == o))


def guess_github_org(name: str, domain: str) -> tuple[str | None, str]:
    """(org, rationale). Candidates from a github.com-restricted web search plus slug guesses; each is verified
    through the GitHub org endpoint (homepage domain == account domain, or org name resembles the company)."""
    candidates: list[str] = []
    try:
        for r in web.search(f"{name} github", domains=["github.com"], limit=8):
            path = urlparse(r.url).path.strip("/").split("/")
            if path and path[0].lower() not in RESERVED_GITHUB_PATHS:
                candidates.append(path[0])
    except Exception as e:  # noqa: BLE001
        log.warning("github org web search failed: %s", str(e)[:160])
    base = domain.split(".")[0]
    name_slug = re.sub(r"[^a-z0-9]", "", name.lower())
    name_dash = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    for s in (base, name_slug, name_dash):
        if s and s not in candidates:
            candidates.append(s)
    seen: set[str] = set()
    tried = 0
    for c in candidates:
        key = c.lower()
        if key in seen or not _resembles(c, name, domain):
            continue
        seen.add(key)
        if tried >= 4:
            break
        tried += 1
        prof = github_api.org_profile(c)
        if not prof:
            continue
        blog_dom = web.domain_of(prof.get("blog") or "")
        if blog_dom and (blog_dom == domain or blog_dom.endswith("." + domain) or domain.endswith("." + blog_dom)):
            return prof["login"], f"GitHub org {prof['login']} verified: homepage {prof.get('blog')} matches {domain}."
        if _resembles(prof.get("name") or prof["login"], name, domain) and _tokens(prof.get("name") or "") == _tokens(name):
            return prof["login"], f"GitHub org {prof['login']} verified: org name '{prof.get('name')}' matches company name."
    return None, "No GitHub org found whose homepage or name matches the company."


def resolve(query: str) -> Account:
    """Domain, URL, or company name -> Account (persisted via store.put_account)."""
    query = query.strip()
    domain = normalize_domain(query)
    rationale: list[str] = []
    matches = _identify(domain, None) if domain else []
    matched_on = "domain" if matches else None
    if not matches:
        name_q = query if not domain else domain.split(".")[0]
        matches = _identify(None, name_q)
        matched_on = "name" if matches else None
    match, pick_note = _pick_match(matches, query)
    if pick_note:
        rationale.append(pick_note)

    cd_data = (match or {}).get("company_data") or {}
    bi = cd_data.get("basic_info") or {}
    conf_score = float((match or {}).get("confidence_score") or 0)

    if match:
        if matched_on == "domain" and conf_score >= 0.999:
            confidence = 0.95
            rationale.append(f"Crustdata identify matched on domain {domain} with confidence 1.0.")
        elif matched_on == "domain":
            confidence = 0.8
            rationale.append(f"Crustdata identify matched on domain {domain} with confidence {conf_score:.2f}.")
        else:
            confidence = 0.7
            rationale.append(f"Crustdata identify matched on name '{query}' (confidence {conf_score:.2f}).")
        domain = (bi.get("primary_domain") or domain or "").lower() or domain
    else:
        confidence = 0.0
        rationale.append("Crustdata identify found no match.")
        if not domain:
            try:
                hits = web.search(f"{query} official site", limit=5)
            except Exception:  # noqa: BLE001
                hits = []
            if hits:
                domain = web.domain_of(hits[0].url)
                confidence = 0.4
                rationale.append(f"Domain {domain} guessed from a web search result ({hits[0].url}).")
    if not domain:
        raise ValueError(f"could not resolve '{query}' to a domain")

    name = bi.get("name") or bi.get("profile_name") or (query if not normalize_domain(query) else domain.split(".")[0].title())
    acct = Account(domain=domain, name=name, crustdata_company_id=cd_data.get("crustdata_company_id"),
                   linkedin_url=bi.get("professional_network_url"), linkedin_id=bi.get("professional_network_id"),
                   industries=list(bi.get("industries") or []), employee_range=bi.get("employee_count_range"),
                   description=bi.get("description"))

    # public / ticker / cik
    markets = list(bi.get("markets") or [])
    is_public_cd = (bi.get("company_type") == "Public Company") or bool(markets)
    sec = None
    try:
        sec = edgar.lookup(domain) or edgar.lookup(name)
    except Exception as e:  # noqa: BLE001
        log.warning("edgar lookup failed: %s", str(e)[:160])
    if sec and not _edgar_name_plausible(sec.get("title") or "", name, domain):
        rationale.append(f"EDGAR candidate '{sec.get('title')}' rejected: name does not resemble {name}.")
        sec = None
    acct.is_public = bool(is_public_cd or sec)
    if sec:
        acct.ticker = sec.get("ticker")
        acct.cik = sec.get("cik")
        rationale.append(f"SEC ticker file: {sec.get('title')} ({sec.get('ticker')}, CIK {sec.get('cik')}).")
    elif is_public_cd:
        rationale.append(f"Crustdata says public ({bi.get('company_type')}, markets {markets}) but no SEC ticker match; non-US listing or name mismatch.")

    # hq via enrich (same body as the researcher => one paid call)
    if acct.crustdata_company_id:
        try:
            enr = get_crustdata().company_enrich(acct.crustdata_company_id, ENRICH_FIELDS) or {}
        except (CrustdataError, CacheMiss) as e:
            log.warning("enrich failed in resolver: %s", str(e)[:160])
            enr = {}
        loc = enr.get("locations") or {}
        acct.hq = loc.get("headquarters") or ", ".join(x for x in (loc.get("city"), loc.get("state"), loc.get("country")) if x) or None
        ebi = enr.get("basic_info") or {}
        if not acct.hq and ebi.get("headquarters"):
            acct.hq = ebi.get("headquarters")
        acct.description = acct.description or ebi.get("description")

    # github org
    try:
        org, note = guess_github_org(name, domain)
    except Exception as e:  # noqa: BLE001
        org, note = None, f"GitHub org lookup failed: {str(e)[:120]}"
    acct.github_org = org
    rationale.append(note)

    aliases = {name, bi.get("profile_name"), domain.split(".")[0], acct.ticker, (sec or {}).get("title")}
    acct.aliases = sorted(a for a in aliases if a and a != name)
    acct.resolution_confidence = confidence
    acct.resolution_rationale = " ".join(rationale)
    get_store().put_account(acct)
    log.info("resolved %r -> %s (crustdata %s, cik %s, github %s, conf %.2f)", query, acct.domain,
             acct.crustdata_company_id, acct.cik, acct.github_org, confidence)
    return acct


def _edgar_name_plausible(sec_title: str, name: str, domain: str) -> bool:
    st = _tokens(sec_title)
    nt = _tokens(name)
    base = domain.split(".")[0].lower()
    if not st:
        return False
    if base in st or base == "".join(st)[: len(base)]:
        return True
    return bool(nt) and (nt[0] in st)
