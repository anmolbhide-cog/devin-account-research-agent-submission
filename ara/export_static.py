"""Export the API responses the web console consumes as static JSON under web/public/data/.

The Vercel deployment has no Python API, so the Next.js client reads these files when
NEXT_PUBLIC_DATA_MODE=static (or when the live API is unreachable). Every file mirrors one GET
endpoint in ara/api.py one to one, so the client types in web/lib/api.ts need no static variants.

Sources: the SQLite store (out/ara.sqlite) for the runs named in samples/<domain>/summary.json,
plus the files under context/ and ara/positioning/ that the endpoints already read. Nothing is inferred.

Run from the repo root:  .venv/bin/python -m ara.export_static  [--out web/public/data]

Layout written:
  accounts.json                         GET /accounts
  accounts/<domain>/brief.json          GET /accounts/<domain>/brief  (the sample run; `runs` lists exported runs only)
  accounts/<domain>/brief.md            GET /accounts/<domain>/brief.md
  accounts/<domain>/company-card.json   GET /accounts/<domain>/company-card  (the fixed company card the plan page opens with)
  runs/<run_id>.json                    GET /runs/<run_id>
  runs/<run_id>/events.json             the event list the SSE stream replays
  signals/hierarchy.json                GET /signals/hierarchy
  reps/<rep_id>.json                    GET /reps/<rep_id>   (every rep folder under context/reps/)
  reps/<rep_id>/network.json            GET /reps/<rep_id>/network  (reps with an imported LinkedIn network)
  accounts/<domain>/warm-paths.json     GET /accounts/<domain>/warm-paths?rep=<first rep with a network>
  accounts/<domain>/plan.json           GET /accounts/<domain>/plan?rep=admin  (break-in plan; cached in out/plans/)
  positioning.json                      GET /positioning
  positioning/kb/<name>.json            GET /positioning/kb/<name>
  customers.json                        GET /customers
  customer-graph.json                   GET /customers/graph (CUSTOMER_GRAPH.md + dossiers keyed by slug)
  archetypes.json                       GET /archetypes
  manifest.json                         what was exported, when
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from ara.config import settings
from ara.static_slim import dumps, slim_brief, slim_warm

__all__ = ["export_account", "export_static", "main"]

DEFAULT_OUT = settings.root / "web" / "public" / "data"
SAMPLES_DIR = settings.root / "samples"


def _write(path: Path, payload: Any) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(payload, str):
        path.write_text(payload, encoding="utf-8")
    else:
        path.write_text(json.dumps(payload, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    return path.stat().st_size


def _sample_runs() -> list[tuple[str, str]]:
    """(domain, run_id) for every samples/<domain>/summary.json, then every other account whose latest run in the
    store finished: the static demo carries everything a rep has researched, not only the committed samples."""
    out: list[tuple[str, str]] = []
    if SAMPLES_DIR.is_dir():
        for summary in sorted(SAMPLES_DIR.glob("*/summary.json")):
            data = json.loads(summary.read_text(encoding="utf-8"))
            run = data.get("run") or {}
            domain = (data.get("account") or {}).get("domain") or summary.parent.name
            if run.get("run_id"):
                out.append((domain, run["run_id"]))
    seen = {d for d, _ in out}
    try:
        from ara.facts.store import get_store
        for r in get_store().list_runs():  # newest first
            if r.stage == "done" and r.account_domain and r.account_domain not in seen:
                out.append((r.account_domain, r.run_id))
                seen.add(r.account_domain)
    except Exception as exc:  # noqa: BLE001
        print(f"warning: store runs not exported: {exc}", file=sys.stderr)
    return out


def export_static(out_dir: Path = DEFAULT_OUT, clean: bool = True) -> dict[str, Any]:
    # Imported lazily so `--help` works without the API's optional dependencies.
    from ara import api
    from ara.facts.store import get_store
    from ara.render import render_brief_md
    from ara.schemas import now_iso

    store = get_store()
    if clean and out_dir.is_dir():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    written: dict[str, int] = {}
    samples = _sample_runs()
    if not samples:
        print(f"no samples/<domain>/summary.json found under {SAMPLES_DIR}", file=sys.stderr)

    # --- accounts.json: GET /accounts, with latest_run pinned to the committed sample run.
    exported_run_ids = {rid for _, rid in samples}
    accounts: list[dict[str, Any]] = []
    for domain, run_id in samples:
        run = store.get_run(run_id)
        if run is None:
            print(f"warning: run {run_id} for {domain} is not in {store.path}; skipping", file=sys.stderr)
            continue
        acct = store.get_account(domain) or api.Account(domain=domain)
        accounts.append({
            "account": acct.model_dump(),
            "latest_run": api._run_payload(store, run, run_id),
            "run_count": sum(1 for r in store.list_runs(domain) if r.run_id in exported_run_ids),
            "plan": api.plan_summary(api.plan_for_account(store, domain, run_id)),
        })
    accounts.sort(key=lambda x: ((x["plan"] or {}).get("priority") or 3, -(api._ts((x["latest_run"] or {}).get("started_at")))))
    written["accounts.json"] = _write(out_dir / "accounts.json", accounts)

    # --- briefs, runs and events.
    for domain, run_id in samples:
        if store.get_run(run_id) is None:
            continue
        brief = api.build_brief(domain, run_id)
        brief["runs"] = [r for r in brief["runs"] if r.get("run_id") in exported_run_ids]
        written[f"accounts/{domain}/brief.json"] = _write(out_dir / "accounts" / domain / "brief.json", dumps(slim_brief(brief)))
        written[f"accounts/{domain}/brief.md"] = _write(out_dir / "accounts" / domain / "brief.md", render_brief_md(brief))
        written[f"accounts/{domain}/company-card.json"] = _write(out_dir / "accounts" / domain / "company-card.json",
                                                                 {**brief["company_card"], "run_id": run_id})
        written[f"runs/{run_id}.json"] = _write(out_dir / "runs" / f"{run_id}.json", api.get_run(run_id))
        written[f"runs/{run_id}/events.json"] = _write(out_dir / "runs" / run_id / "events.json", store.events(run_id))

    # --- context pages.
    written["signals/hierarchy.json"] = _write(out_dir / "signals" / "hierarchy.json", api.signals_hierarchy())
    reps_dir = settings.context_dir / "reps"
    rep_ids = sorted(p.name for p in reps_dir.iterdir() if p.is_dir()) if reps_dir.is_dir() else []
    if "anmol" not in rep_ids:
        rep_ids.append("anmol")
    for rep_id in rep_ids:
        written[f"reps/{rep_id}.json"] = _write(out_dir / "reps" / f"{rep_id}.json", api.rep_page(rep_id))

    # --- rep relationship maps and the per-account warm paths that include the rep's network routes.
    from ara.network.connections import load_network
    from ara.network.routes import network_payload, warm_paths_payload
    net_reps: list[str] = []
    for rep_id in rep_ids:
        try:
            net = load_network(rep_id)
        except Exception as exc:  # noqa: BLE001
            print(f"warning: network map for {rep_id} unreadable ({exc}); skipping", file=sys.stderr)
            continue
        if net.connections:
            net_reps.append(rep_id)
            written[f"reps/{rep_id}/network.json"] = _write(out_dir / "reps" / rep_id / "network.json", network_payload(net))
    demo_rep = "anmol" if "anmol" in net_reps else (net_reps[0] if net_reps else None)
    for domain, run_id in samples:
        if store.get_run(run_id) is None:
            continue
        written[f"accounts/{domain}/warm-paths.json"] = _write(out_dir / "accounts" / domain / "warm-paths.json",
                                                              dumps(slim_warm(warm_paths_payload(domain, demo_rep, run_id))))

    positioning = api.positioning()
    written["positioning.json"] = _write(out_dir / "positioning.json", positioning)
    for f in positioning.get("files", []):
        name = f["name"]
        written[f"positioning/kb/{name}.json"] = _write(out_dir / "positioning" / "kb" / f"{name}.json", api.positioning_file(name))

    written["customers.json"] = _write(out_dir / "customers.json", api.customers())
    graph = api.customer_graph()
    written["customer-graph.json"] = _write(out_dir / "customer-graph.json", graph)
    written["archetypes.json"] = _write(out_dir / "archetypes.json", api.archetypes())

    manifest = {
        "exported_at": now_iso(),
        "runs": [{"domain": d, "run_id": r} for d, r in samples],
        "reps": rep_ids,
        "networks": net_reps,
        "customers": len(graph.get("customers", {})),
        "kb_files": [f["name"] for f in positioning.get("files", [])],
        "files": len(written) + 1,
        "bytes": sum(written.values()),
    }
    written["manifest.json"] = _write(out_dir / "manifest.json", manifest)
    return {"out_dir": str(out_dir), "files": written, "manifest": manifest}


def export_account(domain: str, out_dir: Path = DEFAULT_OUT) -> dict[str, int]:
    """Rewrite one sample account's files (brief.json, brief.md, warm-paths.json) and the rep network maps, leaving
    the rest of the folder alone. For refreshing an account after its samples changed (e.g. ara.people_photos)."""
    from ara import api
    from ara.network.connections import load_network
    from ara.network.routes import network_payload, warm_paths_payload
    from ara.render import render_brief_md

    runs = dict(_sample_runs())
    if domain not in runs:
        raise SystemExit(f"{domain} has no samples/{domain}/summary.json")
    run_id = runs[domain]
    exported_run_ids = set(runs.values())
    written: dict[str, int] = {}
    brief = api.build_brief(domain, run_id)
    brief["runs"] = [r for r in brief["runs"] if r.get("run_id") in exported_run_ids]
    written[f"accounts/{domain}/brief.json"] = _write(out_dir / "accounts" / domain / "brief.json", dumps(slim_brief(brief)))
    written[f"accounts/{domain}/brief.md"] = _write(out_dir / "accounts" / domain / "brief.md", render_brief_md(brief))
    written[f"accounts/{domain}/company-card.json"] = _write(out_dir / "accounts" / domain / "company-card.json",
                                                             {**brief["company_card"], "run_id": run_id})
    reps_dir = settings.context_dir / "reps"
    net_reps = []
    for p in sorted(reps_dir.iterdir()) if reps_dir.is_dir() else []:
        if p.is_dir() and (p / "network.json").exists():
            net = load_network(p.name)
            if net.connections:
                net_reps.append(p.name)
                written[f"reps/{p.name}/network.json"] = _write(out_dir / "reps" / p.name / "network.json", network_payload(net))
    demo_rep = "anmol" if "anmol" in net_reps else (net_reps[0] if net_reps else None)
    written[f"accounts/{domain}/warm-paths.json"] = _write(out_dir / "accounts" / domain / "warm-paths.json",
                                                          dumps(slim_warm(warm_paths_payload(domain, demo_rep, run_id), brief)))
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"output folder (default {DEFAULT_OUT})")
    ap.add_argument("--keep", action="store_true", help="do not delete the output folder first")
    ap.add_argument("--account", action="append", help="only rewrite this sample account's files (repeatable); nothing is deleted")
    ap.add_argument("--plans", action="store_true", help="only write accounts/<domain>/plan.json for the sample accounts")
    ap.add_argument("--plan-rep", default=PLAN_REP, help=f"rep whose break-in plan is exported (default {PLAN_REP})")
    args = ap.parse_args(argv)
    if args.plans:
        for name, size in export_plans(args.out, args.plan_rep).items():
            print(f"  {size / 1024:7.1f} KB  {name}")
        return 0
    if args.account:
        for d in args.account:
            for name, size in export_account(d.strip().lower(), args.out).items():
                print(f"  {size / 1024:7.1f} KB  {name}")
        return 0
    result = export_static(args.out, clean=not args.keep)
    files = result["files"]
    total = sum(files.values())
    print(f"wrote {len(files)} files ({total / 1024:.0f} KB) to {result['out_dir']}")
    for name, size in files.items():
        print(f"  {size / 1024:7.1f} KB  {name}")
    return 0




# ---------------------------------------------------------------------------------------------------------------
# Rep accounts and LinkedIn backgrounds (ara/reps/). Appended by the reps agent; wraps export_static so `main`
# and callers see the extra files:
#   reps/index.json                 GET /reps   (ids, names, has_background, placeholder; no secrets)
#   reps/<rep_id>/background.json   GET /reps/<rep_id>/background
# A rep without a built background gets a clearly labelled placeholder (placeholder: true). `anmol` is built live
# only when fixtures/reps/anmol/linkedin_url.txt exists (about 11 credits, cached afterwards); `jordan` is a
# fictional demo rep so multi-rep is visible in the static console.
# ---------------------------------------------------------------------------------------------------------------
DEMO_REPS: dict[str, str] = {"anmol": "Anmol Bhide", "jordan": "Jordan Example"}


def export_reps(out_dir: Path = DEFAULT_OUT) -> dict[str, int]:
    from ara.reps import accounts
    from ara.reps.background import build_background, load_background, placeholder_background
    from ara.schemas import now_iso

    written: dict[str, int] = {}
    names: dict[str, str] = dict(DEMO_REPS)
    for r in accounts.public_reps():
        if r.get("id"):
            names[r["id"]] = r.get("name") or names.get(r["id"]) or r["id"]
    reps_dir = settings.context_dir / "reps"
    if reps_dir.is_dir():
        for p in reps_dir.iterdir():
            if p.is_dir() and (p / "background.json").exists():
                names.setdefault(p.name, p.name)

    index: list[dict[str, Any]] = []
    for rep_id in sorted(names):
        bg = load_background(rep_id)
        if (bg is None or bg.placeholder) and rep_id == "anmol":
            url_file = settings.fixtures_dir / "reps" / "anmol" / "linkedin_url.txt"
            if url_file.exists() and url_file.read_text().strip() and not settings.offline:
                try:
                    bg = build_background("anmol", url_file.read_text().strip())
                except Exception as e:  # noqa: BLE001
                    print(f"warning: live background for anmol failed: {e}", file=sys.stderr)
        if bg is None:
            bg = placeholder_background(rep_id, names[rep_id])
        payload = bg.model_dump()
        written[f"reps/{rep_id}/background.json"] = _write(out_dir / "reps" / rep_id / "background.json", payload)
        index.append({"id": rep_id, "name": bg.name or names[rep_id], "has_background": not bg.placeholder,
                      "placeholder": bg.placeholder, "built_at": bg.built_at})
    written["reps/index.json"] = _write(out_dir / "reps" / "index.json", {"reps": index, "exported_at": now_iso()})
    return written


_export_static_core = export_static


def export_static(out_dir: Path = DEFAULT_OUT, clean: bool = True) -> dict[str, Any]:  # noqa: F811
    result = _export_static_core(out_dir, clean)
    reps_files = export_reps(out_dir)
    result["files"].update(reps_files)
    result["manifest"]["rep_backgrounds"] = sorted(k.split("/")[1] for k in reps_files if k.endswith("background.json"))
    _write(out_dir / "manifest.json", result["manifest"])
    return result



# ---------------------------------------------------------------------------------------------------------------
# Structured signal hierarchy. Appended: signals/hierarchy.json keeps its original keys (markdown, weights, taxonomy)
# and gains meta, ranked, not_predictive and companies from context/signals/hierarchy.json (written by the backtest,
# or rebuilt from HIERARCHY.md with `python -m ara.signals.hierarchy_json`). Company names and logo URLs come from
# Crustdata; logos are keyed by `domain` in web/public/logos/.
# ---------------------------------------------------------------------------------------------------------------
STRUCTURED_HIERARCHY_KEYS = ("meta", "ranked", "not_predictive", "companies")


def signals_hierarchy_payload() -> dict[str, Any]:
    from ara import api
    payload = dict(api.signals_hierarchy())
    src = settings.context_dir / "signals" / "hierarchy.json"
    structured = json.loads(src.read_text(encoding="utf-8")) if src.exists() else {}
    for key in STRUCTURED_HIERARCHY_KEYS:
        payload.setdefault(key, structured.get(key))
    payload.setdefault("generated_at", structured.get("generated_at"))
    return payload


def export_signals_hierarchy(out_dir: Path = DEFAULT_OUT) -> dict[str, int]:
    from ara.signals.patterns import load_patterns
    return {"signals/hierarchy.json": _write(out_dir / "signals" / "hierarchy.json", signals_hierarchy_payload()),
            "signals/patterns.json": _write(out_dir / "signals" / "patterns.json", load_patterns())}


_export_static_with_reps = export_static


def export_static(out_dir: Path = DEFAULT_OUT, clean: bool = True) -> dict[str, Any]:  # noqa: F811
    result = _export_static_with_reps(out_dir, clean)
    result["files"].update(export_signals_hierarchy(out_dir))
    return result


# ---------------------------------------------------------------------------------------------------------------
# Efficiency pressure watchlist (ara/watcher/). Appended: watchlist.json mirrors GET /watchlist?limit=<all> from
# context/watchlist/latest.json (written by `ara watch refresh` or the weekly workflow). Skipped when no refresh has run.
# ---------------------------------------------------------------------------------------------------------------
def export_watchlist(out_dir: Path = DEFAULT_OUT) -> dict[str, int]:
    from ara.watcher.store import load_latest, watchlist_payload
    doc = load_latest()
    if not doc:
        return {}
    return {"watchlist.json": _write(out_dir / "watchlist.json", watchlist_payload(limit=None, doc=doc))}


# ---------------------------------------------------------------------------------------------------------------
# Break-in plans (ara/breakin/). accounts/<domain>/plan.json for every sample account, for rep PLAN_REP. Served from
# the plan cache (out/plans/) when its key still matches, else built (one Claude call + voice rewrites per account).
# ---------------------------------------------------------------------------------------------------------------
PLAN_REP = "anmol"


def _sample_domains() -> list[str]:
    return sorted({d for d, _ in _sample_runs()} | {p.parent.name for p in SAMPLES_DIR.glob("*/contacts.json")}) if SAMPLES_DIR.is_dir() else []


def export_plans(out_dir: Path = DEFAULT_OUT, rep: str = PLAN_REP, domains: list[str] | None = None) -> dict[str, int]:
    from ara.breakin.plan import get_plan
    written: dict[str, int] = {}
    for domain in domains or _sample_domains():
        try:
            plan = get_plan(domain, rep)
        except Exception as exc:  # noqa: BLE001
            print(f"warning: break-in plan for {domain}/{rep} failed: {exc}", file=sys.stderr)
            continue
        written[f"accounts/{domain}/plan.json"] = _write(out_dir / "accounts" / domain / "plan.json", plan)
    return written


_export_static_with_hierarchy = export_static


# ---------------------------------------------------------------------------------------------------------------
# Org charts (ara/researchers/hierarchy.py). accounts/<domain>/org-chart.json mirrors GET /accounts/<domain>/org-chart
# for every sample account: computed from the stored contacts and relationships, no network.
# ---------------------------------------------------------------------------------------------------------------
def export_org_charts(out_dir: Path = DEFAULT_OUT, domains: list[str] | None = None) -> dict[str, int]:
    from ara.researchers.hierarchy import org_chart_payload
    from ara.static_slim import dumps
    written: dict[str, int] = {}
    for domain in domains or _sample_domains():
        try:
            payload = org_chart_payload(domain)
        except Exception as exc:  # noqa: BLE001
            print(f"warning: org chart for {domain} failed: {exc}", file=sys.stderr)
            continue
        written[f"accounts/{domain}/org-chart.json"] = _write(out_dir / "accounts" / domain / "org-chart.json", dumps(payload))
    return written


def export_static(out_dir: Path = DEFAULT_OUT, clean: bool = True) -> dict[str, Any]:  # noqa: F811
    result = _export_static_with_hierarchy(out_dir, clean)
    result["files"].update(export_watchlist(out_dir))
    result["files"].update(export_plans(out_dir))
    result["files"].update(export_org_charts(out_dir))
    result["files"].update(export_screener(out_dir))
    result["files"].update(export_tracker(out_dir))
    result["files"].update(export_settings(out_dir))
    result["files"].update(export_pattern_screens(out_dir))
    return result


def export_pattern_screens(out_dir: Path = DEFAULT_OUT, limit: int = 12) -> dict[str, int]:
    """signals/pattern_screens.json (the list) and signals/pattern_screens/<id>.json (each finished search), so the
    static console's Recent pattern searches are searches the API really ran, matches included."""
    from ara.signals.pattern_screen import get_screen, list_screens
    rows = [r for r in list_screens(limit=200) if r.get("status") in ("done", "capped")]
    rows.sort(key=lambda r: (r.get("matched") or 0, r.get("started_at") or ""), reverse=True)
    rows = rows[:limit]
    written = {"signals/pattern_screens.json": _write(out_dir / "signals" / "pattern_screens.json", rows)}
    for r in rows:
        doc = get_screen(r["id"])
        if doc:
            name = f"signals/pattern_screens/{r['id']}.json"
            written[name] = _write(out_dir / "signals" / "pattern_screens" / f"{r['id']}.json", doc)
    return written


