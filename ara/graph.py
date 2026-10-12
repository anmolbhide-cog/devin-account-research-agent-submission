"""Pipeline orchestration (LangGraph).

Shape: resolve -> [research_company || map_org || sumble] -> [find_signals || deep -> find_warm_paths -> photos] -> check_touches
       -> conversations -> draft -> finalize.
Every node is idempotent, catches its own exceptions (a failed researcher never kills the run; it records
an error and the brief shows the gap), and appends an event row so the UI can stream progress.
State is checkpointed to SQLite per run (thread_id = run_id), so a crashed run resumes at the failed node.

Optional depth (off by default, so a plain run costs what it always did):
  ARA_DEEP=1     `deep`: a year of the anchors' own posts from the index (0.5 credit per post), their engager lists
                 re-read live where the index is incomplete (1 credit + 5 per 100 reactors + 5 for comments per post),
                 colleagues who engage enriched as contacts (1 credit each), colleague edges and tie strength. Runs
                 before warm paths so colleague routes see the ties. Then the reporting-line hook (see _hierarchy).
  ARA_PHOTOS=1   `photos`: a local face for every contact, route person and engager (cached responses first, then one
                 person_enrich pass at 1 credit per never-seen person) under web/public/faces.
  ARA_DEEP_LIVE_ANCHORS  anchors whose posts are read live when the index has none (default 8, 1 credit per post)
  ARA_DEEP_BUDGET  credits the two stages may spend together per run (default 150: about ten anchors' posts from the
                 index plus a dozen live engager reads; the samples' deep enrichment spent several hundred per account
                 over many rounds). Each stage stops before the call that would cross it; the run console shows the spend.
"""
from __future__ import annotations

import logging
import operator
import os
import sqlite3
import time
import traceback
from collections.abc import Callable
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from ara.config import settings
from ara.facts.store import get_store
from ara.schemas import (
    Account,
    Contact,
    CostLedger,
    Draft,
    Fact,
    RelationshipEdge,
    RunSummary,
    Signal,
    Touch,
    WarmPath,
    now_iso,
    stable_id,
)

log = logging.getLogger(__name__)

__all__ = ["RunState", "build_graph", "deep_budget", "deep_enabled", "photos_enabled", "run_account"]


def _flag(name: str) -> bool:
    return (os.getenv(name) or "").strip().lower() in ("1", "true", "yes", "on")


def deep_enabled() -> bool:
    return _flag("ARA_DEEP")


def photos_enabled() -> bool:
    return _flag("ARA_PHOTOS")


def deep_budget() -> float:
    """Credits the optional deep and photos stages may spend together in one run (ARA_DEEP_BUDGET, default 150)."""
    try:
        return max(0.0, float(os.getenv("ARA_DEEP_BUDGET") or 150))
    except ValueError:
        return 150.0


class _Budget:
    """keep_going(cost) for the deep researchers: True while this run's optional spend plus `cost` stays under the cap."""

    def __init__(self, cd: Any, limit: float, already: float = 0.0):
        self.cd, self.limit, self.already = cd, limit, already
        self.start = cd.ledger.crustdata_credits

    @property
    def spent(self) -> float:
        return round(self.cd.ledger.crustdata_credits - self.start, 3)

    def __call__(self, cost: float) -> bool:
        return self.already + self.spent + float(cost) <= self.limit


class RunState(TypedDict, total=False):
    query: str
    mode: str
    rep_id: str | None
    run_id: str
    max_contacts: int
    account: dict[str, Any]
    facts: Annotated[list[dict[str, Any]], operator.add]
    contacts: list[dict[str, Any]]
    signals: list[dict[str, Any]]
    warm_paths: list[dict[str, Any]]
    relationships: list[dict[str, Any]]
    touches: list[dict[str, Any]]
    interactions: list[dict[str, Any]]
    next_step: dict[str, Any] | None
    drafts: list[dict[str, Any]]
    deep_credits: float  # what the optional deep stage spent, so photos knows what is left of ARA_DEEP_BUDGET
    errors: Annotated[list[str], operator.add]
    notes: Annotated[list[str], operator.add]


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------
def _event(run_id: str, stage: str, kind: str, detail: Any = "") -> None:
    try:
        get_store().event(run_id, stage, kind, detail)
    except Exception:  # noqa: BLE001
        log.exception("event write failed")


