"""Break-in plan: one page per (account, rep) that answers "how do I break in, through whom, and what do I say".

Sources (all already on disk or in the CRM; nothing here starts research or spends Crustdata credits):
  - the account's latest run (store, else samples/<domain>/): buying map contacts, stored warm paths, verified signals
  - the rep's uploaded LinkedIn network (context/reps/<rep>/network.json) through ara.network.paths.network_warm_paths
  - prior touches from the CRM: HubSpot (HUBSPOT_ACCESS_TOKEN set) or the fake CRM fixtures otherwise; read-only
  - drafts: one Claude call writes the summary and every draft as prose; each draft body then goes through the
    existing rep-voice rewrite (ara.drafting.voice.rewrite: Together when TOGETHER_API_KEY is set, Claude Haiku fallback)

Code decides everything that is not prose: which contacts are targets, the route per target and its strength, the
order, the next step (a rule table over the touches), and the day-by-day steps. Models never pick a route or a date.

Route policy: a route is warm ONLY when a real person at Cognition knows the connector. That means the rep's own
uploaded LinkedIn network, or any other rep's uploaded network (context/reps/*/network.json: every BDR who uploads
their connections widens the map for everyone). Two people at the account engaging with each other's posts is
relationship evidence for the org chart, never a route: nobody at Cognition can ask them for anything.

Route strength (route.strength), best first:
  strong  the rep is connected to the target (direct), or to a connector at the account whose title scores >= 0.3 in
          ara.network.paths.connection_score, or a stored warm path runs through one of the rep's own connections;
          a Cognition colleague is connected to the target directly (ask the colleague for the intro)
  medium  a junior connection at the account, a connection who used to work there (enriched), a 2nd-degree path, a
          Cognition colleague who used to work there (alumni_bridge), the rep's own mutual_connection paths, or a
          connector that a Cognition colleague (not the rep) is connected to (route.through_rep names them)
  none    cold
Connections at Devin customers / partners (connection_bridge) are not routes to a named person; the best one becomes an
account-level step ("ask whether they know anyone at <account>").

Cold targeting: with no warm route the plan aims lower, at a Director, line manager or senior practitioner who feels
the problem, not the CTO. select_targets scales a cold contact's rank by COLD_FIT[seniority]; the prose prompt tells
the model the route is cold so the copy reads as a peer observation with one small question, never an intro ask.

Cache: out/plans/<domain>/<rep>.json keyed by (domain, rep, network uploaded_at, latest run id, CRM source, version).
GET serves the cache; regenerate recomputes (CRM touches and model calls included).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ara.config import settings
from ara.schemas import Account, Contact, RelationshipEdge, Signal, WarmPath, now_iso

log = logging.getLogger(__name__)

__all__ = ["build_breakin_plan", "get_plan", "stack_why_now", "cache_key", "cache_path", "render_plan_text", "select_targets", "next_step_for",
           "build_steps", "why_now", "crm_for_plan", "PLAN_VERSION", "STRENGTH_RANK"]

PLAN_VERSION = 7  # 3: people block and mentions (ara.breakin.people)
MAX_TARGETS = 6
MIN_TARGETS = 3
DEFAULT_TARGETS = 5
SUMBLE_BONUS = 0.1  # rank bonus for a contact Sumble's engineering-leadership search also returns
STRENGTH_RANK: dict[str, int] = {"strong": 3, "medium": 2, "weak": 1, "none": 0}
# How good a cold target someone is, by Crustdata seniority: people who live with the problem answer cold notes;
# executives do not. Unknown seniority counts as a manager.
COLD_FIT: dict[str, float] = {"CXO": 0.25, "Owner / Partner": 0.3, "Vice President": 0.5, "Strategic": 0.5,
                              "Director": 1.0, "Experienced Manager": 1.0, "Entry Level Manager": 0.9, "Senior": 0.85,
                              "Entry Level": 0.5, "In Training": 0.2}
ROLE_ORDER: dict[str, int] = {"champion": 0, "economic_buyer": 1, "technical_evaluator": 2, "adjacent": 3, "wider_net": 4,
                              "unknown": 5, "blocker": 6}
ROLE_LABEL: dict[str, str] = {"economic_buyer": "economic buyer", "champion": "champion", "technical_evaluator": "technical evaluator",
                              "blocker": "blocker", "adjacent": "adjacent", "wider_net": "wider net", "unknown": "contact"}
_DASH = re.compile(r"\s*[—–]\s*")


# ---------------------------------------------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------------------------------------------
def _first(name: str | None) -> str:
    return (name or "").split()[0] if name else "them"


def _person(owner: str | None) -> str:
    from ara.plan import _person as p
    return p(owner)


def _day(s: str | None) -> date | None:
    from ara.plan import _iso_day
    return _iso_day(s)


def _clean(text: str | None) -> str:
    return _DASH.sub(", ", (text or "")).strip()


def _month(d: date | None) -> str:
    return d.strftime("%b %Y") if d else "an unknown date"


def _slug(url: str | None) -> str | None:
    from ara.network.connections import linkedin_slug
    return linkedin_slug(url)


# ---------------------------------------------------------------------------------------------------------------
# context
# ---------------------------------------------------------------------------------------------------------------
def _sample(domain: str, name: str) -> Any:
    p = settings.root / "samples" / domain / name
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except json.JSONDecodeError:
        return None


def load_context(domain: str, run_id: str | None = None) -> dict[str, Any]:
    """Account, contacts, stored warm paths, signals, the run id and the rep the run was made for."""
    from ara.facts.store import get_store
    from ara.network.routes import account_context
    acct, contacts, existing, rid = account_context(domain, run_id)
    store = get_store()
    signals: list[Signal] = store.signals(rid) if rid else []
    run_rep: str | None = None
    if rid:
        run = store.get_run(rid)
        run_rep = run.rep_id if run else None
    summ = _sample(acct.domain, "summary.json") or {}
    if not signals:
        signals = [Signal(**s) for s in (_sample(acct.domain, "signals.json") or [])]
    if not rid:
        rid = (summ.get("run") or {}).get("run_id")
        run_rep = run_rep or (summ.get("run") or {}).get("rep_id")
    edges: list[RelationshipEdge] = store.relationships(rid) if rid else []
    if not edges:
        edges = [RelationshipEdge(**e) for e in (_sample(domain, "relationships.json") or [])]
    return {"account": acct, "contacts": contacts, "existing": existing, "run_id": rid, "signals": signals, "run_rep": run_rep,
            "edges": edges}


def _network(rep: str) -> Any:
    from ara.network.connections import load_network
    try:
        return load_network(rep)
    except Exception as exc:  # noqa: BLE001
        log.warning("network for %s unreadable: %s", rep, exc)
        from ara.network.connections import empty_map
        return empty_map(rep)


def _cognition_networks(rep: str) -> list[tuple[str, str, Any]]:
    """Every other rep's uploaded network: (rep_id, rep name, NetworkMap). Their connections are warm routes too,
    through that colleague."""
    from ara.network.connections import load_network
    out: list[tuple[str, str, Any]] = []
    reps_dir = settings.context_dir / "reps"
    if not reps_dir.is_dir():
        return out
    for p in sorted(reps_dir.glob("*/network.json")):
        other = p.parent.name
        if other == rep:
            continue
        try:
            m = load_network(other)
        except Exception as exc:  # noqa: BLE001
            log.warning("network for %s unreadable: %s", other, exc)
            continue
        if m.connections:
            out.append((other, _rep_name(other, m), m))
    return out


def _rep_name(rep: str, network: Any) -> str:
    try:
        from ara.reps.accounts import public_reps
        hit = next((r for r in public_reps() if r.get("id") == rep and r.get("name")), None)
        if hit:
            return str(hit["name"])
    except Exception:  # noqa: BLE001
        pass
    from ara.drafting.voice.style_card import load_rep
    prof = load_rep(rep)
    if prof and prof.name:
        return prof.name
    try:
        from ara.reps.background import load_background
        bg = load_background(rep)
        if bg and bg.name and not bg.placeholder:
            return bg.name
    except Exception:  # noqa: BLE001
        pass
    owner = getattr(network, "owner", None)
    return owner or rep.title()


def _rep_email(rep: str) -> str | None:
    """The rep's email from the login registry (context/reps/registry.json), so their own sequences are not 'someone else's'."""
    try:
        from ara.reps.accounts import public_reps
        return next((r.get("email") for r in public_reps() if r.get("id") == rep and r.get("email")), None)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------------------------------------------
# why now
# ---------------------------------------------------------------------------------------------------------------
def why_now(signals: list[Signal], k: int = 3) -> list[dict[str, Any]]:
    """Top k signals that clear SIGNAL_FLOOR (quote-verified, with a URL, strength >= 2, confidence >= 0.6), ranked by
    strength x confidence x deal weight (ara.signals.ranking), newest first on ties, at most one per class first. Each
    item carries the signal's deal_evidence so the plan can show "seen at N of M customers before they bought". Fewer
    than k, or none, is the honest answer when nothing clears the bar."""
    from ara.signals.ranking import attach_deal_evidence, clears_floor
    ok = [s for s in signals if s.quote_verified and s.url and clears_floor(s)]
    if any(s.deal_evidence is None for s in ok):
        attach_deal_evidence(ok)
    ok = [s for s in ok if deal_correlated(s.deal_evidence)]  # only what has preceded Cognition deals
    ranked = sorted(ok, key=lambda s: (s.rank_score or s.strength * s.confidence, s.published_at or ""), reverse=True)
    picked: list[Signal] = []
    seen: set[str] = set()
    for s in ranked:
        if s.cls not in seen:
            picked.append(s)
            seen.add(s.cls)
        if len(picked) == k:
            break
    for s in ranked:
        if len(picked) == k:
            break
        if s not in picked:
            picked.append(s)
    return [{"id": s.id, "text": _clean(s.claim), "headline": _headline(s), "so_what": None,
             "url": s.url, "date": (s.published_at or "")[:10] or None, "cls": s.cls,
             "strength": s.strength, "quote": _clean(s.quote)[:300] or None,
             "deal_evidence": s.deal_evidence.model_dump() if s.deal_evidence else None} for s in picked]


# A signal earns a place in "Why now" only when the same class preceded Cognition deals: at least a quarter of the
# customers with a dossier showed it in the year before they bought, and (when the backtest measured it) it appeared
# more often at customers than at lookalikes. Everything else stays in the research view, never in the plan.
DEAL_MIN_SHARE = 0.25
DEAL_MIN_LIFT = 1.1


def deal_correlated(de: Any) -> bool:
    if de is None or not de.of or de.of < 10:
        return False
    if de.seen_in / de.of < DEAL_MIN_SHARE:
        return False
    return de.lift is None or de.lift >= DEAL_MIN_LIFT


def _headline(s: Signal) -> str:
    """A short bold line from the claim: the part after the class label, first sentence, trimmed. The prose call
    may replace it with a better one (<= 12 words); this is the deterministic fallback."""
    body = _clean(s.claim)
    body = body.split(":", 1)[1].strip() if ":" in body[:60] else body
    first = re.split(r"(?<=[.!?])\s", body, 1)[0].strip().rstrip(".")
    return (first[:110] + ("..." if len(first) > 110 else "")) or body[:110]


def stack_why_now(prof: Any, why: list[dict[str, Any]], k: int = 3) -> list[dict[str, Any]]:
    """Fill why-now slots the signals left empty with the newest Sumble job posts that name Devin-relevant tools
    (dated, linked, the tools as Sumble extracted them). Never displaces a verified signal."""
    if not prof or len(why) >= k:
        return []
    seen = {w.get("url") for w in why}
    out: list[dict[str, Any]] = []
    for j in sorted([j for j in prof.jobs if j.matched and j.url], key=lambda j: j.posted or "", reverse=True):
        if j.url in seen:
            continue
        out.append({"text": _clean(f"Job post '{j.title or 'untitled'}' names {', '.join(j.matched[:3])} (Sumble)"),
                    "url": j.url, "date": j.posted})
        seen.add(j.url)
        if len(why) + len(out) >= k:
            break
    return out


# ---------------------------------------------------------------------------------------------------------------
# routes (code only)
# ---------------------------------------------------------------------------------------------------------------
def _route(**kw: Any) -> dict[str, Any]:
    base = {"type": "warm", "via_name": None, "via_title": None, "via_company": None, "via_linkedin": None, "relationship": None,
            "strength": "none", "ask": None, "through_rep": None, "_score": 0.0, "_kind": None, "_connector": None, "_target": None, "_direct": False,
            "_via_job": None}
    base.update(kw)
    return base


def cold_route(c: Contact) -> dict[str, Any]:
    return _route(type="cold", relationship=f"No one in your network connects to {_first(c.name)} yet, so this one starts cold.",
                  strength="none", _kind="cold", _connector=None)


def _target_desc(c: Contact) -> str:
    return f"{c.name} ({c.title})" if c.title else c.name


def route_candidates(account: Account, contacts: list[Contact], existing: list[WarmPath], rep: str, run_id: str | None,
                     run_rep: str | None, network: Any) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]], list[dict[str, Any]]]:
    """(routes by contact id, account-level connectors usable for any target, customer/partner bridges)."""
    from ara.network.connections import connected_date, current_company, current_title
    from ara.network.paths import connection_score, network_warm_paths
    acct = account.name or account.domain
    by_target: dict[str, list[dict[str, Any]]] = {}
    generic: list[dict[str, Any]] = []
    bridges: list[dict[str, Any]] = []
    first_degree = {(_slug(c.url) or c.id): c for c in network.connections if c.degree == 1}
    by_id = {c.id: c for c in contacts}

    def add(cid: str | None, r: dict[str, Any]) -> None:
        if cid:
            by_target.setdefault(cid, []).append(r)

    def from_network(net: Any, net_rep: str, through: tuple[str, str] | None) -> None:
        """Routes from one uploaded network. `through` = (rep_id, rep name) when it is a colleague's, not the rep's."""
        paths, _ = network_warm_paths(account, contacts, net_rep, run_id, existing_paths=existing, network=net)
        conns = {(_slug(c.url) or c.id): c for c in net.connections}
        who = "you" if through is None else through[1]
        knows = "you have been connected on LinkedIn" if through is None else f"your colleague {through[1]} has been connected on LinkedIn"
        tr = None if through is None else {"rep": through[0], "name": through[1]}
        cap = (lambda st: st) if through is None else (lambda st: "medium" if st == "strong" else st)
        for p in paths:
            conn = conns.get(_slug(p.via_url) or "")
            name = conn.name if conn else (p.via or "").split(" (")[0]
            title = current_title(conn) if conn else None
            since = connected_date(conn.connected_on) if conn else None
            company = current_company(conn) if conn else None
            if p.type == "first_degree" and p.reciprocity and p.target_contact_id:
                t = by_id.get(p.target_contact_id)
                tn = _first(t.name if t else name)
                add(p.target_contact_id, _route(
                    via_name=name, via_title=title, via_company=company or acct, via_linkedin=p.via_url, through_rep=tr,
                    relationship=(f"You and {tn} are already connected on LinkedIn (since {_month(since)})." if through is None
                                  else f"{through[1]} at Cognition is connected to {tn} on LinkedIn (since {_month(since)}); ask them for the intro."),
                    strength="strong", ask=None, _score=2.0 if through is None else 1.2, _kind="direct" if through is None else "colleague_direct",
                    _connector=_slug(p.via_url), _direct=through is None))
            elif p.type == "first_degree":
                sc = connection_score(conn)["score"] if conn else p.score
                cur = next((j for j in (conn.enriched.jobs if conn and conn.enriched else []) if j.current), None)
                generic.append(_route(_via_job=(title, cur.start if cur else None, None),
                    via_name=name, via_title=title, via_company=company or acct, via_linkedin=p.via_url, through_rep=tr,
                    relationship=f"{name} works at {acct} as {title or 'an employee'}; {knows} since {_month(since)}.",
                    strength=cap("strong" if sc >= 0.3 else "medium"), _score=0.4 + float(sc) - (0.1 if through else 0.0),
                    _kind="first_degree", _connector=_slug(p.via_url), _target=p.target_contact_id))
            elif p.type == "connection_alumni":
                q = (p.evidence[0].quote if p.evidence else "") or ""
                m = re.search(r":\s*(.*?) at (.*?) until (\S+)", q)
                past = f"worked at {acct} as {m.group(1)} until {m.group(3)[:7]}" if m else f"used to work at {acct}"
                pj = next((j for j in sorted((conn.enriched.jobs if conn and conn.enriched else []), key=lambda x: x.end or "", reverse=True)
                           if not j.current and m and (j.title or "") == m.group(1)), None)
                generic.append(_route(_via_job=(m.group(1) if m else None, pj.start if pj else None, m.group(3)[:10] if m else "unknown"),
                    via_name=name, via_title=title, via_company=company, via_linkedin=p.via_url, through_rep=tr,
                    relationship=f"{name} {past}; {knows} since {_month(since)}.",
                    strength="medium", _score=float(p.score) - (0.1 if through else 0.0), _kind="connection_alumni",
                    _connector=_slug(p.via_url), _target=p.target_contact_id))
            elif p.type == "second_degree" and p.target_contact_id:
                t = by_id.get(p.target_contact_id)
                add(p.target_contact_id, _route(
                    via_name=name, via_title=title, via_company=company or acct, via_linkedin=p.via_url, through_rep=tr,
                    relationship=f"{_first(t.name if t else 'They')} works at {acct} with {name}, who {who} {'have' if through is None else 'has'} been connected to since {_month(since)}.",
                    strength="medium", _score=float(p.score) - (0.1 if through else 0.0), _kind="second_degree", _connector=_slug(p.via_url)))
            elif p.type == "connection_bridge" and through is None:
                kind = next((e.extractor.rsplit(":", 1)[-1] for e in p.evidence if e.extractor and ":" in e.extractor), "bridge")
                bridges.append({"name": name, "title": title, "company": company, "linkedin": p.via_url, "kind": kind,
                                "score": float(p.score), "seniority": connection_score(conn)["seniority"] if conn else 0.0})

    if network.connections:
        from_network(network, rep, None)
    colleague_first_degree: dict[str, tuple[str, str]] = {}
    for other_rep, other_name, other_net in _cognition_networks(rep):
        from_network(other_net, other_rep, (other_rep, other_name))
        for c in other_net.connections:
            if c.degree == 1:
                colleague_first_degree.setdefault(_slug(c.url) or c.id, (other_rep, other_name))

    for w in existing:
        tid = w.target_contact_id
        t = by_id.get(tid) if tid else None
        via_name = w.via_name or (w.via or "").split(" (")[0] or None
        in_net = bool(w.via_url) and (_slug(w.via_url) in first_degree)
        rep_owned = any((e.source or "") == f"rep_network:{rep}" for e in w.evidence)
        if w.type in ("vendor_cluster", "shared_community", "profile_similarity", "prior_exposure", "connection_bridge",
                      "shared_background", "direct_engagement"):
            continue  # angles, account-level ideas or people outside the account: not a person who can introduce you
        if w.type in ("first_degree", "connection_alumni", "second_degree"):
            continue  # a stored copy of a network route: from_network rebuilds it live with the right sentence
            # (a stored connection_alumni once became "works alongside X at the account" through the branch below)
        other_rep = next((e.source.split(":", 1)[1] for e in w.evidence if (e.source or "").startswith("rep_network:")), None)
        via_slug = _slug(w.via_url) or ""
        colleague_knows = colleague_first_degree.get(via_slug)
        if w.type == "colleague_bridge" and not in_net and not colleague_knows:
            continue  # two people at the account engaging with each other: org-chart evidence, nobody at Cognition knows them
        if w.type == "colleague_bridge" and t and colleague_knows and not in_net:
            m = re.search(r"They (comment on|engage with) each other's posts \(([^)]*)\)", w.route or "")
            how = f"they {m.group(1)} each other's LinkedIn posts ({m.group(2)})" if m else "they engage with each other's LinkedIn posts"
            add(tid, _route(via_name=via_name, via_title=(w.via_title or "").replace("colleague at ", "").strip() or None,
                            via_company=acct, via_linkedin=w.via_url, through_rep={"rep": colleague_knows[0], "name": colleague_knows[1]},
                            relationship=f"{colleague_knows[1]} at Cognition is connected to {via_name}, who works with {_first(t.name)} at {acct}; {how}.",
                            strength="medium", _score=float(w.score), _kind="colleague_bridge", _connector=via_slug))
            continue
        if w.type == "mutual_connection" and not (rep_owned or in_net) and not other_rep:
            continue  # cannot tell whose connection this is
        if w.type in ("mutual_connection", "colleague_bridge") and not w.reciprocity:
            continue  # a connection engaged with the target but the target never engaged back: not a route
        if in_net and t:
            add(tid, _route(via_name=via_name, via_title=w.via_title, via_company=acct if w.type == "colleague_bridge" else None,
                            via_linkedin=w.via_url,
                            relationship=f"{via_name} is one of your LinkedIn connections and works alongside {_first(t.name)} at {acct}.",
                            strength="strong", _score=max(0.5, w.score), _kind=w.type, _connector=_slug(w.via_url)))
            continue
        if w.type == "alumni_bridge":
            r = _route(via_name=via_name, via_title=w.via_title, via_company="Cognition", via_linkedin=w.via_url,
                       relationship=f"{via_name} is your colleague at Cognition and used to work at {acct}.",
                       strength="medium", _score=float(w.score), _kind="alumni_bridge", _connector=_slug(w.via_url) or via_name)
            if t:
                add(tid, r)
            else:
                generic.append(r)
        elif w.type == "mutual_connection" and t:
            mine = rep_owned or in_net
            tr = None if mine else {"rep": other_rep, "name": _rep_name(other_rep, None)}
            rel = _clean(w.route).split(":")[0].rstrip(".") + "."
            if not mine:
                rel = f"{tr['name']} at Cognition is connected to {via_name}. {rel}"
            add(tid, _route(via_name=via_name, via_title=w.via_title, via_company=acct, via_linkedin=w.via_url, through_rep=tr,
                            relationship=rel, strength=("strong" if w.score >= 0.5 else "medium") if mine else "medium",
                            _score=float(w.score) - (0.0 if mine else 0.1), _kind="mutual_connection", _connector=_slug(w.via_url)))
    return by_target, generic, bridges


def followers_for(target: Contact, edges: list[RelationshipEdge], network: Any, account: Account, rep_name: str,
                  limit: int = 5) -> list[dict[str, Any]]:
    """People the rep is connected to who engage with this target's posts, wherever they work, ranked by how often.
    They are not a warm route (the plan never claims they know the target) but worth one question: "do you know
    them?". Counts come from the stored engagement edges (reactions, comments, replies); the ask never cites them."""
    from ara.network.connections import company_key, current_company, current_title
    from ara.schemas import ENGAGEMENT_KINDS
    mine = {(_slug(c.url) or c.id): c for c in network.connections if c.degree == 1}
    tslug = _slug(target.linkedin_url) or ""
    tname = target.name.strip().lower()
    tally: dict[str, dict[str, Any]] = {}
    for e in edges:
        if e.kind not in ENGAGEMENT_KINDS:
            continue
        if (_slug(e.dst_url) or "") != tslug and (e.dst_name or "").strip().lower() != tname:
            continue
        sslug = _slug(e.src_url) or ""
        conn = mine.get(sslug)
        if conn is None or sslug == tslug:
            continue
        row = tally.setdefault(sslug, {"name": conn.name, "linkedin": conn.url, "title": current_title(conn), "company": current_company(conn),
                                       "reactions": 0, "comments": 0, "last_at": None, "same_company": False})
        if e.kind == "reaction":
            row["reactions"] += 1
        else:
            row["comments"] += 1
        if e.at and (row["last_at"] is None or e.at > row["last_at"]):
            row["last_at"] = e.at[:10]
    acct = account.name or account.domain
    tfirst = _first(target.name)
    out = []
    for r in sorted(tally.values(), key=lambda r: (r["comments"] * 2 + r["reactions"], r["last_at"] or ""), reverse=True)[:limit]:
        r["same_company"] = company_key(r["company"] or "") in {company_key(acct), company_key(account.domain.split(".")[0])}
        r["total"] = r["reactions"] + r["comments"]
        v = _first(r["name"])
        r["ask"] = (f"Hi {v}, quick question: do you happen to know {target.name} at {acct}? I noticed you follow {tfirst}'s posts. "
                    f"I'm talking to {acct}'s engineering leaders about Devin, and a short note from someone {tfirst} knows would land better than a cold one. "
                    f"No worries at all if not.\n\n{rep_name.split()[0]}")
        out.append(r)
    return out


