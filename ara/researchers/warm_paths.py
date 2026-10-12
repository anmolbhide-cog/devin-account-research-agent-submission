"""Warm paths into an account: who can introduce us, who already engaged with Cognition, which vendors are close
to the anchors, and which communities the anchors show up in.

Sources and costs (Crustdata):
  (a) person_search: Cognition staff who used to work at the account (alumni_bridge) and account staff who used to
      work at a Devin customer (prior_exposure). 0.03 cr/profile. Tier 2.
  (b) social_post_search: Cognition/Devin posts with reactors at the account (direct_engagement). 0.5 cr/post. Tier 2.
  (c) social_post_list_live with reactors and comments on the top anchors' posts (vendor_cluster, forward direction).
      Expensive on this key: ~11 cr per post (1 cr post + reactor/comment blocks). Tunable with
      ARA_WARM_ENGAGE_ANCHORS (default 5) and ARA_WARM_ENGAGE_POSTS (default 3). Tier 2.
  (d) social_post_search: company posts the account's people react to (vendor_cluster, reverse direction). 0.5 cr/post.
  (e) hashtags and conference names in anchor posts (shared_community). Free (posts cached by org.py). Tier 1.
Mode "watch" runs (a) and (b) only.
  (f) with `rep_id`: the rep's own imported LinkedIn network (ara.network.paths: first_degree, connection_alumni,
      connection_bridge, second_degree; free) and shared background from ara.reps.overlap when that module exists.
  (g) with `rep_id`: profile_similarity (ara.reps.similarity: rep vs each target's enriched profile, 1 cr per target)
      and mutual_connection proxies (ara.reps.mutuals: Crustdata has no connections graph, so these come from post
      engagement and the rep's Connections.csv and are labelled "likely"). ~12 cr per uncached post-engager read;
      capped by ARA_REP_ROUTE_BUDGET (default 60 credits per account).
      Merged with the same dedupe (id, then type/via/target); at equal score the rep's own routes rank first.

What is inferred: every score is computed in code (strength x route availability x relevance, 180-day half-life).
Engager role classes come from ara.researchers.engagers (regex). Reciprocity is only set when the anchor replied under
their own post naming the commenter. Nothing here states a relationship as fact; the route text says "engaged with".
"""
from __future__ import annotations

import logging
import os
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from ara.adapters.cache import CacheMiss
from ara.adapters.crustdata import Crustdata, CrustdataError, and_, eq, get_crustdata, in_, literal
from ara.config import settings
from ara.facts.store import get_store
from ara.researchers.profiles import edge_detail
from ara.researchers.engagers import classify_engager, company_from_headline, normalize_company
from ara.researchers.org import fetch_anchor_posts
from ara.researchers.ties import HALF_LIFE_DAYS, KIND_WEIGHT, Tie, apply_ties, decay, is_icp, tie_phrase
from ara.schemas import Account, Contact, Evidence, RelationshipEdge, WarmPath, stable_id

__all__ = ["find_warm_paths", "_merge_paths", "_rep_profile_paths", "enrich_via_people", "route_availability", "decay",
           "vendor_strength", "BUILTIN_CUSTOMERS", "community_tags", "colleague_routes", "rank_paths", "KIND_WEIGHT", "HALF_LIFE_DAYS"]

log = logging.getLogger(__name__)

COGNITION_DOMAIN = "cognition.com"
COGNITION_NAMES = {"cognition", "cognition ai", "cognition labs", "cognition ai labs", "devin", "windsurf"}

BUILTIN_CUSTOMERS = ["nubank.com.br", "itau.com.br", "ramp.com", "bilt.com", "angellist.com", "ebanx.com", "ripple.com",
                     "fefundinfo.com", "comarch.com", "litera.com", "wpp.com", "ahead.com", "endava.com", "modal.com",
                     "airbyte.com", "gumroad.com", "rohlik.cz"]

DEVIN_GA_DATE = "2024-12-10"  # Devin general availability; fallback when a customer has no conversion proxy

DEVIN_PARTNERS = ["cognizant", "infosys", "endava", "wpp", "ahead", "aws", "amazon web services", "ltm", "ltimindtree"]
DEV_TOOLS = ["gitlab", "github", "atlassian", "datadog", "snowflake", "databricks", "google cloud", "google", "microsoft",
             "hashicorp", "splunk"]
ROLE_WORDS = {"practitioner": "engineer", "eng_leader": "engineering leader", "seller": "sales", "recruiter": "recruiter",
              "media": "media", "other": "other"}
ROLE_WEIGHT = {"practitioner": 1.0, "eng_leader": 1.0, "seller": 0.2, "recruiter": 0.0, "media": 0.0, "other": 0.3}

ENGAGE_ANCHORS = int(os.getenv("ARA_WARM_ENGAGE_ANCHORS", "5"))
ENGAGE_POSTS = int(os.getenv("ARA_WARM_ENGAGE_POSTS", "3"))
ENGAGE_FIELDS = ["share_url", "date_posted", "text", "engagement", "reactors", "comments"]

_EVENT_RX = re.compile(
    r"\b(re:?invent ?\d{0,4}|google ?(cloud )?next ?'?\d{0,4}|kubecon|aws summit|microsoft ignite|ignite ?\d{4}|"
    r"ces ?\d{4}|gartner [a-z&/ ]{0,30}summit|qcon|devopsdays|platformcon|ai4 ?\d{0,4}|nvidia gtc|gtc ?\d{4}|dreamforce|"
    r"web summit|sxsw|kubernetes community days|open source summit|automotive ?ai|autotech|ai summit|data \+ ai summit|"
    r"snowflake summit|github universe|gitlab commit|hashiconf|dash ?\d{4}|build ?\d{4}|ai engineer (world'?s fair|summit))\b",
    re.I,
)
_EVENT_TAG_RX = re.compile(r"#(\w*(con|summit|next|ignite|ces|gtc|reinvent|universe|commit|fair|days|week|expo)\w*\d*)\b", re.I)


# ---------------------------------------------------------------------------------------------------------------
# scoring helpers (code only)
# ---------------------------------------------------------------------------------------------------------------
def route_availability(company: str | None, path_type: str) -> float:
    if path_type in ("alumni_bridge", "direct_engagement", "prior_exposure"):
        return 1.0
    n = normalize_company(company)
    if not n:
        return 0.3
    if n in COGNITION_NAMES:
        return 1.0
    if any(n == p or n.startswith(p + " ") or (len(p) > 3 and p in n) for p in DEVIN_PARTNERS):
        return 0.7
    if any(n == t or n.startswith(t + " ") or (len(t) > 5 and t in n) for t in DEV_TOOLS):
        return 0.5
    return 0.3


def vendor_strength(engagements: list[dict[str, Any]]) -> float:
    """Sum of role_weight x kind_weight x decay, scaled so two fresh eng comments saturate at 1.0."""
    raw = sum(ROLE_WEIGHT.get(e["role_class"], 0.3) * KIND_WEIGHT.get(e["kind"], 1.0) * decay(e.get("at")) for e in engagements)
    return round(min(1.0, raw / 4.0), 3)


def _score(strength: float, availability: float, relevance: float, reciprocity: bool = False) -> float:
    s = strength * availability * relevance * (1.25 if reciprocity else 1.0)
    return round(max(0.0, min(1.0, s)), 3)


