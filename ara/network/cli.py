"""`ara network ...`: the rep relationship map from the command line. Registered by ara/cli.py (one line).

  ara network import <rep> <csv>                       parse LinkedIn's Connections.csv, replace the rep's map
  ara network enrich <rep> [--limit 100] [--for-account ford.com] [--second-degree]
  ara network ask <rep> "<question>"
  ara network paths <rep> <domain> [--contacts file]   warm paths into the account from the rep's network
  ara network stats <rep>
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import typer
from rich import print as rprint
from rich.console import Console
from rich.table import Table

network_app = typer.Typer(help="Rep relationship map: LinkedIn connections export -> warm paths. Enrich costs 1 Crustdata credit per matched profile.")
console = Console()

__all__ = ["network_app"]


def _log(verbose: bool) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")


@network_app.command("import")
def network_import(rep: str, csv: Path = typer.Argument(..., exists=True, readable=True, help="LinkedIn Connections.csv"),
                   owner: Optional[str] = typer.Option(None, help="display name of the rep")) -> None:
    """Parse the export and replace the rep's map (enrichment already paid for is carried over by id)."""
    from ara.network.connections import import_csv
    m = import_csv(rep, csv, owner=owner)
    first = sum(1 for c in m.connections if c.degree == 1)
    rprint(f"[green]imported[/green] {first} connections for {rep} from {csv.name} -> context/reps/{rep}/network.json "
           f"(enriched {m.enrich.done}/{m.enrich.total})")


@network_app.command("enrich")
def network_enrich(rep: str, limit: Optional[int] = typer.Option(None, help="rows per round (25 per Crustdata call); default 100, or with --for-account only the people at that account"),
                   for_account: Optional[str] = typer.Option(None, "--for-account", help="domain: enrich people at this account, Devin customers, partners and its vendor clusters first"),
                   second_degree: bool = typer.Option(False, "--second-degree", help="also search the account for champion-fit people reachable via the rep's connections there (0.03 cr/profile)"),
                   verbose: bool = typer.Option(False, "-v")) -> None:
    """Crustdata person enrich: 1 credit per MATCHED profile, not_found rows are free. Use --for-account to spend
    a few credits on one account instead of enriching the whole export."""
    _log(verbose)
    from ara.adapters.crustdata import get_crustdata
    from ara.network.connections import load_network, save_network
    from ara.network.enrich import enrich_next
    from ara.network.routes import account_context, priority_keys
    m = load_network(rep)
    if not m.connections:
        raise typer.BadParameter(f"no network imported for {rep}; run `ara network import` first")
    prio = None
    acct = None
    if for_account:
        from ara.network.connections import company_key, current_company
        acct, _, existing, _ = account_context(for_account)
        prio = priority_keys(acct, existing)
        rprint(f"priority: {len(prio)} company keys ({', '.join(prio[:6])}...)")
        if limit is None:
            own = {company_key(k) for k in [acct.name or "", acct.domain.split(".")[0], *acct.aliases]} - {""}
            limit = sum(1 for c in m.connections if c.degree == 1 and c.enriched is None and company_key(current_company(c)) in own)
            if not limit:
                rprint(f"no un-enriched connections at {acct.name}; pass --limit to enrich beyond the account")
                return
            rprint(f"enriching the {limit} connections at {acct.name} only (pass --limit to go beyond)")
    out = enrich_next(m, n=limit or 100, prioritize=prio)
    if second_degree and acct is not None:
        from ara.network.enrich import second_degree as sd
        res = sd(m, m.icp, acct)
        rprint(f"second degree: {len(res['added'])} added via {len(res['seeds'])} connections at {acct.name} ({res['credits']:.2f} cr)")
    save_network(m)
    rprint(f"enriched {len(out['updated'])} rows, {out['credits']:.1f} credits this round (map total {m.enrich.credits:.1f}); "
           f"{out['done']}/{out['total']} done{' [yellow]throttled[/yellow]' if out['throttled'] else ''}; "
           f"ledger {get_crustdata().ledger.crustdata_credits:.1f} cr")


