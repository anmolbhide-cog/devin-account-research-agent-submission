"""Control dossiers: industry-and-size lookalikes of each Devin customer, backfilled over the same window with the
same sources as the customer dossiers, so ara/signals/patterns.py compares like with like.

Selection (backtest.py's rule): a Crustdata company_search on the customer's professional_network_industry and
employee_count_range, largest headcount first, never a customer and never a control already used. Pairs the first
backtest made (context/signals/hierarchy.json, `paired_with`) are kept. The list lives in
context/signals/controls.yaml so a re-run is free and reproducible.

Build: customer_graph._Builder over the control with the paired customer's conversion date, running the same
stages as a customer dossier minus the three that only make sense for a customer (case study, buying-center
snapshot, narrative). Posts and Devin-mention limits come from the same env knobs as customer dossiers
(ARA_DOSSIER_POST_LIMIT, ARA_DOSSIER_MENTION_LIMIT, ARA_DOSSIER_BUDGET). A control whose window mentions Devin is
written but flagged (`devin_mentions`) and patterns.py excludes it.

Cost: ~0.4 cr to pick a control (company_search rows) and 2-8 cr to build it (enrich 2, hires and jobs 0.03 per
row, posts 0.5 per quote post). `--max-credits` stops starting new builds once the run has spent that much.

CLI: .venv/bin/python -m ara.signals.controls [--max-credits 120] [--only slug,slug] [--force]
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from ara.adapters.crustdata import and_, eq, get_crustdata
from ara.config import settings
from ara.signals.customer_graph import OUT_DIR as CUSTOMERS_DIR
from ara.signals.customer_graph import _Builder, load_customers

log = logging.getLogger(__name__)

__all__ = ["CONTROLS_DIR", "CONTROLS_YAML", "build_control", "load_controls", "select_controls"]

CONTROLS_DIR = settings.context_dir / "signals" / "controls"
CONTROLS_YAML = settings.context_dir / "signals" / "controls.yaml"
HIERARCHY_JSON = settings.context_dir / "signals" / "hierarchy.json"
SEARCH_FIELDS = ["crustdata_company_id", "basic_info.name", "basic_info.primary_domain", "headcount.total"]


def _slug(domain: str) -> str:
    return "ctrl-" + "".join(ch if ch.isalnum() else "-" for ch in domain.lower()).strip("-")


def load_controls(path: Path | None = None) -> list[dict[str, Any]]:
    p = Path(path or CONTROLS_YAML)
    if not p.exists():
        return []
    return (yaml.safe_load(p.read_text()) or {}).get("controls") or []


def _save_controls(rows: list[dict[str, Any]], path: Path | None = None) -> None:
    p = Path(path or CONTROLS_YAML)
    p.parent.mkdir(parents=True, exist_ok=True)
    header = ("# Industry-and-size lookalikes of Devin customers, one per customer, picked by ara/signals/controls.py the way\n"
              "# backtest.py picks them (same Crustdata industry and employee range, largest first). conversion_date_proxy is the\n"
              "# paired customer's date. Never a customer; a control that mentions Devin is flagged in its dossier and excluded.\n")
    p.write_text(header + yaml.safe_dump({"version": 1, "controls": rows}, sort_keys=False, allow_unicode=True, width=120))


def _customer_meta(slug: str) -> dict[str, Any] | None:
    p = CUSTOMERS_DIR / f"{slug}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _backtest_pairs() -> dict[str, dict[str, Any]]:
    """customer slug -> control row from the first backtest's pairing (hierarchy.json), when present."""
    try:
        doc = json.loads(HIERARCHY_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for c in doc.get("companies") or []:
        if not c.get("is_customer") and c.get("paired_with") and c.get("domain") and not c.get("error"):
            out[c["paired_with"]] = {"domain": c["domain"], "name": c.get("name") or c["domain"], "crustdata_company_id": c.get("crustdata_id"),
                                     "source": "backtest pairing (hierarchy.json)"}
    return out


def select_controls(customers: list[dict[str, Any]] | None = None, cd: Any = None, persist: bool = True,
                    only: set[str] | None = None) -> list[dict[str, Any]]:
    """One control per customer that has a dossier. Reuses controls.yaml and the backtest's pairs; searches for the rest."""
    customers = customers if customers is not None else load_customers()
    rows = load_controls()
    have = {r["paired_with"] for r in rows}
    used = {r["domain"].lower() for r in rows} | {c["domain"].lower() for c in customers}
    pairs = _backtest_pairs()
    cd = cd or get_crustdata()
    for c in customers:
        slug = c["slug"]
        if slug in have or (only and slug not in only):
            continue
        meta = _customer_meta(slug)
        if not meta or not meta.get("company_id"):
            continue
        conv = str(c.get("conversion_date_proxy"))[:10]
        industry, size = meta.get("industry_crustdata"), meta.get("employee_range")
        pick = pairs.get(slug)
        if pick and pick["domain"].lower() in used:
            pick = None  # the backtest's control is now a customer, or already serves another customer
        if not pick:
            if not industry or not size:
                log.warning("%s: no industry/size on the dossier; no control", slug)
                continue
            filt = and_(eq("taxonomy.professional_network_industry", industry), eq("basic_info.employee_count_range", size))
            log.info("crustdata.company_search control for %s (%s, %s)", slug, industry, size)
            try:
                res = cd.company_search(filt, fields=SEARCH_FIELDS, limit=8)
            except Exception as e:  # noqa: BLE001
                log.warning("company_search for %s failed: %s", slug, e)
                continue
            cands = sorted(res.get("companies") or [], key=lambda x: float((x.get("headcount") or {}).get("total") or 0), reverse=True)
            for x in cands:
                bi = x.get("basic_info") or {}
                dom = (bi.get("primary_domain") or "").lower()
                if dom and dom not in used and x.get("crustdata_company_id"):
                    pick = {"domain": dom, "name": bi.get("name") or dom, "crustdata_company_id": int(x["crustdata_company_id"]),
                            "source": f"company_search industry={industry!r} size={size!r}, largest first"}
                    break
        if not pick:
            log.warning("%s: no lookalike found", slug)
            continue
        used.add(pick["domain"].lower())
        rows.append({"slug": _slug(pick["domain"]), "name": pick["name"], "domain": pick["domain"], "crustdata_company_id": pick.get("crustdata_company_id"),
                     "paired_with": slug, "conversion_date_proxy": conv, "industry": industry, "employee_range": size, "source": pick["source"]})
        have.add(slug)
    if persist:
        _save_controls(rows)
    return rows


def build_control(row: dict[str, Any], out_dir: Path = CONTROLS_DIR, force: bool = False) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jp = out_dir / f"{row['slug']}.json"
    if jp.exists() and not force:
        return json.loads(jp.read_text(encoding="utf-8"))
    entry = {"slug": row["slug"], "name": row["name"], "domain": row["domain"], "industry": row.get("industry"),
             "conversion_date_proxy": row["conversion_date_proxy"], "source_url": None}
    b = _Builder(entry)
    if row.get("crustdata_company_id"):
        b.company_id = int(row["crustdata_company_id"])
        b.company = {"basic_info": {"name": row["name"]}}
    else:
        b.resolve()
    b.headcount()
    b.hires()
    b.jobs()
    b.posts()
    b.news()
    b.filings()
    bi = b.company.get("basic_info") or {}
    mentions = [asdict(e) for e in b.events if e.source == "devin_mention"]
    doc = {"slug": row["slug"], "name": bi.get("name") or row["name"], "domain": row["domain"], "is_customer": False, "paired_with": row["paired_with"],
           "industry": row.get("industry"), "industry_crustdata": (b.company.get("taxonomy") or {}).get("professional_network_industry") or row.get("industry"),
           "employee_range": bi.get("employee_count_range") or row.get("employee_range"), "company_id": b.company_id,
           "conversion_date": b.conv.isoformat(), "window_start": b.start.isoformat(), "devin_mentions": mentions,
           "events": [asdict(e) for e in b.events], "credits": round(b.spent, 2), "errors": b.errors, "built_at": date.today().isoformat()}
    jp.write_text(json.dumps(doc, indent=2, default=str), encoding="utf-8")
    return doc


def main() -> None:
    ap = argparse.ArgumentParser(description="Pick and build control dossiers for the deal-pattern analysis.")
    ap.add_argument("--max-credits", type=float, default=120.0, help="stop starting new builds past this many credits in this run")
    ap.add_argument("--only", help="comma-separated customer slugs to pair and build")
    ap.add_argument("--select-only", action="store_true", help="pick controls, build nothing")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cd = get_crustdata()
    start = cd.ledger.crustdata_credits
    only = {s.strip() for s in a.only.split(",")} if a.only else None
    customers = load_customers()
    if a.select_only:
        rows = select_controls(customers, cd=cd, only=only)
        print(f"{len(rows)} controls listed in {CONTROLS_YAML} ({cd.ledger.crustdata_credits - start:.2f} cr to pick)", file=sys.stderr)
        return
    # One customer at a time, firm-dated customers first (a logo-page date is approximate, so its control's window
    # is too), so selection credits are only spent on controls that get built before the cap.
    order = sorted(customers, key=lambda c: ("approximate" in str(c.get("date_basis") or "").lower(), customers.index(c)))
    built = 0
    for c in order:
        if only and c["slug"] not in only:
            continue
        spent = cd.ledger.crustdata_credits - start
        if spent >= a.max_credits:
            print(f"stopping: {spent:.2f} credits spent >= {a.max_credits}", file=sys.stderr)
            break
        rows = select_controls(customers, cd=cd, only={c["slug"]})
        r = next((x for x in rows if x["paired_with"] == c["slug"]), None)
        if not r:
            continue
        if (CONTROLS_DIR / f"{r['slug']}.json").exists() and not a.force:
            continue
        try:
            d = build_control(r, force=a.force)
            built += 1
            print(f"{r['slug']} (for {r['paired_with']}): {len(d['events'])} events, {d['credits']} cr, mentions={len(d['devin_mentions'])}, errors={len(d['errors'])}", file=sys.stderr)
        except Exception as e:  # noqa: BLE001
            print(f"{r['slug']}: FAILED {e}", file=sys.stderr)
    print(f"built {built}; run spent {cd.ledger.crustdata_credits - start:.2f} credits", file=sys.stderr)


if __name__ == "__main__":
    main()