def _ask_for(route: dict[str, Any], c: Contact, account: Account) -> str | None:
    acct = account.name or account.domain
    v = _first(route.get("via_name"))
    t = _target_desc(c)
    k = route.get("_kind")
    if k == "cold":
        return None
    if k == "direct":
        return f"Message {_first(c.name)} directly; no intro needed."
    tr = route.get("through_rep")
    if k == "colleague_direct" and tr:
        return f"Ask {tr['name']} to introduce you to {_first(c.name)}; offer the two-line blurb they can forward."
    if tr:
        return f"Ask {tr['name']} to connect you with {v}, then ask {v} for a short intro to {t}."
    if k in ("connection_alumni", "alumni_bridge"):
        return f"Ask {v} whether they still know {t}, or who is closest to them at {acct}, and for a short intro."
    return f"Ask {v} for a short intro to {t}; offer to write the two-line blurb they forward."


def pick_route(c: Contact, by_target: dict[str, list[dict[str, Any]]], generic: list[dict[str, Any]],
               used: dict[str, int]) -> dict[str, Any]:
    """The single best route for one contact: highest strength, then score, penalising connectors already used."""
    from ara.network.paths import INTRO_MIN, intro_credibility
    cands = [dict(r) for r in by_target.get(c.id, [])]
    for g in generic:
        r = dict(g)
        vj = r.get("_via_job")
        if vj and r.get("_kind") in ("first_degree", "connection_alumni"):
            # can this connection actually vouch for THIS person? (a Personal Banker cannot introduce a VP of Engineering)
            cred, why = intro_credibility(vj[0], vj[1], vj[2], c.title, c.start_date)
            if cred < INTRO_MIN:
                continue
            r["_score"] = float(r["_score"]) * (0.5 + cred)
            r["relationship"] = f"{r['relationship']} Likely to know {_first(c.name)}: {why}."
            if r["strength"] == "strong" and cred < 0.6:
                r["strength"] = "medium"
        if r.get("_target") == c.id:  # the network map already matched this connector to this contact by title
            r["_score"] = float(r["_score"]) + 0.1
        cands.append(r)
    if not cands:
        return cold_route(c)

    def key(r: dict[str, Any]) -> tuple[float, float]:
        return (STRENGTH_RANK[r["strength"]], float(r["_score"]) - 0.25 * used.get(r.get("_connector") or "", 0))
    return max(cands, key=key)


