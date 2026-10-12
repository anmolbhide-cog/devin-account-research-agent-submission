"""`ara watch` commands: refresh the efficiency pressure watchlist and list it."""
from __future__ import annotations

import json
import logging

import typer
from rich.console import Console
from rich.table import Table

__all__ = ["watch_app"]

watch_app = typer.Typer(help="Efficiency pressure watcher over the Fortune 1000 (context/watchlist/)")
console = Console()


@watch_app.command("refresh")
def watch_refresh(limit: int | None = typer.Option(None, "--limit", help="only the top N companies of the Fortune list"),
                  dry_run: bool = typer.Option(False, "--dry-run", help="print planned calls and estimated credits; spend nothing"),
                  top_k: int = typer.Option(100, help="companies that get stage 2 (enrich, news, filings)"),
                  verbose: bool = typer.Option(False, "-v")) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    from ara.watcher.pipeline import plan_refresh, refresh
    if dry_run:
        plan = plan_refresh(limit=limit, top_k=top_k)
        t = Table(title=f"Planned calls: {plan['companies']} companies, stage 2 on {plan['stage2_companies']}")
        for col in ("stage", "endpoint", "calls", "unit", "est credits"):
            t.add_column(col)
        for c in plan["calls"]:
            t.add_row(str(c["stage"]), c["endpoint"], str(c["calls"]), c["unit"], f"{c['est_credits']:g}")
        console.print(t)
        console.print(f"Estimated Crustdata credits: [bold]{plan['est_credits']:g}[/bold] "
                      f"({plan['est_credits_per_company']:g}/company); budget cap {plan['credit_budget']:g}. Nothing was spent.")
        return
    doc = refresh(limit=limit, top_k=top_k, progress=lambda m: console.print(m))
    run = doc.get("run") or {}
    console.print(f"credits used: [bold]{doc['credits_used']}[/bold] ({run.get('credits_per_company')}/company); "
                  f"tiers {run.get('tiers')}; wrote context/watchlist/latest.json")


@watch_app.command("list")
def watch_list(limit: int = typer.Option(25, "--limit"), tier: str | None = typer.Option(None, help="hot | warm | watch"),
               as_json: bool = typer.Option(False, "--json")) -> None:
    from ara.watcher.store import watchlist_payload
    payload = watchlist_payload(limit=limit, tier=tier)
    if as_json:
        console.print_json(json.dumps(payload, default=str))
        return
    if not payload["refreshed_at"]:
        console.print("No watchlist yet. Run `ara watch refresh --dry-run`, then `ara watch refresh --limit 10`.")
        return
    t = Table(title=f"Efficiency pressure watchlist (refreshed {payload['refreshed_at']}, {payload['credits_used']} credits)")
    for col in ("score", "tier", "rank", "company", "headcount 180d", "eng 180d", "evidence", "why now"):
        t.add_column(col)
    for c in payload["companies"]:
        hc = c["headcount"]
        fmt = lambda v: "-" if v is None else f"{v:+.1f}%"
        t.add_row(str(c["score"]), c["tier"], str(c["fortune_rank"]), f"{c['name']} ({c['domain']})", fmt(hc["d180_pct"]),
                  fmt(hc["eng_d180_pct"]), str(sum(1 for e in c["evidence"] if e["kind"] != "headcount")), c["why_now"] or "")
    console.print(t)
