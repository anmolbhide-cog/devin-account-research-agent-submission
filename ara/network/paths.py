"""Warm paths from the rep's own LinkedIn connections into an account.

Source: context/reps/<rep_id>/network.json (the rep's Connections.csv, optionally enriched through Crustdata).
Cost: zero; everything here is arithmetic over data already on disk. Tier 2 evidence
(source="rep_network:<rep_id>", the CSV line as the quote, the LinkedIn URL).

Path types (all scores computed in code):
  first_degree       a 1st-degree connection whose current company is the account (company_key match on the CSV
                     Company / enriched company, or domain match when enriched). score = persona fit of their
                     title x seniority weight x recency of connected_on (2-year half-life). When the connection IS
                     an anchor contact (same LinkedIn slug or name) the target is that contact and score = 1.0;
                     otherwise the target is the closest anchor by title overlap, then rank.
  connection_alumni  enriched past job at the account. score = 0.8 x recency of that job's end date (2-year
                     half-life), 0.5 when the end date is unknown.
  connection_bridge  connection currently at a Devin customer (context/customers.yaml), a Cognition partner
                     (cognizant, infosys, endava, wpp, ahead, ltm, aws) or a vendor named in the account's existing
                     vendor_cluster warm paths. score = 0.5 x that cluster's score for vendors; customers 0.35 and
                     partners 0.3, both x (0.6 + 0.4 x recency).
  second_degree      degree-2 rows at the account added by ara.network.enrich.second_degree, reached via a
                     connection. score = 0.35 x the via connection's score.

Relationship edges: the schema has no "connected" kind and is shared, so the map is expressed with existing kinds
and documented here: rep -> connection edges use kind="comment" (first degree: the rep and this person are
LinkedIn connections; src_name is the rep id, src_company "Cognition"), and connection -> degree-2 person edges
use kind="mention" (second degree: the person was found at the employer of a connection). post_url is None on
both; `at` is the connected_on date when known. Inferred: anchor matching by title overlap and the seniority read
off a free-text title (seniority_from_title) are heuristics; the route text says "ask for an intro", never
"knows".
"""
from __future__ import annotations

import logging
import re
from datetime import date
from typing import Any

from ara.network.connections import (Connection, NetworkMap, company_key, connected_date, current_company, current_title,
                                      linkedin_slug, load_network)
from ara.network.enrich import matches_account
from ara.schemas import Account, Contact, Evidence, RelationshipEdge, WarmPath, stable_id

__all__ = ["intro_credibility", "INTRO_MIN", "network_warm_paths", "connection_score", "seniority_from_title", "closest_anchor", "same_person", "PARTNERS",
           "RECENCY_HALF_LIFE_DAYS"]

log = logging.getLogger(__name__)

PARTNERS = ["cognizant", "infosys", "endava", "wpp", "ahead", "ltm", "ltimindtree", "aws", "amazon web services"]
RECENCY_HALF_LIFE_DAYS = 730.0
_SENIORITY_RX: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(chief|cto|cio|ciso|cdo|ceo|coo|cfo|c-level|president)\b", re.I), "CXO"),
    (re.compile(r"\b(svp|evp|avp|vp|vice president)\b", re.I), "Vice President"),
    (re.compile(r"\b(director|head of|global head|executive director)\b", re.I), "Director"),
    (re.compile(r"\b(senior manager|sr\.? manager|group manager|engineering manager|manager)\b", re.I), "Experienced Manager"),
    (re.compile(r"\b(principal|staff|senior|sr\.?|lead|architect)\b", re.I), "Senior"),
    (re.compile(r"\b(founder|owner|partner)\b", re.I), "Owner / Partner"),
    (re.compile(r"\b(intern|trainee|junior|jr\.?|associate|analyst|student)\b", re.I), "Entry Level"),
]



def _end(name: str) -> str:
    """Close a sentence that ends on a name without doubling an initial's period ("Pushpinder D." -> "Pushpinder D.")."""
    return name if name.endswith(".") else f"{name}."

def seniority_from_title(title: str | None) -> str | None:
    """Crustdata-style seniority level read off a free-text title (CSV rows have no structured seniority)."""
    if not title:
        return None
    for rx, level in _SENIORITY_RX:
        if rx.search(title):
            return level
    return None


INTRO_MIN = 0.35  # below this a connection is not offered as a route; the honest answer is "cold"
_JUNIOR_RX = re.compile(r"\b(intern|internship|student|trainee|apprentice|co-?op|fellow|honou?rs|campus|ambassador|volunteer|scholar)\b", re.I)
_TECH_RX = re.compile(r"\b(engineer|engineering|software|developer|devops|platform|cloud|data|architect|architecture|technology|"
                      r"\bit\b|infrastructure|sre|security|ai|ml|machine learning|product|cto|cio|digital|analytics)\b", re.I)