# ---------------------------------------------------------------------------------------------------------------
# CRM touches
# ---------------------------------------------------------------------------------------------------------------
def crm_for_plan() -> tuple[Any, dict[str, Any]]:
    """(adapter, hubspot block). HubSpot when HUBSPOT_ACCESS_TOKEN is set, else the fake CRM fixtures."""
    from ara.adapters.crm_common import env
    if env("HUBSPOT_ACCESS_TOKEN"):
        try:
            from ara.adapters.hubspot import HubSpotCRM
            return HubSpotCRM(), {"connected": True, "source": "hubspot", "error": None}
        except Exception as exc:  # noqa: BLE001
            log.warning("hubspot unavailable, using the fake CRM: %s", exc)
            from ara.adapters.crm import FakeSalesforce
            return FakeSalesforce(), {"connected": False, "source": "fake", "error": f"hubspot: {exc}"[:300]}
    from ara.adapters.crm import FakeSalesforce
    return FakeSalesforce(), {"connected": False, "source": "fake", "error": None}


def touches_for(crm: Any, c: Contact, account: Account, info: dict[str, Any]) -> tuple[Any, list[dict[str, Any]]]:
    try:
        return crm.contact_touches(email=c.email, linkedin_url=c.linkedin_url, name=c.name, company=account.name or account.domain)
    except Exception as exc:  # noqa: BLE001
        log.warning("crm touches for %s failed: %s", c.name, exc)
        info["error"] = (info.get("error") or f"{type(exc).__name__}: {exc}")[:300]
        if info.get("source") == "hubspot":
            info["connected"] = False
        return None, []


