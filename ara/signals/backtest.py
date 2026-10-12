"""Signal backtest: which taxonomy classes were present at Devin customers in the 180 days before conversion,
versus industry/size lookalike controls at the same date.

Sources (cost): Crustdata identify (free), company_enrich headcount+funding (1 cr/company), person_search
(~0.03 cr/profile, 3 queries/company), social_post_search (0.5 cr/post, limit 1, 2 queries/company),
company_search for controls (~0.03 cr/row). Roughly 2.5 cr per company. Budget guard stops the run at
BUDGET_CREDITS spent in this run and writes partial results with a note.

Inferred: nothing. Every feature is a boolean computed from a Crustdata field; lift / Fisher p are statistics
over those booleans. Conversion dates are proxies (see context/customers.yaml date_basis).

CLI: .venv/bin/python -m ara.signals.backtest --n 8 --controls 1 [--customers context/customers.yaml] [--out context/signals]
"""
from __future__ import annotations

import argparse
import logging
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from ara.adapters.crustdata import and_, eq, fuzzy, get_crustdata, gte, in_, literal, lte, or_
from ara.config import settings
from ara.researchers.signals import load_taxonomy

log = logging.getLogger(__name__)

__all__ = ["BUDGET_CREDITS", "FEATURES", "WINDOW_DAYS", "backtest"]

WINDOW_DAYS = 180
BUDGET_CREDITS = 100.0
HEADCOUNT_UP = 0.05
HEADCOUNT_DOWN = -0.03
LEADER_SENIORITY = ["CXO", "Vice President", "Director"]
PEOPLE_FIELDS = ["basic_profile.name", "basic_profile.current_title", "basic_profile.headline",
                 "experience.employment_details.current.start_date"]
# feature key -> (taxonomy class it backs or None, description)
FEATURES: dict[str, tuple[str | None, str]] = {
    "new_leader_champion_role": ("new_leader_champion_role", "VP/Director/CXO in Engineering & Technology started inside the window"),
    "devex_platform_org": ("devex_platform_org", "leader with Developer Experience / Platform Engineering / Productivity in headline present by conversion"),
    "applied_ai_team": ("applied_ai_team", "leader with Applied AI / AI Engineering / AI CoE in headline present by conversion"),
    "headcount_acceleration": (None, "total headcount grew more than 5% over the 180 days before conversion"),
    "hiring_freeze_or_cut": ("efficiency_pressure", "total headcount fell more than 3% over the 180 days before conversion (proxy for efficiency pressure)"),
    "funding_event": (None, "last fundraise date inside the window"),
    "ai_native_mandate": ("ai_native_mandate", "employee LinkedIn post inside the window matching AI-first / coding agents / AI-native keywords"),
    "modernization_program": ("modernization_program", "employee LinkedIn post inside the window matching COBOL / mainframe / modernization keywords"),
}
POST_KEYWORDS = {
    "ai_native_mandate": ["AI-first", "coding agents", "AI-native"],
    "modernization_program": ["COBOL", "mainframe", "legacy modernization"],
}


@dataclass
class CompanyRow:
    slug: str
    name: str
    domain: str
    company_id: int | None
    is_customer: bool
    conversion_date: date
    industry: str | None = None
    employee_range: str | None = None
    features: dict[str, bool] = field(default_factory=dict)
    feature_dates: dict[str, str] = field(default_factory=dict)
    error: str | None = None
    paired_with: str | None = None  # controls only: slug of the customer this control was matched to


class BudgetExceeded(RuntimeError):
    pass


