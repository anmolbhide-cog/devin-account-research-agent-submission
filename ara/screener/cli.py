"""`ara screen` commands: list signals, estimate, run (synchronously), show and list runs."""
from __future__ import annotations

import json
import logging

import typer
from rich.console import Console
from rich.table import Table

__all__ = ["screen_app"]

screen_app = typer.Typer(help="Signal screener: rank companies by the five backtested signals in a time window")
console = Console()

SIGNALS_OPT = typer.Option("", "--signals", help="comma-separated signal keys (blank = all five)")


def _params(signals: str, window: str, universe: str, match: str, rep: str | None, limit: int | None, max_credits: float):
    from ara.screener import catalog
    from ara.screener.runs import RunParams
    keys = [s.strip() for s in signals.split(",") if s.strip()] or list(catalog.SIGNAL_KEYS)
    return RunParams(signals=keys, window=window, universe=universe, match=match, rep=rep, limit=limit,
                     max_credits=max_credits).validate()


@screen_app.command("signals")
def screen_signals(as_json: bool = typer.Option(False, "--json")) -> None:
    from ara.screener.catalog import signals_payload
    rows = signals_payload()
    if as_json:
        console.print_json(json.dumps(rows))
        return
    t = Table(title="Screener signals (context/signals/HIERARCHY.md)")
    for col in ("key", "label", "strength", "lift", "customers", "lookalikes", "lead days", "cr/company 90d"):
        t.add_column(col)
    for r in rows:
        t.add_row(r["key"], r["label"], r["strength"], str(r["lift"]), f"{r['customers_seen']}/{r['customers_total']}",
                  str(r["lookalikes_seen"]), str(r["lead_days"]), f"{r['credits_per_company']:g}")
    console.print(t)


@screen_app.command("estimate")
def screen_estimate(signals: str = SIGNALS_OPT, window: str = typer.Option("90d"), universe: str = typer.Option("fortune1000"),
                    match: str = typer.Option("any"), rep: str | None = typer.Option(None), limit: int | None = typer.Option(None)) -> None:
    from ara.screener.runs import estimate
    console.print_json(json.dumps(estimate(_params(signals, window, universe, match, rep, limit, 0))))


@screen_app.command("run")
def screen_run(signals: str = SIGNALS_OPT, window: str = typer.Option("90d"), universe: str = typer.Option("fortune1000"),
               match: str = typer.Option("any"), rep: str | None = typer.Option(None), limit: int | None = typer.Option(None),
               max_credits: float = typer.Option(300.0, "--max-credits"), top: int = typer.Option(20, help="rows to print"),
               verbose: bool = typer.Option(False, "-v")) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    from ara.screener.runs import estimate, execute, new_run_doc, save_run
    p = _params(signals, window, universe, match, rep, limit, max_credits)
    est = estimate(p)
    console.print(f"estimate: {est['companies']} companies, ~{est['credits_estimate']} credits, {est['cached_share']:.0%} cached; cap {max_credits}")
    doc = new_run_doc(p)
    save_run(doc)
    doc = execute(doc, say=lambda m: console.print(m))
    _print(doc, top)


@screen_app.command("show")
def screen_show(run_id: str, top: int = typer.Option(20)) -> None:
    from ara.screener.runs import get_run
    doc = get_run(run_id)
    if not doc:
        raise typer.BadParameter(f"no run {run_id}")
    _print(doc, top)


@screen_app.command("list")
def screen_list(rep: str | None = typer.Option(None)) -> None:
    from ara.screener.runs import list_runs
    t = Table(title="Screener runs")
    for col in ("run", "status", "window", "universe", "signals", "matched", "credits", "finished"):
        t.add_column(col)
    for r in list_runs(rep=rep):
        p = r["params"] or {}
        t.add_row(r["run_id"], r["status"], p.get("window", ""), p.get("universe", ""), str(len(p.get("signals") or [])),
                  str(r["counts"]["matched"]), str(r["credits_used"]), str(r["finished_at"] or ""))
    console.print(t)


def _print(doc: dict, top: int) -> None:
    t = Table(title=f"{doc['run_id']} {doc['status']}: {len(doc.get('results') or [])} companies matched, "
                    f"{doc.get('credits_used')} credits, window {doc.get('window_start')} to {doc.get('window_end')}")
    for col in ("score", "rank", "company", "signals", "why"):
        t.add_column(col)
    for r in (doc.get("results") or [])[:top]:
        why = "; ".join(f"{m['label']} x{m['count']}" for m in r["matched"])
        first = next((h["text"] for m in r["matched"] for h in m["hits"]), "")
        t.add_row(str(r["score"]), str(r["fortune_rank"] or "-"), f"{r['name']} ({r['domain']})", why, first[:90])
    console.print(t)
    if doc.get("error"):
        console.print(f"[red]error:[/red] {doc['error']}")
    for n in doc.get("notes") or []:
        console.print(f"note: {n}")