def _ledgers() -> CostLedger:
    """Snapshot of every client's ledger, summed."""
    total = CostLedger()
    try:
        from ara.adapters.crustdata import get_crustdata
        total = total.add(get_crustdata().ledger)
    except Exception:  # noqa: BLE001
        pass
    try:
        from ara.llm import get_llm, get_together
        total = total.add(get_llm().ledger).add(get_together().ledger)
    except Exception:  # noqa: BLE001
        pass
    return total


def _delta(before: CostLedger, after: CostLedger) -> CostLedger:
    return CostLedger(
        crustdata_credits=round(after.crustdata_credits - before.crustdata_credits, 3),
        anthropic_usd=round(after.anthropic_usd - before.anthropic_usd, 5),
        together_usd=round(after.together_usd - before.together_usd, 5),
        other_usd=round(after.other_usd - before.other_usd, 5),
        calls=after.calls - before.calls,
        cache_hits=after.cache_hits - before.cache_hits,
    )


def _guarded(stage: str) -> Callable[[Callable[[RunState], dict]], Callable[[RunState], dict]]:
    """Wrap a node: time it, log start/end events, convert exceptions into state errors."""

    def deco(fn: Callable[[RunState], dict]) -> Callable[[RunState], dict]:
        def wrapper(state: RunState) -> dict:
            run_id = state["run_id"]
            before = _ledgers()
            t0 = time.time()
            _event(run_id, stage, "start")
            try:
                out = fn(state)
            except Exception as e:  # noqa: BLE001
                log.exception("stage %s failed", stage)
                _event(run_id, stage, "error", f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}")
                return {"errors": [f"{stage}: {type(e).__name__}: {e}"]}
            cost = _delta(before, _ledgers())
            _event(run_id, stage, "done", {"seconds": round(time.time() - t0, 1), "cost": cost.model_dump(),
                                            "counts": {k: len(v) for k, v in out.items() if isinstance(v, list)}})
            return out

        wrapper.__name__ = fn.__name__
        return wrapper

    return deco


def _optional(stage: str, enabled: Callable[[], bool]) -> Callable[[Callable[[RunState], dict]], Callable[[RunState], dict]]:
    """A stage that exists only when its flag is on: off, it returns nothing and writes no event, so the run console
    never shows it; on, it behaves like any guarded node (start/done events with the credits it spent)."""

    def deco(fn: Callable[[RunState], dict]) -> Callable[[RunState], dict]:
        guarded = _guarded(stage)(fn)

        def wrapper(state: RunState) -> dict:
            if not enabled() or state.get("mode") in ("watch", "digest"):
                return {}
            return guarded(state)

        wrapper.__name__ = fn.__name__
        return wrapper

    return deco


def _models(cls: type, rows: list[dict[str, Any]] | None) -> list[Any]:
    return [cls.model_validate(r) for r in (rows or [])]


# --------------------------------------------------------------------------------------
# nodes
# --------------------------------------------------------------------------------------
@_guarded("resolve")
def n_resolve(state: RunState) -> dict:
    from ara.resolver import resolve
    acct = resolve(state["query"])
    _event(state["run_id"], "resolve", "info", f"{acct.name} ({acct.domain}) crustdata_id={acct.crustdata_company_id} conf={acct.resolution_confidence}")
    return {"account": acct.model_dump()}


@_guarded("company")
def n_company(state: RunState) -> dict:
    from ara.researchers.company import research_company
    acct = Account.model_validate(state["account"])
    facts = research_company(acct, state["run_id"], state.get("mode", "full"))
    return {"facts": [f.model_dump() for f in facts]}


@_guarded("sumble")
def n_sumble(state: RunState) -> dict:
    """Tech stack, engineering teams, Devin-relevant job posts and engineering leaders from Sumble (skipped without a key)."""
    from ara.researchers.sumble import research_sumble
    acct = Account.model_validate(state["account"])
    facts = research_sumble(acct, state["run_id"], state.get("mode", "full"))
    from ara.adapters.sumble import get_sumble
    led = get_sumble().ledger
    _event(state["run_id"], "sumble", "info", {"facts": len(facts), "sumble_credits": led.credits_used,
                                               "credits_remaining": led.credits_remaining, "gated": led.gated})
    return {"facts": [f.model_dump() for f in facts]}