def export_settings(out_dir: Path = DEFAULT_OUT) -> dict[str, int]:
    """settings.json: the key registry with every key unset, so the demo Settings page renders its fields and
    help text without an API and without ever carrying a real value (not even a masked one)."""
    from ara.settings_api import KEYS
    rows = [{**{x: k[x] for x in ("key", "label", "group", "secret", "help")}, "kind": k.get("kind", "text"),
             "set": False, "masked": None, "source": "unset"} for k in KEYS]
    return {"settings.json": _write(out_dir / "settings.json", {"keys": rows, "path": "context/secrets.env"})}


# ---------------------------------------------------------------------------------------------------------------
# Signal screener (ara/screener/) and tracker (ara/tracker/):
#   screener/signals.json                      GET /screener/signals
#   screener/runs.json                         GET /screener/runs   (the exported runs only)
#   screener/runs/example.json                 GET /screener/runs/<id> for the example run
#   tracker/companies/<rep>.json               GET /tracker/companies?rep=<rep>
#   tracker/updates/<rep>/<domain>.json        GET /tracker/companies/<domain>/updates?rep=<rep>  (latest check)
# The example run is SCREENER_EXAMPLE_RUN when set, else the newest finished fortune1000 run.
# ---------------------------------------------------------------------------------------------------------------
SCREENER_EXAMPLE_RUN: str | None = None
TRACKER_REPS = ("anmol",)
RUN_KEYS = ("run_id", "status", "progress", "params", "credits_used", "started_at", "finished_at", "error", "results",
            "window_start", "window_end", "companies", "notes", "credits_by_signal")