_SENIORITY_WEIGHT = {"CXO": 1.0, "Vice President": 1.0, "Director": 0.9, "Experienced Manager": 0.8, "Owner / Partner": 0.7,
                     "Senior": 0.65, "Entry Level": 0.35, None: 0.6}  # None: a plain "Software Engineer" style title


def _months(a: str | None, b: str | None) -> float | None:
    try:
        d0 = date.fromisoformat((a or "")[:10])
        d1 = date.fromisoformat((b or "")[:10]) if b else date.today()
        return max(0.0, (d1 - d0).days / 30.4)
    except ValueError:
        return None


def intro_credibility(job_title: str | None, job_start: str | None, job_end: str | None,
                      target_title: str | None = None, target_start: str | None = None) -> tuple[float, str]:
    """How believable it is that someone who held `job_title` at the account (start..end; end None = still there)
    can introduce you to the person with `target_title`. 0..1, all by rule:
      seniority of the role there (an exec 1.0, a manager 0.8, a senior IC 0.65, an entry role 0.35)
      x tenure (under a year 0.6, under two 0.85, longer 1.0; unknown 0.8)
      x recency (still there 1.0, left within a year 1.0, two 0.85, three 0.7, longer 0.4)
      x relatedness to the target (title words overlap 1.0, both technology roles 0.8, different worlds 0.5)
      x 0.5 when the target's start date shows they were never there at the same time
    Students, interns and similar roles are 0: they cannot vouch for anyone."""
    from ara.researchers.org import title_overlap
    if not job_title:
        return 0.3, "role at the account unknown"
    if _JUNIOR_RX.search(job_title):
        return 0.0, f"a student or intern role there ({job_title})"
    sen = seniority_from_title(job_title)
    if re.search(r"\b(associate|junior|jr\.?|analyst|assistant)\b", job_title, re.I):
        sen = "Entry Level"  # "Associate Product Manager" is an entry role, whatever "manager" says
    score = _SENIORITY_WEIGHT.get(sen, 0.5)
    why = [f"{job_title} there"]
    months = _months(job_start, job_end)
    if months is not None:
        score *= 0.6 if months < 12 else 0.85 if months < 24 else 1.0
        why.append(f"{int(months)} months")
    else:
        score *= 0.9
    if job_end:
        rec = _recency_iso(job_end)  # half-life two years
        score *= 1.0 if rec >= 0.7 else 0.85 if rec >= 0.5 else 0.7 if rec >= 0.35 else 0.4
        why.append(f"left {job_end[:7]}")
    else:
        why.append("still there")
    if target_title:
        if title_overlap(job_title, target_title) > 0:
            why.append("same area as the target")
        elif _TECH_RX.search(job_title) and _TECH_RX.search(target_title):
            score *= 0.8
            why.append("both technology roles")
        else:
            score *= 0.5
            why.append("a different part of the company from the target")
    if job_end and target_start and job_end[:10] < target_start[:10]:
        score *= 0.5
        why.append("left before the target joined")
    return round(min(1.0, score), 3), "; ".join(why)


def _recency(d: date | None, half_life: float = RECENCY_HALF_LIFE_DAYS) -> float:
    if d is None:
        return 0.5
    days = max(0, (date.today() - d).days)
    return round(0.5 ** (days / half_life), 4)


def _recency_iso(s: str | None) -> float:
    try:
        return _recency(date.fromisoformat((s or "")[:10])) if s else 0.5
    except ValueError:
        return 0.5


def connection_score(c: Connection, personas: dict[str, Any] | None = None) -> dict[str, float]:
    """{fit, seniority, recency, score}: persona fit of the title x seniority weight x recency of connected_on."""
    from ara.researchers.org import load_personas, score_persona
    P = personas or load_personas()
    title = current_title(c)
    sen = seniority_from_title(title)
    _, fit, _ = score_persona(title, sen, None, None, P)
    sw = float(P["seniority_weight"].get(sen or "unknown", P["seniority_weight"]["unknown"]))
    rec = _recency(connected_date(c.connected_on))
    score = round(min(1.0, max(0.2, fit) * sw * (0.5 + 0.5 * rec)), 3)
    return {"fit": fit, "seniority": sw, "recency": rec, "score": score}


def _name_key(s: str | None) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


