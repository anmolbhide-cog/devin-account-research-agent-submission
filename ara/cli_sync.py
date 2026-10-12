"""`ara sync ...`: pull from the configured enterprise systems on demand (the cron-friendly half of the loop).

Sources: the call source (ara.adapters.calls), the CRM (ara.adapters.crm.get_crm) and sequencers
(ara.researchers.touches.default_sequencers), Slack (ara.adapters.slack). Costs: `sync calls` spends one Claude
extraction per new call when ANTHROPIC_API_KEY is set; the rest is API quota only. Inferred: nothing new.

Commands:
  ara sync calls --domain ford.com [--since 2026-09-01]   pull calls, extract, propose the next step
  ara sync crm --domain ford.com [--rep jordan.lee]       refresh the touch map from CRM + sequencers
  ara sync digest --rep jordan.lee [--since ...]           what changed on the rep's accounts; Slack post
  ara sync status                                          which integrations are configured and reachable
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import typer
from rich import print as rprint
from rich.console import Console
from rich.table import Table

from ara.adapters.crm_common import env
from ara.config import settings
from ara.facts.store import get_store
from ara.schemas import Account, now_iso

log = logging.getLogger(__name__)

__all__ = ["digest_changes", "sync_app", "sync_calls", "sync_crm", "sync_digest", "sync_status"]

sync_app = typer.Typer(help="Pull from Gong/Fathom, HubSpot/Salesforce, Outreach/Salesloft; deliver to Slack.", no_args_is_help=True)
console = Console()


def _logging(verbose: bool) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")


def _account(domain: str) -> Account:
    store = get_store()
    d = domain.strip().lower()
    acc = store.get_account(d)
    if acc is None:
        acc = Account(domain=d, name=d)
        store.put_account(acc)
    return acc


@sync_app.command("calls")
def sync_calls(domain: str = typer.Option(..., help="account domain"), since: str | None = typer.Option(None, help="ISO date, default 90 days ago"),
               source: str | None = typer.Option(None, help="gong | fathom | fixtures (default from ARA_CALLS/keys)"),
               slack: bool = typer.Option(False, help="post the next step to Slack"), verbose: bool = typer.Option(False, "-v")) -> None:
    """Pull calls for one account from the configured source, extract them, propose the next step."""
    _logging(verbose)
    from ara.adapters.calls import get_call_source
    from ara.webhooks import handle_call
    acc = _account(domain)
    src = get_call_source(source)
    since_dt = since or (datetime.now(UTC) - timedelta(days=90)).date().isoformat()
    pairs = src.fetch(acc, since=since_dt)
    rprint(f"[bold]{src.name}[/bold]: {len(pairs)} call(s) for {acc.domain} since {since_dt}")
    last: dict[str, Any] = {}
    for it, utts in sorted(pairs, key=lambda p: p[0].at):
        last = handle_call(it, utts, slack=False)
        rprint(f"  {it.at[:16]} {it.title or it.id}: {len(utts)} utterances, extracted={last['extracted']}")
    step = (last or {}).get("next_step")
    if step:
        rprint(f"[bold]next step[/bold] ({step.get('rule')}): {step.get('action')}")
        if slack:
            from ara.adapters.slack import post_next_step
            rprint(post_next_step({"step": step, "crm_task": last.get("crm_task")}, acc.domain))
    elif pairs:
        rprint("no next step yet (extraction needs ANTHROPIC_API_KEY)")


@sync_app.command("crm")
def sync_crm(domain: str = typer.Option(..., help="account domain"), rep: str | None = typer.Option(None, help="rep id / email"),
             verbose: bool = typer.Option(False, "-v")) -> None:
    """Refresh the touch map for one account from the CRM and the sequencers."""
    _logging(verbose)
    from ara.adapters.crm import crm_name, get_crm
    from ara.researchers.touches import check_touches, touch_map
    from ara.webhooks import _run_id
    acc = _account(domain)
    store = get_store()
    rid = _run_id(acc.domain, store, "touches")
    contacts = store.contacts(rid)
    rows = check_touches(acc, contacts, rid, rep, get_crm(), signals=store.signals(rid), store=store)
    m = touch_map(rows)
    t = Table(title=f"{acc.domain} touches via {crm_name()} ({len(rows)} rows, {len(contacts)} contacts)")
    for col in ("contact", "status", "kind", "owner", "reason"):
        t.add_column(col)
    names = {c.id: c.name for c in contacts}
    for cid, v in m.items():
        t.add_row(names.get(cid, cid), v["status"], v["kind"], v.get("owner") or "", (v["reason"] or "")[:90])
    console.print(t)


def _digest_marker(rep: str) -> Path:
    return settings.out_dir / "digests" / f"{rep.replace('@', '_at_')}.json"


def digest_changes(rep: str, since: str | None, store: Any = None) -> tuple[list[dict[str, Any]], str]:
    """Per account the rep owns (runs with rep_id == rep): new runs, new calls, next steps, non-clear touches since `since`."""
    store = store if store is not None else get_store()
    marker = _digest_marker(rep)
    if since is None and marker.exists():
        try:
            since = json.loads(marker.read_text()).get("last_run")
        except json.JSONDecodeError:
            since = None
    since = since or (datetime.now(UTC) - timedelta(days=1)).replace(microsecond=0).isoformat()
    runs = [r for r in store.list_runs() if (r.rep_id or "") == rep or (r.rep_id or "").split("@")[0] == rep.split("@")[0]]
    domains = sorted({r.account_domain for r in runs})
    changes: list[dict[str, Any]] = []
    for d in domains:
        items: list[str] = []
        new_runs = [r for r in runs if r.account_domain == d and r.started_at >= since]
        if new_runs:
            items.append(f"{len(new_runs)} new run(s) ({', '.join(r.stage for r in new_runs)})")
        calls = [i for i in store.interactions(d) if (i.at or "") >= since]
        if calls:
            items.append(f"{len(calls)} new call(s): " + "; ".join((c.title or c.id)[:50] for c in calls[:3]))
        rid = store.latest_run_id(d)
        if rid:
            sigs = [s for s in store.signals(rid) if (s.published_at or "") >= since[:10]]
            if sigs:
                items.append(f"{len(sigs)} new signal(s): " + "; ".join(s.claim[:60] for s in sigs[:2]))
            bad = [t for t in store.touches(rid) if t.status != "clear" and (t.detail.get("checked_at") or "") >= since]
            if bad:
                items.append(f"{len(bad)} touch restriction(s): " + "; ".join(sorted({t.kind for t in bad})))
            drafts = [x for x in store.drafts(run_id=rid) if x.created_at >= since]
            if drafts:
                items.append(f"{len(drafts)} new draft(s)")
        try:
            from ara.conversations.next_step import propose_next_step
            its = store.interactions(d)
            if any((i.at or "") >= since and i.extracted for i in its):
                acc = store.get_account(d) or Account(domain=d)
                ns = propose_next_step(acc, its, store.contacts(rid) if rid else [], rid or "digest", store=store, write_rationale=False)
                if ns.get("step"):
                    items.append(f"next step: {ns['step'].get('action')}")
        except Exception as e:  # noqa: BLE001
            log.info("digest next step skipped for %s: %s", d, e)
        if items:
            changes.append({"domain": d, "items": items})
    return changes, since


@sync_app.command("digest")
def sync_digest(rep: str = typer.Option(..., help="rep id / email"), since: str | None = typer.Option(None, help="ISO datetime; default last digest"),
                slack: bool = typer.Option(True, help="post to Slack when configured"), verbose: bool = typer.Option(False, "-v")) -> None:
    """What changed on the rep's accounts since the last digest; posts to Slack when configured."""
    _logging(verbose)
    changes, since_used = digest_changes(rep, since)
    from ara.adapters.slack import configured, digest_blocks, post_digest
    text, _ = digest_blocks(rep, changes, since_used)
    console.print(text.replace("*", ""))
    if slack and configured():
        rprint(post_digest(rep, changes, since_used))
    marker = _digest_marker(rep)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({"rep": rep, "last_run": now_iso(), "since": since_used, "changes": len(changes)}))