@_guarded("org")
def n_org(state: RunState) -> dict:
    from ara.researchers.org import map_buying_center
    acct = Account.model_validate(state["account"])
    contacts = map_buying_center(acct, state["run_id"], state.get("mode", "full"))
    return {"contacts": [c.model_dump() for c in contacts]}


@_guarded("signals")
def n_signals(state: RunState) -> dict:
    from ara.researchers.signals import find_signals
    acct = Account.model_validate(state["account"])
    contacts = _models(Contact, state.get("contacts"))
    sigs = find_signals(acct, contacts, state["run_id"], state.get("mode", "full"))
    if not sigs:
        _event(state["run_id"], "signals", "info", "no current signal found")
    return {"signals": [s.model_dump() for s in sigs]}


@_guarded("warm_paths")
def n_warm_paths(state: RunState) -> dict:
    from ara.researchers.warm_paths import find_warm_paths
    acct = Account.model_validate(state["account"])
    contacts = _models(Contact, state.get("contacts"))
    if state.get("mode") == "digest":
        return {"warm_paths": [], "relationships": []}
    import inspect
    params = inspect.signature(find_warm_paths).parameters
    kw: dict[str, Any] = {"rep_id": state.get("rep_id")} if "rep_id" in params else {}
    deep_edges = _models(RelationshipEdge, state.get("relationships")) if state.get("deep_credits") is not None else []
    if deep_edges and "extra_edges" in params:  # the deep stage's year of colleague engagement feeds colleague routes
        kw["extra_edges"] = deep_edges
    paths, edges = find_warm_paths(acct, contacts, state["run_id"], state.get("mode", "full"), **kw)
    if deep_edges:
        from ara.researchers.colleagues import merge_edges
        from ara.researchers.ties import apply_ties
        edges = merge_edges(edges, deep_edges)
        apply_ties(edges, contacts)
        get_store().put_relationships(state["run_id"], acct.domain, edges)
    return {"warm_paths": [p.model_dump() for p in paths], "relationships": [e.model_dump() for e in edges]}


# --------------------------------------------------------------------------------------
# optional depth: deep (colleague ties) -> hierarchy hook, photos (faces)
# --------------------------------------------------------------------------------------
def _rep_connection_slugs() -> set[str]:
    """LinkedIn slugs of everyone any rep is connected to (context/reps/*/network.json), so the deep stage keeps their
    engagement with the account's people: a connection who keeps reacting to a target's posts is worth one question."""
    from ara.config import settings
    from ara.network.connections import linkedin_slug, load_network
    out: set[str] = set()
    reps_dir = settings.context_dir / "reps"
    if not reps_dir.is_dir():
        return out
    for p in reps_dir.glob("*/network.json"):
        try:
            m = load_network(p.parent.name)
        except Exception:  # noqa: BLE001
            continue
        out |= {s for s in (linkedin_slug(c.url) for c in m.connections if c.degree == 1) if s}
    return out


