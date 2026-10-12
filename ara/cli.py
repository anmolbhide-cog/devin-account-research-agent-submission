"""Command line surface. Each module runs independently, and `research` runs the full loop."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

import typer
from rich import print as rprint
from rich.console import Console
from rich.table import Table

from ara.config import settings
from ara.facts.store import get_store
from ara.schemas import Account, RunSummary, now_iso, stable_id

app = typer.Typer(help="ARA: account research agent for Devin. Evidence first, messaging last.", no_args_is_help=True)
feedback_app = typer.Typer(help="Rep feedback and learned rules")
voice_app = typer.Typer(help="Rep voice profiles, adapters and evals")
corpus_app = typer.Typer(help="Cross-rep corpus of what converted (redacted)")
customers_app = typer.Typer(help="Closed-won customers: the iterative loop (customers.yaml -> dossier -> archetypes)")
app.add_typer(feedback_app, name="feedback")
app.add_typer(voice_app, name="voice")
app.add_typer(corpus_app, name="corpus")
app.add_typer(customers_app, name="customers")
console = Console()


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")


def _resolve(domain: str) -> Account:
    from ara.resolver import resolve
    return resolve(domain)


def _tmp_run(domain: str, mode: str, stage: str) -> str:
    run_id = stable_id(domain, stage, now_iso())
    get_store().put_run(RunSummary(run_id=run_id, account_domain=domain, mode=mode, started_at=now_iso(), stage=stage))
    return run_id


@app.command()
def research(domain: str, mode: str = typer.Option("full", help="full | watch | digest | ae"),
             rep: Optional[str] = typer.Option(None, help="rep id whose voice and rules to use"),
             contacts: int = typer.Option(5, help="max contacts to draft for"),
             verbose: bool = typer.Option(False, "-v")) -> None:
    """Run the whole loop for one account and write out/<domain>/<run_id>/."""
    _setup_logging(verbose)
    from ara.graph import run_account
    run_id = run_account(domain, mode=mode, rep_id=rep, max_contacts=contacts)
    run = get_store().get_run(run_id)
    from ara.outputs import run_dir
    rprint(f"[bold]{run.stage}[/bold] run {run_id} for {run.account_domain} in mode {mode}")
    rprint(f"counts: {run.counts}")
    rprint(f"cost: {run.cost.model_dump()}")
    if run.errors:
        rprint("[red]errors:[/red]")
        for e in run.errors:
            rprint(f"  - {e}")
    rprint(f"output: {run_dir(run.account_domain, run_id)}")


@app.command()
def company(domain: str, mode: str = "full", verbose: bool = typer.Option(False, "-v")) -> None:
    """Module 1: company research only."""
    _setup_logging(verbose)
    from ara.researchers.company import research_company
    acct = _resolve(domain)
    run_id = _tmp_run(acct.domain, mode, "company")
    facts = research_company(acct, run_id, mode)
    t = Table(title=f"{acct.name} facts ({len(facts)})")
    for col in ("field", "value", "conf", "agreement", "as of", "sources"):
        t.add_column(col)
    for f in facts:
        v = json.dumps(f.value) if isinstance(f.value, (list, dict)) else str(f.value)
        t.add_row(f.field, v[:70], f"{f.confidence:.2f}", f.agreement, f.as_of or "", ", ".join(sorted({e.source for e in f.evidence}))[:40])
    console.print(t)


@app.command("company-refresh")
def company_refresh(domain: str, run_id: Optional[str] = typer.Option(None, help="run to update; default: the run named in samples/<domain>/summary.json, else the latest finished run"),
                    mode: str = "full", verbose: bool = typer.Option(False, "-v")) -> None:
    """Rebuild the company facts (the company card: HQ, industry, who they sell to, money, headcount over time) inside an
    existing run, keeping every fact the other stages wrote (Sumble, contacts). Crustdata and EDGAR replay from the cache,
    so a refresh normally costs 0 credits; the model rewrites only the lines it writes (sells to, HQ review, one-liner)."""
    _setup_logging(verbose)
    from ara.adapters.crustdata import get_crustdata
    from ara.llm import get_llm
    from ara.researchers.company import research_company
    store = get_store()
    domain = domain.strip().lower()
    rid = run_id
    summary = settings.root / "samples" / domain / "summary.json"
    if not rid and summary.is_file():
        rid = (json.loads(summary.read_text()).get("run") or {}).get("run_id")
    if not rid or store.get_run(rid) is None:
        done = [r for r in store.list_runs(domain) if r.stage == "done"]
        rid = done[0].run_id if done else store.latest_run_id(domain)
    if not rid:
        raise typer.BadParameter(f"no run for {domain}")
    acct = store.get_account(domain) or _resolve(domain)
    if acct.is_public and not acct.cik:  # the account was resolved before the ticker-file lookup learned joined names
        from ara.adapters import edgar
        hit = edgar.lookup(acct.domain) or (edgar.lookup(acct.name) if acct.name else None)
        if hit:
            acct.cik, acct.ticker = hit["cik"], hit.get("ticker") or acct.ticker
            store.put_account(acct)
            rprint(f"resolved SEC filer for {domain}: {hit['title']} ({hit.get('ticker')}, CIK {hit['cik']})")
    cd, llm = get_crustdata(), get_llm()
    credits0, usd0 = cd.ledger.crustdata_credits, llm.ledger.anthropic_usd
    new = research_company(acct, rid, mode, persist=False)
    keep = {f.id: f for f in store.facts(rid)}
    keep.update({f.id: f for f in new})
    store.put_facts(rid, list(keep.values()))
    card_fields = [f.field for f in new if f.field.startswith(("company.hq", "company.industry", "company.sells_to", "company.revenue",
                                                              "company.net_income", "company.fiscal_year_end", "company.headcount"))]
    rprint(f"[bold]{domain}[/bold] run {rid}: {len(new)} company facts rebuilt ({len(keep)} facts in the run); card facts: {', '.join(sorted(card_fields))}")
    rprint(f"cost: crustdata credits {cd.ledger.crustdata_credits - credits0:.1f} (cache hits {cd.ledger.cache_hits}), anthropic ${llm.ledger.anthropic_usd - usd0:.3f}")


@app.command()
def contacts(domain: str, mode: str = "full", verbose: bool = typer.Option(False, "-v")) -> None:
    """Module 2: decision-maker hierarchy."""
    _setup_logging(verbose)
    from ara.researchers.org import map_buying_center
    acct = _resolve(domain)
    run_id = _tmp_run(acct.domain, mode, "org")
    cs = map_buying_center(acct, run_id, mode)
    t = Table(title=f"{acct.name} buying map ({len(cs)})")
    for col in ("name", "title", "role", "fit", "rank", "started", "manager (inferred)"):
        t.add_column(col)
    names = {c.id: c.name for c in cs}
    for c in sorted(cs, key=lambda x: (not x.is_anchor, -x.rank_score)):
        t.add_row(("* " if c.is_anchor else "  ") + c.name, (c.title or "")[:50], c.buying_role, f"{c.persona_fit:.2f}", f"{c.rank_score:.2f}",
                  (c.start_date or "")[:10], f"{names.get(c.manager_id, '')} ({c.manager_confidence:.2f})" if c.manager_id else "")
    console.print(t)


@app.command("contacts-background")
def contacts_background(domain: Optional[str] = typer.Argument(None, help="account domain; default: every samples/<domain>"),
                        run_id: Optional[str] = typer.Option(None, help="run to update; default: the run named in samples/<domain>/summary.json, else latest"),
                        force: bool = typer.Option(False, help="refetch even when a background is already filled"),
                        export: bool = typer.Option(True, "--export/--no-export", help="rewrite samples/<domain>/contacts.json and web/public/data"),
                        verbose: bool = typer.Option(False, "-v")) -> None:
    """Fill the career background (roles, schools, photo) behind every contact of a run. 0.03 credits per contact;
    reruns are free (cache). Then re-exports the static console data."""
    _setup_logging(verbose)
    from ara.adapters.crustdata import get_crustdata
    from ara.export_static import SAMPLES_DIR, export_static
    from ara.researchers.org import backfill_background
    store = get_store()
    cd = get_crustdata()
    targets: list[tuple[str, str]] = []
    if domain:
        acct = _resolve(domain)
        rid = run_id or store.latest_run_id(acct.domain)
        if not rid:
            raise typer.BadParameter(f"no runs for {acct.domain}")
        targets.append((acct.domain, rid))
    else:
        for summary in sorted(SAMPLES_DIR.glob("*/summary.json")):
            data = json.loads(summary.read_text(encoding="utf-8"))
            rid = (data.get("run") or {}).get("run_id")
            dom = (data.get("account") or {}).get("domain") or summary.parent.name
            if rid:
                targets.append((dom, rid))
    before = cd.ledger.crustdata_credits
    for dom, rid in targets:
        acct = store.get_account(dom) or _resolve(dom)
        contacts = store.contacts(rid)
        n = backfill_background(cd, acct, contacts, force=force)
        store.put_contacts(rid, contacts)
        filled = sum(1 for c in contacts if c.background.filled)
        rprint(f"{dom} run {rid}: {n} fetched, {filled}/{len(contacts)} contacts with a background")
        sample = SAMPLES_DIR / dom / "contacts.json"
        if export and sample.exists():
            sample.write_text(json.dumps([c.model_dump() for c in contacts], indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    rprint(f"crustdata credits this call: {cd.ledger.crustdata_credits - before:.2f}")
    if export and targets:
        r = export_static()
        rprint(f"static export rewritten: {r['out_dir']} ({r['manifest']['files']} files)")


class _SignalsGroup(typer.core.TyperGroup):
    """`ara signals <domain>` keeps working: a first token that is not a subcommand is a domain for `find`."""

    def resolve_command(self, ctx, args):  # type: ignore[override]
        if args and not args[0].startswith("-") and args[0] not in self.list_commands(ctx):
            args = ["find", *args]
        return super().resolve_command(ctx, args)


signals_app = typer.Typer(cls=_SignalsGroup, no_args_is_help=True,
                          help="Signals: `ara signals <domain>` finds intent signals; `ara signals patterns` learns deal patterns offline.")
app.add_typer(signals_app, name="signals")


@signals_app.command("find")
def signals(domain: str, mode: str = "full", verbose: bool = typer.Option(False, "-v")) -> None:
    """Module 3: intent signals with verified quotes (`ara signals <domain>`)."""
    _setup_logging(verbose)
    from ara.researchers.signals import find_signals
    acct = _resolve(domain)
    run_id = _tmp_run(acct.domain, mode, "signals")
    sigs = find_signals(acct, [], run_id, mode)
    if not sigs:
        rprint("[yellow]No current signal found.[/yellow]")
        return
    for s in sigs:
        rprint(f"[bold]{s.cls}[/bold] strength {s.strength}/5 conf {s.confidence:.2f} verified={s.quote_verified}\n  {s.claim}\n  > {s.quote[:200]}\n  {s.url}\n")


@signals_app.command("patterns")
def signals_patterns(window: int = typer.Option(180, help="days before the conversion proxy"),
                     gap: int = typer.Option(90, help="days allowed between the two events of an ordered pattern"),
                     min_support: int = typer.Option(3, help="fewest customers a pattern must show up at")) -> None:
    """Which combinations of signals, in which order, preceded Devin deals. Offline, from the customer and control
    dossiers; writes context/signals/PATTERNS.md and patterns.json."""
    from ara.signals.patterns import SIGNALS_DIR, run
    doc = run(window_days=window, gap_days=gap, min_support=min_support)
    t = Table(title=f"deal patterns ({doc['universe']['customers']} customers vs {doc['universe']['controls']} controls)")
    for col in ("#", "pattern", "customers", "controls", "precision", "recall", "p", "lead", "label"):
        t.add_column(col)
    for r in doc["patterns"][:15]:
        t.add_row(str(r["rank"]), r["name"], f"{r['customers_with']}/{r['customers']}", f"{r['controls_with']}/{r['controls']}",
                  f"{round(100 * r['precision'])}%", f"{round(100 * r['recall'])}%", f"{r['fisher_p']:.3f}", str(r["median_lead_days"] or "-"), r["label"])
    console.print(t)
    rprint(f"written to {SIGNALS_DIR / 'PATTERNS.md'} and patterns.json")


@signals_app.command("controls")
def signals_controls(max_credits: float = typer.Option(60.0, help="stop starting new control dossiers past this spend"),
                     only: Optional[str] = typer.Option(None, help="comma-separated customer slugs"),
                     force: bool = typer.Option(False), verbose: bool = typer.Option(False, "-v")) -> None:
    """Pick and build industry-and-size lookalike dossiers (context/signals/controls/) for the pattern analysis. Spends credits."""
    _setup_logging(verbose)
    import sys
    from ara.signals import controls as C
    sys.argv = ["controls", "--max-credits", str(max_credits)] + (["--only", only] if only else []) + (["--force"] if force else [])
    C.main()


@signals_app.command("screen")
def signals_screen(pattern_id: str, universe: str = typer.Option("watchlist", help="watchlist | fortune1000 | domains"),
                   limit: int = typer.Option(25), domains: Optional[str] = typer.Option(None, help="comma-separated, with universe=domains"),
                   max_credits: float = typer.Option(40.0), verbose: bool = typer.Option(False, "-v")) -> None:
    """Run one deal pattern over a universe now and print the companies that show it. Spends credits."""
    _setup_logging(verbose)
    from ara.signals.pattern_screen import ScreenParams, execute, new_doc
    params = ScreenParams(pattern_id=pattern_id, universe=universe, limit=limit, max_credits=max_credits,
                          domains=[d.strip() for d in (domains or "").split(",") if d.strip()])
    doc = execute(new_doc(params), say=rprint)
    for r in doc["results"]:
        rprint(f"[bold]{r['name']}[/bold] ({r['domain']}) matched on {r['matched_on']}")
        for e in r["events"]:
            rprint(f"  {e['date']} {e['label']}: {e['title']} {e.get('url') or ''}")
    rprint(f"{doc['status']}: {len(doc['results'])} of {doc['companies']} matched, {doc['credits_used']} credits")


@app.command()
def profiles(domain: str, run_id: Optional[str] = typer.Option(None, help="defaults to the latest run for the domain"),
             samples: bool = typer.Option(False, help="also refresh samples/<domain>/*.json from the run (only when it is the sample's own run)"),
             verbose: bool = typer.Option(False, "-v")) -> None:
    """Backfill photos, headline, summary and followers on a run's contacts (person_enrich, 1 credit each) and attach the
    reaction type, comment text and engager photo to its relationship edges from the cached live posts."""
    _setup_logging(verbose)
    import shutil
    from ara.adapters.crustdata import get_crustdata
    from ara.outputs import write_outputs
    from ara.researchers.profiles import annotate_edges, enrich_contact_profiles
    from ara.researchers.warm_paths import ENGAGE_ANCHORS, ENGAGE_FIELDS, ENGAGE_POSTS
    store = get_store()
    rid = run_id
    summary = settings.root / "samples" / domain / "summary.json"
    if not rid and summary.is_file():
        rid = (json.loads(summary.read_text()).get("run") or {}).get("run_id")  # the committed sample run, not a later probe
    if not rid:
        done = [r for r in store.list_runs(domain) if r.stage == "done"]
        rid = done[0].run_id if done else store.latest_run_id(domain)
    if not rid:
        raise typer.BadParameter(f"no run for {domain}")
    cd = get_crustdata()
    before = cd.ledger.crustdata_credits
    contacts = store.contacts(rid)
    n = enrich_contact_profiles(cd, contacts)
    store.put_contacts(rid, contacts)
    anchors = sorted([c for c in contacts if c.is_anchor], key=lambda c: c.rank_score, reverse=True)
    edges = store.relationships(rid)
    m = annotate_edges(cd, anchors, edges, ENGAGE_POSTS, ENGAGE_FIELDS, 60, 30, ENGAGE_ANCHORS)
    store.put_relationships(rid, domain, edges)
    out = write_outputs(domain, rid)
    sample_rid = (json.loads(summary.read_text()).get("run") or {}).get("run_id") if summary.is_file() else None
    if samples and sample_rid and sample_rid != rid:
        rprint(f"[yellow]not refreshing samples/{domain}: run {rid} is not the committed sample run {sample_rid}[/yellow]")
    elif samples:
        dst = settings.root / "samples" / domain
        for name in ("contacts.json", "relationships.json", "warm_paths.json", "summary.json"):
            shutil.copy(out / name, dst / name)
    with_photo = sum(1 for c in contacts if c.photo_url)
    rprint(f"[bold]{domain}[/bold] run {rid}: {n} profiles enriched ({with_photo}/{len(contacts)} with a photo), "
           f"{m} edges annotated; crustdata credits {cd.ledger.crustdata_credits - before:.1f}; wrote {out}")


@app.command("buying-graph")
def buying_graph(domain: str,
                 run_id: Optional[str] = typer.Option(None, help="default: the committed sample run in samples/<domain>/summary.json"),
                 cap: float = typer.Option(200.0, help="Crustdata credit cap for this account; stops before spending past it"),
                 live_posts: int = typer.Option(10, help="max mapped-buyer posts to fetch live with reactors and comments"),
                 estimate_only: bool = typer.Option(False, "--estimate", help="print the estimate and stop"),
                 export: bool = typer.Option(True, "--export/--no-export", help="rewrite samples/<domain>/*.json and web/public/data"),
                 verbose: bool = typer.Option(False, "-v")) -> None:
    """Everything the buying-map graph draws, from Crustdata: career background and photo for every contact
    (person_search by id, 0.03 cr each), colleague-to-colleague engagement (indexed post search 0.5 cr/post, plus live
    reactors/comments on the buyers' own posts), profile ties (same school, worked together), then tie strength and
    reciprocity (ara.researchers.ties) and the colleague warm routes. Estimates first and refuses to exceed --cap."""
    _setup_logging(verbose)
    from ara.adapters.crustdata import get_crustdata
    from ara.export_static import export_static
    from ara.researchers.colleagues import estimate_colleague_cost, fetch_colleague_edges, merge_edges, profile_edges
    from ara.researchers.org import backfill_background
    from ara.researchers.ties import apply_ties, is_strong_tie
    from ara.researchers.warm_paths import colleague_routes, rank_paths
    store = get_store()
    summary = settings.root / "samples" / domain / "summary.json"
    rid = run_id or ((json.loads(summary.read_text()).get("run") or {}).get("run_id") if summary.is_file() else None) or store.latest_run_id(domain)
    if not rid:
        raise typer.BadParameter(f"no run for {domain}")
    acct = store.get_account(domain) or _resolve(domain)
    cd = get_crustdata()
    start = cd.ledger.crustdata_credits
    contacts = store.contacts(rid)
    need_bg = [c for c in contacts if c.id.isdigit() and not c.background.filled]
    est = estimate_colleague_cost(cd, acct, contacts, live_posts)
    est_bg = 0.03 * len(need_bg)
    total = est_bg + est["total"]
    rprint(f"[bold]{domain}[/bold] run {rid}: estimate {total:.1f} credits (background {est_bg:.1f} for {len(need_bg)} contacts, "
           f"indexed post search {est['search']:.1f}, live posts {est['live']:.1f}); cap {cap:.0f}")
    if estimate_only:
        return
    if total > cap:
        rprint(f"[red]estimate {total:.1f} exceeds the {cap:.0f} credit cap; lower --live-posts or raise --cap[/red]")
        raise typer.Exit(2)
    n_bg = backfill_background(cd, acct, contacts)
    for c in contacts:
        c.photo_url = c.photo_url or c.background.photo_url
    rprint(f"  background: {n_bg} filled; running total {cd.ledger.crustdata_credits - start:.2f} credits")
    spent = cd.ledger.crustdata_credits - start
    colleague = fetch_colleague_edges(cd, acct, contacts, live_posts=live_posts, budget=max(0.0, cap - spent - est["search"]))
    rprint(f"  colleague engagement: {len(colleague)} edges; running total {cd.ledger.crustdata_credits - start:.2f} credits")
    prof = profile_edges(contacts, acct)
    old = [e for e in store.relationships(rid) if e.kind not in ("same_school", "worked_together")]
    edges = merge_edges(old, colleague, prof)
    # keep what the map can draw: every edge touching a mapped contact (the raw responses keep the rest, under fixtures/live)
    from ara.researchers.ties import _Index
    idx = _Index(contacts)
    edges = [e for e in edges if e.kind not in ("reaction", "comment", "reply") or e.src_company != e.dst_company
             or idx.find(e.src_name, e.src_url) or idx.find(e.dst_name, e.dst_url)]
    ties = apply_ties(edges, contacts)
    paths = [w for w in store.warm_paths(rid) if w.type != "colleague_bridge"] + colleague_routes(acct, contacts, ties)
    paths = rank_paths(paths)
    store.put_contacts(rid, contacts)
    store.put_relationships(rid, domain, edges)
    store.put_warm_paths(rid, paths)
    strong = [t for t in ties.values() if is_strong_tie(t)]
    rprint(f"  {len(edges)} edges ({len(colleague)} colleague, {len(prof)} profile), {len(ties)} ties, {len(strong)} strong, "
           f"{sum(1 for t in ties.values() if t.reciprocal)} two-way; {sum(1 for c in contacts if c.photo_url)}/{len(contacts)} contacts with a photo")
    if export:
        dst = settings.root / "samples" / domain
        if dst.is_dir():
            for name, items in (("contacts.json", contacts), ("relationships.json", edges), ("warm_paths.json", paths)):
                (dst / name).write_text(json.dumps([x.model_dump() for x in items], indent=2, default=str))
        r = export_static()
        rprint(f"  static export rewritten: {r['out_dir']} ({r['manifest']['files']} files)")
    rprint(f"[bold]crustdata credits spent: {cd.ledger.crustdata_credits - start:.2f}[/bold]")


@app.command("sumble")
def sumble_cmd(domain: str,
               budget: Optional[float] = typer.Option(None, help="Sumble credit cap for this account (default ARA_SUMBLE_BUDGET or 140)"),
               export: bool = typer.Option(False, "--export", help="attach to samples/<domain> and web/public/data (judge + plan rebuild)"),
               as_json: bool = typer.Option(False, "--json", help="print the profile as JSON"),
               verbose: bool = typer.Option(False, "-v")) -> None:
    """What Sumble knows about an account: tech stack through the Devin lens, engineering teams, Devin-relevant job
    posts, engineering leaders, signals, and the credits it cost. Cached; ARA_OFFLINE=1 replays for free."""
    _setup_logging(verbose)
    from ara.adapters.sumble import get_sumble
    from ara.researchers.sumble import build_profile, profile_facts, save_profile
    store = get_store()
    acct = store.get_account(domain)
    if acct is None:
        summ = settings.root / "samples" / domain / "summary.json"
        acct = Account(**json.loads(summ.read_text())["account"]) if summ.is_file() else Account(domain=domain)
    s = get_sumble()
    s.reset_budget(budget)
    prof = build_profile(acct, s)
    save_profile(prof)
    if as_json:
        print(prof.model_dump_json(indent=1))
    else:
        rprint(f"[bold]{prof.name or domain}[/bold] on Sumble: {prof.sumble_url or 'no match'} (org {prof.org_id})")
        if prof.jobs_count:
            rprint(f"  {prof.employee_count or '?'} employees, {prof.jobs_count} job posts, {prof.teams_count} teams, {prof.people_count} people tracked")
        for h in prof.highlights:
            rprint(f"  [green]*[/green] {h}")
        t = Table(title="Tech stack (counts = job posts confirming use)", show_lines=False)
        t.add_column("Group")
        t.add_column("Technologies")
        for g in prof.stack:
            t.add_row(g.label, ", ".join((f"[bold]{i.name}[/bold]" if i.devin_relevant else i.name) + (f" ({i.jobs})" if i.jobs is not None else "") for i in g.items))
        console.print(t)
        for label, rows in (("Teams", [f"{x.name}: {x.jobs} posts; {', '.join(x.technologies[:5])}  {x.url or ''}" for x in prof.teams]),
                            ("Job posts", [f"{j.posted} {j.title}: {', '.join(j.matched) or '-'}  {j.url or ''}" for j in prof.jobs]),
                            ("People", [f"{p.name}, {p.title}  {p.linkedin_url or ''}" for p in prof.people]),
                            ("Signals", [f"{x.get('date', '')[:10]} {x.get('title')}" for x in prof.signals])):
            if rows:
                rprint(f"[bold]{label}[/bold]")
                for r in rows:
                    rprint(f"  - {r}")
        for k, v in prof.skipped.items():
            rprint(f"  [yellow]skipped {k}[/yellow]: {v[:160]}")
    rprint(f"[bold]sumble credits spent now: {s.ledger.credits_used:.0f}[/bold] (cache hits {s.ledger.cache_hits}, balance "
           f"{s.ledger.credits_remaining if s.ledger.credits_remaining is not None else 'unchanged'}); "
           f"profile fetch cost {prof.credits_used:.0f} {prof.credits_by_step}")
    if export and prof.org_id:
        from ara.sumble_export import attach_to_sample, attach_to_static, sumble_signals
        summ = settings.root / "samples" / domain / "summary.json"
        rid = (json.loads(summ.read_text()).get("run") or {}).get("run_id") if summ.is_file() else None
        sigs = sumble_signals(acct, prof, rid or "sumble")
        facts = profile_facts(prof)
        rprint(f"  {len(sigs)} Sumble job-post signals kept by the judge; {len(facts)} facts")
        rprint(f"  samples: {attach_to_sample(domain, prof, sigs, facts)}")
        for name, size in attach_to_static(domain, acct, prof, sigs, facts).items():
            rprint(f"  {size / 1024:8.1f} KB  {name}")


@app.command("hierarchy")
def hierarchy(domain: str,
              run_id: Optional[str] = typer.Option(None, help="default: the committed sample run in samples/<domain>/summary.json, else the latest run"),
              max_nodes: int = typer.Option(100, help="cap on people in the chart"),
              export: bool = typer.Option(True, "--export/--no-export", help="rewrite samples/<domain>/contacts.json and web/public/data/accounts/<domain>/org-chart.json"),
              verbose: bool = typer.Option(False, "-v")) -> None:
    """Recompute the inferred org chart (ara.researchers.hierarchy) from stored data: no network, works with ARA_OFFLINE=1.
    Writes manager_id / manager_confidence / manager_rationale, reports_count and closeness back onto the contacts."""
    _setup_logging(verbose)
    from ara.researchers.hierarchy import RANK_NAMES, persist_hierarchy
    r = persist_hierarchy(domain, run_id, write_samples=export, max_nodes=max_nodes) if export else None
    if r is None:
        from ara.researchers.hierarchy import apply_hierarchy, chart_payload, load_account_data
        acct, contacts, edges, rid, _ = load_account_data(domain, run_id)
        h = apply_hierarchy(contacts, edges, acct, max_nodes=max_nodes)
        r = {"hierarchy": h, "payload": chart_payload(h, contacts, domain, rid), "written": {}, "contacts": contacts}
    h, payload = r["hierarchy"], r["payload"]
    by_id = {c.id: c for c in r["contacts"]}

    def show(cid: str, depth: int) -> None:
        c = by_id[cid]
        ln = h.lines.get(cid)
        conf = f"{ln.confidence:.2f}" if ln and ln.manager_id in h.tree else "root"
        rprint(f"{'    ' * depth}{'[bold]*[/bold]' if c.is_anchor else ' '} {c.name} [dim]| {(c.title or '')[:60]} | {RANK_NAMES[h.ranks[cid]]} | {c.buying_role} | {conf}[/dim]")
        for k in h.reports.get(cid, []):
            show(k, depth + 1)

    for root in h.roots:
        show(root, 0)
    s = payload["stats"]
    rprint(f"[bold]{domain}[/bold]: {s['nodes']} people drawn of {s['people_in_account']}, {s['inferred_lines']} inferred lines, {s['strong_ties']} strong ties")
    for n in h.notes:
        rprint(f"  {n}")
    for k, v in r["written"].items():
        rprint(f"  {k}: {v}")


@app.command("warm-paths")
def warm_paths(domain: str, mode: str = "full", verbose: bool = typer.Option(False, "-v")) -> None:
    """Module 2b: warm paths from the engagement graph."""
    _setup_logging(verbose)
    from ara.researchers.org import map_buying_center
    from ara.researchers.warm_paths import find_warm_paths
    acct = _resolve(domain)
    run_id = _tmp_run(acct.domain, mode, "warm_paths")
    cs = map_buying_center(acct, run_id, "watch")
    paths, edges = find_warm_paths(acct, cs, run_id, mode)
    rprint(f"{len(edges)} relationship edges")
    for p in paths:
        rprint(f"[bold]{p.type}[/bold] {p.score:.2f} via {p.via}: {p.route}\n  ask: {p.suggested_ask}")


@app.command("rep-routes")
def rep_routes(domain: str, rep: str = typer.Option(..., help="rep id with a built background"),
               run_id: Optional[str] = typer.Option(None, help="run to update (default: the committed sample run)"),
               budget: float = typer.Option(60.0, help="max Crustdata credits for uncached calls"),
               estimate: bool = typer.Option(False, help="print the uncached calls and their estimated credits, spend nothing"),
               write_sample: bool = typer.Option(True, help="also rewrite samples/<domain>/warm_paths.json"),
               verbose: bool = typer.Option(False, "-v")) -> None:
    """Add profile-similarity and likely-mutual routes for one rep to an existing run's warm paths."""
    _setup_logging(verbose)
    from ara.adapters.crustdata import get_crustdata
    from ara.network.routes import account_context
    from ara.reps.similarity import ENRICH_FIELDS, pick_targets
    from ara.researchers import warm_paths as wp
    if run_id is None:
        summ = settings.root / "samples" / domain / "summary.json"
        run_id = json.loads(summ.read_text())["run"]["run_id"] if summ.exists() else None
    acct, contacts, existing, run_id = account_context(domain, run_id)
    cd = get_crustdata()
    if estimate:
        targets = pick_targets(contacts, wp.REP_ROUTE_TARGETS)
        urls = sorted(c.linkedin_url for c in targets if c.linkedin_url)
        est = 0.0 if wp._cached(cd, "/person/enrich", {"professional_network_profile_urls": urls[:25], "fields": ENRICH_FIELDS}, 30) else len(urls)
        rprint(f"enrich {len(urls)} targets: {'cached' if not est else f'~{est:.0f} cr'}")
        for c in targets[:wp.REP_ROUTE_POST_TARGETS]:
            hit = wp._cached(cd, "/social_post/professional_network/enrich/live", wp._live_posts_body(c.linkedin_url or "", 1, 60, 30), 14)
            est += 0 if hit else wp._EST["target_post"]
            rprint(f"post engagers {c.name}: {'cached' if hit else '~' + format(wp._EST['target_post'], '.0f') + ' cr'}")
        from ara.reps.background import load_background
        bg = load_background(rep)
        if bg and bg.linkedin_url:
            hit = wp._cached(cd, "/social_post/professional_network/enrich/live", wp._live_posts_body(bg.linkedin_url, wp.REP_ROUTE_REP_POSTS, 100, 50), 14)
            est += 0 if hit else wp._EST["rep_post"] * wp.REP_ROUTE_REP_POSTS
            rprint(f"rep's own posts: {'cached' if hit else '~' + format(wp._EST['rep_post'] * wp.REP_ROUTE_REP_POSTS, '.0f') + ' cr'}")
        rprint(f"[bold]estimated at most {est:.0f} credits[/bold] (budget {budget:.0f})")
        return
    c0 = cd.ledger.crustdata_credits
    new = wp._rep_profile_paths(cd, acct, contacts, rep, budget=budget)
    base = [w for w in existing if w.type not in ("mutual_connection", "profile_similarity")]
    merged = wp._merge_paths(base + new)
    if run_id:
        get_store().put_warm_paths(run_id, merged)
    if write_sample and (settings.root / "samples" / domain).is_dir():
        (settings.root / "samples" / domain / "warm_paths.json").write_text(
            json.dumps([w.model_dump() for w in merged], indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    rprint(f"{len(new)} new routes ({sum(1 for w in new if w.type == 'mutual_connection')} likely mutual), "
           f"{len(merged)} total; {cd.ledger.crustdata_credits - c0:.2f} Crustdata credits")
    for w in [w for w in merged if w.type in ("mutual_connection", "profile_similarity")][:8]:
        rprint(f"[bold]{w.type}[/bold] {w.score:.2f} {w.via}: {w.route}")


@app.command("warm-paths-contacts")
def warm_paths_contacts(domain: str, run_id: Optional[str] = typer.Option(None, help="default: the latest run for the domain"),
                        limit: int = typer.Option(12, help="people to enrich (photo, business email, phone)"),
                        verbose: bool = typer.Option(False, "-v")) -> None:
    """Backfill photo, name, title, business email and phone for the people the stored warm paths go through."""
    _setup_logging(verbose)
    from ara.adapters.crustdata import get_crustdata
    from ara.facts.store import get_store
    from ara.researchers.warm_paths import enrich_via_people
    store = get_store()
    acct = _resolve(domain)
    rid = run_id or next((r.run_id for r in store.list_runs(acct.domain)), None)
    if not rid:
        rprint(f"[red]no runs for {acct.domain}[/red]")
        raise typer.Exit(1)
    paths = store.warm_paths(rid)
    cd = get_crustdata()
    before = cd.ledger.crustdata_credits
    out = enrich_via_people(cd, paths, limit=limit)
    store.put_warm_paths(rid, out)
    people = [p for p in out if p.via_name]
    rprint(f"run {rid}: {len(people)} person routes of {len(out)}; {cd.ledger.crustdata_credits - before:.2f} credits")
    for p in people:
        rprint(f"  {p.via_name} ({p.via_title or '?'}) photo={'yes' if p.via_photo_url else 'no'} "
               f"email={p.via_email or '-'} phone={p.via_phone or '-'}")


@app.command()
def brief(domain: str, run_id: Optional[str] = None) -> None:
    """Print the latest brief for an account."""
    from ara.outputs import load_brief, write_outputs
    b = load_brief(domain, run_id)
    if not b.get("run"):
        from ara.network.routes import SAMPLES
        if not (SAMPLES / domain).is_dir():
            rprint("no run yet; use `ara research <domain>`")
            raise typer.Exit(1)
        rprint(f"[dim]no run in the store; showing the committed sample for {domain}[/dim]")
        from ara.api import build_brief
        from ara.render import render_brief_md
        print(render_brief_md(build_brief(domain)))
        raise typer.Exit(0)
    p = write_outputs(domain, b["run"]["run_id"])
    console.print((p / "brief.md").read_text())


@app.command()
def runs(domain: Optional[str] = None) -> None:
    """List runs."""
    t = Table(title="runs")
    for col in ("run_id", "account", "mode", "stage", "started", "credits", "usd", "counts"):
        t.add_column(col)
    for r in get_store().list_runs(domain):
        t.add_row(r.run_id, r.account_domain, r.mode, r.stage, r.started_at[:16], f"{r.cost.crustdata_credits:.1f}",
                  f"{r.cost.anthropic_usd + r.cost.together_usd:.3f}", json.dumps(r.counts))
    console.print(t)


@app.command()
def backtest(n: int = typer.Option(6, help="customers to backfill"), controls: int = typer.Option(1)) -> None:
    """Learn which signals precede a Devin purchase from the public customer base; writes context/signals/HIERARCHY.md."""
    from ara.signals.backtest import backtest as bt
    out = bt(settings.context_dir / "customers.yaml", settings.context_dir / "signals", n_customers=n, controls_per_customer=controls)
    rprint(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=2, default=str)[:3000])
    p = settings.context_dir / "signals" / "HIERARCHY.md"
    if p.exists():
        console.print(p.read_text())


@app.command()
def serve(port: int = 8787, reload: bool = False) -> None:
    """Start the API the web UI talks to."""
    import uvicorn
    uvicorn.run("ara.api:app", host="127.0.0.1", port=port, reload=reload)


@feedback_app.command("show")
def feedback_show(rep: str) -> None:
    from ara.feedback.show import summary
    console.print(summary(rep))


@feedback_app.command("learn")
def feedback_learn(rep: str) -> None:
    from ara.feedback.rules import extract_rules
    rules = extract_rules(rep)
    for r in rules:
        rprint(f"[{r.status}] {r.text} (support {r.support}/{r.applicable})")


@voice_app.command("build")
def voice_build(rep: str, emails: Path = typer.Option(..., help="JSON list of sent emails, or a directory of .txt/.eml")) -> None:
    from ara.drafting.voice.style_card import build_style_card
    if emails.is_dir():
        corpus = [p.read_text() for p in sorted(emails.glob("*")) if p.suffix in (".txt", ".eml", ".md")]
    else:
        corpus = json.loads(emails.read_text())
    prof = build_style_card(rep, corpus)
    rprint(json.dumps(prof.style_card.model_dump(), indent=2)[:2500])


@voice_app.command("describe")
def voice_describe(rep: str, description: str, samples: Optional[Path] = None) -> None:
    from ara.drafting.voice.style_card import describe_voice
    corpus = json.loads(samples.read_text()) if samples else []
    prof = describe_voice(rep, description, corpus)
    rprint(json.dumps(prof.style_card.model_dump(), indent=2)[:2500])


@voice_app.command("finetune")
def voice_finetune(rep: str, emails: Path) -> None:
    from ara.drafting.voice.finetune import prepare_pairs, submit_job
    corpus = json.loads(emails.read_text())
    path = prepare_pairs(rep, corpus)
    rprint(submit_job(path))


@feedback_app.command("teach")
def feedback_teach(rep: str, instruction: str, draft_id: Optional[str] = typer.Option(None, help="teach from this stored draft")) -> None:
    """Plain-words coaching: rules with code checks, a style-card patch, a preference pair, a checked before/after."""
    from ara.feedback.coach import teach
    res = teach(rep, instruction, draft_id)
    rprint(res.message)
    for a in res.added:
        rprint(f"  + {a['text']}  [{a['check_label']}, {a['severity']}{', ' + ','.join(a['formats']) if a['formats'] else ''}]")
    for r in res.retired:
        rprint(f"  - retired: {r['text']}")
    if res.after:
        rprint("\n[bold]BEFORE[/bold]\n" + (res.before or "") + "\n\n[bold]AFTER[/bold]" +
               (" (passes checks)" if res.after_passed else f" (fails: {'; '.join(res.after_failures)})" if res.after_passed is not None else "") +
               "\n" + res.after)


@voice_app.command("train")
def voice_train(rep: str, submit: bool = typer.Option(False, "--submit", help="actually submit the Together job (spends money)"),
                force: bool = typer.Option(False, help="ignore the thresholds"),
                stage: Optional[str] = typer.Option(None, help="sft | dpo (default: what the plan says)")) -> None:
    """Build the SFT/DPO datasets with a 20% holdout, print the plan; dry run unless --submit."""
    from ara.drafting.voice.finetune import train
    out = train(rep, dry_run=not submit, force=force, stage=stage)
    rprint(json.dumps({k: v for k, v in out.items() if k not in ("latest", "active")}, indent=1, default=str))


@voice_app.command("status")
def voice_status(rep: str) -> None:
    from ara.drafting.voice.finetune import status
    rprint(json.dumps(status(rep), indent=1, default=str))


@voice_app.command("promote")
def voice_promote(rep: str, version: int) -> None:
    """Promote a candidate adapter when its eval clears the gate (score >= active + 2, pass rate >= 0.95)."""
    import sys
    sys.path.insert(0, str(settings.root))
    from ara.drafting.voice import registry
    from evals.voice.judge import should_promote
    row = next((r for r in registry.load(rep) if r.version == version), None)
    if row is None:
        raise typer.BadParameter(f"adapter v{version} not found")
    act = registry.active(rep)
    ok, why = should_promote(float((row.eval or {}).get("voice_score") or 0.0), float((row.eval or {}).get("pass_rate") or 0.0),
                             float((act.eval or {}).get("voice_score")) if act and (act.eval or {}).get("voice_score") is not None else None)
    if not ok:
        rprint(f"[red]not promotable:[/red] {why}")
        raise typer.Exit(1)
    rprint(registry.promote(rep, version).model_dump())


@voice_app.command("rollback")
def voice_rollback(rep: str) -> None:
    from ara.drafting.voice import registry
    nxt = registry.rollback(rep)
    rprint("active is now " + (f"v{nxt.version} ({nxt.output_name})" if nxt else "the base model"))


@voice_app.command("eval")
def voice_eval(rep: str, limit: int = typer.Option(8, help="drafts to score"), version: Optional[int] = typer.Option(None, help="store the result on this adapter version"),
               holdout: bool = typer.Option(False, help="also run the blind pairwise holdout with the current rewrite chain")) -> None:
    """Rubric (Claude), hard-check pass rate, optional holdout win rate -> voice score 0-100."""
    import sys
    sys.path.insert(0, str(settings.root))
    from evals.voice.judge import evaluate, load_holdout
    rewrite = None
    hold = None
    if holdout:
        from ara.drafting.voice.rewrite import rewrite_in_voice
        from ara.drafting.voice.style_card import load_exemplars, load_rep
        prof = load_rep(rep)
        ex = load_exemplars(rep, k=3)
        hold = load_holdout(rep)

        def rewrite(neutral: str, fmt: str) -> str:
            body, changed = rewrite_in_voice(neutral, prof, ex, [], fmt=fmt)
            return body if not changed else ""
    out = evaluate(rep, holdout=hold, rewrite=rewrite, limit=limit, label=f"v{version}" if version else "current")
    rprint(json.dumps({k: v for k, v in out.items() if k not in ("rubrics", "checks", "holdout")}, indent=1))
    for r in out["rubrics"]:
        rprint(f"  {r['draft_id'][:8]} {r['format']:<17} mean {r['mean']}  {r['note'][:80]}")
    if version:
        from ara.drafting.voice import registry
        registry.set_eval(rep, version, {k: out[k] for k in ("voice_score", "rubric_mean", "pass_rate", "holdout_win_rate", "at", "n_drafts")})
        rprint(f"stored on adapter v{version}")


@corpus_app.command("seed")
def corpus_seed(force: bool = typer.Option(False, help="replace the corpus with the fixture rows")) -> None:
    from ara.feedback.corpus import seed
    p, n = seed(force=force)
    rprint(f"{n} rows -> {p}")


@corpus_app.command("append")
def corpus_append() -> None:
    """Nightly: add real sent/replied/meeting drafts to the corpus, redacted."""
    from ara.feedback.corpus import append_from_outcomes
    rprint(f"+{append_from_outcomes()} rows")


@corpus_app.command("hints")
def corpus_hints(signal_cls: Optional[str] = None, persona: Optional[str] = None, fmt: Optional[str] = typer.Option(None, "--format")) -> None:
    from ara.feedback.corpus import hints
    for h in hints(signal_cls, persona, fmt):
        rprint(f"- {h['text']}  [{h['label']}, p={h['p']}]")


# ---------------------------------------------------------------------------------------------------------------
# customers: the iterative loop. A signed contract is one line in context/customers.yaml (or one webhook POST);
# `graph` builds the dossier for anything new, `archetypes` re-learns who-to-talk-to per industry group.
# ---------------------------------------------------------------------------------------------------------------
@customers_app.command("add")
def customers_add(domain: str, name: Optional[str] = typer.Option(None, help="company name (default: from the domain)"),
                  industry: Optional[str] = typer.Option(None, help="free text, e.g. 'banking' or 'automotive'"),
                  date: Optional[str] = typer.Option(None, help="closed-won date YYYY-MM-DD (default: today)"),
                  source: Optional[str] = typer.Option(None, help="URL or 'crm:<opportunity id>'"),
                  basis: Optional[str] = typer.Option(None, help="where the date comes from, e.g. 'partnership press release date'"),
                  role: Optional[str] = typer.Option(None, help="channel_partner for SIs that use and resell Devin")) -> None:
    """Append a closed-won customer to context/customers.yaml (idempotent by domain)."""
    from ara.signals.archetypes import add_customer
    entry, created = add_customer(domain, name=name, industry=industry, date=date, source=source, date_basis=basis, role=role)
    rprint(("[green]added[/green] " if created else "[yellow]already present[/yellow] ") + json.dumps(entry))
    if created:
        rprint("next: `ara customers graph --new-only && ara customers archetypes` (or push to main and let the Action open a PR)")


@customers_app.command("list")
def customers_list() -> None:
    """Customers in context/customers.yaml with dossier and archetype-group status."""
    from ara.signals.archetypes import CUSTOMERS_DIR, industry_group
    from ara.signals.customer_graph import load_customers
    t = Table(title="customers")
    for col in ("slug", "name", "domain", "industry", "group", "conversion", "dossier"):
        t.add_column(col)
    for c in load_customers():
        has = (CUSTOMERS_DIR / f"{c['slug']}.json").exists()
        t.add_row(c["slug"], c["name"], c["domain"], c.get("industry") or "", industry_group(c.get("industry")),
                  str(c.get("conversion_date_proxy") or "")[:10], "yes" if has else "-")
    console.print(t)


@customers_app.command("graph")
def customers_graph(new_only: bool = typer.Option(True, "--new-only/--all", help="only customers without a dossier"),
                    force: bool = typer.Option(False, help="rebuild even when a dossier exists"),
                    only: Optional[str] = typer.Option(None, help="comma-separated slugs"),
                    verbose: bool = typer.Option(False, "-v")) -> None:
    """Build per-customer dossiers (context/signals/customers/<slug>.json) and the aggregate CUSTOMER_GRAPH.md."""
    _setup_logging(verbose)
    from ara.signals.archetypes import CUSTOMERS_DIR
    from ara.signals.customer_graph import aggregate, build_customer, load_customers
    custs = load_customers()
    if only:
        wanted = {x.strip() for x in only.split(",") if x.strip()}
        custs = [c for c in custs if c["slug"] in wanted]
    elif new_only and not force:
        custs = [c for c in custs if not (CUSTOMERS_DIR / f"{c['slug']}.json").exists()]
    built, failed = 0, 0
    for c in custs:
        try:
            g = build_customer(c, force=force)
            built += 1
            rprint(f"{c['slug']}: {len(g.events)} events, {g.credits} cr, errors={len(g.errors)}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            rprint(f"[red]{c['slug']}: FAILED {e}[/red]")
    agg = aggregate()
    rprint(f"built {built}, failed {failed}; aggregate: {agg['n_customers']} customers -> {CUSTOMERS_DIR / 'CUSTOMER_GRAPH.md'}")


@customers_app.command("archetypes")
def customers_archetypes(backtest: bool = typer.Option(False, help="also rerun the signal backtest (spends credits) to refresh HIERARCHY.md"),
                         verbose: bool = typer.Option(False, "-v")) -> None:
    """Re-learn the per-industry decision-maker archetypes into context/archetypes/ from dossiers + synthetic deals."""
    _setup_logging(verbose)
    from ara.signals.archetypes import ARCHETYPES_DIR, build_archetypes
    res = build_archetypes()
    t = Table(title="archetypes")
    for col in ("group", "real", "synthetic", "confidence", "approach order", "top champion"):
        t.add_column(col)
    for g, a in res.items():
        t.add_row(g, str(a["n_customers"]), str(a["n_synthetic_deals"]), a["confidence"], " -> ".join(a["approach_order"])[:90],
                  (a["champion"][0]["title"] if a["champion"] else "-"))
    console.print(t)
    rprint(f"written to {ARCHETYPES_DIR}")
    if backtest:
        try:
            from ara.signals.backtest import backtest as bt
            bt(settings.context_dir / "customers.yaml", settings.context_dir / "signals", n_customers=None, controls_per_customer=1)
            rprint(f"backtest refreshed {settings.context_dir / 'signals' / 'HIERARCHY.md'}")
        except Exception as e:  # noqa: BLE001
            rprint(f"[red]backtest failed: {e}[/red]")


from ara.cli_sync import sync_app; app.add_typer(sync_app, name="sync")  # enterprise sync commands (ara/cli_sync.py)
from ara.reps.accounts import reps_app; app.add_typer(reps_app, name="reps")  # rep logins (ara/reps/accounts.py)
from ara.network.cli import network_app; app.add_typer(network_app, name="network")  # rep relationship map (ara/network/cli.py)
from ara.watcher.cli import watch_app; app.add_typer(watch_app, name="watch")  # efficiency pressure watchlist (ara/watcher/)
from ara.screener.cli import screen_app; app.add_typer(screen_app, name="screen")  # signal screener (ara/screener/)
from ara.tracker.cli import track_app; app.add_typer(track_app, name="track")  # tracked companies and updates (ara/tracker/)
from ara.breakin.cli import plan_command; app.command("plan")(plan_command)  # break-in plan (ara/breakin/)
from ara.outreach.cli import outreach_app; app.add_typer(outreach_app, name="outreach")  # HeyReach outreach loop (ara/outreach/cli.py)


@app.command("deepen")
def deepen_cmd(domain: str, budget: Optional[float] = typer.Option(None, help="Crustdata credits the deep and photo stages may spend together (default ARA_DEEP_BUDGET or 150)"),
               run_id: Optional[str] = typer.Option(None, help="run to deepen (default: the account's latest)"),
               verbose: bool = typer.Option(False, "-v")) -> None:
    """Give a finished run the Ford sample's depth: a year of post engagement at the account (the dark lines), faces for
    everyone, and the inferred org chart. See ara.deepen."""
    _setup_logging(verbose)
    from ara.deepen import deepen
    out = deepen(domain, run_id=run_id, budget=budget)
    rprint(f"[bold]{domain}[/bold] run {out['run_id']}: {out['contacts']} contacts, {out['edges']} engagement edges ({out['two_way']} two-way), "
           f"{out['faces']} faces; chart {out.get('chart')}; {out['credits']} credits")
    for n in out["notes"]:
        rprint(f"  [dim]{n}[/dim]")
    for e in out["errors"]:
        rprint(f"  [red]{e}[/red]")


if __name__ == "__main__":  # keep last: `python -m ara.cli` must see every command registered above
    app()
