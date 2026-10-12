"""FastAPI backend for the ARA web UI and CLI.

Sources: reads only through `ara.facts.store.get_store()` (SQLite) plus a few files under `context/` and
`ara/positioning/`. Starts research through `ara.graph.run_account` in a background thread.
Costs: none of its own; the pipeline it starts spends credits and reports them on the RunSummary.
Inferred: nothing. Optional modules (feedback, next_step, drafter.regenerate) are imported lazily and the
endpoints degrade to store-only behaviour (or 501) when they are missing.

Run: `.venv/bin/uvicorn ara.api:app --port 8787`
"""
from __future__ import annotations

import asyncio
import hmac
import inspect
import json
import logging
import os
import sqlite3
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from ara.company_card import build_company_card
from ara.config import settings
from ara.facts.store import Store, get_store
from ara.plan import plan_summary
from ara.render import render_brief_md
from ara.schemas import Account, Contact, Draft, Fact, Feedback, RelationshipEdge, RunSummary, Signal, Touch, WarmPath, now_iso, stable_id

log = logging.getLogger(__name__)

__all__ = ["app", "build_brief", "plan_for_account", "start_run", "counts_for_run", "start_closed_won", "closed_won_pipeline"]

app = FastAPI(title="ARA API", version="0.1.0", description="Account Research Agent for Devin")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_API_KEY = os.environ.get("ARA_API_KEY", "").strip()
_OPEN_PATHS = ("/health", "/webhooks/")  # webhooks verify their own signatures / X-ARA-Token


@app.middleware("http")
async def _require_api_key(request, call_next):
    """In a deployment the web app's /api/ara relay is the only caller and sends X-ARA-Key; set ARA_API_KEY there.
    Unset (local dev) leaves the API open as before."""
    if _API_KEY and request.method != "OPTIONS" and not request.url.path.startswith(_OPEN_PATHS):
        if not hmac.compare_digest(request.headers.get("x-ara-key", ""), _API_KEY):
            return JSONResponse({"detail": "missing or wrong X-ARA-Key"}, status_code=401)
    return await call_next(request)


TERMINAL_STAGES = {"done", "failed"}


@app.on_event("startup")
def _fail_interrupted_runs() -> None:
    """A run lives in a thread of this process; a restart (deploy, reload, crash) kills it mid-stage and the store
    would show it as running forever. Mark those failed so the console says what happened and a rep can re-run."""
    try:
        store = get_store()
        for r in store.list_runs():
            if r.stage not in TERMINAL_STAGES and not r.finished_at:
                r.stage = "failed"
                r.finished_at = now_iso()
                r.errors.append("interrupted: the server restarted while this run was in progress; start it again")
                store.put_run(r)
                store.event(r.run_id, "failed", "error", "interrupted by a server restart")
                log.warning("run %s (%s) marked failed: interrupted by restart", r.run_id, r.account_domain)
    except Exception as exc:  # noqa: BLE001
        log.warning("startup run sweep skipped: %s", exc)
EVENT_POLL_SECONDS = 0.7
DEMO_STEP_SECONDS = 0.4  # pause between demo stages (tests set it to 0)


# --------------------------------------------------------------------------- pipeline import (optional)
try:  # the integrator writes ara/graph.py in parallel
    from ara.graph import run_account as _run_account  # type: ignore
    PIPELINE_AVAILABLE = True
except Exception as exc:  # pragma: no cover - depends on the integrator's module
    _run_account = None  # type: ignore
    PIPELINE_AVAILABLE = False
    log.warning("ara.graph.run_account unavailable (%s); POST /runs falls back to a demo run", exc)


def _demo_run(store: Store, run_id: str, domain: str) -> None:
    """Fallback when ara.graph is missing: emit a believable event stream and finish the run."""
    stages = [
        ("resolve", "info", f"resolving {domain}"),
        ("resolve", "note", "demo mode: ara.graph.run_account is not importable"),
        ("company", "info", "company researcher skipped (demo)"),
        ("org", "info", "buying center skipped (demo)"),
        ("signals", "info", "signal search skipped (demo)"),
        ("warm_paths", "info", "warm paths skipped (demo)"),
        ("touches", "info", "touch map skipped (demo)"),
        ("drafting", "info", "drafting skipped (demo)"),
    ]
    run = store.get_run(run_id)
    if run is None:
        return
    if store.get_account(domain) is None:
        store.put_account(Account(domain=domain, name=domain, resolution_rationale="demo placeholder"))
    for stage, kind, detail in stages:
        run.stage = "demo"
        store.put_run(run)
        store.event(run_id, stage, kind, detail)
        time.sleep(DEMO_STEP_SECONDS)
    run.stage = "done"
    run.finished_at = now_iso()
    run.notes.append("demo run: ara.graph.run_account was not importable; no research was performed")
    store.put_run(run)
    store.event(run_id, "done", "done", "demo run finished")


def _alias_of(run: RunSummary) -> str | None:
    for n in run.notes:
        if n.startswith("alias:"):
            return n.split(":", 1)[1].strip()
    return None


def _run_thread(run_id: str, domain: str, mode: str, rep_id: str | None) -> None:
    store = get_store()
    try:
        if not PIPELINE_AVAILABLE or _run_account is None:
            _demo_run(store, run_id, domain)
            return
        params = inspect.signature(_run_account).parameters
        kwargs: dict[str, Any] = {"mode": mode, "rep_id": rep_id}
        if "run_id" in params:
            kwargs["run_id"] = run_id
        real_id = _run_account(domain, **kwargs)
        if real_id and real_id != run_id:
            # The pipeline minted its own run id: alias our placeholder row to it so polling clients converge.
            real = store.get_run(real_id)
            mine = store.get_run(run_id)
            if mine is not None:
                if real is not None:
                    mine.stage = real.stage if real.stage in TERMINAL_STAGES else "done"
                    mine.cost = real.cost
                    mine.counts = real.counts
                    mine.errors = real.errors
                    mine.finished_at = real.finished_at or now_iso()
                else:
                    mine.stage = "done"
                    mine.finished_at = now_iso()
                mine.notes.append(f"alias:{real_id}")
                store.put_run(mine)
        else:
            mine = store.get_run(run_id)
            if mine is not None and mine.stage not in TERMINAL_STAGES:
                mine.stage = "done"
                mine.finished_at = mine.finished_at or now_iso()
                store.put_run(mine)
    except Exception as exc:  # noqa: BLE001
        log.exception("run %s failed", run_id)
        mine = store.get_run(run_id)
        if mine is not None:
            mine.stage = "failed"
            mine.finished_at = now_iso()
            mine.errors.append(f"{type(exc).__name__}: {exc}")
            store.put_run(mine)
        store.event(run_id, "failed", "error", traceback.format_exc(limit=5))