class _Runner:
    def __init__(self, taxonomy: dict) -> None:
        self.cd = get_crustdata()
        self.credits0 = self.cd.ledger.crustdata_credits
        self.tax = taxonomy
        self.devex_kw = taxonomy["devex_platform_org"].keywords[:6]
        self.ai_kw = taxonomy["applied_ai_team"].keywords[:6]

    @property
    def spent(self) -> float:
        return self.cd.ledger.crustdata_credits - self.credits0

    def guard(self) -> None:
        if self.spent > BUDGET_CREDITS:
            raise BudgetExceeded(f"spent {self.spent:.1f} credits > {BUDGET_CREDITS}")

    # ---- resolution ----
    def identify(self, domain: str) -> dict | None:
        log.info("crustdata.identify %s", domain)
        try:
            out = self.cd.identify(domain=domain)
            return out[0]["matches"][0]["company_data"]
        except Exception as e:  # noqa: BLE001
            log.warning("identify %s failed: %s", domain, e)
            return None

    def controls_for(self, row: CompanyRow, exclude: set[str], n: int) -> list[CompanyRow]:
        if not row.industry or not row.employee_range or n <= 0:
            return []
        filt = and_(eq("taxonomy.professional_network_industry", row.industry), eq("basic_info.employee_count_range", row.employee_range))
        log.info("crustdata.company_search controls for %s (%s, %s)", row.slug, row.industry, row.employee_range)
        try:
            res = self.cd.company_search(filt, fields=["crustdata_company_id", "basic_info.name", "basic_info.primary_domain", "headcount.total"],
                                         limit=n + 12)
        except Exception as e:  # noqa: BLE001
            log.warning("company_search failed: %s", e)
            return []
        # prefer the largest lookalikes (closest to a named customer in scale); never reuse a control or a customer
        rows = sorted(res.get("companies", []) or [], key=lambda c: float((c.get("headcount") or {}).get("total") or 0), reverse=True)
        out = []
        for c in rows:
            bi = c.get("basic_info") or {}
            dom = (bi.get("primary_domain") or "").lower()
            if not dom or dom in exclude or not c.get("crustdata_company_id"):
                continue
            exclude.add(dom)
            out.append(CompanyRow(slug=f"ctrl:{dom}", name=bi.get("name") or dom, domain=dom, company_id=int(c["crustdata_company_id"]),
                                  is_customer=False, conversion_date=row.conversion_date, industry=row.industry, employee_range=row.employee_range,
                                  paired_with=row.slug))
            if len(out) >= n:
                break
        return out

    # ---- features ----
    def _people(self, filt: dict) -> tuple[int, list[str]]:
        res = self.cd.person_search(filt, fields=PEOPLE_FIELDS, limit=3)
        total = int(res.get("total_count") or len(res.get("profiles") or []))
        dates = []
        for p in res.get("profiles") or []:
            cur = ((p.get("experience") or {}).get("employment_details") or {}).get("current") or []
            if cur and cur[0].get("start_date"):
                dates.append(str(cur[0]["start_date"])[:10])
        return total, dates

    def features(self, row: CompanyRow) -> None:
        cid, conv = row.company_id, row.conversion_date
        if not cid:
            row.error = "unresolved"
            return
        start = (conv - timedelta(days=WINDOW_DAYS)).isoformat()
        end = conv.isoformat()
        base = eq("experience.employment_details.current.company_id", cid)
        # new leader in window
        try:
            n, dates = self._people(and_(base, eq("basic_profile.normalized_title.department", "Engineering & Technology"),
                                         in_("experience.employment_details.current.seniority_level", LEADER_SENIORITY),
                                         gte("experience.employment_details.current.start_date", start),
                                         lte("experience.employment_details.current.start_date", end)))
            row.features["new_leader_champion_role"] = n > 0
            if dates:
                row.feature_dates["new_leader_champion_role"] = min(dates)
        except Exception as e:  # noqa: BLE001
            log.warning("%s new_leader: %s", row.slug, e)
        # devex / applied ai present by conversion
        for key, kws in (("devex_platform_org", self.devex_kw), ("applied_ai_team", self.ai_kw)):
            try:
                n, dates = self._people(and_(base, in_("experience.employment_details.current.seniority_level", LEADER_SENIORITY + ["Experienced Manager"]),
                                             lte("experience.employment_details.current.start_date", end),
                                             or_(*[fuzzy("basic_profile.headline", k) for k in kws])))
                row.features[key] = n > 0
                if dates:
                    d = max(dates)  # most recent qualifying hire before conversion
                    if (conv - date.fromisoformat(d)).days <= 365:
                        row.feature_dates[key] = d
            except Exception as e:  # noqa: BLE001
                log.warning("%s %s: %s", row.slug, key, e)
        self.guard()
        # headcount + funding
        try:
            log.info("crustdata.company_enrich %s", row.slug)
            data = self.cd.company_enrich(cid, fields=["headcount.timeseries", "funding.last_fundraise_date"]) or {}
            ts = (data.get("headcount") or {}).get("timeseries") or []
            g = _growth(ts, conv - timedelta(days=WINDOW_DAYS), conv)
            if g is not None:
                row.features["headcount_acceleration"] = g > HEADCOUNT_UP
                row.features["hiring_freeze_or_cut"] = g < HEADCOUNT_DOWN
            lf = ((data.get("funding") or {}).get("last_fundraise_date") or "")[:10]
            if lf:
                row.features["funding_event"] = start <= lf <= end
                if row.features["funding_event"]:
                    row.feature_dates["funding_event"] = lf
        except Exception as e:  # noqa: BLE001
            log.warning("%s enrich: %s", row.slug, e)
        self.guard()
        # posts
        for key, kws in POST_KEYWORDS.items():
            try:
                filt = and_(eq("actor.company_name", row.name), gte("date_posted", start), lte("date_posted", end),
                            or_(*[literal("text", k) for k in kws]))
                log.info("crustdata.social_post_search %s %s", row.slug, key)
                res = self.cd.social_post_search(filt, fields=["share_url", "date_posted"], limit=1,
                                                 sorts=[{"field": "date_posted", "order": "asc"}])
                posts = res.get("posts") or []
                total = int(res.get("total_count") or len(posts))
                row.features[key] = total > 0
                if posts and posts[0].get("date_posted"):
                    row.feature_dates[key] = str(posts[0]["date_posted"])[:10]
            except Exception as e:  # noqa: BLE001
                log.warning("%s posts %s: %s", row.slug, key, e)
        self.guard()