# ---------------------------------------------------------------------------------------------------------------
# next step and steps (rule tables)
# ---------------------------------------------------------------------------------------------------------------
def _months(days: list[date]) -> str:
    ms: list[str] = []
    for d in sorted(days):
        m = d.strftime("%b")
        if m not in ms:
            ms.append(m)
    return " and ".join(ms) if len(ms) <= 2 else ", ".join(ms[:-1]) + " and " + ms[-1]


def next_step_for(c: Contact, route: dict[str, Any], touches: list[dict[str, Any]], status: Any, rep_email: str | None,
                  today: date) -> str:
    """First matching rule wins:
      do not contact in the CRM                    -> do not contact
      active sequence owned by someone else         -> check with the owner first
      a reply or meeting in the last 60 days        -> continue that thread
      >= 2 unanswered outbound emails/calls         -> stop cold, use the warm route (or switch channel)
      1 unanswered outbound                         -> one more touch on a different channel / the warm route
      nothing on record                             -> open through the route
    """
    first = _first(c.name)
    via = _first(route.get("via_name")) if route.get("type") == "warm" and not route.get("_direct") else None
    if status is not None and getattr(status, "do_not_contact", False):
        return f"Do not contact: {status.dnc_reason or 'opted out in the CRM'}."
    seqs = [t for t in touches if t["channel"] == "sequence" and t.get("_state") in ("active", "paused")]
    if seqs:
        s = seqs[0]
        owner = s.get("owner")
        if owner and owner != rep_email:
            return (f"{first} is in {_person(owner)}'s sequence \"{s.get('subject')}\" since {_day(s['date']) or 'recently'}; "
                    f"check with {_first(_person(owner))} before you add a touch.")
    dated = [(t, _day(t["date"])) for t in touches if t["channel"] != "sequence" and _day(t["date"])]
    engaged = [(t, d) for t, d in dated if (t["channel"] == "meeting" or (t["channel"] in ("email", "call") and t["direction"] == "in"))
               and d and (today - d).days <= 60]
    if engaged:
        t, d = engaged[0]
        what = "met" if t["channel"] == "meeting" else "replied"
        who = f" with {_person(t.get('owner'))}" if t["channel"] == "meeting" and t.get("owner") else ""
        return (f"{first} {what}{who} on {d.strftime('%b %d')}; follow up on that thread"
                f"{' with ' + _first(_person(t.get('owner'))) if t.get('owner') and t.get('owner') != rep_email else ''} instead of starting a new one.")
    last_in = max((d for t, d in dated if t["direction"] == "in" and d), default=None)
    unanswered = [(t, d) for t, d in dated if t["channel"] in ("email", "call") and t["direction"] == "out" and d
                  and (last_in is None or d > last_in)]
    emails = [d for t, d in unanswered if t["channel"] == "email"]
    calls = [d for t, d in unanswered if t["channel"] == "call"]
    if len(unanswered) >= 2:
        did = []
        if emails:
            did.append(f"emailed {len(emails)} time{'s' if len(emails) != 1 else ''}")
        if calls:
            did.append(f"called {len(calls)} time{'s' if len(calls) != 1 else ''}")
        head = " and ".join(did).capitalize() + f" in {_months([d for _, d in unanswered if d])}, no reply"
        if via:
            return f"{head}. Go through {via} for a warm intro instead of another cold email."
        if route.get("_direct"):
            return f"{head}. You are connected on LinkedIn, so message {first} there instead of another email."
        return f"{head}. Switch channel: a LinkedIn note with a new angle, not another email in the same thread."
    if len(unanswered) == 1:
        t, d = unanswered[0]
        head = f"One {'email' if t['channel'] == 'email' else 'call'} on {d.strftime('%b %d')}, no reply"
        if via:
            return f"{head}. Ask {via} for the intro before touching {first} again."
        return f"{head}. Follow up once on LinkedIn with a different angle."
    notes = [t for t in touches if t["channel"] == "note"]
    lead = "No outreach on record yet" + (" (only internal notes)" if notes else "")
    if route.get("_direct"):
        return f"{lead}. Message {first} on LinkedIn; you are already connected."
    if via:
        return f"{lead}. Ask {via} for the intro first, then email {first} if it stalls."
    return f"{lead}. Email {first} and send a LinkedIn connect the same day."