def _hierarchy(state: RunState, acct: Account, contacts: list[Contact], edges: list[RelationshipEdge]) -> list[Contact]:
    """HOOK for the reporting-line researcher (ara/researchers/hierarchy.py, built on another branch).

    When that module exists and exports `infer_hierarchy`, it is called here, after the deep stage, with whatever of
    (account, contacts, edges, run_id) its signature accepts, and may return the contacts with manager_id /
    manager_confidence / manager_rationale filled in (a list of Contact, or a dict with a "contacts" key). Until then
    this is a no-op that leaves a note on the run. Nothing else in the pipeline depends on it.
    """
    try:
        import importlib
        mod = importlib.import_module("ara.researchers.hierarchy")
    except ImportError:
        _event(state["run_id"], "deep", "info", "reporting lines: ara.researchers.hierarchy not on this branch; hook left in place")
        return contacts
    fn = getattr(mod, "apply_hierarchy", None) or getattr(mod, "infer_hierarchy", None)
    if fn is None:
        _event(state["run_id"], "deep", "info", "reporting lines: ara.researchers.hierarchy has no infer_hierarchy(); hook left in place")
        return contacts
    import inspect
    params = inspect.signature(fn).parameters
    offered = {"account": acct, "contacts": contacts, "edges": edges, "relationships": edges, "run_id": state["run_id"]}
    try:
        out = fn(**{k: v for k, v in offered.items() if k in params})
    except Exception as e:  # noqa: BLE001
        log.exception("hierarchy hook failed")
        _event(state["run_id"], "deep", "error", f"reporting lines: {type(e).__name__}: {e}")
        return contacts
    rows = out.get("contacts") if isinstance(out, dict) else out
    if isinstance(rows, list) and rows and all(isinstance(r, Contact) for r in rows):
        _event(state["run_id"], "deep", "info", f"reporting lines: {sum(1 for c in rows if c.manager_id)} of {len(rows)} contacts placed")
        return rows
    # apply_hierarchy writes onto the contacts it was given and returns the tree itself
    placed = sum(1 for c in contacts if c.manager_id)
    _event(state["run_id"], "deep", "info", f"reporting lines: {placed} of {len(contacts)} contacts placed")
    return contacts


@_optional("deep", deep_enabled)
def n_deep(state: RunState) -> dict:
    """ARA_DEEP=1: a year of the anchors' posts and who at the account engaged with them (ara.researchers.deep), new
    engagers enriched as contacts, colleague edges with tie strength. Spends at most ARA_DEEP_BUDGET credits."""
    from ara.adapters.crustdata import get_crustdata
    from ara.deep_enrich import _is_employee_fn, _owner_fn
    from ara.researchers import deep
    from ara.researchers.colleagues import _Builder, merge_edges, profile_edges
    from ara.researchers.ties import apply_ties, is_strong_tie

    run_id = state["run_id"]
    acct = Account.model_validate(state["account"])
    contacts = _models(Contact, state.get("contacts"))
    anchors = [c for c in contacts if c.is_anchor] or contacts[: max(1, state.get("max_contacts", 5))]
    if not anchors:
        return {"deep_credits": 0.0, "notes": ["deep: no contacts to read posts for"]}
    cd = get_crustdata()
    limit = deep_budget()
    budget = _Budget(cd, limit)
    _event(run_id, "deep", "info", f"budget {limit:.0f} credits; reading a year of posts for {len(anchors)} anchors")

    posts = deep.year_of_posts(cd, acct, anchors, keep_going=budget)
    _event(run_id, "deep", "info", f"{len(posts)} posts from the index ({budget.spent:.1f} credits so far); "
                                   f"{sum(1 for p in posts if deep.needs_live(p))} have incomplete engager lists")
    owner = _owner_fn(contacts)
    # Crustdata's index often holds nothing for a company's people (Bank of America: 0 posts for every anchor). The
    # live read is the fallback that gave Ford its map: 1 credit per post returned, up to 25 per anchor, for the
    # anchors the index missed, most senior first, inside the same budget (ARA_DEEP_LIVE_ANCHORS caps how many).
    covered = {c.id for p in posts for c in [owner(p)] if c is not None}
    missing = [a for a in anchors if a.id not in covered and a.linkedin_url]
    live_cap = max(0, int(os.getenv("ARA_DEEP_LIVE_ANCHORS") or 8))
    read_live = 0
    for a in sorted(missing, key=lambda c: c.rank_score, reverse=True)[:live_cap]:
        # live reads take at most half the budget: the other half pays for engager lists and for enriching the
        # colleagues who engage, which is what puts lines on the chart (Bank of America spent it all on reads)
        if budget.spent + 25.0 > limit * 0.5 or not budget(25.0):
            _event(run_id, "deep", "info", f"live-read share of the budget used; {len(missing) - read_live} anchors not read live")
            break
        try:
            own = deep.live_person_posts(cd, a.linkedin_url, a.name)
        except Exception as e:  # noqa: BLE001
            log.warning("live posts for %s failed: %s", a.name, str(e)[:200])
            continue
        posts += own
        read_live += 1
    if read_live:
        _event(run_id, "deep", "info", f"posts read live for {read_live} anchors the index had nothing for "
                                       f"({len(posts)} posts, {budget.spent:.1f} credits so far)")
    workers = max(1, int(os.getenv("ARA_DEEP_WORKERS") or 1))
    n_live, live_credits = deep.fill_engagers(cd, acct.domain, posts, budget, owner, workers=workers)
    _event(run_id, "deep", "info", f"{n_live} posts re-read live for their engagers ({live_credits:.1f} credits)")

    # colleagues who engage but are not on the map yet: enrich and add them as contacts
    cands = deep.new_engagers(posts, contacts, _is_employee_fn(acct), owner)
    rows: list[dict] = []
    for i in range(0, len(cands), deep.BATCH):
        chunk = cands[i:i + deep.BATCH]
        if not budget(float(len(chunk))):
            _event(run_id, "deep", "info", f"budget reached: {len(cands) - i} engaging colleagues left unenriched")
            break
        try:
            rows += cd.person_enrich_batch([e["url"] for e in chunk], fields=deep.PROFILE_FIELDS)
        except Exception as e:  # noqa: BLE001
            log.warning("engager enrich batch failed: %s", str(e)[:200])
    known = {c.id for c in contacts} | {deep.url_key(c.linkedin_url) for c in contacts if c.linkedin_url}
    new: list[Contact] = []
    for c in deep.contacts_from_profiles(rows, acct, cands):
        if c.id in known or deep.url_key(c.linkedin_url) in known:
            continue
        known.add(c.id)
        new.append(c)
    contacts = contacts + new
    _event(run_id, "deep", "info", f"{len(cands)} engaging colleagues found, {len(new)} added as contacts")

    # colleague edges from the posts, tie strength, recent posts on each contact
    b = _Builder(acct, contacts, known=_rep_connection_slugs())
    for p in posts:
        b.post(p)
    edges = merge_edges(_models(RelationshipEdge, state.get("relationships")), b.edges, profile_edges(contacts, acct))
    ties = apply_ties(edges, contacts)
    deep.attach_recent_posts(contacts, posts, _owner_fn(contacts))
    eng = [t for t in ties.values() if t.a_to_b or t.b_to_a]
    _event(run_id, "deep", "info", f"{len(b.edges)} colleague edges, {len(eng)} pairs, {sum(1 for t in eng if t.reciprocal)} two-way, "
                                   f"{sum(1 for t in eng if is_strong_tie(t))} strong")

    contacts = _hierarchy(state, acct, contacts, edges)
    store = get_store()
    store.put_contacts(run_id, contacts)
    store.put_relationships(run_id, acct.domain, edges)
    return {"contacts": [c.model_dump() for c in contacts], "relationships": [e.model_dump() for e in edges],
            "deep_credits": budget.spent, "notes": [f"deep: {budget.spent:.1f} of {limit:.0f} credits"]}