def start_run(domain: str, mode: str, rep_id: str | None) -> str:
    """Create the RunSummary row first (so polling works), then start the pipeline in a daemon thread."""
    store = get_store()
    domain = domain.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
    if not domain:
        raise HTTPException(400, "domain is required")
    run_id = stable_id(domain, mode, rep_id, now_iso(), time.time_ns())
    run = RunSummary(run_id=run_id, account_domain=domain, mode=mode, rep_id=rep_id,  # type: ignore[arg-type]
                     started_at=now_iso(), stage="queued")
    store.put_run(run)
    store.event(run_id, "queued", "info", f"run queued for {domain} ({mode})")
    t = threading.Thread(target=_run_thread, args=(run_id, domain, mode, rep_id), name=f"ara-run-{run_id}", daemon=True)
    t.start()
    return run_id


# --------------------------------------------------------------------------- helpers
def counts_for_run(store: Store, run_id: str) -> dict[str, int]:
    return {
        "facts": len(store.facts(run_id)),
        "contacts": len(store.contacts(run_id)),
        "signals": len(store.signals(run_id)),
        "warm_paths": len(store.warm_paths(run_id)),
        "relationships": len(store.relationships(run_id)),
        "touches": len(store.touches(run_id)),
        "drafts": len(store.drafts(run_id=run_id)),
    }


def _resolve_run(store: Store, run_id: str) -> tuple[RunSummary, str]:
    """Return (summary, effective_run_id) following a placeholder->pipeline alias if present."""
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(404, f"run {run_id} not found")
    alias = _alias_of(run)
    if alias:
        real = store.get_run(alias)
        if real is not None:
            return real, alias
    return run, run_id


def _run_payload(store: Store, run: RunSummary, effective_id: str) -> dict[str, Any]:
    data = run.model_dump()
    stored = counts_for_run(store, effective_id)
    data["counts"] = {**stored, **{k: v for k, v in run.counts.items()}} if run.counts else stored
    data["effective_run_id"] = effective_id
    return data


EXPECTED_FIELDS = [
    # the company card (the questions a rep asks first)
    "company.one_liner", "company.hq", "company.industry", "company.business_model", "company.sells_to",
    "company.headcount.total", "company.headcount.engineering", "company.headcount.growth_6m", "company.headcount.growth_12m",
    "company.revenue", "company.net_income", "company.founded", "company.ownership",
    # the rest of the company researcher's set
    "company.summary", "company.description", "company.tech.stack", "company.tech.languages",
    "company.open_engineering_roles_60d", "company.news_180d", "company.engineering_leaders",
]


def _missing_fields(facts: list[dict[str, Any]], account: dict[str, Any]) -> list[str]:
    """Fields with confidence < .6 or absent from the expected company field set (the field names the researcher
    actually writes; funding is expected only for private companies, net income only for public ones)."""
    by_field = {f.get("field"): f for f in facts}
    own = (by_field.get("company.ownership") or {}).get("value") or {}
    kind = own.get("kind") if isinstance(own, dict) else None
    public = kind == "public" or (kind is None and account.get("is_public") is True)
    expected = list(EXPECTED_FIELDS) + (["company.funding.total"] if kind in ("private", "subsidiary") else [])
    if not public and "company.net_income" in expected:
        expected.remove("company.net_income")
    out: list[str] = []
    for field in expected:
        f = by_field.get(field)
        if f is None:
            out.append(f"{field}: not found")
        elif float(f.get("confidence") or 0) < 0.6:
            out.append(f"{field}: low confidence ({float(f.get('confidence') or 0):.2f})")
    for field, f in by_field.items():
        if field not in expected and float(f.get("confidence") or 0) < 0.6:
            out.append(f"{field}: low confidence ({float(f.get('confidence') or 0):.2f})")
    if not account.get("name"):
        out.append("account.name: not resolved")
    return out


class _ReadOnlyStore:
    """Store view for building a brief: reads pass through, run events are dropped (a GET must not log to the run)."""

    def __init__(self, store: Any) -> None:
        self._store = store

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    def event(self, *args: Any, **kwargs: Any) -> None:
        return None


def _next_step(account: Account, interactions: list[Any], contacts: list[Any], run_id: str | None = None) -> dict[str, Any] | None:
    """Call-based next step for the brief. Deterministic (no rationale call): this runs on every brief read."""
    if not interactions:
        return None
    try:
        from ara.conversations.next_step import propose_next_step  # type: ignore
    except Exception:
        return None
    try:
        # No LLM rationale here: the brief is rebuilt on every read, so it applies the rule table only.
        return propose_next_step(account, interactions, contacts, run_id or "brief",
                                 store=_ReadOnlyStore(get_store()), write_rationale=False)
    except Exception as exc:  # noqa: BLE001
        log.warning("propose_next_step failed: %s", exc)
        return {"error": f"{type(exc).__name__}: {exc}"}


def plan_for_account(store: Store, domain: str, run_id: str | None) -> dict[str, Any]:
    """The plan (ara.plan.build_plan) from the stored rows of one run, without facts or utterances."""
    from ara.plan import build_plan

    account = store.get_account(domain) or Account(domain=domain)
    run = store.get_run(run_id) if run_id else None
    contacts = store.contacts(run_id) if run_id else []
    drafts = (store.drafts(run_id=run_id) if run_id else []) or store.drafts(account_domain=domain)
    interactions = store.interactions(domain)
    return build_plan({
        "run": run.model_dump() if run else None,
        "contacts": [c.model_dump() for c in contacts],
        "drafts": [d.model_dump() for d in drafts],
        "touches": [t.model_dump() for t in store.touches(run_id)] if run_id else [],
        "warm_paths": [w.model_dump() for w in store.warm_paths(run_id)] if run_id else [],
        "signals": [s.model_dump() for s in store.signals(run_id)] if run_id else [],
        "interactions": [i.model_dump() for i in interactions],
        "next_step": _next_step(account, interactions, contacts, run_id),
    })


