"""`ara track` commands: add / remove / list tracked companies, check one or all, show updates."""
from __future__ import annotations

import json
import logging

import typer
from rich.console import Console
from rich.table import Table

__all__ = ["track_app"]

track_app = typer.Typer(help="Track companies and get relevant signal updates (context/tracker/)")
console = Console()


def _log(verbose: bool) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)


@track_app.command("add")
def track_add(domain: str, rep: str = typer.Option(..., "--rep"), name: str | None = typer.Option(None)) -> None:
    from ara.tracker.updates import track_company
    row = track_company(rep, domain, name)
    console.print(f"tracking {row['name']} ({row['domain']}) for {rep}; crustdata id {row.get('crustdata_company_id')}")


@track_app.command("remove")
def track_remove(domain: str, rep: str = typer.Option(..., "--rep")) -> None:
    from ara.tracker.store import remove_tracked
    console.print("removed" if remove_tracked(rep, domain) else "was not tracked")


@track_app.command("list")
def track_list(rep: str = typer.Option(..., "--rep")) -> None:
    from ara.tracker.updates import companies_payload
    t = Table(title=f"Tracked by {rep}")
    for col in ("company", "tracked", "last checked", "new", "top update"):
        t.add_column(col)
    for c in companies_payload(rep):
        top = c["top_update"]
        t.add_row(f"{c['name']} ({c['domain']})", str(c["tracked_at"])[:10], str(c["last_checked"] or "-")[:16], str(c["new_updates"]),
                  f"{top['date']} {top['title']}" if top else "-")
    console.print(t)


@track_app.command("check")
def track_check(domain: str, rep: str = typer.Option(..., "--rep"), window: str = typer.Option("30d"),
                as_json: bool = typer.Option(False, "--json"), verbose: bool = typer.Option(False, "-v")) -> None:
    _log(verbose)
    from ara.tracker.updates import check_company, updates_payload
    doc = updates_payload(check_company(rep, domain, window=window))
    if as_json:
        console.print_json(json.dumps(doc, default=str))
        return
    _print(doc)


@track_app.command("show")
def track_show(domain: str, rep: str = typer.Option(..., "--rep")) -> None:
    from ara.tracker.store import load_check
    from ara.tracker.updates import updates_payload
    doc = load_check(rep, domain)
    if not doc:
        raise typer.BadParameter(f"no check yet; run `ara track check {domain} --rep {rep}`")
    _print(updates_payload(doc))


@track_app.command("check-all")
def track_check_all(window: str = typer.Option("30d"), rep: str | None = typer.Option(None, "--rep"),
                    verbose: bool = typer.Option(False, "-v")) -> None:
    _log(verbose)
    from ara.tracker.updates import check_all
    s = check_all(window=window, reps=[rep] if rep else None, say=lambda m: console.print(m))
    console.print(f"checked {s['checked']}, failed {s['failed']}, {s['credits']} credits")


def _print(doc: dict) -> None:
    t = Table(title=f"{doc['name']} ({doc['domain']}): {len(doc['updates'])} updates, window {doc['window']}, "
                    f"checked {doc['checked_at']}, rules {doc['rules_version']}, {doc.get('credits_used')} credits")
    for col in ("score", "new", "date", "signal", "update", "quote"):
        t.add_column(col)
    for u in doc["updates"]:
        t.add_row(str(u["relevance"]["score"]), "yes" if u["new"] else "", str(u["date"] or ""), u["label"], u["title"],
                  (u["source"].get("quote") or "")[:80])
    console.print(t)
    if doc["suppressed"]:
        s = Table(title="Suppressed")
        s.add_column("update")
        s.add_column("reason")
        for x in doc["suppressed"]:
            s.add_row(str(x["title"])[:80], x["reason"])
        console.print(s)