def same_person(c: Connection, contact: Contact) -> bool:
    a, b = linkedin_slug(c.url), linkedin_slug(contact.linkedin_url)
    if a and b:
        return a == b
    return _name_key(c.name) == _name_key(contact.name) and bool(_name_key(c.name))


def best_vouch(job_title: str | None, job_start: str | None, job_end: str | None, contacts: list[Contact]) -> tuple[Contact | None, float, str]:
    """The anchor this person can most plausibly introduce you to, with the credibility and its reason: the maximum
    of intro_credibility over the anchors (ties by rank), so a Cloud AI Engineer routes to the cloud SVP, not to
    whichever anchor happens to share a word with their title."""
    from ara.researchers.org import title_overlap
    pool = [c for c in contacts if c.is_anchor] or sorted(contacts, key=lambda x: x.rank_score, reverse=True)[:10]
    best: tuple[Contact | None, float, str] = (None, 0.0, "")
    best_key = (-1.0, -1.0, -1.0)
    for a in pool:
        cred, why = intro_credibility(job_title, job_start, job_end, a.title, a.start_date)
        key = (cred, title_overlap(job_title, a.title), a.rank_score)  # same credibility: the closer title, then rank
        if key > best_key:
            best_key, best = key, (a, cred, why)
    return best


def closest_anchor(title: str | None, contacts: list[Contact]) -> Contact | None:
    """The anchor (else the best-ranked contact) whose title overlaps most with the connection's; ties by rank."""
    from ara.researchers.org import title_overlap
    pool = [c for c in contacts if c.is_anchor] or sorted(contacts, key=lambda x: x.rank_score, reverse=True)[:10]
    if not pool:
        return None
    return sorted(pool, key=lambda a: (title_overlap(title, a.title), a.rank_score), reverse=True)[0]


def _month_year(c: Connection) -> str:
    d = connected_date(c.connected_on)
    return d.strftime("%B %Y") if d else "date unknown"


def _csv_summary(c: Connection) -> str:
    return f"{c.name}, {current_title(c) or '?'} at {current_company(c) or '?'}, connected {c.connected_on or 'unknown'}"[:300]


def _evidence(c: Connection, rep_id: str, kind: str, quote: str | None = None) -> Evidence:
    d = connected_date(c.connected_on)
    return Evidence(source=f"rep_network:{rep_id}", tier=2, url=c.url, quote=quote or _csv_summary(c),
                    observed_at=d.isoformat() if d else None, extractor=f"ara.network.paths:{kind}")


def _ask_intro(c: Connection, account: Account, anchor: Contact | None) -> str:
    acct = account.name or account.domain
    who = f"{anchor.name} ({anchor.title})" if anchor and anchor.title else (anchor.name if anchor else f"whoever owns developer productivity at {acct}")
    return (f"Hi {c.first or c.name}, I am working with engineering leaders at {acct} on autonomous coding agents for backlog, "
            f"migrations and test coverage. Would you be open to a short intro to {who}, or point me to the right person there?")


def _rep_edge(rep_id: str, c: Connection) -> RelationshipEdge:
    d = connected_date(c.connected_on)
    return RelationshipEdge(src_name=rep_id, src_url=None, src_company="Cognition", src_role_class="seller", dst_name=c.name, dst_url=c.url,
                            dst_company=current_company(c), kind="comment", post_url=None, at=d.isoformat() if d else None)


def _customers() -> dict[str, str]:
    """company_key -> display name for every Devin customer (context/customers.yaml, else the built-in list)."""
    from ara.researchers.warm_paths import _customers as wp_customers
    out: dict[str, str] = {}
    for dom, info in wp_customers().items():
        name = info.get("name") or dom.split(".")[0].title()
        k = company_key(name)
        if any(k == p or k.startswith(p + " ") or company_key(dom.split(".")[0]) == p for p in PARTNERS):
            continue  # an SI that uses and resells Devin (Cognizant, Infosys, LTM) is a Cognition partner for a bridge, not a customer
        out[k] = name
        out[company_key(dom.split(".")[0])] = name
        out["@" + dom.lower()] = name
    out.pop("", None)
    return out


def _bridge_kind(c: Connection, customers: dict[str, str], vendors: dict[str, tuple[str, float]]) -> tuple[str, str, float] | None:
    """(kind, display, base) for a connection at a Devin customer, a partner or a vendor-cluster company."""
    k = company_key(current_company(c))
    dom = (c.enriched.domain or "").lower() if c.enriched else ""
    if not k and not dom:
        return None
    if k in customers or ("@" + dom) in customers:
        return "customer", customers.get(k) or customers["@" + dom], 0.35
    hit = next((ck for ck in customers if not ck.startswith("@") and len(ck) > 3 and k.startswith(ck + " ")), None)
    if hit:
        return "customer", customers[hit], 0.35
    for p in PARTNERS:
        if k == p or k.startswith(p + " "):
            return "partner", current_company(c) or p, 0.3
    if k in vendors:
        return "vendor", vendors[k][0], 0.5 * vendors[k][1]
    return None