def status_rows() -> list[tuple[str, str, str, str]]:
    """(integration, configured, reachable, detail): one cheap authenticated call per configured system."""
    rows: list[tuple[str, str, str, str]] = []

    def add(name: str, configured: bool, probe: Any) -> None:
        if not configured:
            rows.append((name, "no", "-", "set the env vars in .env.example"))
            return
        if settings.offline:
            rows.append((name, "yes", "skipped", "ARA_OFFLINE=1"))
            return
        try:
            r = probe()
            rows.append((name, "yes", "yes" if r.get("ok") else "no", str(r.get("detail") or "")[:80]))
        except Exception as e:  # noqa: BLE001
            rows.append((name, "yes", "no", str(e)[:80]))

    add("hubspot", bool(env("HUBSPOT_ACCESS_TOKEN")), lambda: __import__("ara.adapters.hubspot", fromlist=["HubSpotCRM"]).HubSpotCRM().status())
    add("salesforce", bool(env("SALESFORCE_INSTANCE_URL") and env("SALESFORCE_ACCESS_TOKEN")),
        lambda: __import__("ara.adapters.salesforce", fromlist=["SalesforceCRM"]).SalesforceCRM().status())
    add("gong", bool(env("GONG_ACCESS_KEY") and env("GONG_ACCESS_KEY_SECRET")), lambda: __import__("ara.adapters.gong", fromlist=["GongClient"]).GongClient().status())

    def fathom_probe() -> dict[str, Any]:
        import httpx

        from ara.conversations.ingest import FATHOM_URL
        r = httpx.get(FATHOM_URL, params={"include_transcript": "false"}, headers={"X-Api-Key": settings.fathom_api_key or ""}, timeout=30)
        return {"ok": r.status_code == 200, "detail": f"HTTP {r.status_code}, {len((r.json() or {}).get('items') or []) if r.status_code == 200 else 0} meeting(s) on page 1"}
    add("fathom", bool(settings.fathom_api_key), fathom_probe)
    add("outreach", bool(env("OUTREACH_TOKEN")), lambda: __import__("ara.adapters.outreach", fromlist=["OutreachSequencer"]).OutreachSequencer().status())
    add("salesloft", bool(env("SALESLOFT_API_KEY")), lambda: __import__("ara.adapters.salesloft", fromlist=["SalesloftSequencer"]).SalesloftSequencer().status())
    add("slack", bool(env("SLACK_WEBHOOK_URL") or (env("SLACK_BOT_TOKEN") and env("SLACK_CHANNEL_ID"))),
        lambda: __import__("ara.adapters.slack", fromlist=["auth_test"]).auth_test())
    return rows


@sync_app.command("status")
def sync_status(verbose: bool = typer.Option(False, "-v")) -> None:
    """Which integrations are configured and reachable (one cheap authenticated call each)."""
    _logging(verbose)
    from ara.adapters.calls import call_source_name
    from ara.adapters.crm import crm_name
    t = Table(title=f"ARA integrations (CRM={crm_name()}, calls={call_source_name()}, writes={'live' if env('ARA_CRM_WRITE') == '1' else 'dry run'})")
    for col in ("integration", "configured", "reachable", "detail"):
        t.add_column(col)
    for row in status_rows():
        t.add_row(*row)
    console.print(t)
    rprint(f"webhook token: {'set' if env('ARA_WEBHOOK_TOKEN') else 'NOT set (webhooks accept any caller)'}")