def build_brief(domain: str, run_id: str | None = None) -> dict[str, Any]:
    store = get_store()
    domain = domain.strip().lower()
    account = store.get_account(domain)
    rid = run_id or store.display_run_id(domain)
    run = None
    if rid:
        run, rid = _resolve_run(store, rid)
    from ara.network.routes import SAMPLES
    if account is None and run is None and not (SAMPLES / domain).is_dir():
        raise HTTPException(404, f"no account or run for {domain}")
    account = account or Account(domain=domain)
    facts = store.facts(rid) if rid else []
    contacts = store.contacts(rid) if rid else []
    signals = store.signals(rid) if rid else []
    warm_paths = store.warm_paths(rid) if rid else []
    relationships = store.relationships(rid) if rid else []
    touches = store.touches(rid) if rid else []
    if not facts and not contacts:
        # no run in this store: a committed sample (samples/<domain>/) answers the brief the same way the plan and the
        # company card already do, so the "missing" list and the card are not empty on a fresh install
        from ara.network.routes import SAMPLES, _sample
        if (SAMPLES / domain).is_dir():
            summ = _sample(domain, "summary.json") or {}
            if summ.get("account") and account.name is None:
                account = Account(**summ["account"])
            facts = [Fact(**f) for f in (_sample(domain, "facts.json") or [])]
            contacts = contacts or [Contact(**c) for c in (_sample(domain, "contacts.json") or [])]
            signals = signals or [Signal(**x) for x in (_sample(domain, "signals.json") or [])]
            warm_paths = warm_paths or [WarmPath(**w) for w in (_sample(domain, "warm_paths.json") or [])]
            relationships = relationships or [RelationshipEdge(**e) for e in (_sample(domain, "relationships.json") or [])]
            touches = touches or [Touch(**t) for t in (_sample(domain, "touches.json") or [])]
            if rid is None and summ.get("run", {}).get("run_id"):
                rid = summ["run"]["run_id"]
            sample_drafts = [Draft(**d) for d in (_sample(domain, "drafts.json") or [])]
    drafts = store.drafts(run_id=rid) if rid else []
    if not drafts and "sample_drafts" in locals() and sample_drafts:
        drafts = sample_drafts
    if not drafts:
        drafts = store.drafts(account_domain=domain)
    drafts = [_freshen(d) for d in drafts]
    interactions = store.interactions(domain)
    utterances = {it.id: [u.model_dump() for u in store.utterances(it.id)] for it in interactions}
    facts_d = [f.model_dump() for f in facts]
    account_d = account.model_dump()
    from ara.outputs import draft_gaps, visible_drafts
    from ara.plan import build_plan

    # drafts that failed their checks are rejected by the drafter: they stay out of the brief and the plan, and the
    # Messages tab shows "no draft cleared the checks for X" in their place
    all_drafts = [d.model_dump() for d in drafts]
    drafts_d = visible_drafts(all_drafts)
    gaps = draft_gaps(all_drafts, {c.id: c.name for c in contacts})
    next_step = _next_step(account, interactions, contacts, rid)
    run_d = _run_payload(store, run, rid) if run and rid else None
    plan = build_plan({
        "run": run_d, "contacts": [c.model_dump() for c in contacts], "drafts": drafts_d,
        "touches": [t.model_dump() for t in touches], "warm_paths": [w.model_dump() for w in warm_paths],
        "signals": [s.model_dump() for s in signals], "interactions": [it.model_dump() for it in interactions],
        "next_step": next_step,
    })
    return {
        "domain": domain,
        "account": account_d,
        "run": run_d,
        "runs": [r.model_dump() for r in store.list_runs(domain)],
        "facts": facts_d,
        "contacts": [c.model_dump() for c in contacts],
        "signals": [s.model_dump() for s in signals],
        "warm_paths": [w.model_dump() for w in warm_paths],
        "relationships": [e.model_dump() for e in relationships],
        "touches": [t.model_dump() for t in touches],
        "drafts": drafts_d,
        "draft_gaps": gaps,
        "interactions": [it.model_dump() for it in interactions],
        "utterances": utterances,
        "next_step": next_step,
        "plan": plan,
        "company_card": build_company_card(facts_d, account_d),
        "missing": _missing_fields(facts_d, account_d),
        "tech_stack": tech_stack_for(domain, facts, contacts),
    }


def tech_stack_for(domain: str, facts: list[Fact], contacts: list[Contact]) -> dict[str, Any] | None:
    """The "What they run" view: the run's saved Sumble profile (out/sumble or samples/<domain>/sumble.json), else the
    company.tech_stack fact the run stored. People are deduped against the run's contacts by LinkedIn URL."""
    from ara.researchers.sumble import load_profile, stack_view
    prof = load_profile(domain)
    if prof and prof.stack:
        return stack_view(prof, contacts)
    f = next((x for x in facts if x.field == "company.tech_stack"), None)
    return f.value if f and isinstance(f.value, dict) else None
def company_card_for(domain: str, run_id: str | None = None) -> dict[str, Any]:
    """The card alone (GET /accounts/{domain}/company-card): the plan page shows it without loading the whole brief."""
    store = get_store()
    domain = domain.strip().lower()
    account = store.get_account(domain)
    rid = run_id or store.display_run_id(domain)
    run = None
    if rid:
        run, rid = _resolve_run(store, rid)
    facts = [f.model_dump() for f in (store.facts(rid) if rid else [])]
    if not facts:
        from ara.network.routes import SAMPLES, _sample
        if (SAMPLES / domain).is_dir():  # a fresh install: the committed sample answers the card
            summ = _sample(domain, "summary.json") or {}
            if summ.get("account") and account is None:
                account = Account(**summ["account"])
            facts = _sample(domain, "facts.json") or []
            rid = rid or (summ.get("run") or {}).get("run_id")
    if account is None and run is None and not facts:
        raise HTTPException(404, f"no account or run for {domain}")
    account = account or Account(domain=domain)
    card = build_company_card(facts, account.model_dump())
    card["run_id"] = rid
    return card


def _draft_run_id(store: Store, draft_id: str) -> str | None:
    conn = sqlite3.connect(store.path, timeout=30)
    try:
        r = conn.execute("SELECT run_id FROM drafts WHERE id=?", (draft_id,)).fetchone()
    finally:
        conn.close()
    return r[0] if r else None


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8") if path.is_file() else None
    except OSError:
        return None


def _read_yaml(path: Path) -> Any:
    text = _read_text(path)
    if text is None:
        return None
    try:
        import yaml
        return yaml.safe_load(text)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"could not parse {path.name}: {exc}"}


def _read_json(path: Path) -> Any:
    text = _read_text(path)
    if text is None:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        return {"error": f"could not parse {path.name}: {exc}"}


# --------------------------------------------------------------------------- request models
class RunRequest(BaseModel):
    domain: str
    mode: Literal["full", "watch", "digest", "ae"] = "full"
    rep_id: str | None = None