@_optional("photos", photos_enabled)
def n_photos(state: RunState) -> dict:
    """ARA_PHOTOS=1: a local face (web/public/faces) for every contact, route person and engager of this run, from
    cached responses first and then one person_enrich pass (1 credit per never-seen person) within what is left of
    ARA_DEEP_BUDGET after the deep stage."""
    from ara import people_photos as pp

    run_id = state["run_id"]
    acct = Account.model_validate(state["account"])
    contacts = _models(Contact, state.get("contacts"))
    edges = _models(RelationshipEdge, state.get("relationships"))
    paths = _models(WarmPath, state.get("warm_paths"))
    people: dict[str, dict[str, Any]] = {}

    def add(where: str, name: str | None, url: str | None, pid: Any = None, pic: str | None = None) -> None:
        s = pp.slug_of(url)
        if not s:
            return
        p = people.setdefault(s, {"name": name, "url": url, "pid": None, "where": set(), "pic": None})
        p["where"].add(where)
        if pid is not None and str(pid).isdigit():
            p["pid"] = int(pid)
        if pic and not str(pic).startswith("/faces/") and not p["pic"]:
            p["pic"] = pic

    for c in contacts:
        add("contact", c.name, c.linkedin_url, c.id, c.photo_url or c.background.photo_url)
    for e in edges:
        add("engager", e.src_name, e.src_url, pic=e.src_photo_url)
        add("engaged", e.dst_name, e.dst_url, pic=e.dst_photo_url)
    for w in paths:
        add("route", w.via_name, w.via_url, pic=w.via_photo_url)
        if w.connector:
            add("connector", w.connector.name, w.connector.url, pic=w.connector.photo_url)
    if not people:
        return {"notes": ["photos: nobody with a LinkedIn URL on this run"]}

    pics, empty = pp.cached_photos()
    led = pp._ledger()

    def source(s: str) -> str | None:
        p = people[s]
        ans = (led.get("people") or {}).get(s)
        if ans:
            return ans.get("pic") or None
        for k in (f"p:{p['pid']}" if p["pid"] else None, f"s:{s}"):
            if k and k in pics:
                return pics[k]
        return p["pic"]

    def answered(s: str) -> bool:
        p = people[s]
        return s in (led.get("people") or {}) or f"s:{s}" in empty or (p["pid"] is not None and f"p:{p['pid']}" in empty)

    unseen = sorted(s for s in people if not source(s) and not answered(s))
    remaining = max(0.0, deep_budget() - float(state.get("deep_credits") or 0.0))
    _event(run_id, "photos", "info", f"{len(people)} people; {len(unseen)} never seen by Crustdata; {remaining:.0f} credits left of the deep budget")
    spent = 0.0
    if unseen and remaining >= 1:
        spent = pp.fetch(people, unseen, remaining)
        led = pp._ledger()
    photo: dict[str, str] = {}
    for s in people:
        src = source(s)
        loc = pp.localize(s, src) if src else None
        if loc:
            photo[s] = loc
    rows_c = [c.model_dump() for c in contacts]
    rows_e = [e.model_dump() for e in edges]
    rows_w = [w.model_dump() for w in paths]
    n_c, n_e, n_w = pp._patch_contacts(rows_c, photo), pp._patch_edges(rows_e, photo), pp._patch_paths(rows_w, photo)
    for w in rows_w:
        p = photo.get(pp.slug_of(w.get("via_url")) or "")
        if p and w.get("via_photo_url") != p:
            w["via_photo_url"] = p
            n_w += 1
    _event(run_id, "photos", "info", f"{len(photo)} faces local ({spent:.1f} credits); patched {n_c} contacts, {n_e} edges, {n_w} routes")
    store = get_store()
    store.put_contacts(run_id, _models(Contact, rows_c))
    store.put_relationships(run_id, acct.domain, _models(RelationshipEdge, rows_e))
    store.put_warm_paths(run_id, _models(WarmPath, rows_w))
    return {"contacts": rows_c, "relationships": rows_e, "warm_paths": rows_w,
            "notes": [f"photos: {len(photo)} of {len(people)} people have a local face; {spent:.1f} credits"]}