@network_app.command("ask")
def network_ask(rep: str, question: str, icp: Optional[str] = typer.Option(None, help="ICP wording (saved on the map)"),
                verbose: bool = typer.Option(False, "-v")) -> None:
    """Ask the model about the roster: ids back, one short answer."""
    _log(verbose)
    from ara.network.ask import ask_network
    from ara.network.connections import current_company, current_title, load_network, save_network
    m = load_network(rep)
    if not m.connections:
        raise typer.BadParameter(f"no network imported for {rep}")
    if icp:
        m.icp = icp
        save_network(m)
    out = ask_network(m, question, icp)
    rprint(f"[bold]{out['answer']}[/bold]")
    by = {c.id: c for c in m.connections}
    t = Table("id", "name", "title", "company", "degree")
    for cid in out["ids"][:40]:
        c = by[cid]
        t.add_row(c.id, c.name, current_title(c) or "", current_company(c) or "", str(c.degree))
    console.print(t)
    if len(out["ids"]) > 40:
        rprint(f"... {len(out['ids']) - 40} more")


@network_app.command("paths")
def network_paths(rep: str, domain: str,
                  contacts: Optional[Path] = typer.Option(None, help="contacts JSON (default: the store's latest run, else samples/<domain>/contacts.json)"),
                  research: bool = typer.Option(False, help="no contacts anywhere: resolve + map_buying_center(watch) (spends credits)"),
                  verbose: bool = typer.Option(False, "-v")) -> None:
    """Warm paths into the account from the rep's network, merged with the account's stored warm paths."""
    _log(verbose)
    import json

    from ara.network.connections import load_network
    from ara.network.paths import network_warm_paths
    from ara.network.routes import account_context
    from ara.researchers.warm_paths import _merge_paths
    from ara.schemas import Contact, now_iso, stable_id
    acct, cs, existing, run_id = account_context(domain)
    if contacts:
        cs = [Contact(**c) for c in json.loads(contacts.read_text())]
    if not cs and research:
        from ara.facts.store import get_store
        from ara.researchers.org import map_buying_center
        from ara.resolver import resolve
        from ara.schemas import RunSummary
        acct = resolve(domain)
        run_id = stable_id("network-paths", domain, now_iso())
        get_store().put_run(RunSummary(run_id=run_id, account_domain=acct.domain, mode="watch", started_at=now_iso(), stage="org"))
        cs = map_buying_center(acct, run_id, "watch")
    m = load_network(rep)
    if not m.connections:
        raise typer.BadParameter(f"no network imported for {rep}")
    paths, edges = network_warm_paths(acct, cs, rep, run_id, existing_paths=existing, network=m)
    by = {c.id: c for c in cs}
    t = Table("score", "type", "via", "target", "route", title=f"Warm paths into {acct.name or acct.domain} for {rep}")
    for p in _merge_paths(existing + paths)[:30]:
        tgt = by.get(p.target_contact_id or "")
        own = p.type in {"first_degree", "connection_alumni", "connection_bridge", "second_degree"}
        t.add_row(f"{p.score:.2f}", f"[cyan]{p.type}[/cyan]" if own else p.type, p.via[:48], (tgt.name if tgt else "")[:28], p.route[:110])
    console.print(t)
    rprint(f"{len(paths)} network paths, {len(edges)} edges; {len(existing)} stored paths (run {run_id or 'samples'}), {len(cs)} contacts")


@network_app.command("stats")
def network_stats(rep: str) -> None:
    """Counts per view, enrichment progress and the biggest clusters."""
    from ara.network.connections import load_network
    from ara.network.layout import assign_groups, view_counts
    m = load_network(rep)
    first = [c for c in m.connections if c.degree == 1]
    rprint(f"[bold]{rep}[/bold]: {len(first)} connections, {len(m.connections) - len(first)} 2nd degree; file {m.file or '-'} uploaded {m.uploaded_at or '-'}")
    rprint(f"enriched {m.enrich.done}/{m.enrich.total} ({m.enrich.credits:.1f} credits); views {view_counts(m.connections)}")
    t = Table("company", "people")
    for k, g in sorted(assign_groups(first, "companies").items(), key=lambda kv: -len(kv[1]["ids"]))[:15]:
        t.add_row(g["label"], str(len(g["ids"])))
    console.print(t)