class FeedbackRequest(BaseModel):
    rep_id: str
    kind: Literal["thumbs_up", "thumbs_down", "edit", "regenerate", "skip", "sent", "replied", "positive_reply", "meeting",
                  "bounced", "fact_correction"]
    note: str | None = None
    before: str | None = None
    after: str | None = None
    reasons: list[str] = Field(default_factory=list, description="thumbs_down reason chips: too long, generic, wrong tone, wrong fact")


class TeachRequest(BaseModel):
    """Natural-language instruction for the coach. draft_id when teaching from a stored draft; draft_text + format when
    teaching from a plan message that is not a stored draft."""
    instruction: str
    draft_id: str | None = None
    draft_text: str | None = None
    format: str | None = None


class RegenerateManyRequest(BaseModel):
    draft_ids: list[str] = Field(default_factory=list, description="at most 10 per call")
    note: str = ""


class RuleToggle(BaseModel):
    enabled: bool


class OutcomeRequest(BaseModel):
    """An outcome for a draft, or for a plan message with no stored draft (then contact_id + domain + body create one)."""
    kind: Literal["sent", "replied", "positive_reply", "meeting", "bounced", "opened"]
    draft_id: str | None = None
    contact_id: str | None = None
    domain: str | None = None
    channel: Literal["email", "linkedin"] | None = None
    subject: str | None = None
    body: str | None = None
    source: Literal["ui", "plan"] = "ui"


class VoiceTrainRequest(BaseModel):
    dry_run: bool = True
    force: bool = False
    stage: Literal["sft", "dpo"] | None = None


class VoicePromoteRequest(BaseModel):
    version: int


class RegenerateRequest(BaseModel):
    note: str = ""
    rep_id: str | None = None


class ClosedWonRequest(BaseModel):
    """CRM closed-won webhook body. `token` must equal env ARA_WEBHOOK_TOKEN."""
    domain: str
    name: str | None = None
    industry: str | None = None
    closed_at: str | None = Field(default=None, description="ISO date the contract was signed")
    source: str | None = Field(default=None, description="CRM opportunity URL or id, e.g. 'crm:006...'")
    token: str


# --------------------------------------------------------------------------- closed-won loop
CLOSED_WON_JOBS: dict[str, dict[str, Any]] = {}  # domain -> {status, steps, errors, started_at, finished_at}


def closed_won_pipeline(entry: dict[str, Any], force: bool = False) -> dict[str, Any]:
    """Dossier -> aggregate -> archetypes -> backtest (best effort). Each step is recorded; a failing step does not
    stop the next. Runs in a background thread from the webhook, or synchronously from tests."""
    job = CLOSED_WON_JOBS.setdefault(entry["domain"], {"status": "running", "steps": [], "errors": [], "started_at": now_iso(),
                                                       "finished_at": None, "slug": entry.get("slug")})
    from ara.signals.archetypes import build_archetypes
    from ara.signals.customer_graph import aggregate, build_customer
    steps: list[tuple[str, Any]] = [
        ("dossier", lambda: build_customer(entry, force=force)),
        ("aggregate", aggregate),
        ("archetypes", build_archetypes),
    ]
    for name, fn in steps:
        try:
            fn()
            job["steps"].append({"step": name, "ok": True, "at": now_iso()})
        except Exception as exc:  # noqa: BLE001
            log.exception("closed-won %s: %s failed", entry["domain"], name)
            job["steps"].append({"step": name, "ok": False, "at": now_iso()})
            job["errors"].append(f"{name}: {type(exc).__name__}: {exc}")
    try:
        from ara.signals.backtest import backtest
        backtest(settings.context_dir / "customers.yaml", settings.context_dir / "signals", n_customers=None, controls_per_customer=1)
        job["steps"].append({"step": "backtest", "ok": True, "at": now_iso()})
    except Exception as exc:  # noqa: BLE001
        log.warning("closed-won %s: backtest skipped: %s", entry["domain"], exc)
        job["steps"].append({"step": "backtest", "ok": False, "at": now_iso()})
        job["errors"].append(f"backtest: {type(exc).__name__}: {exc}")
    job["status"] = "done" if not job["errors"] else "done_with_errors"
    job["finished_at"] = now_iso()
    return job


def start_closed_won(entry: dict[str, Any], force: bool = False) -> threading.Thread:
    CLOSED_WON_JOBS[entry["domain"]] = {"status": "queued", "steps": [], "errors": [], "started_at": now_iso(), "finished_at": None,
                                        "slug": entry.get("slug")}
    t = threading.Thread(target=closed_won_pipeline, args=(entry, force), name=f"ara-closed-won-{entry['domain']}", daemon=True)
    t.start()
    return t


# --------------------------------------------------------------------------- endpoints
@app.get("/health")
def health() -> dict[str, Any]:
    store = get_store()
    return {
        "ok": True,
        "time": now_iso(),
        "db": str(store.path),
        "pipeline": PIPELINE_AVAILABLE,
        "offline": settings.offline,
    }


@app.get("/accounts")
def list_accounts() -> list[dict[str, Any]]:
    store = get_store()
    accounts = {a.domain: a for a in store.list_accounts()}
    runs = store.list_runs()
    domains: list[str] = list(accounts.keys())
    for r in runs:
        if r.account_domain not in domains:
            domains.append(r.account_domain)
    # committed samples (samples/<domain>/) are accounts too, so a fresh install lists them before any run exists
    from ara.network.routes import SAMPLES, _sample
    if SAMPLES.is_dir():
        for p in sorted(SAMPLES.glob("*/summary.json")):
            d = p.parent.name
            if d not in domains:
                domains.append(d)
                summ = _sample(d, "summary.json") or {}
                if summ.get("account") and d not in accounts:
                    accounts[d] = Account(**summ["account"])
    out: list[dict[str, Any]] = []
    for d in domains:
        acct = accounts.get(d) or Account(domain=d)
        rid = store.latest_run_id(d)
        latest = None
        eff = None
        if rid:
            run, eff = _resolve_run(store, rid)
            latest = _run_payload(store, run, eff)
        out.append({"account": acct.model_dump(), "latest_run": latest, "run_count": sum(1 for r in runs if r.account_domain == d),
                    "plan": plan_summary(plan_for_account(store, d, eff))})
    out.sort(key=lambda x: ((x["plan"] or {}).get("priority") or 3, -(_ts((x["latest_run"] or {}).get("started_at")))))
    return out


def _ts(iso: str | None) -> float:
    if not iso:
        return 0.0
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