@_guarded("touches")
def n_touches(state: RunState) -> dict:
    from ara.researchers.touches import check_touches
    acct = Account.model_validate(state["account"])
    contacts = _models(Contact, state.get("contacts"))
    sigs = _models(Signal, state.get("signals"))
    touches = check_touches(acct, contacts, state["run_id"], state.get("rep_id"), signals=sigs)
    return {"touches": [t.model_dump() for t in touches]}


@_guarded("conversations")
def n_conversations(state: RunState) -> dict:
    """Reads prior calls for the account (Fathom or fixtures), extracts the per-call schema, proposes the next step."""
    acct = Account.model_validate(state["account"])
    store = get_store()
    try:
        from ara.conversations.extract import extract_call
        from ara.conversations.ingest import ingest_account_calls
        from ara.conversations.next_step import propose_next_step
    except ImportError as e:
        return {"interactions": [], "next_step": None, "notes": [f"conversations module unavailable: {e}"]}
    interactions = ingest_account_calls(acct, store)
    for it in interactions:
        if not it.extracted:
            it.extracted = extract_call(it, store.utterances(it.id)) or {}
    contacts = _models(Contact, state.get("contacts"))
    step = propose_next_step(acct, interactions, contacts, state["run_id"]) if interactions else None
    return {"interactions": [i.model_dump() for i in interactions], "next_step": step}