def _growth(ts: list[dict], start: date, end: date) -> float | None:
    pts = []
    for p in ts:
        try:
            pts.append((date.fromisoformat(str(p["date"])[:10]), float(p["employee_count"])))
        except (KeyError, ValueError, TypeError):
            continue
    if len(pts) < 2:
        return None
    pts.sort()

    def nearest(d: date) -> tuple[date, float] | None:
        best = min(pts, key=lambda x: abs((x[0] - d).days))
        return best if abs((best[0] - d).days) <= 45 else None

    a, b = nearest(start), nearest(end)
    if not a or not b or a[1] <= 0 or a[0] == b[0]:
        return None
    return (b[1] - a[1]) / a[1]


def _fisher(a: int, b: int, c: int, d: int) -> float:
    try:
        from scipy.stats import fisher_exact
        return float(fisher_exact([[a, b], [c, d]], alternative="greater")[1])
    except Exception:  # noqa: BLE001
        return 1.0


def _stats(rows: list[CompanyRow]) -> dict[str, dict[str, Any]]:
    cust = [r for r in rows if r.is_customer and not r.error]
    ctrl = [r for r in rows if not r.is_customer and not r.error]
    out: dict[str, dict[str, Any]] = {}
    for key, (cls, desc) in FEATURES.items():
        cu = [r for r in cust if key in r.features]
        co = [r for r in ctrl if key in r.features]
        hc, hk = sum(r.features[key] for r in cu), sum(r.features[key] for r in co)
        p_c = hc / len(cu) if cu else None
        p_k = hk / len(co) if co else None
        lift = None
        if p_c is not None and p_k is not None:
            lift = ((hc + 0.5) / (len(cu) + 1)) / ((hk + 0.5) / (len(co) + 1))
        p_val = _fisher(hc, len(cu) - hc, hk, len(co) - hk) if cu and co else None
        leads = [(r.conversion_date - date.fromisoformat(r.feature_dates[key])).days for r in cu if key in r.feature_dates and r.features[key]]
        out[key] = {"class": cls, "description": desc, "n_customers": len(cu), "n_controls": len(co), "hits_customers": hc,
                    "hits_controls": hk, "p_customer": p_c, "p_control": p_k, "lift": lift, "support": hc + hk, "p_value": p_val,
                    "median_lead_days": (int(statistics.median(leads)) if leads else None), "window_days": WINDOW_DAYS}
    return out


