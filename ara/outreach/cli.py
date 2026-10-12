"""`ara outreach ...`: the loop from the command line. Registered by ara/cli.py.

  ara outreach run ford.com --rep admin [--contacts a,b] [--channel linkedin|email] [--campaign 123] [--live] [--research]
  ara outreach sync [--rep admin] [--days 30]          poll HeyReach conversations and record replies
  ara outreach report <outreach_id> [--json]           the report: sent, replied, what to change
  ara outreach list [--rep admin]                      loops on disk
  ara outreach status                                  what the guard would do right now

`--live` only lifts the forced dry run; the send still needs HEYREACH_API_KEY, ARA_SEND_LIVE=1 and the allowlist.
"""
from __future__ import annotations

import json
import logging

import typer
from rich.console import Console
from rich.table import Table

__all__ = ["outreach_app"]

outreach_app = typer.Typer(help="Send a plan's messages through HeyReach (dry run by default), collect replies, report.", no_args_is_help=True)
console = Console()


def _logging(verbose: bool) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")


@outreach_app.command("run")
def outreach_run(domain: str = typer.Argument(..., help="account domain, e.g. ford.com"),
                 rep: str = typer.Option(..., "--rep", help="rep id whose plan and voice to use"),
                 contacts: str | None = typer.Option(None, "--contacts", help="comma-separated contact ids (default: the plan's targets)"),
                 channel: str = typer.Option("linkedin", "--channel", help="linkedin | email"),
                 campaign: str | None = typer.Option(None, "--campaign", help="HeyReach campaign id (default HEYREACH_CAMPAIGN_ID)"),
                 live: bool = typer.Option(False, "--live", help="do not force a dry run (the guard still decides)"),
                 research: bool = typer.Option(False, "--research", help="start a research run when none exists (Crustdata spend)"),
                 no_llm: bool = typer.Option(False, "--no-llm", help="skip the model-based draft check"),
                 as_json: bool = typer.Option(False, "--json"), verbose: bool = typer.Option(False, "-v")) -> None:
    """Research -> plan -> checked drafts -> HeyReach list + campaign (dry run unless --live and the guard passes)."""
    _logging(verbose)
    from ara.outreach.loop import run_outreach
    ids = [c.strip() for c in contacts.split(",") if c.strip()] if contacts else None
    try:
        doc = run_outreach(domain, rep, contact_ids=ids, channel=channel, campaign_id=campaign, dry_run=not live, research=research,
                           llm_checks=False if no_llm else None)
    except LookupError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc
    if as_json:
        typer.echo(json.dumps(doc, indent=1, ensure_ascii=False, default=str))
        return
    mode = doc["mode"].upper().replace("_", " ")
    console.print(f"[bold]{mode}[/bold] outreach {doc['outreach_id']} for {doc['account']['name']} ({doc['domain']}) as {rep}, channel {doc['channel']}")
    console.print(f"guard: {doc['guard']['reason']}" + (f"  campaign {doc['heyreach'].get('campaign_id')}" if doc.get("heyreach", {}).get("campaign_id") else ""))
    t = Table(title="contacts")
    for col in ("contact", "role", "route", "status", "reason", "message"):
        t.add_column(col, overflow="fold")
    for c in doc["contacts"]:
        r = c.get("route") or {}
        t.add_row(f"{c.get('name')}\n{c.get('title') or ''}", c.get("role") or "", f"{r.get('type')} {r.get('strength') or ''}".strip(),
                  c["status"], c.get("reason") or "", (c.get("message") or "")[:160])
    console.print(t)
    for todo in doc.get("todos") or []:
        console.print(f"[yellow]TO-DO[/yellow] intro request to {todo['via_name']} for {todo['for']}:\n  " + todo["body"].replace("\n", "\n  "))
    if doc.get("heyreach", {}).get("note"):
        console.print(f"[yellow]note:[/yellow] {doc['heyreach']['note']}")
    console.print(f"saved: context/outreach/{doc['outreach_id']}.json")


@outreach_app.command("sync")
def outreach_sync(rep: str | None = typer.Option(None, "--rep"), days: int = typer.Option(30, "--days"),
                  verbose: bool = typer.Option(False, "-v")) -> None:
    """Read HeyReach conversations for recent live sends and record replies (when no webhook is configured)."""
    _logging(verbose)
    from ara.outreach.sync import sync_replies
    res = sync_replies(rep=rep, within_days=days)
    typer.echo(json.dumps(res, indent=1, default=str))


@outreach_app.command("report")
def outreach_report(outreach_id: str = typer.Argument(...), as_json: bool = typer.Option(False, "--json"),
                    no_llm: bool = typer.Option(False, "--no-llm"), verbose: bool = typer.Option(False, "-v")) -> None:
    """What was sent, who replied, the classified replies and what to change."""
    _logging(verbose)
    from ara.outreach.report import build_report
    from ara.outreach.store import load_doc
    doc = load_doc(outreach_id)
    if doc is None:
        typer.echo(f"no outreach {outreach_id}", err=True)
        raise typer.Exit(2)
    rep = build_report(doc, use_llm=False if no_llm else None)
    if as_json:
        typer.echo(json.dumps(rep, indent=1, ensure_ascii=False, default=str))
        return
    s = rep["loop"]
    console.print(f"[bold]REPORT[/bold] {rep['outreach_id']} {rep['account']['name']} ({rep['mode']}): sent {s['sent']}, replied {s['replied']}, "
                  f"meetings {s['meetings']}, dry run {s['dry_run']}, skipped {s['skipped']}")
    console.print(rep["paragraph"])
    if rep["replied"]:
        t = Table(title="replies")
        for col in ("who", "label", "quote"):
            t.add_column(col, overflow="fold")
        for r in rep["replied"]:
            t.add_row(r["name"] or r["contact_id"], r["label"] or "", r["quote"] or "")
        console.print(t)
    console.print("[bold]What to change[/bold]")
    for ch in rep["what_to_change"]:
        console.print(f"  - {ch['change']}\n    because {ch['because']}")


@outreach_app.command("list")
def outreach_list(rep: str | None = typer.Option(None, "--rep")) -> None:
    """Loops on disk, newest first."""
    from ara.outreach.store import list_docs
    t = Table(title="outreach loops")
    for col in ("id", "account", "rep", "mode", "created", "counts"):
        t.add_column(col)
    for d in list_docs(rep=rep):
        t.add_row(d["outreach_id"], d["domain"], d["rep"], d["mode"], (d.get("created_at") or "")[:16], json.dumps(d.get("counts")))
    console.print(t)


@outreach_app.command("status")
def outreach_status() -> None:
    """What the HeyReach guard would do right now, and whether the key works."""
    from ara.adapters.heyreach import HeyReachClient, status
    st = status()
    if st["configured"]:
        st["api"] = HeyReachClient().status()
    typer.echo(json.dumps(st, indent=1))