@_guarded("draft")
def n_draft(state: RunState) -> dict:
    from ara.drafting.drafter import draft_for_contact
    from ara.positioning.loader import load_kb

    if state.get("mode") in ("watch", "digest"):
        _event(state["run_id"], "draft", "info", f"mode {state.get('mode')}: drafting skipped by design")
        return {"drafts": []}
    acct = Account.model_validate(state["account"])
    contacts = _models(Contact, state.get("contacts"))
    sigs = _models(Signal, state.get("signals"))
    paths = _models(WarmPath, state.get("warm_paths"))
    facts = _models(Fact, state.get("facts"))
    touches = _models(Touch, state.get("touches"))
    kb = load_kb()
    rep_id = state.get("rep_id")
    profile = None
    if rep_id:
        try:
            from ara.drafting.voice.style_card import load_rep
            profile = load_rep(rep_id)
        except ImportError:
            profile = None

    status_by_contact = {t.contact_id: t for t in touches if t.contact_id}
    eligible = []
    for c in sorted(contacts, key=lambda x: x.rank_score, reverse=True):
        if not c.is_anchor:
            continue
        t = status_by_contact.get(c.id)
        if t and t.status in ("suppressed", "blocked"):
            _event(state["run_id"], "draft", "info", f"skip {c.name}: {t.status} ({t.reason})")
            continue
        eligible.append(c)
    eligible = eligible[: state.get("max_contacts", 5)]

    # Conversation context in the drafter's shape, given only to people who were on the call or were named in it
    # (plus the next step's target). Everyone else gets the standard variants; call details are not broadcast.
    conv_ctx: dict[str, Any] | None = None
    call_people: set[str] = set()
    if state.get("interactions"):
        store = get_store()
        latest = state["interactions"][0]
        conv_ctx = {"interaction": latest, "extracted": latest.get("extracted") or {},
                    "utterances": [u.model_dump() for u in store.utterances(latest["id"])],
                    "next_step": state.get("next_step")}
        for p_ in latest.get("participants") or []:
            call_people.add(str(p_).lower())
        # People merely mentioned on the call are NOT given call-led drafts: quoting a private conversation to a
        # third party reads badly. They get the standard variants; the call shapes only the next step.
        ns = state.get("next_step") or {}
        target = (ns.get("draft_request") or {}).get("contact_id") if isinstance(ns, dict) else None
        if target:
            call_people.add(str(target).lower())

    def _on_call(c: Contact) -> bool:
        key = c.name.lower()
        return c.id.lower() in call_people or any(key in p_ or p_ in key for p_ in call_people if len(p_) > 3)

    def _draft_one(c: Contact) -> list[Draft]:
        out: list[Draft] = []
        try:
            ctx = conv_ctx if (conv_ctx and _on_call(c)) else None
            # The drafter runs the deterministic checks, the voice pass, and the judge itself.
            out = draft_for_contact(acct, c, sigs, paths, facts, kb, profile, conversation_ctx=ctx, touches=touches,
                                    run_id=state["run_id"], rep_id=rep_id)
            for d in out:
                d.rep_id = rep_id or d.rep_id or "unassigned"
        except Exception as e:  # noqa: BLE001
            log.exception("draft failed for %s", c.name)
            _event(state["run_id"], "draft", "error", f"{c.name}: {e}")
        # draft_for_contact returns only the drafts that cleared every check; the rejected ones are stored with
        # status "rejected" and surface as "no draft cleared the checks" lines in the brief
        _event(state["run_id"], "draft", "info" if out else "warn",
               (f"{c.name}: {len(out)} drafts cleared every check" if out else f"{c.name}: no draft cleared the checks")
               + (" (call context)" if conv_ctx and _on_call(c) else ""))
        return out

    from concurrent.futures import ThreadPoolExecutor
    drafts: list[Draft] = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for batch in pool.map(_draft_one, eligible):
            drafts.extend(batch)
    get_store().put_drafts(state["run_id"], drafts)
    return {"drafts": [d.model_dump() for d in drafts]}


