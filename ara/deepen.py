"""`ara deepen <domain>`: give a finished run the depth the Ford sample has, without re-running research.

Runs the two optional pipeline stages (ara.graph n_deep and n_photos) over the account's latest stored run and then
recomputes the inferred org chart:

  deep     a year of the anchors' posts and who at the account engaged with them (reactions, comments, replies),
           engaging colleagues added as contacts, colleague edges with tie strength (the dark lines on the chart)
  photos   a local face for every contact, route person and engager
  chart    reporting lines over the buying center (ara.researchers.hierarchy), written back to the run

Credits: the two stages share one budget (--budget, else ARA_DEEP_BUDGET, default 150) and stop before the call that
would cross it; nothing else in the run spends. Replays from the cache are free.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from ara.facts.store import get_store

__all__ = ["deepen"]

log = logging.getLogger(__name__)


def deepen(domain: str, run_id: str | None = None, budget: float | None = None, chart: bool = True) -> dict[str, Any]:
    domain = domain.lower().strip()
    os.environ["ARA_DEEP"] = "1"
    os.environ["ARA_PHOTOS"] = "1"
    if budget is not None:
        os.environ["ARA_DEEP_BUDGET"] = str(budget)
    from ara import graph
    from ara.adapters.crustdata import get_crustdata

    store = get_store()
    rid = run_id or store.latest_run_id(domain)
    acct = store.get_account(domain)
    if not rid or acct is None:
        raise LookupError(f"no stored run for {domain}; run `ara research {domain}` first")
    cd = get_crustdata()
    before = cd.ledger.crustdata_credits
    state: dict[str, Any] = {
        "run_id": rid, "mode": "full", "rep_id": None, "max_contacts": 5, "account": acct.model_dump(),
        "contacts": [c.model_dump() for c in store.contacts(rid)],
        "warm_paths": [w.model_dump() for w in store.warm_paths(rid)],
        "relationships": [e.model_dump() for e in store.relationships(rid)],
        "deep_credits": 0.0, "errors": [], "notes": [],
    }
    out: dict[str, Any] = {"domain": domain, "run_id": rid}
    for name, fn in (("deep", graph.n_deep), ("photos", graph.n_photos)):
        upd = fn(state) or {}
        state.update({k: v for k, v in upd.items() if k not in ("errors", "notes")})
        state["errors"] = list(state.get("errors", [])) + list(upd.get("errors", []))
        state["notes"] = list(state.get("notes", [])) + list(upd.get("notes", []))
        out[name] = {k: upd.get(k) for k in ("deep_credits", "photos_credits") if k in upd}
    contacts = store.contacts(rid)
    edges = store.relationships(rid)
    out["contacts"] = len(contacts)
    out["edges"] = len(edges)
    out["two_way"] = sum(1 for e in edges if e.reciprocal)
    out["faces"] = sum(1 for c in contacts if c.photo_url)
    if chart:
        from ara.researchers.hierarchy import persist_hierarchy
        h = persist_hierarchy(domain, rid, write_samples=False)
        out["chart"] = {k: h.get(k) for k in ("nodes", "lines", "inferred_lines", "strong_ties") if isinstance(h, dict) and k in h}
    out["credits"] = round(cd.ledger.crustdata_credits - before, 2)
    out["errors"] = state["errors"]
    out["notes"] = state["notes"]
    return out