def build_steps(targets: list[dict[str, Any]], bridge: dict[str, Any] | None, account: Account) -> list[dict[str, Any]]:
    """Day-by-day sequence from the ordered targets (code only)."""
    acct = account.name or account.domain
    rows: list[tuple[int, int, str, str | None]] = []  # (day, tiebreak, action, contact)
    opener_days = [1, 1, 3, 3, 5, 5]
    seq = 0
    for i, t in enumerate(targets):
        first = _first(t["name"])
        r = t["route"]
        ns = t["next_step"]
        day = opener_days[min(i, len(opener_days) - 1)]
        if ns.startswith("Do not contact"):
            continue
        if t.get("_seq_owner"):
            owner = _person(t["_seq_owner"])
            rows.append((1, seq, f"Ask {owner} about {first} before any touch; {first} is in their active sequence", t["contact_id"]))
            seq += 1
            continue
        if "follow up on that thread" in ns:
            rows.append((day, seq, f"Follow up with {first} on the existing thread", t["contact_id"]))
            seq += 1
            continue
        if r["type"] == "cold" and ("Switch channel" in ns or "Follow up once on LinkedIn" in ns):
            rows.append((day, seq, f"Send {first} the LinkedIn message (new angle; no more cold email)", t["contact_id"]))
            rows.append((day + 5, seq, f"No reply from {first}: try one call, then park until a new signal", t["contact_id"]))
            seq += 1
            continue
        if r["type"] == "warm" and not r.get("_direct"):
            v = _first(r["via_name"])
            rows.append((day, seq, f"Send {v} the intro request for {first} ({t['title'] or t['role']})", t["contact_id"]))
            rows.append((day + 4, seq, f"If {v} has not replied, nudge once; if the intro stalls, email {first} directly", t["contact_id"]))
        elif r.get("_direct"):
            rows.append((day, seq, f"Message {first} on LinkedIn (you are already connected)", t["contact_id"]))
            rows.append((day + 4, seq, f"No reply from {first}: send the email version", t["contact_id"]))
        else:
            rows.append((day, seq, f"Email {first} and send a LinkedIn connect", t["contact_id"]))
            rows.append((day + 4, seq, f"No reply from {first}: send the LinkedIn message, then call", t["contact_id"]))
        seq += 1
    if bridge:
        who = f"{bridge['name']} ({bridge['title'] or 'connection'} at {bridge['company']})"
        what = {"customer": "a Devin customer", "partner": "a Cognition partner"}.get(bridge["kind"], "a company close to the account")
        rows.append((2, 99, f"Ask {who}, {what}, whether they know anyone on {acct}'s engineering side", None))
    rows.sort(key=lambda x: (x[0], x[1]))
    rows = rows[:10]
    return [{"order": i + 1, "when": f"Day {d}", "action": a, "target_contact_id": cid} for i, (d, _, a, cid) in enumerate(rows)]


# ---------------------------------------------------------------------------------------------------------------
# target selection
# ---------------------------------------------------------------------------------------------------------------
def select_targets(contacts: list[Contact], routes: dict[str, dict[str, Any]], blocked: set[str], n: int = DEFAULT_TARGETS,
                   evidence: dict[str, str] | None = None) -> list[Contact]:
    """Best economic buyer, champion and technical evaluator first, then the best remaining routes; blockers and
    do-not-contact people are left out. `routes` holds the chosen route per contact id. `evidence` (contact id -> line,
    from ara.researchers.sumble.target_evidence) breaks ties between equally reachable people in favour of the ones
    Sumble independently places in engineering leadership (a SUMBLE_BONUS on rank, never above route strength)."""
    pool = [c for c in contacts if c.id not in blocked and c.buying_role != "blocker"]
    ev = evidence or {}

    def k(c: Contact) -> tuple[float, float]:
        r = routes.get(c.id) or {}
        st = STRENGTH_RANK.get(r.get("strength", "none"), 0)
        fit = 1.0 if st else COLD_FIT.get(c.seniority or "", 0.9)  # cold: aim lower in the org
        return (st, float(c.rank_score) * fit + (SUMBLE_BONUS if c.id in ev else 0.0))
    chosen: list[Contact] = []
    for role in ("champion", "economic_buyer", "technical_evaluator"):
        best = sorted([c for c in pool if c.buying_role == role and c not in chosen], key=k, reverse=True)[:3]
        if best:
            chosen.append(max(best, key=k))
    rest = sorted([c for c in pool if c not in chosen], key=k, reverse=True)
    for c in rest:
        if len(chosen) >= n:
            break
        chosen.append(c)
    # any extra strong warm route among the pool earns a slot up to MAX_TARGETS
    for c in rest:
        if len(chosen) >= MAX_TARGETS:
            break
        if c not in chosen and (routes.get(c.id) or {}).get("strength") == "strong":
            chosen.append(c)
    return chosen


def _pool(contacts: list[Contact], by_target: dict[str, list[dict[str, Any]]], evidence: dict[str, str] | None = None) -> list[Contact]:
    anchors = [c for c in contacts if c.is_anchor]
    top = sorted(contacts, key=lambda c: c.rank_score, reverse=True)
    pool = anchors if len(anchors) >= MIN_TARGETS else top[:15]
    ids = {c.id for c in pool}
    for c in top[:60]:  # someone the rep can reach warmly, or whom Sumble independently names, but who is not an anchor
        if c.id not in ids and (any(r["strength"] == "strong" for r in by_target.get(c.id, [])) or c.id in (evidence or {})):
            pool.append(c)
            ids.add(c.id)
    return pool


# ---------------------------------------------------------------------------------------------------------------
# prose (one model call) and voice
# ---------------------------------------------------------------------------------------------------------------
class _TargetProse(BaseModel):
    contact_id: str
    email_subject: str = Field(description="1-4 words, no punctuation tricks")
    email_body: str = Field(description="first-touch email to the target, 50-110 words, greeting and sign-off included")
    linkedin_body: str = Field(description="LinkedIn message to the target, under 450 characters")
    intro_request_body: str | None = Field(default=None, description="note to the connector asking for the intro; null when the route is cold or direct")


class _WhyProse(BaseModel):
    signal_id: str
    headline: str = Field(description="<= 12 words, specific and concrete: the program, role, tool or number from the evidence; no company name")
    so_what: str = Field(description="<= 20 words, a plain fact about them, never advice or a pitch: what this change means for their engineering work right now")


class _PlanProseV2(BaseModel):  # renamed from _PlanProseV2: the LLM cache keys on the schema name
    summary: str = Field(description="2-3 plain sentences: the angle for this account and who to start with")
    why_now: list[_WhyProse] = Field(default_factory=list, description="one entry per why_now_signals line, in order")
    targets: list[_TargetProse]


def _banned_words() -> list[str]:
    try:
        from ara.positioning.loader import load_kb
        return [w.lower() for w in load_kb().banned_words]
    except Exception:  # noqa: BLE001
        return []