def network_warm_paths(account: Account, contacts: list[Contact], rep_id: str, run_id: str | None = None,
                       existing_paths: list[WarmPath] | None = None, network: NetworkMap | None = None
                       ) -> tuple[list[WarmPath], list[RelationshipEdge]]:
    """Warm paths into `account` from the rep's own network (see module docstring). `existing_paths` are the
    account's warm paths from this run (vendor_cluster scores feed connection_bridge); when None they are read
    from the store for `run_id`. Returns (paths sorted by score, edges). Nothing is written to the store."""
    m = network if network is not None else load_network(rep_id)
    if not m.connections:
        return [], []
    if existing_paths is None and run_id:
        from ara.facts.store import get_store
        existing_paths = get_store().warm_paths(run_id)
    vendors: dict[str, tuple[str, float]] = {}
    for wp in existing_paths or []:
        if wp.type == "vendor_cluster" and wp.via:
            k = company_key(wp.via)
            if k and (k not in vendors or wp.score > vendors[k][1]):
                vendors[k] = (wp.via, wp.score)
    customers = _customers()
    acct = account.name or account.domain
    acct_keys = {company_key(account.name), company_key(account.domain.split(".")[0])} | {company_key(a) for a in account.aliases}
    acct_keys.discard("")
    by_id = {c.id: c for c in m.connections}
    paths: list[WarmPath] = []
    edges: list[RelationshipEdge] = []
    scores: dict[str, float] = {}

    for c in m.connections:
        if c.degree != 1:
            continue
        sc = connection_score(c)
        scores[c.id] = sc["score"]
        title = current_title(c)
        # ---- first degree: currently at the account
        if matches_account(c, account):
            me = next((k for k in contacts if same_person(c, k)), None)
            anchor = me or closest_anchor(title, contacts)
            score = 1.0 if me else sc["score"]
            if me:
                route = f"You are connected to {c.name} ({title or 'title unknown'}, connected {_month_year(c)}); message them directly, no intro needed."
                ask = (f"Hi {c.first or c.name}, we connected a while back and I have been following {acct}'s engineering work. "
                       f"Would you have 20 minutes to compare notes on autonomous coding agents for backlog and migrations?")
            else:
                cur = next((j for j in (c.enriched.jobs if c.enriched else []) if j.current), None)
                anchor, cred, why = best_vouch(title, cur.start if cur else None, None, contacts)
                if cred < INTRO_MIN:
                    log.info("%s: %s is at the account but cannot vouch for %s (%.2f: %s)", account.domain, c.name, anchor.name if anchor else "?", cred, why)
                    continue
                score = round(min(1.0, score * (0.5 + cred)), 3)
                scores[c.id] = score  # second-degree paths through this connection inherit the adjusted score
                route = f"Ask {c.first or c.name} ({title or 'title unknown'}, connected {_month_year(c)}) for an intro to {_end(anchor.name if anchor else 'the platform engineering lead')}"
                ask = _ask_intro(c, account, anchor)
            paths.append(WarmPath(
                id=stable_id(account.domain, "first_degree", rep_id, c.id), account_domain=account.domain, type="first_degree",
                target_contact_id=anchor.id if anchor else None, via=f"{c.name} ({title or '?'}, {acct})"[:160], via_url=c.url,
                route=route, suggested_ask=ask, score=round(score, 3), reciprocity=bool(me), evidence=[_evidence(c, rep_id, "first_degree")]))
            edges.append(_rep_edge(rep_id, c))
            continue
        # ---- alumni: an enriched past job at the account
        past = [j for j in (c.enriched.jobs if c.enriched else []) if not j.current and (
            company_key(j.company) in acct_keys or any(company_key(j.company).startswith(x + " ") for x in acct_keys)
            or (j.domain or "").lower() == account.domain.lower())]
        if past:
            j = sorted(past, key=lambda x: x.end or "", reverse=True)[0]
            anchor, cred, why = best_vouch(j.title, j.start, j.end, contacts)
            if cred < INTRO_MIN:
                log.info("%s: %s used to work there but cannot vouch for %s (%.2f: %s)", account.domain, c.name, anchor.name if anchor else "?", cred, why)
                continue
            score = round((0.8 * _recency_iso(j.end) if j.end else 0.5) * (0.5 + cred), 3)
            paths.append(WarmPath(
                id=stable_id(account.domain, "connection_alumni", rep_id, c.id), account_domain=account.domain, type="connection_alumni",
                target_contact_id=anchor.id if anchor else None, via=f"{c.name} ({title or '?'}, ex-{acct})"[:160], via_url=c.url,
                route=f"Ask {c.first or c.name} ({title or '?'}, formerly {j.title or 'at'} {acct} until {(j.end or 'unknown')[:7]}, connected {_month_year(c)}) who they still know there and for an intro to {_end(anchor.name if anchor else 'the platform team')}",
                suggested_ask=(f"Hi {c.first or c.name}, you were at {acct} until {(j.end or 'recently')[:4]}; I am talking to their engineering leaders about autonomous coding agents. "
                               f"Who on the platform or developer-experience side would you still introduce me to?"),
                score=score, reciprocity=False,
                evidence=[_evidence(c, rep_id, "connection_alumni", quote=f"{c.name}: {j.title or '?'} at {j.company} until {(j.end or 'unknown')[:10]} (Crustdata); connected {c.connected_on or 'unknown'}")]))
            edges.append(_rep_edge(rep_id, c))
            continue
        # ---- bridge: at a Devin customer, a partner or a vendor already clustered around the anchors
        br = _bridge_kind(c, customers, vendors)
        if br:
            kind, display, base = br
            score = round(min(1.0, base if kind == "vendor" else base * (0.6 + 0.4 * sc["recency"])), 3)
            anchor = closest_anchor(title, contacts)
            tier_txt = {"customer": "a Devin customer", "partner": "a Cognition partner", "vendor": "a vendor whose people already engage with the anchors"}[kind]
            paths.append(WarmPath(
                id=stable_id(account.domain, "connection_bridge", rep_id, c.id), account_domain=account.domain, type="connection_bridge",
                target_contact_id=anchor.id if anchor else None, via=f"{c.name} ({title or '?'}, {display})"[:160], via_url=c.url,
                route=f"Ask {c.first or c.name} ({title or '?'} at {display}, {tier_txt}; connected {_month_year(c)}) whether they know anyone at {acct}, or for an intro to {anchor.name if anchor else 'their counterpart there'}.",
                suggested_ask=(f"Hi {c.first or c.name}, does {display} work with anyone on the engineering side at {acct}? "
                               f"If so I would value an intro, or your read on who there owns developer productivity."),
                score=score, reciprocity=False,
                evidence=[_evidence(c, rep_id, f"connection_bridge:{kind}")]))
            edges.append(_rep_edge(rep_id, c))

    # ---- second degree: rows added by enrich.second_degree at the account
    for c in m.connections:
        if c.degree != 2 or not matches_account(c, account):
            continue
        via = sorted((by_id[v] for v in c.via if v in by_id), key=lambda v: scores.get(v.id, 0), reverse=True)
        if not via:
            continue
        v = via[0]
        me = next((k for k in contacts if same_person(c, k)), None)
        title = current_title(c)
        score = round(0.35 * scores.get(v.id, connection_score(v)["score"]), 3)
        paths.append(WarmPath(
            id=stable_id(account.domain, "second_degree", rep_id, c.id), account_domain=account.domain, type="second_degree",
            target_contact_id=me.id if me else None, via=f"{v.name} ({current_title(v) or '?'}, {acct})"[:160], via_url=v.url,
            route=f"Ask {v.first or v.name} ({current_title(v) or '?'}, connected {_month_year(v)}) for an intro to {c.name} ({title or '?'}), who is at {acct} with them.",
            suggested_ask=(f"Hi {v.first or v.name}, do you know {c.name} ({title or 'at ' + acct})? "
                           f"I am talking to {acct} engineering leaders about autonomous coding agents and would value a short intro."),
            score=score, reciprocity=False,
            evidence=[_evidence(c, rep_id, "second_degree", quote=f"{c.name}: {title or '?'} at {current_company(c) or acct} (Crustdata person_search), via {v.name}")]))
        d = connected_date(v.connected_on)
        edges.append(RelationshipEdge(src_name=v.name, src_url=v.url, src_company=current_company(v), src_role_class="other", dst_name=c.name,
                                      dst_url=c.url, dst_company=current_company(c), kind="mention", post_url=None, at=d.isoformat() if d else None))
    paths.sort(key=lambda p: p.score, reverse=True)
    log.info("%s: %d network paths for rep %s (%d first-degree)", account.domain, len(paths), rep_id, sum(1 for p in paths if p.type == "first_degree"))
    return paths, edges
