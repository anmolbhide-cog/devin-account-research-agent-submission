"""Who at Cognition knows someone at the account: every uploaded network (the rep's own first, then each
colleague's) listed against the account, with the rule's verdict on each person.

A target's route only ever goes through someone who can plausibly vouch for the rep to that target
(ara.network.paths.intro_credibility, threshold INTRO_MIN). The people who fail that bar still matter: an associate
at the account can say who owns what, forward a note, or warm a name. So the plan carries all of them, with the
reason each one can or cannot be the route, and never hides a colleague's connection just because it is junior.
"""
from __future__ import annotations

from typing import Any

from ara.network.connections import NetworkMap, company_key, connected_date, current_company, current_title
from ara.network.paths import INTRO_MIN, best_vouch
from ara.schemas import Account, Contact

__all__ = ["team_ins"]


def _account_keys(account: Account) -> set[str]:
    keys = {company_key(account.name), company_key(account.domain.split(".")[0])} | {company_key(a) for a in account.aliases}
    keys.discard("")
    return keys


def _at_account(company: str | None, keys: set[str]) -> bool:
    k = company_key(company)
    return bool(k) and any(k == x or k.startswith(x + " ") or x.startswith(k + " ") for x in keys)


def _rows(net: NetworkMap, keys: set[str], contacts: list[Contact]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for c in net.connections:
        if c.degree != 1:
            continue
        jobs = c.enriched.jobs if c.enriched else []
        there_now = _at_account(current_company(c), keys)
        job = next((j for j in jobs if j.current and _at_account(j.company, keys)), None)
        past = None if there_now else next((j for j in jobs if not j.current and _at_account(j.company, keys)), None)
        if not there_now and past is None:
            continue
        former = not there_now
        title = (past.title if former and past and past.title else None) or (job.title if job and job.title else None) or current_title(c)
        start = past.start if former and past else (job.start if job else None)
        end = past.end if former and past else None
        target, score, reason = best_vouch(title, start, end, contacts)
        since = connected_date(c.connected_on)
        out.append({
            "name": c.name, "title": title, "linkedin": c.url, "photo": c.enriched.pic if c.enriched else None,
            "connected_since": since.strftime("%Y-%m") if since else None,
            "former": former, "left": (end or "")[:7] or None,
            "can_vouch": score >= INTRO_MIN, "vouch_score": round(score, 2), "vouch_reason": reason,
            "vouch_for": {"contact_id": target.id, "name": target.name, "title": target.title} if target and score >= INTRO_MIN else None,
        })
    out.sort(key=lambda r: (int(r["former"]), -int(r["can_vouch"]), -r["vouch_score"], r["name"]))
    return out


def team_ins(account: Account, contacts: list[Contact], rep: str, rep_name: str, network: NetworkMap | None,
             colleague_nets: list[tuple[str, str, Any]]) -> list[dict[str, Any]]:
    """[{rep, name, yours, connections[], can_vouch}] for every network with at least one person at the account."""
    keys = _account_keys(account)
    groups: list[dict[str, Any]] = []
    nets = ([(rep, rep_name, network, True)] if network is not None else []) + [(r, n, m, False) for r, n, m in colleague_nets]
    for rid, name, net, yours in nets:
        if net is None or not getattr(net, "connections", None):
            continue
        rows = _rows(net, keys, contacts)
        if rows:
            groups.append({"rep": rid, "name": name, "yours": yours, "connections": rows,
                           "can_vouch": sum(1 for r in rows if r["can_vouch"])})
    return groups