def banned_hits(text: str, banned: list[str]) -> list[str]:
    t = (text or "").lower()
    return [w for w in banned if re.search(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", t)]


_PLAN_CHECKS = ("no_em_dash", "banned_words", "one_question_max", "no_meeting_ask_first_touch", "no_pitch_in_note", "opener", "greeting_signoff")


def plan_text_checks(text: str, fmt: str | None, rep: str = "plan", rep_profile: Any = None) -> list[str]:
    """The drafter's code checks that apply to a plan message with no evidence context: dashes, banned words (KB and
    the rep's own), one question, no meeting ask on a first touch, no pitch in a note. Length is the plan prompt's own
    (50-110 words), so the drafter's email limit is not applied here. Returns the failures (empty = pass)."""
    from ara.drafting.checks import DETERMINISTIC
    from ara.positioning.loader import load_kb
    from ara.schemas import Draft
    if not (text or "").strip():
        return []
    kb_fmt = fmt if fmt in ("email", "email_followup", "linkedin_note", "linkedin_message", "internal_forward") else "internal_forward"
    d = Draft(id="plan", account_domain="plan", contact_id="plan", rep_id=rep, format=kb_fmt, variant="signal_led", body=text)  # type: ignore[arg-type]
    ctx: dict[str, Any] = {"kb": load_kb(), "rep_profile": rep_profile, "facts": [], "signals": [], "allowed_lower": set(),
                           "is_followup": fmt is None, "utterance_ids": [], "extra_number_text": "", "extra_support_ids": set()}
    fails = []
    for name, fn in DETERMINISTIC:
        if name not in _PLAN_CHECKS:
            continue
        try:
            r = fn(d, ctx)
        except Exception as exc:  # noqa: BLE001
            r = {"passed": False, "detail": f"check error: {exc}"}
        if not r.get("passed"):
            fails.append(f"{name}: {r.get('detail')}")
    return fails


def _prose_prompt(account: Account, rep_name: str, why: list[dict[str, Any]], signals: list[Signal],
                  targets: list[dict[str, Any]], banned: list[str]) -> tuple[str, str]:
    from ara.llm import wrap_data
    acct = account.name or account.domain
    sig_lines = []
    for s in signals[:3]:
        sig_lines.append(f"- signal_id={s.id} | {_clean(s.claim)} (published {s.published_at or 'n/a'}; quote: \"{s.quote}\"; Devin use: {s.devin_use_case or 'n/a'})")
    t_lines = []
    for t in targets:
        r = t["route"]
        touches = "; ".join(f"{(x['date'] or '')[:10]} {x['channel']} {x['direction'] or ''} {x['subject'] or ''} (by {_person(x.get('owner')) if x.get('owner') else 'unknown'})".strip()
                            for x in t["prior_touches"][:5]) or "none"
        t_lines.append(
            f"contact_id={t['contact_id']} | {t['name']} | {t['title'] or '?'} | role {t['role']} | route {r['type']}"
            + (f" via {r['via_name']} ({r['via_title'] or '?'}, {r['via_company'] or '?'}): {r['relationship']}" if r["type"] == "warm" and not r.get("_direct") else "")
            + (f" | the connector is known through {rep_name}'s colleague {r['through_rep']['name']}, not {rep_name}" if r.get("through_rep") else "")
            + (" | already connected to the rep on LinkedIn" if r.get("_direct") else "")
            + (" | COLD: nobody at Cognition knows this person" if r["type"] == "cold" else "")
            + f" | prior touches: {touches} | next step: {t['next_step']}")
    system = (
        f"You write short outbound copy for {rep_name}, a seller at Cognition (makers of Devin, an autonomous AI software engineer). "
        "Plain, specific, human. No em dashes or en dashes. No hype. Use only the facts given in the data: no customer names, "
        "metrics, links or dates that are not in it. Never claim the rep knows someone they do not. One question at most per message. "
        "Do not ask for a meeting length (no '15 minutes'). Avoid these words entirely: " + ", ".join(banned[:80]) + ".\n"
        "Write for each target: an email (subject 1-4 words; body 50-110 words with a greeting 'Hi <first name>,' and the sign-off "
        f"'{rep_name.split()[0]}'), a LinkedIn message under 450 characters, and for warm routes with a connector an intro request "
        "addressed to the connector (40-90 words) that includes a two-line blurb they can forward. intro_request_body is null for "
        "cold routes and for people already connected to the rep. Prior touches were often made by other people at Cognition "
        "(the 'by' name): never imply the writer sent them, and do not repeat their opener. Quote nothing from CRM notes. "
        "Address people by first name only. The summary is 2-3 sentences: the angle for the account and who to start with.\n"
        "why_now: for each why_now_signals line, a headline of at most 12 words that names the concrete thing (the program, "
        "the role, the tool, the number) and a so_what of at most 20 words stating plainly what it means for their engineering "
        "work now (a fact about them, never 'pitch', 'offer', 'engage' or any instruction to the rep). No company name, no hype.\n"
        "Cold routes: the reader is a practitioner or line manager who lives with the problem. Open with the specific, dated "
        "evidence about their team or codebase, make one peer-level observation, and ask one small question they can answer "
        "in a sentence. No intro framing, no 'I noticed you are the decision maker', no name-dropping people the rep does not "
        "know. The LinkedIn message for a cold route must work as a connection note. Warm routes: say plainly who knows whom "
        "and nothing more than the data states."
    )
    user = (f"Account: {acct} ({account.domain}).\n\n"
            + wrap_data("why_now_signals", "\n".join(sig_lines) or "none") + "\n\n"
            + wrap_data("targets", "\n".join(t_lines)) + "\n\nReturn JSON for every contact_id above, in the same order.")
    return system, user


def _template_prose(account: Account, rep_name: str, why: list[dict[str, Any]], targets: list[dict[str, Any]]) -> _PlanProseV2:
    """Deterministic copy for offline runs or when the model is unavailable."""
    acct = account.name or account.domain
    hook = (why[0]["text"].split(":", 1)[-1].strip().rstrip(".") + ".") if why else f"{acct} is investing in engineering."
    sign = rep_name.split()[0]
    out = []
    for t in targets:
        f = _first(t["name"])
        r = t["route"]
        intro = None
        if r["type"] == "warm" and not r.get("_direct"):
            v = _first(r["via_name"])
            intro = (f"Hi {v},\n\nWould you be open to introducing me to {t['name']} at {acct}? Two lines you can forward: "
                     f"\"{sign} works with engineering leaders on Devin, Cognition's autonomous software engineer, for migration and "
                     f"backlog work. Worth a short chat with {f}?\"\n\nThanks either way,\n{sign}")
        out.append(_TargetProse(
            contact_id=t["contact_id"], email_subject=f"{acct.split()[0]} engineering backlog",
            email_body=(f"Hi {f},\n\n{hook} Teams in that spot use Devin, Cognition's autonomous software engineer, to take "
                        f"migration and backlog tickets end to end while engineers review every PR.\n\nWould a scoped example on one of "
                        f"your repos be useful?\n\n{sign}"),
            linkedin_body=(f"Hi {f}, {hook} I work on Devin at Cognition; we take migration and backlog tickets end to end with "
                           f"engineers reviewing each PR. Open to a scoped example?"),
            intro_request_body=intro))
    return _PlanProseV2(summary=(f"{acct}: {hook} Start with {targets[0]['name']}" + (f" through {targets[0]['route']['via_name']}."
                               if targets and targets[0]["route"]["type"] == "warm" and not targets[0]["route"].get("_direct") else ".")
                               if targets else f"{acct}: no reachable buying-center contacts yet."), targets=out)


def write_prose(account: Account, rep_name: str, why: list[dict[str, Any]], signals: list[Signal], targets: list[dict[str, Any]],
                use_llm: bool = True, stack: list[str] | None = None) -> tuple[_PlanProseV2, str | None]:
    """(prose, model) from one structured Claude call; deterministic templates when the model is unavailable.
    `stack` is the Sumble tech-stack highlights (counts of job posts naming each tool), passed to the model as data."""
    banned = _banned_words()
    if use_llm and settings.anthropic_api_key and not settings.offline and targets:
        from ara.llm import get_llm, wrap_data
        system, user = _prose_prompt(account, rep_name, why, signals, targets, banned)
        if stack:
            user += ("\n\n" + wrap_data("tech_stack_from_job_posts", "\n".join(stack))
                     + "\nYou may name one tool from tech_stack_from_job_posts (the source control Devin would open PRs in, or an "
                       "AI coding tool they already use) when it makes a message more specific. Never quote the counts.")
        for attempt in range(2):
            try:
                res = get_llm().structured(_PlanProseV2, user=user, system=system, model=settings.model_reason, effort="low", max_tokens=8000)
            except Exception as exc:  # noqa: BLE001
                log.warning("plan prose call failed: %s", exc)
                res = None
            if res is None:
                break
            hits = sorted({h for tp in res.targets for x in (tp.email_subject, tp.email_body, tp.linkedin_body, tp.intro_request_body or "")
                           for h in banned_hits(x, banned)} | set(banned_hits(res.summary, banned)))
            if not hits or attempt == 1:
                return res, settings.model_reason
            user += "\n\nYour previous answer used banned words: " + ", ".join(hits) + ". Rewrite without them."
    return _template_prose(account, rep_name, why, targets), None


class _ThreadLog(logging.Handler):
    """Records which provider ara.drafting.voice.rewrite used, per thread (it only says so in its log lines)."""

    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.by_thread: dict[int, list[str]] = {}
        self._lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        msg = record.getMessage()
        if msg.startswith("voice rewrite via"):
            with self._lock:
                self.by_thread.setdefault(record.thread or 0, []).append(msg)


def _voice_profile(rep: str, rep_name: str) -> tuple[Any, str | None]:
    """(profile, note). The rep's style card, else a neutral house card so the rewrite still runs (noted in voiced_by)."""
    from ara.drafting.voice.style_card import describe_voice, load_rep
    prof = load_rep(rep)
    if prof is not None:
        return prof, None
    prof = describe_voice(rep, "Plain, short and direct. Short sentences, no filler, one clear ask, friendly but not chatty.",
                          [], name=rep_name, llm=None, persist=False)
    return prof, f"house voice; no style card for {rep}"


def voice_drafts(rep: str, rep_name: str, prose: _PlanProseV2, targets: list[dict[str, Any]]) -> dict[str, tuple[dict[str, Any], str | None]]:
    """contact_id -> (drafts dict, voiced_by). Each body goes through rewrite_in_voice; a rewrite that changes facts,
    fails the voice check or adds a banned word keeps the neutral body."""
    from ara.drafting.voice.rewrite import rewrite_in_voice
    from ara.drafting.voice.style_card import load_exemplars
    prof, note = _voice_profile(rep, rep_name)
    exemplars = load_exemplars(rep, k=3)
    banned = _banned_words()
    by_id = {t["contact_id"]: t for t in targets}
    handler = _ThreadLog()
    rlog = logging.getLogger("ara.drafting.voice.rewrite")
    prev_level = rlog.level
    rlog.addHandler(handler)
    if rlog.getEffectiveLevel() > logging.INFO:
        rlog.setLevel(logging.INFO)

    def one(body: str, fmt: str | None, preserve: list[str]) -> tuple[str, str | None]:
        if not body.strip():
            return body, None
        try:
            new, changed = rewrite_in_voice(body, prof, exemplars, preserve, fmt=fmt)
        except Exception as exc:  # noqa: BLE001
            log.warning("voice rewrite failed: %s", exc)
            return body, None
        used = (handler.by_thread.get(threading.get_ident()) or [None])[-1]
        if changed or banned_hits(new, banned):
            return body, None
        new = _clean(new)
        fails = plan_text_checks(new, fmt, rep, prof)
        if fails:  # the voice pass may never turn a passing message into a failing one
            log.info("voiced plan %s kept neutral: %s", fmt, "; ".join(fails)[:200])
            return body, None
        m = re.search(r"via (together|claude fallback) \((.*?)\)", used or "")
        return new, (f"{'together' if m.group(1) == 'together' else 'claude'}:{m.group(2)}" if m else None)

    jobs: list[tuple[str, str, str, str | None, list[str]]] = []
    for tp in prose.targets:
        t = by_id.get(tp.contact_id)
        if t is None:
            continue
        def keep(text: str, *names: str) -> list[str]:
            """Facts the rewrite must keep verbatim: the names actually in the text, and every number."""
            return [n for n in names if n and n in text] + re.findall(r"\d[\d,.]*%?", text)
        first, via = _first(t["name"]), t["route"].get("via_name") or ""
        jobs.append((tp.contact_id, "email", _clean(tp.email_body), "email", keep(tp.email_body, first)))
        jobs.append((tp.contact_id, "linkedin", _clean(tp.linkedin_body), "linkedin_message", keep(tp.linkedin_body, first)))
        if tp.intro_request_body and t["route"]["type"] == "warm" and not t["route"].get("_direct"):
            body = tp.intro_request_body
            jobs.append((tp.contact_id, "intro", _clean(body), None, keep(body, _first(via), t["name"])))
    try:
        with ThreadPoolExecutor(max_workers=6) as ex:
            results = list(ex.map(lambda j: one(j[2], j[3], j[4]), jobs))
    finally:
        rlog.removeHandler(handler)
        rlog.setLevel(prev_level)
    out: dict[str, tuple[dict[str, Any], str | None]] = {}
    voiced: dict[str, set[str]] = {}
    texts: dict[tuple[str, str], str] = {}
    for (cid, kind, _, _, _), (body, model) in zip(jobs, results):
        texts[(cid, kind)] = body
        if model:
            voiced.setdefault(cid, set()).add(model)
    for tp in prose.targets:
        if tp.contact_id not in by_id:
            continue
        t = by_id[tp.contact_id]
        intro = texts.get((tp.contact_id, "intro"))
        models = sorted(voiced.get(tp.contact_id, set()))
        vb = ", ".join(models) if models else None
        if vb and note:
            vb += f" ({note})"
        out[tp.contact_id] = ({
            "email": {"subject": _clean(tp.email_subject), "body": texts.get((tp.contact_id, "email"), _clean(tp.email_body))},
            "linkedin": {"body": texts.get((tp.contact_id, "linkedin"), _clean(tp.linkedin_body))},
            "intro_request": {"body": intro} if intro and t["route"]["type"] == "warm" and not t["route"].get("_direct") else None,
        }, vb)
    return out


# ---------------------------------------------------------------------------------------------------------------
# build, cache, render
# ---------------------------------------------------------------------------------------------------------------
def cache_key(domain: str, rep: str, uploaded_at: str | None, run_id: str | None, source: str) -> str:
    raw = json.dumps([PLAN_VERSION, domain.lower(), rep, uploaded_at, run_id, source])
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def cache_path(domain: str, rep: str) -> Path:
    safe = re.sub(r"[^a-z0-9_.-]", "_", rep.lower())
    return settings.out_dir / "plans" / domain.lower() / f"{safe}.json"


def _public_route(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r.get(k) for k in ("type", "via_name", "via_title", "via_company", "via_linkedin", "relationship", "strength", "ask", "through_rep")}


def _public_touch(t: dict[str, Any]) -> dict[str, Any]:
    return {k: t.get(k) for k in ("date", "channel", "direction", "subject", "summary", "owner", "source", "url")}


def build_breakin_plan(domain: str, rep: str, *, run_id: str | None = None, crm: Any = None, crm_info: dict[str, Any] | None = None,
                       use_llm: bool = True, voice: bool = True, n_targets: int = DEFAULT_TARGETS, now: datetime | None = None,
                       persist: bool = True) -> dict[str, Any]:
    """Compute the plan (see module docstring). `crm` overrides the adapter (tests); persist writes the cache."""
    now = now or datetime.now(timezone.utc)
    today = now.date()
    ctx = load_context(domain, run_id)
    account: Account = ctx["account"]
    contacts: list[Contact] = ctx["contacts"]
    network = _network(rep)
    rep_name = _rep_name(rep, network)
    if crm is None:
        crm, info = crm_for_plan()
    else:
        info = dict(crm_info or {"connected": False, "source": "fake", "error": None})
    rep_email = _rep_email(rep)

    by_target, generic, bridges = route_candidates(account, contacts, ctx["existing"], rep, ctx["run_id"], ctx["run_rep"], network)
    from ara.researchers.sumble import load_profile, plan_stack, target_evidence
    stack_prof = load_profile(account.domain)
    sumble_ev = target_evidence(stack_prof, contacts)
    pool = _pool(contacts, by_target, sumble_ev)

    # touches for the pool (do-not-contact people drop out before selection)
    looked: dict[str, tuple[Any, list[dict[str, Any]]]] = {}
    for c in sorted(pool, key=lambda c: c.rank_score, reverse=True)[:15]:
        looked[c.id] = touches_for(crm, c, account, info)
    blocked = {cid for cid, (st, _) in looked.items() if st is not None and getattr(st, "do_not_contact", False)}

    prelim = {c.id: pick_route(c, by_target, generic, {}) for c in pool}
    chosen = select_targets([c for c in pool if c.id in looked], prelim, blocked, n=n_targets, evidence=sumble_ev)
    # final routes: spread connectors across targets, best-route targets first
    chosen.sort(key=lambda c: (-STRENGTH_RANK[prelim[c.id]["strength"]], -float(prelim[c.id]["_score"]),
                               ROLE_ORDER.get(c.buying_role, 9), -c.rank_score))
    used: dict[str, int] = {}
    targets: list[dict[str, Any]] = []
    for c in chosen:
        r = pick_route(c, by_target, generic, used)
        if r.get("_connector"):
            used[r["_connector"]] = used.get(r["_connector"], 0) + 1
        r["ask"] = _ask_for(r, c, account)
        st, touches = looked.get(c.id, (None, []))
        last = max((d for d in (_day(t["date"]) for t in touches) if d), default=None)
        seq_owner = next((x.get("owner") for x in touches if x["channel"] == "sequence" and x.get("_state") in ("active", "paused")
                          and x.get("owner") and x.get("owner") != rep_email), None)
        targets.append({
            "_seq_owner": seq_owner,
            "contact_id": c.id, "name": c.name, "title": c.title, "role": c.buying_role, "linkedin": c.linkedin_url,
            "email": c.email, "photo": c.photo_url, "route": r, "prior_touches": touches,
            "last_touch_days": (today - last).days if last else None,
            "next_step": next_step_for(c, r, touches, st, rep_email, today),
            "followers": followers_for(c, ctx.get("edges") or [], network, account, rep_name),
        })
    targets.sort(key=lambda t: (-STRENGTH_RANK[t["route"]["strength"]], -float(t["route"]["_score"]), ROLE_ORDER.get(t["role"], 9)))

    why = why_now(ctx["signals"])
    why += stack_why_now(stack_prof, why, k=3)
    for w in why:
        w.setdefault("headline", _clean(w.get("text", ""))[:110])
        w.setdefault("so_what", None)
    # the model sees the why-now signals first, in order, so its headlines line up with them by signal id
    why_ids = [w.get("id") for w in why if w.get("id")]
    by_id = {s.id: s for s in ctx["signals"]}
    top_signals = [by_id[i] for i in why_ids if i in by_id]
    top_signals += [s for s in sorted([s for s in ctx["signals"] if s.quote_verified], key=lambda s: s.strength * s.confidence, reverse=True)
                    if s.id not in why_ids]
    prose, prose_model = write_prose(account, rep_name, why, top_signals, targets, use_llm=use_llm,
                                     stack=(stack_prof.highlights if stack_prof else None))
    # the model's short headline and so-what for each why-now signal, when it wrote them (the deterministic ones stay otherwise)
    by_sig = {wp.signal_id: wp for wp in (getattr(prose, "why_now", None) or [])}
    for w in why:
        wp = by_sig.get(w.get("id") or "")
        if wp and 0 < len(wp.headline.split()) <= 16:
            w["headline"] = _clean(wp.headline).rstrip(".")
        if wp and wp.so_what:
            w["so_what"] = _clean(wp.so_what)
    if voice:
        voiced = voice_drafts(rep, rep_name, prose, targets)
    else:
        voiced = {tp.contact_id: ({"email": {"subject": _clean(tp.email_subject), "body": _clean(tp.email_body)},
                                   "linkedin": {"body": _clean(tp.linkedin_body)},
                                   "intro_request": {"body": _clean(tp.intro_request_body)} if tp.intro_request_body else None}, None)
                  for tp in prose.targets}
    fallback = {tp.contact_id: tp for tp in _template_prose(account, rep_name, why, targets).targets}
    bridge = max(bridges, key=lambda b: (b["seniority"], b["score"]), default=None) if bridges else None
    if any(t["route"]["type"] == "warm" for t in targets) and bridge and bridge["seniority"] < 0.8:
        bridge = None  # only worth a step when there is no better route or the bridge is senior
    steps = build_steps(targets, bridge, account)
    from ara.breakin.ins import team_ins
    from ara.breakin.people import build_people
    people = build_people(account=account, rep=rep, rep_name=rep_name, contacts=contacts, existing=ctx["existing"], network=network,
                          colleague_nets=_cognition_networks(rep), targets=targets, bridge=bridge, run_id=ctx["run_id"], sumble_ev=sumble_ev)

    out_targets = []
    for t in targets:
        drafts, vb = voiced.get(t["contact_id"]) or (None, None)
        if drafts is None:
            tp = fallback[t["contact_id"]]
            drafts = {"email": {"subject": tp.email_subject, "body": tp.email_body}, "linkedin": {"body": tp.linkedin_body},
                      "intro_request": {"body": tp.intro_request_body} if tp.intro_request_body else None}
        if t["route"]["type"] != "warm" or t["route"].get("_direct"):
            drafts["intro_request"] = None
        out_targets.append({**{k: t[k] for k in ("contact_id", "name", "title", "role", "linkedin", "email", "photo")},
                            "evidence": sumble_ev.get(t["contact_id"]),
                            "route": _public_route(t["route"]), "prior_touches": [_public_touch(x) for x in t["prior_touches"]],
                            "last_touch_days": t["last_touch_days"], "next_step": t["next_step"],
                            "followers": t.get("followers") or [],
                            "drafts": {**drafts, "voiced_by": vb}})
    plan = {
        "domain": account.domain, "account": {"name": account.name, "domain": account.domain}, "rep": rep,
        "generated_at": now_iso(), "summary": _clean(prose.summary), "why_now": why, "targets": out_targets, "steps": steps,
        "stack": plan_stack(stack_prof), "people": people["people"], "mentions": people["mentions"],
        "ins": team_ins(account, contacts, rep, rep_name, network, _cognition_networks(rep)),
        "hubspot": {"connected": bool(info.get("connected")), "source": info.get("source") or "fake", "error": info.get("error")},
    }
    key = cache_key(account.domain, rep, getattr(network, "uploaded_at", None), ctx["run_id"], plan["hubspot"]["source"])
    if persist:
        p = cache_path(account.domain, rep)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"key": key, "run_id": ctx["run_id"], "prose_model": prose_model, "plan": plan}, indent=1,
                                ensure_ascii=False, default=str), encoding="utf-8")
    log.info("break-in plan %s/%s: %d targets (%d warm), prose %s", account.domain, rep, len(out_targets),
             sum(1 for t in out_targets if t["route"]["type"] == "warm"), prose_model or "template")
    return plan