def _example_run_id() -> str | None:
    from ara.screener.runs import list_runs
    if SCREENER_EXAMPLE_RUN:
        return SCREENER_EXAMPLE_RUN
    rows = [r for r in list_runs(limit=200) if r["status"] in ("done", "capped") and (r["params"] or {}).get("universe") == "fortune1000"]
    rows.sort(key=lambda r: ((r["counts"] or {}).get("companies") or 0, r.get("finished_at") or ""), reverse=True)
    return rows[0]["run_id"] if rows else None


def export_screener(out_dir: Path = DEFAULT_OUT) -> dict[str, int]:
    from ara.screener.catalog import signals_payload
    from ara.screener.runs import get_run, list_runs, refresh_flags
    written = {"screener/signals.json": _write(out_dir / "screener" / "signals.json", signals_payload())}
    rid = _example_run_id()
    doc = get_run(rid) if rid else None
    if doc:
        payload = {k: doc.get(k) for k in RUN_KEYS}
        refresh_flags(payload)
        written["screener/runs/example.json"] = _write(out_dir / "screener" / "runs" / "example.json", payload)
        written["screener/runs.json"] = _write(out_dir / "screener" / "runs.json", [r for r in list_runs(limit=200) if r["run_id"] == rid])
    return written


def export_tracker(out_dir: Path = DEFAULT_OUT, reps: tuple[str, ...] = TRACKER_REPS) -> dict[str, int]:
    from ara.tracker.store import list_tracked, load_check
    from ara.tracker.updates import companies_payload, updates_payload
    written: dict[str, int] = {}
    for rep in reps:
        rows = companies_payload(rep)
        if not rows:
            continue
        written[f"tracker/companies/{rep}.json"] = _write(out_dir / "tracker" / "companies" / f"{rep}.json", rows)
        for c in list_tracked(rep):
            doc = load_check(rep, c["domain"])
            if doc:
                name = f"tracker/updates/{rep}/{c['domain']}.json"
                written[name] = _write(out_dir / "tracker" / "updates" / rep / f"{c['domain']}.json", updates_payload(doc))
    return written


if __name__ == "__main__":
    raise SystemExit(main())