@app.get("/runs")
def list_runs(domain: str | None = None) -> list[dict[str, Any]]:
    store = get_store()
    return [r.model_dump() for r in store.list_runs(domain)]


@app.post("/runs")
def create_run(req: RunRequest) -> dict[str, Any]:
    run_id = start_run(req.domain, req.mode, req.rep_id)
    return {"run_id": run_id, "pipeline": PIPELINE_AVAILABLE}


@app.get("/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    store = get_store()
    run, eff = _resolve_run(store, run_id)
    return _run_payload(store, run, eff)


@app.get("/runs/{run_id}/events")
async def run_events(run_id: str, request: Request) -> EventSourceResponse:
    store = get_store()
    if store.get_run(run_id) is None:
        raise HTTPException(404, f"run {run_id} not found")

    async def gen():
        last: dict[str, int] = {}
        while True:
            if await request.is_disconnected():
                break
            run = store.get_run(run_id)
            if run is None:
                break
            ids = [run_id]
            alias = _alias_of(run)
            if alias:
                ids.append(alias)
            fresh: list[dict[str, Any]] = []
            for rid in ids:
                for ev in store.events(rid):
                    if int(ev["id"]) > last.get(rid, 0):
                        fresh.append(ev)
                        last[rid] = int(ev["id"])
            fresh.sort(key=lambda e: (e["at"], e["run_id"] != run_id, e["id"]))
            for ev in fresh:
                yield {"event": "progress", "id": f"{ev['run_id']}:{ev['id']}", "data": json.dumps(ev)}
            effective, eff_id = _resolve_run(store, run_id)
            payload = _run_payload(store, effective, eff_id)
            yield {"event": "status", "data": json.dumps(payload)}
            if effective.stage in TERMINAL_STAGES or run.stage in TERMINAL_STAGES:
                yield {"event": "done", "data": json.dumps(payload)}
                break
            await asyncio.sleep(EVENT_POLL_SECONDS)

    return EventSourceResponse(gen(), ping=15)


@app.get("/accounts/{domain}/brief")
def account_brief(domain: str, run_id: str | None = None, full: bool = False) -> dict[str, Any]:
    """The console's brief: the wider net is trimmed to short cards (ara.static_slim) unless ?full=1."""
    from ara.static_slim import slim_brief
    brief = build_brief(domain, run_id)
    return brief if full else slim_brief(brief)


@app.get("/accounts/{domain}/company-card")
def account_company_card(domain: str, run_id: str | None = None) -> dict[str, Any]:
    """The fixed company card (HQ, headcount, industry, business model, who they sell to, money, founded, ownership)."""
    return company_card_for(domain, run_id)


@app.get("/accounts/{domain}/org-chart")
def account_org_chart(domain: str, run_id: str | None = None) -> dict[str, Any]:
    """The inferred org chart over the buying center (ara.researchers.hierarchy): anchors, their chains up to the top
    technology leader, their reports, and the engagement lines between drawn people. Computed from stored data only."""
    from ara.researchers.hierarchy import org_chart_payload
    try:
        return org_chart_payload(domain.strip().lower(), run_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@app.get("/accounts/{domain}/brief.md", response_class=PlainTextResponse)
def account_brief_md(domain: str, run_id: str | None = None) -> PlainTextResponse:
    md = render_brief_md(build_brief(domain, run_id))
    return PlainTextResponse(md, media_type="text/markdown; charset=utf-8")


def _freshen(d: Draft) -> Draft:
    """Re-run the positioning freshness check on read (a KB edit after drafting must show on the draft, not persist)."""
    try:
        from ara.drafting.checks import c_positioning_fresh
        from ara.positioning.loader import load_kb
        r = c_positioning_fresh(d, {"kb": load_kb()})
        d.checks = {**(d.checks or {}), "positioning_fresh": r}
        if not r.get("passed"):
            d.passed_all_checks = False
    except Exception as exc:  # noqa: BLE001
        log.debug("positioning freshness skipped: %s", exc)
    return d


@app.get("/drafts/{draft_id}")
def get_draft(draft_id: str) -> dict[str, Any]:
    store = get_store()
    d = store.get_draft(draft_id)
    if d is None:
        raise HTTPException(404, f"draft {draft_id} not found")
    return {"draft": _freshen(d).model_dump(), "feedback": [f.model_dump() for f in store.feedback(draft_id=draft_id)],
            "outcomes": [o.model_dump() for o in store.outcomes(draft_id=draft_id)]}


def _record_feedback(fb: Feedback) -> dict[str, Any]:
    store = get_store()
    recorded_by = "store"
    try:
        from ara.feedback.capture import record  # type: ignore
        record(fb)
        recorded_by = "ara.feedback.capture"
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.warning("feedback.capture.record failed (%s); storing directly", exc)
    if not any(f.id == fb.id for f in store.feedback(draft_id=fb.draft_id)):
        store.put_feedback(fb)
    return {"recorded_by": recorded_by}


_STATUS_FOR_KIND: dict[str, str] = {
    "edit": "approved", "thumbs_up": "approved", "thumbs_down": "rejected", "sent": "sent", "skip": "skipped",
    "replied": "sent", "positive_reply": "sent", "meeting": "sent", "bounced": "sent",
}


@app.post("/drafts/{draft_id}/feedback")
def draft_feedback(draft_id: str, req: FeedbackRequest) -> dict[str, Any]:
    store = get_store()
    d = store.get_draft(draft_id)
    if d is None:
        raise HTTPException(404, f"draft {draft_id} not found")
    before = req.before if req.before is not None else (d.body if req.kind == "edit" else None)
    note = req.note
    if req.reasons:
        note = ("reasons: " + ", ".join(r.strip() for r in req.reasons if r.strip())) + (f"; {note}" if note else "")
    fb = Feedback(id=stable_id(draft_id, req.rep_id, req.kind, now_iso(), time.time_ns()), draft_id=draft_id,
                  rep_id=req.rep_id, kind=req.kind, note=note, before=before, after=req.after)
    meta = _record_feedback(fb)
    changed = False
    if req.kind == "edit" and req.after is not None:
        d.body = req.after
        changed = True
    new_status = _STATUS_FOR_KIND.get(req.kind)
    if new_status and d.status != new_status and not (req.kind == "thumbs_up" and d.status == "sent"):
        d.status = new_status  # type: ignore[assignment]
        changed = True
    if changed:
        rid = _draft_run_id(store, draft_id) or store.latest_run_id(d.account_domain) or "manual"
        store.put_drafts(rid, [d])
    return {"feedback": fb.model_dump(), "draft": d.model_dump(), **meta}


@app.post("/drafts/{draft_id}/regenerate")
def draft_regenerate(draft_id: str, req: RegenerateRequest) -> dict[str, Any]:
    store = get_store()
    d = store.get_draft(draft_id)
    if d is None:
        raise HTTPException(404, f"draft {draft_id} not found")
    try:
        from ara.drafting.drafter import regenerate  # type: ignore
    except Exception:
        raise HTTPException(501, "regenerate is not available: ara.drafting.drafter.regenerate is missing")
    fb = Feedback(id=stable_id(draft_id, req.rep_id or d.rep_id, "regenerate", now_iso(), time.time_ns()),
                  draft_id=draft_id, rep_id=req.rep_id or d.rep_id, kind="regenerate", note=req.note, before=d.body)
    _record_feedback(fb)
    try:
        new = regenerate(draft_id, req.note)
    except Exception as exc:  # noqa: BLE001
        log.exception("regenerate failed")
        raise HTTPException(500, f"regenerate failed: {type(exc).__name__}: {exc}")
    if isinstance(new, Draft):
        rid = _draft_run_id(store, draft_id) or store.latest_run_id(d.account_domain) or "manual"
        if store.get_draft(new.id) is None or new.id == draft_id:
            store.put_drafts(rid, [new])
        return {"draft": new.model_dump(), "feedback": fb.model_dump()}
    return {"draft": new, "feedback": fb.model_dump()}


@app.post("/customers/closed-won", status_code=202)
def customers_closed_won(req: ClosedWonRequest) -> dict[str, Any]:
    """A signed contract. Appends to context/customers.yaml (idempotent by domain) and starts, in the background,
    dossier + aggregate + archetypes + backtest. Nothing is committed: the GitHub Action turns the YAML edit into a PR."""
    expected = os.getenv("ARA_WEBHOOK_TOKEN")
    if not expected:
        raise HTTPException(503, "ARA_WEBHOOK_TOKEN is not configured on the server")
    if not hmac.compare_digest(req.token.encode(), expected.encode()):
        raise HTTPException(401, "bad token")
    from ara.signals.archetypes import add_customer
    try:
        entry, created = add_customer(req.domain, name=req.name, industry=req.industry, date=req.closed_at, source=req.source)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    existing = CLOSED_WON_JOBS.get(entry["domain"])
    if existing and existing.get("status") in ("queued", "running"):
        return {"customer": entry, "created": created, "started": False, "job": existing, "note": "already running"}
    start_closed_won(entry, force=False)
    return {"customer": entry, "created": created, "started": True, "job": CLOSED_WON_JOBS.get(entry["domain"]),
            "steps": ["dossier", "aggregate", "archetypes", "backtest"],
            "next": "push context/customers.yaml to main (or run the customer-graph workflow) to open the review PR"}


@app.get("/customers")
def customers() -> dict[str, Any]:
    """customers.yaml plus dossier presence, industry group and any running closed-won jobs."""
    from ara.signals.archetypes import CUSTOMERS_DIR, industry_group
    data = _read_yaml(settings.context_dir / "customers.yaml") or {}
    custs = data.get("customers") if isinstance(data, dict) else None
    rows = []
    for c in custs or []:
        dossier_path = CUSTOMERS_DIR / f"{c.get('slug')}.json"
        dossier = _read_json(dossier_path) if dossier_path.is_file() else None
        events = dossier.get("events") if isinstance(dossier, dict) else None
        rows.append({**c, "group": industry_group(c.get("industry")), "dossier": dossier_path.is_file(),
                     "n_events": len(events) if isinstance(events, list) else 0,
                     "job": CLOSED_WON_JOBS.get(c.get("domain"))})
    return {"customers": rows, "jobs": CLOSED_WON_JOBS}


@app.get("/customers/graph")
def customer_graph() -> dict[str, Any]:
    """CUSTOMER_GRAPH.md plus every per-customer markdown dossier keyed by slug (context/signals/customers/)."""
    from ara.signals.archetypes import CUSTOMERS_DIR
    dossiers: dict[str, str] = {}
    if CUSTOMERS_DIR.is_dir():
        for p in sorted(CUSTOMERS_DIR.glob("*.md")):
            if p.name == "CUSTOMER_GRAPH.md":
                continue
            text = _read_text(p)
            if text is not None:
                dossiers[p.stem] = text
    return {"markdown": _read_text(CUSTOMERS_DIR / "CUSTOMER_GRAPH.md"), "customers": dossiers}


@app.get("/archetypes")
def archetypes() -> dict[str, Any]:
    """The learned per-industry decision-maker archetypes (context/archetypes/)."""
    from ara.signals.archetypes import ARCHETYPES_DIR, GROUPS
    return {"markdown": _read_text(ARCHETYPES_DIR / "README.md"),
            "groups": {g: _read_yaml(ARCHETYPES_DIR / f"{g}.yaml") for g in GROUPS if (ARCHETYPES_DIR / f"{g}.yaml").is_file()}}


@app.get("/signals/hierarchy")
def signals_hierarchy() -> dict[str, Any]:
    base = settings.context_dir / "signals"
    return {
        "markdown": _read_text(base / "HIERARCHY.md"),
        "weights": _read_yaml(base / "weights.yaml"),
        "taxonomy": _read_yaml(base / "taxonomy.yaml"),
        # structured rows (ranked, not_predictive, companies with names and logos, meta), same as the static export
        **{k: v for k, v in (json.loads((base / "hierarchy.json").read_text()) if (base / "hierarchy.json").exists() else {}).items()
           if k not in ("markdown", "weights", "taxonomy")},
    }


@app.get("/reps/{rep_id}")
def rep_page(rep_id: str) -> dict[str, Any]:
    store = get_store()
    rep_dir = settings.context_dir / "reps" / rep_id
    summary: str | None = None
    try:
        from ara.feedback.show import summary as _summary  # type: ignore
        summary = _summary(rep_id)
    except Exception as exc:  # noqa: BLE001
        fbs = store.feedback(rep_id=rep_id)
        if fbs:
            kinds: dict[str, int] = {}
            for f in fbs:
                kinds[f.kind] = kinds.get(f.kind, 0) + 1
            lines = [f"# Feedback for {rep_id}", "", f"{len(fbs)} items recorded.", ""]
            lines += [f"- {k}: {v}" for k, v in sorted(kinds.items())]
            lines += ["", "_ara.feedback.show is not available; this is a store-only summary._"]
            summary = "\n".join(lines)
        else:
            summary = f"# Feedback for {rep_id}\n\n_No feedback recorded yet._"
        log.info("feedback.show.summary unavailable (%s); used store summary", exc)
    # Rules are read from disk only: mining feedback into rules (extract_rules, Opus) runs from `ara feedback learn`
    # or the coach, never on a page load.
    rules: Any = _read_yaml(rep_dir / "rules.yaml")
    try:
        from ara.feedback.rule_checks import describe
        from ara.feedback.rules import load_rules
        rules = [{**r.model_dump(), "check_label": describe(r.check)} for r in load_rules(rep_id)]
    except Exception as exc:  # noqa: BLE001
        log.info("rules unreadable for %s: %s", rep_id, exc)
    return {
        "rep_id": rep_id,
        "summary_markdown": summary,
        "style_card": _read_json(rep_dir / "style_card.json"),
        "rules": rules,
        "feedback": [f.model_dump() for f in store.feedback(rep_id=rep_id)],
        "drafts": [d.model_dump() for d in store.drafts(rep_id=rep_id)[:50]],
        "voice": _voice_card(rep_id),
        "hints": _hints_safe(),
    }


# --------------------------------------------------------------------------- voice learning (coach, rules, outcomes, adapters)
def _hints_safe(signal_cls: str | None = None, persona: str | None = None, fmt: str | None = None) -> list[dict[str, Any]]:
    try:
        from ara.feedback.corpus import hints
        return hints(signal_cls or None, persona or None, fmt or None)
    except Exception as exc:  # noqa: BLE001
        log.info("hints unavailable: %s", exc)
        return []


def _voice_card(rep_id: str) -> dict[str, Any]:
    """The model card: adapter registry, thresholds progress, eval history. No network (jobs are not polled here)."""
    try:
        from ara.drafting.voice import registry
        from ara.drafting.voice.finetune import DPO_MIN, NEW_ROWS_MIN, RETRAIN_DAYS, SFT_MIN, plan_training, status
        store = get_store()
        plan = plan_training(rep_id, store)
        st = status(rep_id, poll=False)
        rows = registry.load(rep_id)
        trend = [{"version": r.version, "status": r.status, "trained_at": r.trained_at, "voice_score": (r.eval or {}).get("voice_score"),
                  "pass_rate": (r.eval or {}).get("pass_rate"), "holdout_win_rate": (r.eval or {}).get("holdout_win_rate")} for r in rows]
        try:
            from ara.feedback.outcomes import ab_report
            ab = ab_report(store, rep_id, by="adapter")
        except Exception:  # noqa: BLE001
            ab = None
        return {"active": st["active"], "adapters": st["adapters"], "trend": trend, "plan": {k: v for k, v in plan.items() if k not in ("paths",)},
                "progress": {"sft": {"have": plan["counts"]["sft_train"], "need": SFT_MIN},
                             "dpo": {"have": plan["counts"]["dpo_train"], "need": DPO_MIN},
                             "new_rows": {"have": plan["new_rows"], "need": NEW_ROWS_MIN}, "retrain_days": RETRAIN_DAYS},
                "can_train": bool(plan["ok"]), "reasons": plan["reasons"], "ab_by_adapter": ab}
    except Exception as exc:  # noqa: BLE001
        log.info("voice card unavailable for %s: %s", rep_id, exc)
        return {"active": None, "adapters": [], "trend": [], "plan": None, "progress": None, "can_train": False,
                "reasons": [f"unavailable: {type(exc).__name__}"], "ab_by_adapter": None}


@app.post("/reps/{rep_id}/teach")
def rep_teach(rep_id: str, req: TeachRequest) -> dict[str, Any]:
    """Natural-language coaching: one structured Claude call, then rules (with code checks), a style-card patch, a
    preference pair, and a checked before/after of the current draft."""
    try:
        from ara.feedback.coach import teach
    except Exception:
        raise HTTPException(501, "the coach is not available (ara.feedback.coach missing)")
    if not (req.instruction or "").strip():
        raise HTTPException(400, "instruction is required")
    try:
        res = teach(rep_id, req.instruction, req.draft_id, draft_text=req.draft_text, fmt=req.format)
    except KeyError as exc:
        raise HTTPException(404, str(exc))
    except Exception as exc:  # noqa: BLE001
        log.exception("teach failed")
        raise HTTPException(500, f"teach failed: {type(exc).__name__}: {exc}")
    out = res.model_dump()
    out["affected"] = res.affected
    return out


@app.post("/reps/{rep_id}/teach/regenerate")
def rep_regenerate_many(rep_id: str, req: RegenerateManyRequest) -> dict[str, Any]:
    """Regenerate up to 10 of the rep's drafts under the (now active) rules. One drafter call each."""
    try:
        from ara.drafting.drafter import regenerate  # type: ignore
    except Exception:
        raise HTTPException(501, "regenerate is not available")
    store = get_store()
    done, failed = [], []
    for did in req.draft_ids[:10]:
        d = store.get_draft(did)
        if d is None or d.rep_id != rep_id:
            failed.append({"draft_id": did, "error": "not found for this rep"})
            continue
        try:
            new = regenerate(did, req.note or "apply my updated writing rules")
            done.append(new.model_dump() if isinstance(new, Draft) else new)
        except Exception as exc:  # noqa: BLE001
            log.warning("regenerate %s failed: %s", did, exc)
            failed.append({"draft_id": did, "error": f"{type(exc).__name__}: {exc}"})
    return {"regenerated": done, "failed": failed}


@app.get("/reps/{rep_id}/rules")
def rep_rules(rep_id: str) -> dict[str, Any]:
    from ara.feedback.rule_checks import describe
    from ara.feedback.rules import load_rules
    return {"rep_id": rep_id, "rules": [{**r.model_dump(), "check_label": describe(r.check)} for r in load_rules(rep_id)]}


@app.patch("/reps/{rep_id}/rules/{rule_id}")
def rep_rule_toggle(rep_id: str, rule_id: str, req: RuleToggle) -> dict[str, Any]:
    from ara.feedback.rule_checks import describe
    from ara.feedback.rules import set_enabled
    try:
        r = set_enabled(rep_id, rule_id, req.enabled)
    except KeyError as exc:
        raise HTTPException(404, str(exc))
    return {"rule": {**r.model_dump(), "check_label": describe(r.check)}}


@app.get("/reps/{rep_id}/hints")
def rep_hints(rep_id: str, signal_cls: str | None = None, persona: str | None = None, format: str | None = None) -> dict[str, Any]:
    """Team findings for this slice from the redacted cross-rep corpus (aggregates only)."""
    try:
        from ara.feedback.corpus import stats
        st = stats()
    except Exception:  # noqa: BLE001
        st = None
    return {"rep_id": rep_id, "signal_cls": signal_cls, "persona": persona, "format": format,
            "hints": _hints_safe(signal_cls, persona, format), "corpus": st}


@app.post("/reps/{rep_id}/outcomes")
def rep_outcome(rep_id: str, req: OutcomeRequest) -> dict[str, Any]:
    """Record sent / replied / meeting for a stored draft, or for a plan message (a sent Draft row is created so the
    learning loop has something to learn from)."""
    from ara.feedback.outcomes import record_outcome
    store = get_store()
    draft_id = req.draft_id
    if not draft_id:
        if not (req.contact_id and req.domain and req.body):
            raise HTTPException(400, "draft_id, or contact_id + domain + body, is required")
        fmt = "email" if (req.channel or "email") == "email" else "linkedin_message"
        draft_id = stable_id("plan", rep_id, req.domain, req.contact_id, fmt, req.body[:120])
        if store.get_draft(draft_id) is None:
            d = Draft(id=draft_id, account_domain=req.domain, contact_id=req.contact_id, rep_id=rep_id, format=fmt,  # type: ignore[arg-type]
                      variant="signal_led", subject=req.subject, body=req.body, body_pre_voice=None, status="sent",
                      checks={"source": "plan"})
            store.put_drafts(f"plan:{req.domain}", [d])
    elif store.get_draft(draft_id) is None:
        raise HTTPException(404, f"draft {draft_id} not found")
    o = record_outcome(draft_id, req.kind, source=req.source, raw={"channel": req.channel}, store=store, rep_id=rep_id, channel=req.channel)
    d = store.get_draft(draft_id)
    return {"outcome": o.model_dump(), "draft": d.model_dump() if d else None}


@app.get("/reps/{rep_id}/voice")
def rep_voice(rep_id: str) -> dict[str, Any]:
    return {"rep_id": rep_id, **_voice_card(rep_id)}


@app.post("/reps/{rep_id}/voice/train")
def rep_voice_train(rep_id: str, req: VoiceTrainRequest) -> dict[str, Any]:
    """Dry run by default: writes the JSONL and the plan, submits nothing. dry_run=false submits a Together job only
    when the thresholds pass (or force)."""
    from ara.drafting.voice.finetune import train
    try:
        return train(rep_id, get_store(), dry_run=req.dry_run, force=req.force, stage=req.stage)
    except Exception as exc:  # noqa: BLE001
        log.exception("voice train failed")
        raise HTTPException(500, f"train failed: {type(exc).__name__}: {exc}")


@app.post("/reps/{rep_id}/voice/promote")
def rep_voice_promote(rep_id: str, req: VoicePromoteRequest) -> dict[str, Any]:
    """Promote a candidate adapter: only when its eval clears the gate (score >= active + 2, pass rate >= 0.95)."""
    from ara.drafting.voice import registry
    rows = {r.version: r for r in registry.load(rep_id)}
    row = rows.get(req.version)
    if row is None:
        raise HTTPException(404, f"adapter v{req.version} not found")
    try:
        from evals.voice.judge import should_promote
        act = registry.active(rep_id)
        ok, why = should_promote(float((row.eval or {}).get("voice_score") or 0.0), float((row.eval or {}).get("pass_rate") or 0.0),
                                 float((act.eval or {}).get("voice_score")) if act and (act.eval or {}).get("voice_score") is not None else None)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"promotion gate unavailable: {exc}")
    if not ok:
        raise HTTPException(409, f"not promotable: {why}")
    try:
        return {"adapter": registry.promote(rep_id, req.version).model_dump()}
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.post("/reps/{rep_id}/voice/rollback")
def rep_voice_rollback(rep_id: str) -> dict[str, Any]:
    from ara.drafting.voice import registry
    nxt = registry.rollback(rep_id)
    return {"active": nxt.model_dump() if nxt else None}


def _kb_dir() -> Path:
    return settings.root / "ara" / "positioning" / "kb"


@app.get("/positioning")
def positioning() -> dict[str, Any]:
    kb = _kb_dir()
    manifest = _read_json(settings.root / "ara" / "positioning" / "manifest.json") or _read_json(kb / "manifest.json")
    files: list[dict[str, Any]] = []
    if kb.is_dir():
        for p in sorted(kb.glob("*.md")):
            files.append({"name": p.name, "size": p.stat().st_size, "modified": time.strftime("%Y-%m-%d", time.gmtime(p.stat().st_mtime))})
    diff = _read_text(settings.context_dir / "positioning" / "proposed_diff.md")
    banned = _read_text(settings.context_dir / "positioning" / "banned_words.txt")
    return {
        "manifest": manifest,
        "files": files,
        "proposed_diff": diff,
        "banned_words": [w.strip() for w in banned.splitlines() if w.strip()] if banned else [],
    }


@app.get("/positioning/kb/{name}")
def positioning_file(name: str) -> dict[str, Any]:
    if "/" in name or name.startswith(".") or not name.endswith(".md"):
        raise HTTPException(400, "invalid file name")
    path = _kb_dir() / name
    text = _read_text(path)
    if text is None:
        raise HTTPException(404, f"{name} not found")
    return {"name": name, "content": text}


from ara.webhooks import router as webhooks_router; app.include_router(webhooks_router)  # enterprise webhooks (ara/webhooks.py)
from ara.network.routes import router as network_router; app.include_router(network_router)  # rep relationship map (ara/network/routes.py)

from ara.reps.routes import router as reps_router; app.include_router(reps_router)  # rep accounts and LinkedIn backgrounds (ara/reps/)
from ara.watcher.routes import router as watcher_router; app.include_router(watcher_router)  # efficiency pressure watchlist (ara/watcher/)
from ara.breakin.routes import router as breakin_router; app.include_router(breakin_router)  # break-in plan (ara/breakin/)
from ara.outreach.routes import router as outreach_router; app.include_router(outreach_router)  # HeyReach outreach loop (ara/outreach/)
from ara.screener.routes import router as screener_router; app.include_router(screener_router)  # signal screener (ara/screener/)
from ara.tracker.routes import router as tracker_router; app.include_router(tracker_router)  # tracked companies and updates (ara/tracker/)
from ara.signals.routes import router as patterns_router; app.include_router(patterns_router)  # deal patterns and pattern screens (ara/signals/)

from ara.settings_api import router as settings_router; app.include_router(settings_router)  # keys and switches set from the console (ara/settings_api.py)