def current_key(domain: str, rep: str) -> str:
    from ara.adapters.crm_common import env
    ctx_run = load_context(domain)["run_id"]
    net = _network(rep)
    return cache_key(domain, rep, getattr(net, "uploaded_at", None), ctx_run, "hubspot" if env("HUBSPOT_ACCESS_TOKEN") else "fake")


def get_plan(domain: str, rep: str, *, regenerate: bool = False, **kw: Any) -> dict[str, Any]:
    """Cached plan when the key still matches (same network upload, same latest run, same CRM source), else build."""
    domain = domain.strip().lower()
    if not regenerate:
        p = cache_path(domain, rep)
        if p.exists():
            try:
                row = json.loads(p.read_text(encoding="utf-8"))
                if row.get("key") == current_key(domain, rep):
                    plan = row["plan"]
                    if "stack" not in plan:  # plans cached before the Sumble step: attach the stack block, prose untouched
                        from ara.researchers.sumble import load_profile, plan_stack
                        plan["stack"] = plan_stack(load_profile(domain))
                    return attach_ins(plan, domain, rep)
            except (json.JSONDecodeError, KeyError):
                pass
    return attach_ins(build_breakin_plan(domain, rep, **kw), domain, rep)


def attach_ins(plan: dict[str, Any], domain: str, rep: str) -> dict[str, Any]:
    """plan["ins"]: everyone at Cognition who knows someone at the account (ara.breakin.ins). Computed on every read,
    outside the cache, so a colleague's upload shows up without regenerating the prose."""
    try:
        from ara.breakin.ins import team_ins
        from ara.network.connections import load_network
        from ara.network.routes import account_context
        acct, contacts, _, _ = account_context(domain)
        try:
            net = load_network(rep)
        except Exception:  # noqa: BLE001
            net = None
        plan["ins"] = team_ins(acct, contacts, rep, _rep_name(rep, net), net, _cognition_networks(rep))
    except Exception as exc:  # noqa: BLE001
        log.warning("ins for %s/%s: %s", domain, rep, exc)
        plan.setdefault("ins", [])
    return plan