@_guarded("finalize")
def n_finalize(state: RunState) -> dict:
    from ara.outputs import write_outputs
    acct = Account.model_validate(state["account"])
    write_outputs(acct.domain, state["run_id"])
    return {}


# --------------------------------------------------------------------------------------
# graph
# --------------------------------------------------------------------------------------
_graph_cache: Any = None


def build_graph() -> Any:
    global _graph_cache
    if _graph_cache is not None:
        return _graph_cache
    b = StateGraph(RunState)
    rp = RetryPolicy(max_attempts=2, initial_interval=1.0, backoff_factor=2.0)
    b.add_node("resolve", n_resolve)
    b.add_node("company", n_company, retry_policy=rp)
    b.add_node("org", n_org, retry_policy=rp)
    b.add_node("sumble", n_sumble)
    b.add_node("signals", n_signals, retry_policy=rp)
    b.add_node("deep", n_deep)  # no retry: a second attempt would spend the budget twice
    b.add_node("warm_paths", n_warm_paths, retry_policy=rp)
    b.add_node("photos", n_photos)
    b.add_node("touches", n_touches)
    b.add_node("conversations", n_conversations)
    b.add_node("draft", n_draft)
    b.add_node("finalize", n_finalize)
    b.add_edge(START, "resolve")
    b.add_edge("resolve", "company")
    b.add_edge("resolve", "org")
    b.add_edge("resolve", "sumble")
    # joins: a node with several plain incoming edges runs once per predecessor superstep in LangGraph, which is how
    # drafting used to run twice per account (once after signals, once after photos); a list edge waits for all of them
    b.add_edge(["sumble", "company", "org"], "signals")
    b.add_edge("org", "deep")
    b.add_edge("deep", "warm_paths")
    b.add_edge("warm_paths", "photos")
    b.add_edge(["signals", "photos"], "touches")
    b.add_edge("touches", "conversations")
    b.add_edge("conversations", "draft")
    b.add_edge("draft", "finalize")
    b.add_edge("finalize", END)
    conn = sqlite3.connect(settings.out_dir / "checkpoints.sqlite", check_same_thread=False)
    _graph_cache = b.compile(checkpointer=SqliteSaver(conn))
    return _graph_cache


def run_account(domain: str, mode: str = "full", rep_id: str | None = None, max_contacts: int = 5,
                run_id: str | None = None) -> str:
    """Run the whole pipeline for one account. Returns run_id. Synchronous; the API wraps it in a thread."""
    store = get_store()
    run_id = run_id or stable_id(domain, mode, now_iso())
    summary = RunSummary(run_id=run_id, account_domain=domain, mode=mode, rep_id=rep_id, started_at=now_iso(), stage="running")
    store.put_run(summary)
    before = _ledgers()
    from ara.adapters.crustdata import get_crustdata
    get_crustdata().start_budget_window()  # ARA_CREDIT_BUDGET counts from here
    graph = build_graph()
    cfg = {"configurable": {"thread_id": run_id}}
    final: dict[str, Any] = {}
    try:
        final = graph.invoke({"query": domain, "mode": mode, "rep_id": rep_id, "run_id": run_id, "max_contacts": max_contacts,
                              "facts": [], "errors": [], "notes": [], "deep_credits": None}, cfg, durability="sync")
        summary.stage = "done"
    except Exception as e:  # noqa: BLE001
        log.exception("run failed")
        summary.stage = "failed"
        summary.errors.append(f"{type(e).__name__}: {e}")
    summary.finished_at = now_iso()
    summary.cost = _delta(before, _ledgers())
    summary.counts = {k: len(final.get(k) or []) for k in ("facts", "contacts", "signals", "warm_paths", "relationships", "touches", "interactions", "drafts")}
    summary.errors.extend(final.get("errors") or [])
    summary.notes.extend(final.get("notes") or [])
    if final.get("account"):
        summary.account_domain = final["account"].get("domain", domain)
    store.put_run(summary)
    _event(run_id, "run", summary.stage, summary.cost.model_dump())
    try:  # rewrite the output folder now that the summary carries final stage, counts and cost
        from ara.outputs import write_outputs
        write_outputs(summary.account_domain, run_id)
    except Exception:  # noqa: BLE001
        log.exception("final output write failed")
    return run_id