def _is_account(company: str | None, account: Account) -> bool:
    n = normalize_company(company)
    if not n:
        return False
    names = {normalize_company(account.name)} | {normalize_company(a) for a in account.aliases}
    names.discard("")
    head = normalize_company(account.domain.split(".")[0])
    return any(n == x or n.startswith(x + " ") or x.startswith(n + " ") for x in names) or n == head or n.startswith(head + " ")


def _is_cognition(company: str | None) -> bool:
    return normalize_company(company) in COGNITION_NAMES


# ---------------------------------------------------------------------------------------------------------------
# customers list
# ---------------------------------------------------------------------------------------------------------------
def _customers() -> dict[str, dict[str, Any]]:
    """domain -> {name, conversion_date_proxy} from context/customers.yaml (agent C), else the built-in list."""
    p: Path = settings.context_dir / "customers.yaml"
    builtin = {d: {"name": d.split(".")[0].title(), "conversion_date_proxy": None} for d in BUILTIN_CUSTOMERS}
    if not p.exists():
        return builtin
    try:
        data = yaml.safe_load(p.read_text()) or {}
    except yaml.YAMLError:
        return builtin
    found: dict[str, dict[str, Any]] = {}

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            d = x.get("domain")
            if isinstance(d, str) and "." in d:
                found[d.strip().lower()] = {"name": x.get("name"), "conversion_date_proxy": str(x.get("conversion_date_proxy") or "")[:10] or None}
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(data)
    return found or builtin


def _customer_domains() -> list[str]:
    return sorted(_customers())


def _company_id(cd: Crustdata, domain: str) -> tuple[int | None, str | None]:
    try:
        r = cd.identify(domain=domain)
        cdata = r[0]["matches"][0]["company_data"]
        return cdata["crustdata_company_id"], cdata["basic_info"]["name"]
    except (CacheMiss, CrustdataError, KeyError, IndexError, TypeError) as e:
        log.info("identify %s: no match (%s)", domain, type(e).__name__)
        return None, None


def _company_ids(cd: Crustdata, domains: list[str]) -> dict[str, tuple[int, str]]:
    """Batched identify (free endpoint, but rate limited well below the client's 'free' class): 20 domains per call,
    cached 90 days; falls back to per-domain lookups for any batch that fails."""
    out: dict[str, tuple[int, str]] = {}
    for i in range(0, len(domains), 20):
        batch = domains[i:i + 20]
        try:
            resp = cd._post("/company/identify", {"domains": batch}, "enrich", ttl_days=90)
        except (CacheMiss, CrustdataError) as e:
            log.warning("batched identify failed (%s); falling back per domain", type(e).__name__)
            for d in batch:
                cid, name = _company_id(cd, d)
                if cid:
                    out[d] = (cid, name or d)
            continue
        for row in resp or []:
            try:
                cdata = row["matches"][0]["company_data"]
                dom = (row.get("matched_on") or cdata["basic_info"].get("primary_domain") or "").lower()
                out[dom] = (cdata["crustdata_company_id"], cdata["basic_info"]["name"])
            except (KeyError, IndexError, TypeError):
                continue
    log.info("identified %d of %d customer domains", len(out), len(domains))
    return out


PERSON_FIELDS = ["basic_profile.name", "basic_profile.current_title", "basic_profile.headline",
                 "social_handles.professional_network_identifier",
                 "experience.employment_details.current.title", "experience.employment_details.current.name",
                 "experience.employment_details.current.crustdata_company_id",
                 "experience.employment_details.past.title", "experience.employment_details.past.name",
                 "experience.employment_details.past.crustdata_company_id", "experience.employment_details.past.end_date"]


def _people(cd: Crustdata, filters: dict, limit: int, label: str) -> list[dict]:
    try:
        r = cd.person_search(filters, fields=PERSON_FIELDS, limit=limit)
    except CacheMiss:
        log.warning("offline: no cached person_search for %s", label)
        return []
    profiles = r.get("profiles") or []
    log.info("person_search[%s] -> %d (total %s)", label, len(profiles), r.get("total_count"))
    return profiles