def render_plan_text(plan: dict[str, Any]) -> str:
    """Readable plain-text plan for the CLI."""
    a = plan["account"]
    lines = [f"BREAK-IN PLAN: {a.get('name') or a['domain']} ({a['domain']})  rep {plan['rep']}  generated {plan['generated_at'][:16]}",
             f"CRM: {plan['hubspot']['source']}{' (connected)' if plan['hubspot']['connected'] else ''}"
             + (f"  error: {plan['hubspot']['error']}" if plan['hubspot'].get('error') else ""), "", plan["summary"], ""]
    if plan["why_now"]:
        lines.append("WHY NOW")
        lines += [f"  - {w['text']} ({w['date'] or 'n/a'}) {w['url']}" for w in plan["why_now"]]
        lines.append("")
    lines.append("WHO AND HOW")
    for i, t in enumerate(plan["targets"], 1):
        r = t["route"]
        lines.append(f"{i}. {t['name']}, {t['title'] or '?'} [{ROLE_LABEL.get(t['role'], t['role'])}]")
        if r["type"] == "warm":
            lines.append(f"   route: WARM ({r['strength']}) via {r['via_name']}" + (f", {r['via_title']}" if r.get("via_title") else ""))
        else:
            lines.append("   route: COLD")
        lines.append(f"   {r['relationship']}")
        if r.get("ask"):
            lines.append(f"   ask: {r['ask']}")
        if t["prior_touches"]:
            lines.append(f"   prior touches ({len(t['prior_touches'])}, last {t['last_touch_days']} days ago):")
            for x in t["prior_touches"][:5]:
                lines.append(f"     {(x['date'] or '')[:10]}  {x['channel']:<8} {x['direction'] or '':<3} {x['subject'] or ''}  [{_person(x.get('owner')) if x.get('owner') else '?'}]")
        else:
            lines.append("   prior touches: none on record")
        lines.append(f"   NEXT: {t['next_step']}")
        d = t["drafts"]
        lines.append(f"   email \"{d['email']['subject']}\" (voiced by {d.get('voiced_by') or 'not voiced'}):")
        lines += ["     " + x for x in d["email"]["body"].splitlines()]
        lines.append("   linkedin:")
        lines += ["     " + x for x in d["linkedin"]["body"].splitlines()]
        if d.get("intro_request"):
            lines.append(f"   intro request to {r['via_name']}:")
            lines += ["     " + x for x in d["intro_request"]["body"].splitlines()]
        lines.append("")
    lines.append("STEPS")
    lines += [f"  {s['when']:<6} {s['action']}" for s in plan["steps"]]
    return "\n".join(lines)
