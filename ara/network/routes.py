"""FastAPI routes for the rep relationship map. Mounted by ara/api.py (one appended include_router line).

  POST /reps/{rep}/network/import     multipart CSV (field `file`) or JSON {text, file}; replaces the rep's map
  GET  /reps/{rep}/network            stats, per-view counts, the light connections the canvas draws (the browser lays
                                      them out); ?view= adds the server layout of that one view
  POST /reps/{rep}/network/enrich     {limit, for_account}: Crustdata person enrich, the account's people first
  POST /reps/{rep}/network/ask        {question, icp}: ids + a one-paragraph answer (model)
  GET  /accounts/{domain}/warm-paths  ?rep=: the account's stored warm paths merged with the rep's network paths

Costs: import/GET/warm-paths are free; enrich spends 1 Crustdata credit per matched profile (see ara.network.enrich);
ask spends one model call per 350 people plus one for the answer. Account context (account, contacts, existing
warm paths) is read from the store's latest run, else from samples/<domain>/; this module never starts research.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ara.config import settings
from ara.network.connections import NetworkMap, company_key, import_csv, light_connection, load_network, save_network
from ara.network.enrich import enrich_next, enrich_stats
from ara.network.layout import VIEWS, layout_network, view_counts
from ara.schemas import Account, Contact, WarmPath

__all__ = ["router", "network_payload", "account_context", "priority_keys", "warm_paths_payload"]

log = logging.getLogger(__name__)
router = APIRouter(tags=["network"])
SAMPLES = settings.root / "samples"


# ---------------------------------------------------------------------------------------------------------------
# shared helpers (also used by the CLI and the static export)
# ---------------------------------------------------------------------------------------------------------------
def network_payload(m: NetworkMap, view: str | None = None) -> dict[str, Any]:
    done, total = enrich_stats(m)
    first = [c for c in m.connections if c.degree == 1]
    # The browser lays the map out itself, so a layout is only computed when one view is asked for: all five
    # views over a 2,500-person export took minutes and made GET /reps/{rep}/network look hung.
    views = [view] if view else []
    companies = {company_key(c.company) for c in first if c.company}
    companies.discard("")
    return {
        "rep_id": m.rep_id, "owner": m.owner, "uploaded_at": m.uploaded_at, "file": m.file, "icp": m.icp,
        "stats": {"connections": len(first), "second": len(m.connections) - len(first), "companies": len(companies),
                  "enriched": sum(1 for c in first if c.enriched and c.enriched.status == "matched"),
                  "done": done, "total": total, "credits": m.enrich.credits, "enriched_at": m.enrich.at},
        "enrich": m.enrich.model_dump(), "second": m.second.model_dump(), "counts": view_counts(m.connections),
        "views": {v: layout_network(m.connections, v) for v in views},
        "connections": [light_connection(c).model_dump() for c in m.connections],
        "logos": m.logos,
    }


def _sample(domain: str, name: str) -> Any:
    p = SAMPLES / domain / name
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def account_context(domain: str, run_id: str | None = None) -> tuple[Account, list[Contact], list[WarmPath], str | None]:
    """(account, contacts, existing warm paths, run_id): the given run, else the store's latest run, falling back
    to samples/<domain>/ for whatever the run lacks."""
    from ara.facts.store import get_store
    store = get_store()
    domain = domain.lower().strip()
    acct = store.get_account(domain)
    run_id = run_id or store.display_run_id(domain)
    contacts = store.contacts(run_id) if run_id else []
    paths = store.warm_paths(run_id) if run_id else []
    if acct is None:
        summ = _sample(domain, "summary.json") or {}
        acct = Account(**summ["account"]) if summ.get("account") else Account(domain=domain, name=domain.split(".")[0].title())
    if not contacts:
        contacts = [Contact(**c) for c in (_sample(domain, "contacts.json") or [])]
    if not paths:
        paths = [WarmPath(**w) for w in (_sample(domain, "warm_paths.json") or [])]
    return acct, contacts, paths, run_id


def priority_keys(account: Account, existing: list[WarmPath]) -> list[str]:
    """Company keys enriched first for `--for-account`: the account, Devin customers, partners and vendor clusters."""
    from ara.network.paths import PARTNERS, _customers
    keys = [account.name or "", account.domain.split(".")[0]] + list(account.aliases)
    keys += list(dict.fromkeys(_customers().values()))
    keys += PARTNERS
    keys += [w.via for w in existing if w.type == "vendor_cluster" and w.via]
    out: list[str] = []
    for k in keys:
        ck = company_key(k)
        if ck and ck not in out:
            out.append(ck)
    return out


def warm_paths_payload(domain: str, rep_id: str | None, run_id: str | None = None) -> dict[str, Any]:
    from ara.network.paths import network_warm_paths
    from ara.researchers.warm_paths import _merge_paths
    acct, contacts, existing, run_id = account_context(domain, run_id)
    net_paths: list[WarmPath] = []
    edges: list[Any] = []
    net_stats: dict[str, Any] | None = None
    if rep_id:
        try:
            m = load_network(rep_id)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(400, f"network map for {rep_id} unreadable: {exc}") from exc
        if m.connections:
            net_paths, edges = network_warm_paths(acct, contacts, rep_id, run_id, existing_paths=existing, network=m)
            done, total = enrich_stats(m)
            net_stats = {"connections": total, "done": done, "second": sum(1 for c in m.connections if c.degree == 2)}
    merged = _merge_paths(existing + net_paths)
    policy: dict[str, Any] | None = None
    if rep_id:
        # the rep sees only routes their own connections can carry; everything else is research, not a way in
        from ara.network.policy import direct_paths
        merged, policy = direct_paths(merged, m)
    return {
        "domain": acct.domain, "rep": rep_id, "run_id": run_id, "account": acct.model_dump(),
        "contacts": [c.model_dump() for c in contacts],
        "warm_paths": [w.model_dump() for w in merged],
        "policy": policy,
        "network_paths": [w.model_dump() for w in net_paths],
        "edges": [e.model_dump() for e in edges],
        "network": net_stats,
    }


# ---------------------------------------------------------------------------------------------------------------
# routes
# ---------------------------------------------------------------------------------------------------------------
class ImportBody(BaseModel):
    text: str
    file: str | None = None
    owner: str | None = None


@router.post("/reps/{rep}/network/import")
async def network_import(rep: str, request: Request) -> dict[str, Any]:
    ct = request.headers.get("content-type", "")
    text: str | None = None
    fname: str | None = None
    owner: str | None = None
    if ct.startswith("multipart/form-data"):
        form = await request.form()
        up = form.get("file")
        if up is None or isinstance(up, str):
            raise HTTPException(400, "multipart field 'file' (Connections.csv) is required")
        text = (await up.read()).decode("utf-8", errors="replace")
        fname = up.filename
        owner = form.get("owner") if isinstance(form.get("owner"), str) else None
    else:
        try:
            body = ImportBody.model_validate(await request.json())
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(400, f"send multipart 'file' or JSON {{text, file}}: {exc}") from exc
        text, fname, owner = body.text, body.file, body.owner
    try:
        m = import_csv(rep, fname or "Connections.csv", owner=owner, text=text)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return network_payload(m)


@router.get("/reps/{rep}/network")
def network_get(rep: str, view: str | None = None) -> dict[str, Any]:
    if view and view not in {v["id"] for v in VIEWS}:
        raise HTTPException(400, f"unknown view {view}")
    try:
        m = load_network(rep)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"network map unreadable: {exc}") from exc
    return network_payload(m, view)


class EnrichBody(BaseModel):
    limit: int = 100
    for_account: str | None = None
    second_degree: bool = False


@router.post("/reps/{rep}/network/enrich")
def network_enrich(rep: str, body: EnrichBody) -> dict[str, Any]:
    m = load_network(rep)
    if not m.connections:
        raise HTTPException(404, f"no network imported for {rep}")
    prio: list[str] | None = None
    acct: Account | None = None
    if body.for_account:
        acct, _, existing, _ = account_context(body.for_account)
        prio = priority_keys(acct, existing)
    out = enrich_next(m, n=max(1, min(500, body.limit)), prioritize=prio)
    added: dict[str, Any] | None = None
    if body.second_degree and acct is not None:
        from ara.network.enrich import second_degree
        added = second_degree(m, m.icp, acct)
    save_network(m)
    return {**out, "second_degree": added, "stats": network_payload(m)["stats"], "updated_rows": [
        light_connection(c).model_dump() for c in m.connections if c.id in set(out["updated"]) | set((added or {}).get("added", []))]}


class AskBody(BaseModel):
    question: str
    icp: str | None = None


@router.post("/reps/{rep}/network/ask")
def network_ask(rep: str, body: AskBody) -> dict[str, Any]:
    from ara.network.ask import ask_network
    m = load_network(rep)
    if not m.connections:
        raise HTTPException(404, f"no network imported for {rep}")
    if not body.question.strip():
        raise HTTPException(400, "question is required")
    if body.icp is not None and body.icp.strip() != (m.icp or ""):
        m.icp = body.icp.strip() or None
        save_network(m)
    return ask_network(m, body.question.strip(), body.icp)


@router.get("/accounts/{domain}/warm-paths")
def account_warm_paths(domain: str, rep: str | None = None, run_id: str | None = None, full: bool = False) -> dict[str, Any]:
    from ara.static_slim import slim_warm
    payload = warm_paths_payload(domain, rep, run_id)
    return payload if full else slim_warm(payload)