def _url(p: dict) -> str | None:
    return ((p.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url")


def _jobs(p: dict, which: str) -> list[dict]:
    return (((p.get("experience") or {}).get("employment_details") or {}).get(which)) or []


# ---------------------------------------------------------------------------------------------------------------
# (a) alumni bridge and prior exposure
# ---------------------------------------------------------------------------------------------------------------
def _alumni_and_exposure(cd: Crustdata, account: Account, contacts_by_id: dict[str, Contact]) -> list[WarmPath]:
    paths: list[WarmPath] = []
    cog_id, _ = _company_id(cd, COGNITION_DOMAIN)
    acct_id = account.crustdata_company_id
    if cog_id and acct_id:
        for p in _people(cd, and_(eq("experience.employment_details.current.company_id", cog_id),
                                  eq("experience.employment_details.past.company_id", acct_id)), 20, "alumni_bridge"):
            name = (p.get("basic_profile") or {}).get("name") or "?"
            past = next((j for j in _jobs(p, "past") if j.get("crustdata_company_id") == acct_id), {})
            title = (p.get("basic_profile") or {}).get("current_title")
            ev = Evidence(source="crustdata.person_search", tier=2, url=_url(p),
                          quote=f"{name}: {title} at Cognition; previously {past.get('title')} at {past.get('name')}",
                          observed_at=(past.get("end_date") or None), extractor="ara.researchers.warm_paths:alumni_bridge")
            strength = decay(past.get("end_date")) if past.get("end_date") else 0.7
            paths.append(WarmPath(
                id=stable_id(account.domain, "alumni_bridge", _url(p) or name), account_domain=account.domain,
                type="alumni_bridge", target_contact_id=None, via=f"{name} ({title}, Cognition; ex-{account.name})",
                via_url=_url(p),
                route=f"Ask {name} at Cognition, formerly {past.get('title') or 'at'} {account.name}, who they still know there and for a warm intro.",
                suggested_ask=f"Who on the {account.name} engineering side would you introduce us to, and what did they care about when you were there?",
                score=_score(max(0.5, strength), 1.0, 1.0), evidence=[ev]))
    # prior exposure: current account staff who worked at a Devin customer
    customers = _customers()
    cust: dict[int, dict[str, Any]] = {}
    for d, (cid, cname) in _company_ids(cd, sorted(customers)).items():
        if cid and cid != acct_id:
            cust[cid] = {"name": customers.get(d, {}).get("name") or cname or d,
                         "since": customers.get(d, {}).get("conversion_date_proxy") or DEVIN_GA_DATE}
    if cust and acct_id:
        from ara.researchers.org import load_personas, off_domain_multiplier
        personas = load_personas()
        base = and_(eq("experience.employment_details.current.company_id", acct_id),
                    in_("experience.employment_details.past.company_id", list(cust.keys())))
        profiles = _people(cd, and_(base, in_("experience.employment_details.current.seniority_level", ["CXO", "Vice President", "Director"])), 30, "prior_exposure:leaders")
        profiles += _people(cd, and_(base, eq("basic_profile.normalized_title.department", "Engineering & Technology")), 30, "prior_exposure:eng")
        seen: set[str] = set()
        exposure: list[WarmPath] = []
        for p in profiles:
            pid = str(p.get("crustdata_person_id"))
            if pid in seen:
                continue
            seen.add(pid)
            name = (p.get("basic_profile") or {}).get("name") or "?"
            bp = p.get("basic_profile") or {}
            title = bp.get("current_title")
            past = [j for j in _jobs(p, "past") if j.get("crustdata_company_id") in cust]
            # They must have been at the customer while Devin was there: end date on/after the customer's conversion proxy
            # (90-day grace). Unknown end dates are kept at reduced relevance.
            def _overlaps(j: dict) -> bool | None:
                end = (j.get("end_date") or "")[:10]
                if not end:
                    return None
                since = cust[j["crustdata_company_id"]]["since"]
                return end >= _shift(since, -90)
            past = [j for j in past if _overlaps(j) is not False]
            if not past:
                continue
            j = sorted(past, key=lambda x: x.get("end_date") or "", reverse=True)[0]
            customer = cust[j["crustdata_company_id"]]["name"]
            role_class = classify_engager(name, bp.get("headline"), title, account.name)
            in_map = pid in contacts_by_id
            relevance = (1.0 if role_class in ("eng_leader", "practitioner") else 0.3) * (1.0 if in_map else 0.7)
            relevance *= off_domain_multiplier(title, None, personas)
            if _overlaps(j) is None:
                relevance *= 0.6
            ev = Evidence(source="crustdata.person_search", tier=2, url=_url(p),
                          quote=f"{name}: {title} at {account.name}; previously {j.get('title')} at {j.get('name')} until {(j.get('end_date') or 'unknown')[:10]}",
                          observed_at=(j.get("end_date") or None), extractor="ara.researchers.warm_paths:prior_exposure")
            exposure.append(WarmPath(
                id=stable_id(account.domain, "prior_exposure", pid), account_domain=account.domain, type="prior_exposure",
                target_contact_id=pid if in_map else None,
                via=f"{name} ({title}), formerly at {customer}", via_url=_url(p),
                route=f"Open with {name}'s time at {customer}, a Devin customer, and ask what they saw of Devin there before pitching.",
                suggested_ask=f"You were at {customer} around the time they rolled out Devin. Worth comparing notes on whether the same playbooks fit {account.name}?",
                score=_score(max(0.5, decay(j.get("end_date"))) if j.get("end_date") else 0.6, 1.0, relevance), evidence=[ev]))
        exposure.sort(key=lambda w: w.score, reverse=True)
        paths += exposure[:10]
    return paths


def _shift(iso: str, days: int) -> str:
    from datetime import timedelta
    try:
        return (date.fromisoformat(iso[:10]) + timedelta(days=days)).isoformat()
    except ValueError:
        return DEVIN_GA_DATE


# ---------------------------------------------------------------------------------------------------------------
# (b) direct engagement with Cognition posts
# ---------------------------------------------------------------------------------------------------------------
POST_SEARCH_FIELDS = ["share_url", "date_posted", "text", "actor.name", "actor.company_name", "actor.professional_network_url",
                      "reactors.reactor.name", "reactors.reactor.professional_network_url", "reactors.reactor.headline",
                      "reactors.reactor.company", "comments.commenter.name", "comments.commenter.headline",
                      "comments.commenter.professional_network_url", "comments.commenter.company", "comments.comment_text"]


def _direct_engagement(cd: Crustdata, account: Account, contacts_by_id: dict[str, Contact]) -> tuple[list[WarmPath], list[RelationshipEdge]]:
    paths: list[WarmPath] = []
    edges: list[RelationshipEdge] = []
    acct_name = account.name or account.domain
    queries = [
        ("cognition_reactors", and_(eq("actor.company_name", "Cognition"), eq("reactors.company", acct_name))),
        ("devin_text_reactors", and_(eq("actor.company_name", "Cognition"), literal("text", "Devin"), eq("reactors.company", acct_name))),
        ("cognition_commenters", and_(eq("actor.company_name", "Cognition"), eq("comments.company", acct_name))),
    ]
    seen_posts: set[str] = set()
    by_url: dict[str, Contact] = {c.linkedin_url: c for c in contacts_by_id.values() if c.linkedin_url}
    by_name: dict[str, Contact] = {c.name.lower(): c for c in contacts_by_id.values()}
    for label, f in queries:
        try:
            r = cd.social_post_search(f, fields=POST_SEARCH_FIELDS, limit=10, sorts=[{"field": "date_posted", "order": "desc"}])
        except CacheMiss:
            log.warning("offline: no cached social_post_search for %s", label)
            continue
        posts = r.get("posts") or []
        log.info("social_post_search[%s] -> %d (total %s)", label, len(posts), r.get("total_count"))
        for post in posts:
            url = post.get("share_url") or ""
            if url in seen_posts:
                continue
            seen_posts.add(url)
            at = (post.get("date_posted") or "")[:10] or None
            actor = post.get("actor") or {}
            engs: list[tuple[dict, str, str | None]] = []
            for rx in post.get("reactors") or []:
                engs.append((rx.get("reactor") or {}, "reaction", None, rx.get("reaction_type")))
            for cm in post.get("comments") or []:
                engs.append((cm.get("commenter") or {}, "comment", cm.get("comment_text"), None))
            for person, kind, text, rtype in engs:
                if not _is_account(person.get("company"), account) and not _is_account(company_from_headline(person.get("headline")), account):
                    continue
                name = person.get("name") or "?"
                purl = person.get("professional_network_url")
                rc = classify_engager(name, person.get("headline"), None, person.get("company"))
                edges.append(RelationshipEdge(src_name=name, src_url=purl, src_company=acct_name, src_role_class=rc,
                                              dst_name=actor.get("name") or "Cognition", dst_url=actor.get("professional_network_url"),
                                              dst_company="Cognition", kind=kind, post_url=url, at=at,
                                              **edge_detail(person, kind, text, post.get("text"), rtype)))
                target = by_url.get(purl or "") or by_name.get(name.lower())
                relevance = 1.0 if rc in ("eng_leader", "practitioner") else 0.4 if rc == "other" else 0.2
                strength = min(1.0, (0.9 if kind == "comment" else 0.7) * (0.5 + 0.5 * decay(at)))
                ev = Evidence(source="crustdata.social_post_search", tier=2, url=url,
                              quote=(text or f"{name} reacted to a Cognition post: " + " ".join((post.get("text") or "").split()[:30]))[:400],
                              observed_at=at, extractor=f"ara.researchers.warm_paths:{label}")
                paths.append(WarmPath(
                    id=stable_id(account.domain, "direct_engagement", purl or name, url), account_domain=account.domain,
                    type="direct_engagement", target_contact_id=target.id if target else None,
                    via=f"{name} ({person.get('headline') or ''})"[:160], via_url=purl,
                    route=f"{name} {'commented on' if kind == 'comment' else 'reacted to'} a Cognition post on {at}; open by picking up that post, not with a pitch.",
                    suggested_ask="You engaged with our post on Devin; what prompted it, and is anyone on your team already trying autonomous agents on real backlog?",
                    score=_score(strength, 1.0, relevance, reciprocity=(kind == "comment")), reciprocity=(kind == "comment"), evidence=[ev]))
    return paths, edges


# ---------------------------------------------------------------------------------------------------------------
# (c) vendor cluster, forward: who engages with the anchors
# ---------------------------------------------------------------------------------------------------------------
def _engagement_posts(cd: Crustdata, anchor: Contact) -> list[dict]:
    if not anchor.linkedin_url:
        return []
    try:
        r = cd.social_post_list_live(anchor.linkedin_url, limit=ENGAGE_POSTS, fields=ENGAGE_FIELDS, max_reactors=60, max_comments=30)
    except CacheMiss:
        log.warning("offline: no cached engagement posts for %s", anchor.name)
        return []
    posts = r.get("posts") or [] if isinstance(r, dict) else []
    log.info("social_post_list_live(engagement) %s -> %d posts", anchor.name, len(posts))
    return posts


def _first_name(name: str) -> str:
    return re.sub(r"[^a-z]", "", (name.split() or [""])[0].lower())


def _forward_cluster(cd: Crustdata, account: Account, anchors: list[Contact]) -> tuple[list[WarmPath], list[RelationshipEdge]]:
    edges: list[RelationshipEdge] = []
    paths: list[WarmPath] = []
    # vendor key -> engagements; direct (Cognition) engagers handled separately
    vendors: dict[str, dict[str, Any]] = defaultdict(lambda: {"display": "", "engs": [], "anchors": set(), "urls": set(),
                                                             "reciprocity": False, "eng_leader": False, "names": set()})
    direct: list[tuple[Contact, dict, str, str, str | None, str | None]] = []
    for a in anchors[:ENGAGE_ANCHORS]:
        for post in _engagement_posts(cd, a):
            url = post.get("share_url")
            at = (post.get("date_posted") or "")[:10] or None
            replies = [c for c in post.get("comments") or [] if _first_name((c.get("commenter") or {}).get("name") or "") == _first_name(a.name)]
            reply_text = " ".join((c.get("comment_text") or "") for c in replies).lower()
            engs: list[tuple[dict, str, str | None, str | None, str | None]] = []
            for rx in post.get("reactors") or []:
                engs.append((rx.get("reactor") or {}, "reaction", None, at, rx.get("reaction_type")))
            for cm in post.get("comments") or []:
                person = cm.get("commenter") or {}
                if _first_name(person.get("name") or "") == _first_name(a.name):
                    continue  # the anchor's own replies become reply edges below
                engs.append((person, "comment", cm.get("comment_text"), (cm.get("created_at") or "")[:10] or at, None))
            for person, kind, text, when, rtype in engs:
                if (person.get("actor_type") or "person") != "person":
                    continue
                name = person.get("name") or "?"
                headline = person.get("headline")
                company = person.get("company") or company_from_headline(headline)
                rc = classify_engager(name, headline, person.get("title"), company)
                purl = person.get("professional_network_url")
                edges.append(RelationshipEdge(src_name=name, src_url=purl, src_company=company, src_role_class=rc,
                                              dst_name=a.name, dst_url=a.linkedin_url, dst_company=account.name,
                                              kind=kind, post_url=url, at=when, **edge_detail(person, kind, text, post.get("text"), rtype)))
                replied = kind == "comment" and bool(_first_name(name)) and _first_name(name) in reply_text
                if replied:
                    edges.append(RelationshipEdge(src_name=a.name, src_url=a.linkedin_url, src_company=account.name,
                                                  src_role_class="eng_leader", dst_name=name, dst_url=purl, dst_company=company,
                                                  kind="reply", post_url=url, at=when, src_photo_url=a.photo_url,
                                                  text=" ".join(c.get("comment_text") or "" for c in replies).strip()[:600] or None))
                if _is_cognition(company):
                    direct.append((a, person, kind, url or "", text, when))
                    continue
                if not company or _is_account(company, account):
                    continue
                key = normalize_company(company)
                v = vendors[key]
                v["display"] = v["display"] or company
                v["engs"].append({"role_class": rc, "kind": kind, "at": when, "name": name, "anchor": a.name, "headline": headline, "url": purl, "post": url})
                v["anchors"].add(a.name)
                v["urls"].add(url)
                v["names"].add(name)
                v["reciprocity"] = v["reciprocity"] or replied
                v["eng_leader"] = v["eng_leader"] or rc == "eng_leader"
    for key, v in vendors.items():
        strength = vendor_strength(v["engs"])
        if strength <= 0:
            continue
        avail = route_availability(v["display"], "vendor_cluster")
        relevance = 1.0 if v["eng_leader"] else 0.8 if any(e["role_class"] == "practitioner" for e in v["engs"]) else 0.4
        score = _score(strength, avail, relevance, v["reciprocity"])
        if score < 0.05:
            continue
        useful = [e for e in v["engs"] if ROLE_WEIGHT.get(e["role_class"], 0) >= 1.0]
        who = ", ".join(sorted({f"{e['name']} ({ROLE_WORDS.get(e['role_class'], 'other')})" for e in (useful or v["engs"])})[:3])
        anchors_txt = ", ".join(sorted(v["anchors"]))
        evidence = [Evidence(source="crustdata.social_post_list_live", tier=2, url=e["post"],
                             quote=f"{e['name']} ({e['headline'] or ''}) {e['kind']} on {e['anchor']}'s post"[:300],
                             observed_at=e["at"], extractor="ara.researchers.warm_paths:_forward_cluster") for e in v["engs"][:8]]
        tier_txt = "a Devin partner" if avail >= 0.7 else "a dev-tools vendor" if avail >= 0.5 else "a vendor"
        paths.append(WarmPath(
            id=stable_id(account.domain, "vendor_cluster", key), account_domain=account.domain, type="vendor_cluster",
            target_contact_id=next((a.id for a in anchors if a.name in v["anchors"]), None),
            via=v["display"], via_url=None,
            route=(f"{v['display']} ({tier_txt}) people engaged with {anchors_txt}'s posts: {who}. Ask the {v['display']} team "
                   f"covering {account.name} to put us in the same room, or reference the shared thread when reaching out.")[:400],
            suggested_ask=f"Would you introduce us to {anchors_txt.split(',')[0]} at {account.name}, or co-host a working session on autonomous engineering with them?",
            score=score, reciprocity=v["reciprocity"], evidence=evidence))
    for a, person, kind, url, text, when in direct:
        name = person.get("name") or "?"
        purl = person.get("professional_network_url")
        ev = Evidence(source="crustdata.social_post_list_live", tier=2, url=url, quote=(text or f"{name} {kind} on {a.name}'s post")[:300],
                      observed_at=when, extractor="ara.researchers.warm_paths:_forward_cluster")
        paths.append(WarmPath(
            id=stable_id(account.domain, "direct_engagement", purl or name, url), account_domain=account.domain,
            type="direct_engagement", target_contact_id=a.id, via=f"{name} (Cognition)", via_url=purl,
            route=f"{name} from Cognition already {kind}ed on {a.name}'s post on {when}; have {name} make the first touch.",
            suggested_ask=f"{name}, you engaged with {a.name}'s post; would you send the first note and loop us in?",
            score=_score(0.9 if kind == "comment" else 0.7, 1.0, 1.0), reciprocity=False, evidence=[ev]))
    paths.sort(key=lambda p: p.score, reverse=True)
    return paths[:15] + [p for p in paths[15:] if p.type == "direct_engagement"], edges


# ---------------------------------------------------------------------------------------------------------------
# (d) reverse: company posts the account's engineers react to
# ---------------------------------------------------------------------------------------------------------------
REVERSE_FIELDS = ["share_url", "date_posted", "actor.company_name", "actor.name", "actor.professional_network_url",
                  "reactors.reactor.name", "reactors.reactor.company", "reactors.reactor.headline", "reactors.reactor.professional_network_url"]
REVERSE_LIMIT = int(os.getenv("ARA_WARM_REVERSE_LIMIT", "40"))


def _reverse_cluster(cd: Crustdata, account: Account, anchors: list[Contact]) -> tuple[list[WarmPath], list[RelationshipEdge]]:
    acct_name = account.name or account.domain
    try:
        r = cd.social_post_search(and_(eq("reactors.company", acct_name), eq("actor.actor_type", "company")),
                                  fields=REVERSE_FIELDS, limit=REVERSE_LIMIT, sorts=[{"field": "date_posted", "order": "desc"}])
    except CacheMiss:
        log.warning("offline: no cached reverse post search")
        return [], []
    posts = r.get("posts") or []
    log.info("social_post_search[reverse] -> %d (total %s)", len(posts), r.get("total_count"))
    edges: list[RelationshipEdge] = []
    vendors: dict[str, dict[str, Any]] = defaultdict(lambda: {"display": "", "engs": [], "urls": [], "names": set()})
    anchor_names = {a.name.lower() for a in anchors}
    for post in posts:
        actor = post.get("actor") or {}
        vendor = actor.get("company_name") or actor.get("name")
        if not vendor or _is_account(vendor, account):
            continue
        at = (post.get("date_posted") or "")[:10] or None
        url = post.get("share_url")
        for rx in post.get("reactors") or []:
            person = rx.get("reactor") or {}
            if not _is_account(person.get("company"), account):
                continue
            name = person.get("name") or "?"
            rc = classify_engager(name, person.get("headline"), None, person.get("company"))
            edges.append(RelationshipEdge(src_name=name, src_url=person.get("professional_network_url"), src_company=acct_name,
                                          src_role_class=rc, dst_name=vendor, dst_url=actor.get("professional_network_url"),
                                          dst_company=vendor, kind="reaction", post_url=url, at=at))
            if rc not in ("practitioner", "eng_leader"):
                continue
            key = normalize_company(vendor)
            v = vendors[key]
            v["display"] = v["display"] or vendor
            v["engs"].append({"role_class": rc, "kind": "reaction", "at": at, "name": name, "headline": person.get("headline"),
                              "post": url, "anchor": name.lower() in anchor_names})
            v["urls"].append(url)
            v["names"].add(name)
    paths: list[WarmPath] = []
    for key, v in vendors.items():
        strength = vendor_strength(v["engs"])
        avail = route_availability(v["display"], "vendor_cluster")
        relevance = 0.6 + (0.2 if any(e["anchor"] for e in v["engs"]) else 0.0)
        score = _score(strength, avail, relevance)
        if score < 0.05:
            continue
        who = ", ".join(sorted(v["names"])[:3])
        evidence = [Evidence(source="crustdata.social_post_search", tier=2, url=e["post"],
                             quote=f"{e['name']} ({e['headline'] or ''}) reacted to a {v['display']} post"[:300], observed_at=e["at"],
                             extractor="ara.researchers.warm_paths:_reverse_cluster") for e in v["engs"][:6]]
        paths.append(WarmPath(
            id=stable_id(account.domain, "vendor_cluster_reverse", key), account_domain=account.domain, type="vendor_cluster",
            target_contact_id=None, via=v["display"], via_url=None,
            route=(f"{account.name} engineers ({who}) react to {v['display']}'s company posts; ask the {v['display']} partner "
                   f"team which of their account contacts at {account.name} they would introduce.")[:400],
            suggested_ask=f"Which of your {account.name} contacts would be open to a joint session on autonomous engineering?",
            score=score, reciprocity=False, evidence=evidence))
    paths.sort(key=lambda p: p.score, reverse=True)
    return paths[:10], edges


# ---------------------------------------------------------------------------------------------------------------
# (e) shared community: events and hashtags in anchor posts
# ---------------------------------------------------------------------------------------------------------------
def _canon_tag(tag: str) -> str:
    t = re.sub(r"[^a-z0-9]", "", tag.lower().replace("cloud", ""))
    return t


def community_tags(text: str | None) -> list[str]:
    """Event and conference mentions, canonicalized ('#GoogleNext26', 'Google Cloud Next '26' -> 'googlenext26')."""
    if not text:
        return []
    raw = [m.group(0).strip() for m in _EVENT_RX.finditer(text)] + [m.group(0) for m in _EVENT_TAG_RX.finditer(text)]
    seen: dict[str, str] = {}
    for r in raw:
        k = _canon_tag(r)
        if len(k) >= 3 and k not in seen:
            seen[k] = k
    return sorted(seen)


def _shared_community(cd: Crustdata, account: Account, anchors: list[Contact]) -> list[WarmPath]:
    found: dict[str, dict[str, Any]] = defaultdict(lambda: {"anchors": {}, "posts": []})
    for a in anchors:
        if not a.linkedin_url:
            continue
        for post in fetch_anchor_posts(cd, a.linkedin_url):
            for tag in community_tags(post.get("text")):
                found[tag]["anchors"][a.id] = a
                found[tag]["posts"].append((a, post))
    paths: list[WarmPath] = []
    for tag, v in found.items():
        latest = max(((p.get("date_posted") or "")[:10] for _, p in v["posts"]), default=None)
        strength = min(1.0, 0.4 + 0.15 * len(v["anchors"])) * (0.5 + 0.5 * decay(latest))
        names = ", ".join(sorted(a.name for a in v["anchors"].values()))
        evidence = [Evidence(source="crustdata.social_post_list_live", tier=1, url=p.get("share_url"),
                             quote=" ".join((p.get("text") or "").split()[:40]), observed_at=(p.get("date_posted") or "")[:10] or None,
                             extractor="ara.researchers.warm_paths:_shared_community") for _, p in v["posts"][:4]]
        first = sorted(v["anchors"].values(), key=lambda c: c.rank_score, reverse=True)[0]
        paths.append(WarmPath(
            id=stable_id(account.domain, "shared_community", tag), account_domain=account.domain, type="shared_community",
            target_contact_id=first.id, via=tag, via_url=None,
            route=f"{names} posted about {tag}; reference it in the opener or meet them at the next edition rather than cold.",
            suggested_ask=f"You wrote about {tag}; which of the agentic-engineering sessions there matched what your teams are trying?",
            score=_score(strength, 0.3, 0.5), reciprocity=False, evidence=evidence))
    paths.sort(key=lambda p: p.score, reverse=True)
    return paths[:8]


# ---------------------------------------------------------------------------------------------------------------
# (f) colleague bridge: account people who engage with a buyer's posts (ties from ara.researchers.ties)
# ---------------------------------------------------------------------------------------------------------------
def _month(iso: str | None) -> str:
    try:
        return date.fromisoformat((iso or "")[:10]).strftime("%b %Y")
    except ValueError:
        return "date unknown"


def colleague_routes(account: Account, contacts: list[Contact], ties: dict[tuple[str, str], Tie], limit: int = 10) -> list[WarmPath]:
    """A route to a buyer through a colleague they engage with on LinkedIn. Score = tie strength x availability (0.6:
    the rep still has to reach the colleague) x the buyer's persona fit, with the x1.25 reciprocity factor for two-way
    ties, so a two-way tie ranks above a one-way tie of the same base score. Route text says which it is."""
    by_id = {c.id: c for c in contacts}
    paths: list[WarmPath] = []
    for t in ties.values():
        if not (t.a_to_b or t.b_to_a) or t.strength <= 0:
            continue
        ends = [(by_id.get(t.a), t.b, t.b_name), (by_id.get(t.b), t.a, t.a_name)]
        # the target is the ICP-fit end (or the better-fit mapped end); the other end is the bridge
        cands = [(c, other, oname) for c, other, oname in ends if c is not None and c.buying_role not in ("unknown",)]
        if not cands:
            continue
        cands.sort(key=lambda x: (is_icp(x[0]), x[0].persona_fit, x[0].rank_score), reverse=True)
        target, via_key, via_name = cands[0]
        via_c = by_id.get(via_key)
        if via_c is not None:
            via_name = via_c.name
        relevance = max(0.3, target.persona_fit)
        what = tie_phrase(t)
        latest = _month(t.latest)
        if t.reciprocal:
            why = (f"They comment on each other's posts ({what}, latest {latest})" if (t.comments or t.replies)
                   else f"They engage with each other's posts ({what}, latest {latest})")
        else:
            via_engages = (t.a_to_b > 0) == (via_key == t.a)
            who, whom = (via_name, target.name) if via_engages else (target.name, via_name)
            why = f"{who} engages with {whom}'s posts, one way so far ({what}, latest {latest})"
        if t.icp_manager:
            why += f"; {by_id[t.icp_manager].name.split()[0]} is in the inferred reporting line above, which makes it the strongest kind of tie"
        ev = [Evidence(source="crustdata.social_post", tier=2,
                       url=e.post_url, quote=(f"{e.src_name} {e.kind} on {e.dst_name}'s post" + (f": {e.text}" if e.text else ""))[:300],
                       observed_at=e.at, extractor="ara.researchers.warm_paths:colleague_routes")
              for e in sorted(t.edges, key=lambda x: x.at or "", reverse=True)[:6] if e.post_url]
        if not ev:
            continue
        paths.append(WarmPath(
            id=stable_id(account.domain, "colleague_bridge", t.a, t.b), account_domain=account.domain, type="colleague_bridge",
            target_contact_id=target.id, via=f"{via_name} (colleague at {account.name or account.domain})",
            via_url=(via_c.linkedin_url if via_c else None) or _url_of(via_name, t),
            route=f"Reach {target.name} through {via_name}. {why}."[:400],
            suggested_ask=f"You and {target.name.split()[0]} trade notes on LinkedIn; would you forward a short note on what we are doing with autonomous engineering?",
            score=_score(t.strength, 0.6, relevance, reciprocity=t.reciprocal), reciprocity=t.reciprocal, evidence=ev))
    return rank_paths(paths)[:limit]


def _url_of(name: str, t: Tie) -> str | None:
    for e in t.edges:
        if e.src_name == name and e.src_url:
            return e.src_url
        if e.dst_name == name and e.dst_url:
            return e.dst_url
    return None


def rank_paths(paths: list[WarmPath]) -> list[WarmPath]:
    """Highest score first; at equal score a reciprocal route outranks a one-way one."""
    return sorted(paths, key=lambda w: (w.score, w.reciprocity), reverse=True)


# ---------------------------------------------------------------------------------------------------------------
# contact details for the people a route goes through
# ---------------------------------------------------------------------------------------------------------------
_VIA_RE = re.compile(r"^\s*(?P<name>[^(]+?)\s*(?:\((?P<title>[^)]*)\))?\s*(?P<rest>,.*)?$")
_PERSON_URL_RE = re.compile(r"linkedin\.com/in/", re.I)
CONTACT_ENRICH = os.getenv("ARA_WARM_CONTACT_ENRICH", "1") != "0"
CONTACT_ENRICH_LIMIT = int(os.getenv("ARA_WARM_CONTACT_LIMIT", "12"))
# Faces come from the legacy screener enrich (Crustdata.person_photos), the same route GTM OS uses: the 2025-11-01
# person/enrich returns an empty profile_picture_permalink on this key and 403s profile_picture_url (verified
# 2026-10-08), while the screener returns a durable crustdata-media permalink. ARA_WARM_PHOTO_ENRICH=0 turns it off.
PHOTO_ENRICH = os.getenv("ARA_WARM_PHOTO_ENRICH", "1") != "0"
CONTACT_FIELDS = ["contact.business_emails", "contact.phone_numbers"]


def _norm_url(u: str | None) -> str:
    u = (u or "").strip().lower().split("?")[0].rstrip("/")
    return re.sub(r"^https?://(www\.)?", "", u)


def _split_via(via: str) -> tuple[str | None, str | None]:
    """'Charity Quinn (Applied AI Engineer, Cognition; ex-Capital One)' -> name, title.
    'Samuel Amorin (Product Manager), formerly at Citi' -> name, 'Product Manager, formerly at Citi'."""
    m = _VIA_RE.match(via or "")
    if not m or not m.group("name"):
        return None, None
    title = (m.group("title") or "").strip() or None
    rest = (m.group("rest") or "").strip(" ,") or None
    return m.group("name").strip(), (f"{title}, {rest}" if title and rest else title or rest)


def _first_email(contact: dict) -> str | None:
    for e in contact.get("business_emails") or []:
        if isinstance(e, str) and "@" in e:
            return e
        if isinstance(e, dict):
            v = e.get("email") or e.get("value") or e.get("address")
            if isinstance(v, str) and "@" in v:
                return v
    return None


def _first_phone(contact: dict) -> str | None:
    for ph in contact.get("phone_numbers") or []:
        if isinstance(ph, str) and ph.strip():
            return ph.strip()
        if isinstance(ph, dict):
            v = ph.get("number") or ph.get("value") or ph.get("phone")
            if isinstance(v, str) and v.strip():
                return v.strip()
    return None


def _rows_by_url(rows: list[dict]) -> dict[str, dict]:
    """Enrich rows keyed by the normalized LinkedIn URL they were matched on (and the canonical profile URL)."""
    out: dict[str, dict] = {}
    for row in rows or []:
        if row.get("match_status") != "matched":
            continue
        matches = row.get("matches") or []
        pd = (matches[0].get("person_data") if matches else None) or {}
        key = _norm_url(row.get("matched_on"))
        if key:
            out[key] = pd
        ident = ((pd.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url")
        if ident:
            out.setdefault(_norm_url(ident), pd)
    return out


def _slug(u: str | None) -> str:
    m = re.search(r"linkedin\.com/in/([^/?#]+)", u or "", re.I)
    return m.group(1).lower() if m else ""


def _photos_by_slug(rows: list[dict]) -> dict[str, dict]:
    """Screener rows keyed by LinkedIn slug, from the flagship URL and the slug the row was queried on."""
    out: dict[str, dict] = {}
    for row in rows or []:
        keys = {_slug(row.get("linkedin_flagship_url"))}
        keys.update(str(q).lower() for q in (row.get("query_linkedin_profile_urn_or_slug") or []) if q)
        for k in keys - {""}:
            out.setdefault(k, row)
    return out


def enrich_via_people(cd: Crustdata, paths: list[WarmPath], limit: int | None = None) -> list[WarmPath]:
    """Fill via_name / via_title / via_photo_url / via_email / via_phone for the top routes that go through a person
    (a LinkedIn via_url). Batched Crustdata calls, cached 30 days: person/contact/enrich (billed only for what is
    on file: business email 1, phone 2) and the legacy screener enrich for the face (ARA_WARM_PHOTO_ENRICH=0 skips
    it). Names and titles are also parsed from the via string so the UI has them offline. Vendor and
    community routes are untouched. ARA_WARM_CONTACT_ENRICH=0 skips the paid calls; ARA_WARM_CONTACT_LIMIT caps
    people (default 12)."""
    limit = CONTACT_ENRICH_LIMIT if limit is None else limit
    out: list[WarmPath] = []
    todo: list[tuple[int, str]] = []
    for i, wp in enumerate(paths):
        is_person = bool(wp.via_url and _PERSON_URL_RE.search(wp.via_url))
        if is_person and not wp.via_name:
            name, title = _split_via(wp.via)
            wp = wp.model_copy(update={"via_name": name, "via_title": title})
        out.append(wp)
        if is_person and wp.via_url and len(todo) < limit and not (wp.via_photo_url and (wp.via_email or wp.via_phone)):
            todo.append((i, wp.via_url))
    if not todo or not CONTACT_ENRICH:
        return out
    urls = list(dict.fromkeys(u for _, u in todo))
    profiles: dict[str, dict] = {}
    contacts: dict[str, dict] = {}
    credits0 = cd.ledger.crustdata_credits
    for start in range(0, len(urls), 25):
        chunk = urls[start:start + 25]
        if PHOTO_ENRICH:
            try:
                profiles.update(_photos_by_slug(cd.person_photos(chunk)))
            except CacheMiss:
                log.warning("offline: no cached screener enrich for %d warm-path people", len(chunk))
            except Exception as exc:  # noqa: BLE001
                log.warning("screener enrich (photos) for warm-path people failed: %s", exc)
        try:
            contacts.update(_rows_by_url(cd.person_contact_enrich(chunk, fields=CONTACT_FIELDS)))
        except CacheMiss:
            log.warning("offline: no cached contact enrich for %d warm-path people", len(chunk))
        except Exception as exc:  # noqa: BLE001
            log.warning("contact enrich for warm-path people failed: %s", exc)
    filled = 0
    for i, url in todo:
        key = _norm_url(url)
        prof = profiles.get(_slug(url)) or {}
        ct = (contacts.get(key) or {}).get("contact") or {}
        cur = out[i]
        # the permalink is a durable S3 copy; the licdn URL expires within weeks, so it is only a fallback
        photo = prof.get("profile_picture_permalink") or prof.get("profile_picture_url") or None
        upd = {
            "via_name": cur.via_name or prof.get("name"),
            "via_title": cur.via_title or prof.get("title"),
            "via_photo_url": photo or cur.via_photo_url,
            "via_email": _first_email(ct) or cur.via_email,
            "via_phone": _first_phone(ct) or cur.via_phone,
        }
        if any(upd[k] != getattr(cur, k) for k in upd):
            filled += 1
        out[i] = cur.model_copy(update=upd)
    log.info("warm-path contact enrich: %d people, %d updated, %.2f credits", len(urls), filled,
             cd.ledger.crustdata_credits - credits0)
    return out


# ---------------------------------------------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------------------------------------------
def _rep_paths(account: Account, contacts: list[Contact], rep_id: str, run_id: str, existing: list[WarmPath]) -> tuple[list[WarmPath], list[RelationshipEdge]]:
    """Paths from the rep's own data: the imported LinkedIn network (ara.network.paths) and, when the module exists,
    shared background from the rep's own history (ara.reps.overlap, written by another agent). Both guarded: a
    missing map or module adds nothing."""
    paths: list[WarmPath] = []
    edges: list[RelationshipEdge] = []
    try:
        from ara.network.connections import load_network
        from ara.network.paths import network_warm_paths
        net = load_network(rep_id)
        if net.connections:
            p, e = network_warm_paths(account, contacts, rep_id, run_id, existing_paths=existing, network=net)
            paths += p
            edges += e
    except Exception as exc:  # noqa: BLE001
        log.warning("rep network paths skipped for %s: %s", rep_id, exc)
    try:
        import inspect
        from ara.reps import overlap as _overlap  # type: ignore
        fn = next((getattr(_overlap, n) for n in ("shared_background_paths", "find_shared_background", "overlap_paths", "shared_background")
                   if callable(getattr(_overlap, n, None))), None)
        if fn is not None:
            params = inspect.signature(fn).parameters
            kw = {k: v for k, v in {"account": account, "contacts": contacts, "rep_id": rep_id, "run_id": run_id}.items() if k in params}
            out = fn(**kw)
            extra = out[0] if isinstance(out, tuple) else out
            paths += [w for w in (extra or []) if isinstance(w, WarmPath)]
            if isinstance(out, tuple) and len(out) > 1:
                edges += [e for e in (out[1] or []) if isinstance(e, RelationshipEdge)]
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.warning("shared_background paths skipped for %s: %s", rep_id, exc)
    try:
        paths += _rep_profile_paths(get_crustdata(), account, contacts, rep_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("similarity/mutual paths skipped for %s: %s", rep_id, exc)
    return paths, edges


REP_ROUTE_BUDGET = float(os.getenv("ARA_REP_ROUTE_BUDGET", "60"))       # Crustdata credits per account, uncached calls only
REP_ROUTE_TARGETS = int(os.getenv("ARA_REP_ROUTE_TARGETS", "12"))        # contacts enriched for similarity (1 cr each)
REP_ROUTE_POST_TARGETS = int(os.getenv("ARA_REP_ROUTE_POST_TARGETS", "6"))  # targets whose latest post engagers are read
REP_ROUTE_REP_POSTS = int(os.getenv("ARA_REP_ROUTE_REP_POSTS", "2"))      # rep's own posts read for their engagers
_EST = {"enrich": 1.0, "target_post": 12.0, "rep_post": 12.0}


def _cached(cd: Crustdata, path: str, body: dict, ttl_days: int) -> bool:
    try:
        return cd.cache.get("crustdata" + path.replace("/", "."), body, ttl_days) is not None
    except Exception:  # noqa: BLE001
        return False


def _live_posts_body(url: str, limit: int, max_reactors: int, max_comments: int) -> dict:
    return {"limit": limit, "professional_network_profile_url": url, "fields": ENGAGE_FIELDS,
            "max_reactors": max_reactors, "max_comments": max_comments}


def _rep_profile_paths(cd: Crustdata, account: Account, contacts: list[Contact], rep_id: str,
                       budget: float = REP_ROUTE_BUDGET) -> list[WarmPath]:
    """profile_similarity (ara.reps.similarity) and mutual_connection proxies (ara.reps.mutuals) for the rep.
    Uncached Crustdata calls stop once `budget` credits would be exceeded; cached calls always run."""
    from ara.network.connections import load_network
    from ara.reps.background import load_background
    from ara.reps.mutuals import mutual_paths
    from ara.reps.similarity import ENRICH_FIELDS, enrich_targets, pick_targets, similarity_paths
    bg = load_background(rep_id)
    if bg is None or bg.placeholder:
        log.info("rep %s has no built background; similarity and mutual routes skipped", rep_id)
        return []
    start = cd.ledger.crustdata_credits

    def affordable(est: float) -> bool:
        return cd.ledger.crustdata_credits - start + est <= budget

    targets = pick_targets(contacts, REP_ROUTE_TARGETS)
    urls = sorted(c.linkedin_url for c in targets if c.linkedin_url)
    body = {"professional_network_profile_urls": urls[:25], "fields": ENRICH_FIELDS}
    profiles: dict[str, dict[str, Any]] = {}
    if urls and (_cached(cd, "/person/enrich", body, 30) or affordable(_EST["enrich"] * len(urls))):
        profiles = enrich_targets(cd, targets)
    else:
        log.warning("similarity: enrich of %d targets skipped (budget %.0f)", len(urls), budget)

    target_posts: dict[str, list[dict]] = {}
    for c in targets[:REP_ROUTE_POST_TARGETS]:
        if not c.linkedin_url:
            continue
        b = _live_posts_body(c.linkedin_url, 1, 60, 30)
        if not (_cached(cd, "/social_post/professional_network/enrich/live", b, 14) or affordable(_EST["target_post"])):
            log.info("mutuals: post engagers for %s skipped (budget)", c.name)
            continue
        try:
            r = cd.social_post_list_live(c.linkedin_url, limit=1, fields=ENGAGE_FIELDS, max_reactors=60, max_comments=30)
            target_posts[c.id] = (r.get("posts") or []) if isinstance(r, dict) else []
        except (CacheMiss, CrustdataError) as e:
            log.warning("mutuals: posts for %s unavailable (%s)", c.name, type(e).__name__)
    rep_posts: list[dict] = []
    if bg.linkedin_url and REP_ROUTE_REP_POSTS > 0:
        b = _live_posts_body(bg.linkedin_url, REP_ROUTE_REP_POSTS, 100, 50)
        if _cached(cd, "/social_post/professional_network/enrich/live", b, 14) or affordable(_EST["rep_post"] * REP_ROUTE_REP_POSTS):
            try:
                r = cd.social_post_list_live(bg.linkedin_url, limit=REP_ROUTE_REP_POSTS, fields=ENGAGE_FIELDS, max_reactors=100, max_comments=50)
                rep_posts = (r.get("posts") or []) if isinstance(r, dict) else []
            except (CacheMiss, CrustdataError) as e:
                log.warning("mutuals: rep posts unavailable (%s)", type(e).__name__)
    try:
        net = load_network(rep_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("network map for %s unreadable: %s", rep_id, exc)
        net = None
    sim = similarity_paths(account, contacts, bg, profiles)
    mut = mutual_paths(account, targets, rep_id, net, target_posts, rep_posts, profiles, rep_name=bg.name, rep_url=bg.linkedin_url)
    log.info("%s: %d similarity and %d likely-mutual routes for rep %s (%d targets enriched, %d with post engagers, %d rep posts); %.2f credits",
             account.domain, len(sim), len(mut), rep_id, len(profiles), len(target_posts), len(rep_posts), cd.ledger.crustdata_credits - start)
    return sim + mut


def _merge_paths(paths: list[WarmPath]) -> list[WarmPath]:
    """De-duplicate by id and by (type, via, target), keeping the best score. Sort by score; at equal score the
    rep's own routes (network and shared background) rank above vendor clusters and the other inferred types."""
    best: dict[str, WarmPath] = {}
    for wp in paths:
        if wp.id not in best or wp.score > best[wp.id].score:
            best[wp.id] = wp
    by_key: dict[tuple[str, str, str | None], WarmPath] = {}
    for wp in best.values():
        key = (wp.type, (wp.via_url or wp.via).lower(), wp.target_contact_id)
        if key not in by_key or wp.score > by_key[key].score:
            by_key[key] = wp
    # A likely-mutual route through a connection supersedes that connection's plain first_degree route to the same person.
    mutual = {((w.via_url or "").lower(), w.target_contact_id) for w in by_key.values() if w.type == "mutual_connection" and w.via_url}
    kept = [w for w in by_key.values() if not (w.type == "first_degree" and ((w.via_url or "").lower(), w.target_contact_id) in mutual)]
    own = {"first_degree", "connection_alumni", "connection_bridge", "second_degree", "shared_background", "mutual_connection",
           "profile_similarity"}
    return sorted(kept, key=lambda w: (w.score, 1 if w.type in own else 0, w.reciprocity), reverse=True)


def find_warm_paths(account: Account, contacts: list[Contact], run_id: str, mode: str = "full",
                    rep_id: str | None = None, extra_edges: list[RelationshipEdge] | None = None) -> tuple[list[WarmPath], list[RelationshipEdge]]:
    """`extra_edges`: relationship edges gathered elsewhere (ara.deep_enrich's year of colleague engagement), merged in
    before tie strength is computed so they reach colleague routes."""
    cd = get_crustdata()
    credits0 = cd.ledger.crustdata_credits
    contacts_by_id = {c.id: c for c in contacts}
    anchors = sorted([c for c in contacts if c.is_anchor], key=lambda c: c.rank_score, reverse=True)
    paths: list[WarmPath] = []
    edges: list[RelationshipEdge] = []
    paths += _alumni_and_exposure(cd, account, contacts_by_id)
    p, e = _direct_engagement(cd, account, contacts_by_id)
    paths += p
    edges += e
    if mode == "full":
        p, e = _forward_cluster(cd, account, anchors)
        paths += p
        edges += e
        p, e = _reverse_cluster(cd, account, anchors)
        paths += p
        edges += e
        paths += _shared_community(cd, account, anchors)
    if mode == "full" and os.getenv("ARA_COLLEAGUE_TIES", "1") == "1":
        from ara.researchers.colleagues import fetch_colleague_edges, profile_edges
        edges += fetch_colleague_edges(cd, account, contacts)
        edges += profile_edges(contacts, account)
    if extra_edges:
        from ara.researchers.colleagues import merge_edges
        edges = merge_edges(edges, extra_edges)
    ties = apply_ties(edges, contacts)
    paths += colleague_routes(account, contacts, ties)
    if rep_id:
        p, e = _rep_paths(account, contacts, rep_id, run_id, paths)
        paths += p
        edges += e
    out = enrich_via_people(cd, _merge_paths(paths))
    store = get_store()
    store.put_warm_paths(run_id, out)
    store.put_relationships(run_id, account.domain, edges)
    log.info("%s: %d warm paths, %d edges (run %s); crustdata credits this call: %.2f", account.domain, len(out), len(edges),
             run_id, cd.ledger.crustdata_credits - credits0)
    return out, edges
