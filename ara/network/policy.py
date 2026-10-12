"""Which warm paths a rep may be shown as a way in. One rule, used by the My network page (and anything else
that lists routes): a route is a route only when a real person the rep is connected to can carry it.

Kept, in order of usefulness:
  first_degree        a connection who works at the account now
  connection_alumni   a connection who used to work at the account
  second_degree       someone at the account who works alongside one of the rep's connections there
  mutual_connection / colleague_bridge
                      a connection who has engaged with the target's posts AND the target engaged back
                      (reciprocity), so the connection can forward a note to someone who knows their name

Dropped, with the count reported so the UI can say so: anything whose "via" is not one of the rep's connections
(two strangers at the account engaging with each other, Devin's own post reactors), and account-level angles that
are not a person (vendor clusters, shared communities, profile similarity, prior exposure, shared background).
With nothing left the honest answer is "no direct path from your connections", never a cold suggestion.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from ara.network.connections import NetworkMap, linkedin_slug
from ara.schemas import WarmPath

__all__ = ["direct_paths", "DIRECT_TYPES", "ENGAGED_TYPES", "RULE"]

DIRECT_TYPES = ("first_degree", "connection_alumni", "second_degree")
ENGAGED_TYPES = ("mutual_connection", "colleague_bridge")
RULE = ("Only your own connections: people at the account now, people who used to work there, and connections who "
        "trade comments or reactions with the person you need (both directions).")


def first_degree_slugs(network: NetworkMap) -> set[str]:
    return {s for s in ((linkedin_slug(c.url) or c.id) for c in network.connections if c.degree == 1) if s}


def direct_paths(paths: list[WarmPath], network: NetworkMap) -> tuple[list[WarmPath], dict[str, Any]]:
    """(paths the rep can act on, report). The report carries the rule text and what was dropped and why."""
    mine = first_degree_slugs(network)
    kept: list[WarmPath] = []
    dropped: Counter[str] = Counter()
    for p in paths:
        via = linkedin_slug(p.via_url) or ""
        if p.type in DIRECT_TYPES:
            if via in mine or p.type == "second_degree":
                kept.append(p)
            else:
                dropped["not_your_connection"] += 1
        elif p.type in ENGAGED_TYPES:
            if via not in mine:
                dropped["not_your_connection"] += 1
            elif not p.reciprocity:
                dropped["one_way_engagement"] += 1
            else:
                kept.append(p)
        else:
            dropped["not_a_person"] += 1
    kept.sort(key=lambda p: (DIRECT_TYPES.index(p.type) if p.type in DIRECT_TYPES else len(DIRECT_TYPES), -p.score))
    return kept, {"rule": RULE, "kept": len(kept), "dropped": dict(dropped),
                  "has_direct_path": bool(kept)}