def _fmt(v: Any, nd: int = 2) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def _write_outputs(out_dir: Path, stats: dict[str, dict[str, Any]], rows: list[CompanyRow], spent: float, note: str | None) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    ranked = sorted(stats.items(), key=lambda kv: (-(kv[1]["lift"] or 0), kv[1]["p_value"] if kv[1]["p_value"] is not None else 1.0))
    pred = [(k, v) for k, v in ranked if (v["lift"] or 0) > 1.0]
    notp = [(k, v) for k, v in ranked if (v["lift"] or 0) <= 1.0]
    n_c = sum(1 for r in rows if r.is_customer and not r.error)
    n_k = sum(1 for r in rows if not r.is_customer and not r.error)
    lines = ["# Signal hierarchy (backtest)", "",
             f"Generated {datetime.now().replace(microsecond=0).isoformat()} | customers {n_c} | controls {n_k} | window {WINDOW_DAYS} days before conversion proxy | Crustdata credits this run: {spent:.2f}", ""]
    if note:
        lines += [f"**Note:** {note}", ""]
    lines += ["Lift = smoothed P(feature | customer) / P(feature | control). Fisher exact is one-sided (greater). "
              "Rows with support < 6 are labelled *hypothesis*: not enough observations to rank on.", "",
              "## Ranked (lift > 1)", "",
              "| rank | feature | class | p_customer | p_control | lift | support | fisher p | median lead (days) | label |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for i, (k, v) in enumerate(pred, 1):
        label = "hypothesis" if v["support"] < 6 else ("predictive" if (v["p_value"] or 1) < 0.1 else "weak")
        lines.append(f"| {i} | {k} | {v['class'] or '-'} | {_fmt(v['p_customer'])} | {_fmt(v['p_control'])} | {_fmt(v['lift'])} | {v['support']} | {_fmt(v['p_value'], 3)} | {_fmt(v['median_lead_days'])} | {label} |")
    if not pred:
        lines.append("| - | none | | | | | | | | |")
    lines += ["", "## Not predictive (lift <= 1 or no data)", "",
              "| feature | class | p_customer | p_control | lift | support | fisher p | label |", "|---|---|---|---|---|---|---|---|"]
    for k, v in notp:
        label = "hypothesis" if v["support"] < 6 else "not predictive"
        lines.append(f"| {k} | {v['class'] or '-'} | {_fmt(v['p_customer'])} | {_fmt(v['p_control'])} | {_fmt(v['lift'])} | {v['support']} | {_fmt(v['p_value'], 3)} | {label} |")
    lines += ["", "## Feature definitions", ""]
    for k, (cls, desc) in FEATURES.items():
        lines.append(f"- `{k}`" + (f" (class `{cls}`)" if cls else "") + f": {desc}")
    lines += ["", "## Companies", "", "| slug | customer | conversion proxy | id | features present | error |", "|---|---|---|---|---|---|"]
    for r in rows:
        present = ", ".join(k for k, v in r.features.items() if v) or "-"
        lines.append(f"| {r.slug} | {'yes' if r.is_customer else 'control'} | {r.conversion_date.isoformat()} | {r.company_id or '-'} | {present} | {r.error or ''} |")
    (out_dir / "HIERARCHY.md").write_text("\n".join(lines) + "\n")
    weights = {}
    for k, v in stats.items():
        override = None
        if v["support"] >= 6 and v["lift"] is not None and v["lift"] < 0.8 and v["class"]:
            override = max(1, int(_ceiling_of(v["class"])) - 1)
        weights[v["class"] or k] = {"feature": k, "lift": (round(v["lift"], 3) if v["lift"] is not None else None), "support": v["support"],
                                   "p_value": (round(v["p_value"], 4) if v["p_value"] is not None else None), "window_days": WINDOW_DAYS,
                                   "median_lead_days": v["median_lead_days"], "ceiling_override": override}
    (out_dir / "weights.yaml").write_text(yaml.safe_dump({"generated": datetime.now().replace(microsecond=0).isoformat(), "note": note,
                                                           "credits": round(spent, 2), "weights": weights}, sort_keys=False))
    # Structured twin of HIERARCHY.md for the console (company names/logos via one batched, cached company_search).
    from ara.signals.hierarchy_json import from_stats, write_json
    write_json(from_stats(stats, rows, spent, note, WINDOW_DAYS, FEATURES, out_dir), out_dir)


def _ceiling_of(cls: str) -> int:
    try:
        return load_taxonomy()[cls].ceiling
    except Exception:  # noqa: BLE001
        return 3


def backtest(customers_path: Path, out_dir: Path, n_customers: int | None = None, controls_per_customer: int = 2) -> dict:
    """Run the backtest, write out_dir/HIERARCHY.md, out_dir/hierarchy.json and out_dir/weights.yaml, return {stats, rows, credits, note}."""
    customers_path, out_dir = Path(customers_path), Path(out_dir)
    data = yaml.safe_load(customers_path.read_text())
    custs = data.get("customers", [])
    if n_customers:
        custs = custs[:n_customers]
    taxonomy = load_taxonomy()
    run = _Runner(taxonomy)
    customer_domains = {c["domain"].lower() for c in data.get("customers", [])}  # grows with used controls
    rows: list[CompanyRow] = []
    note: str | None = None
    try:
        for c in custs:
            conv = date.fromisoformat(str(c["conversion_date_proxy"])[:10])
            row = CompanyRow(slug=c["slug"], name=c["name"], domain=c["domain"], company_id=None, is_customer=True, conversion_date=conv)
            info = run.identify(c["domain"])
            if info:
                bi = info.get("basic_info") or {}
                row.company_id = int(info.get("crustdata_company_id") or bi.get("crustdata_company_id") or 0) or None
                row.name = bi.get("name") or row.name
                row.employee_range = bi.get("employee_count_range")
                inds = bi.get("industries") or []
                row.industry = inds[0] if isinstance(inds, list) and inds else (inds if isinstance(inds, str) else None)
            rows.append(row)
            run.features(row)
            log.info("%s features=%s", row.slug, {k: v for k, v in row.features.items() if v})
            for ctrl in run.controls_for(row, customer_domains, controls_per_customer):
                rows.append(ctrl)
                run.features(ctrl)
                log.info("%s features=%s", ctrl.slug, {k: v for k, v in ctrl.features.items() if v})
    except BudgetExceeded as e:
        note = f"Budget guard stopped the run early ({e}); results are partial."
        log.warning(note)
    stats = _stats(rows)
    _write_outputs(out_dir, stats, rows, run.spent, note)
    log.info("backtest done: %d rows, %.2f credits -> %s", len(rows), run.spent, out_dir)
    return {"stats": stats, "rows": [r.__dict__ for r in rows], "credits": run.spent, "note": note,
            "hierarchy_path": str(out_dir / "HIERARCHY.md"), "weights_path": str(out_dir / "weights.yaml")}


def main() -> None:
    ap = argparse.ArgumentParser(description="Backtest signal classes against Devin customers vs lookalike controls.")
    ap.add_argument("--n", type=int, default=None, help="number of customers (cheap first pass: 8)")
    ap.add_argument("--controls", type=int, default=2, help="controls per customer")
    ap.add_argument("--customers", type=Path, default=settings.context_dir / "customers.yaml")
    ap.add_argument("--out", type=Path, default=settings.context_dir / "signals")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    res = backtest(a.customers, a.out, n_customers=a.n, controls_per_customer=a.controls)
    print((a.out / "HIERARCHY.md").read_text())
    print(f"credits: {res['credits']:.2f}")


if __name__ == "__main__":
    main()
