"""Structured form of the signal hierarchy: context/signals/hierarchy.json.

Two producers share one shape:
  * `from_stats(...)`     called by ara.signals.backtest._write_outputs on a fresh run (rows + stats in memory);
  * `from_markdown(...)`  rebuilds the same JSON from an existing HIERARCHY.md without rerunning the backtest.

Company display data (name, domain, logo, industry, HQ country, headcount, LinkedIn) comes from ONE batched
Crustdata company_search on `crustdata_company_id in [...]` (~0.03 cr/row). The raw response is kept in
context/signals/companies.crustdata.json; ids already in that file are never fetched again.

CLI: .venv/bin/python -m ara.signals.hierarchy_json [--no-fetch]   (rebuilds hierarchy.json from HIERARCHY.md)
"""
from __future__ import annotations

import argparse
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ara.config import settings

log = logging.getLogger(__name__)

__all__ = ["SIGNALS_DIR", "CACHE_NAME", "from_markdown", "from_stats", "load_company_info", "pair_controls", "parse_markdown",
           "write_json", "label_for"]

SIGNALS_DIR = settings.context_dir / "signals"
CACHE_NAME = "companies.crustdata.json"
COMPANY_FIELDS = ["crustdata_company_id", "basic_info", "headcount.total", "locations", "taxonomy.professional_network_industry"]


# ---------------------------------------------------------------- shared helpers
def label_for(support: int, lift: float | None, p_value: float | None) -> str:
    """Same rule as the markdown writer in backtest._write_outputs."""
    if (lift or 0) > 1.0:
        return "hypothesis" if support < 6 else ("predictive" if (p_value or 1) < 0.1 else "weak")
    return "hypothesis" if support < 6 else "not predictive"


def pair_controls(companies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Set `paired_with` on each control: the customer it was matched to by the same conversion date.

    The backtest emits a customer followed by its controls, so the nearest preceding customer with the same
    conversion date wins (two customers can share a date). Falls back to any customer with that date."""
    last_by_date: dict[str, str] = {}
    any_by_date: dict[str, str] = {}
    for c in companies:
        if c.get("is_customer"):
            any_by_date.setdefault(c["conversion_date"], c["slug"])
    last_customer: dict[str, Any] | None = None
    for c in companies:
        if c.get("is_customer"):
            last_customer = c
            last_by_date[c["conversion_date"]] = c["slug"]
            c.setdefault("paired_with", None)
            continue
        if c.get("paired_with"):
            continue
        if last_customer is not None and last_customer["conversion_date"] == c["conversion_date"]:
            c["paired_with"] = last_customer["slug"]
        else:
            c["paired_with"] = last_by_date.get(c["conversion_date"]) or any_by_date.get(c["conversion_date"])
    return companies


def _num(s: str) -> float | None:
    s = s.strip()
    if s in ("", "n/a", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _int(s: str) -> int | None:
    v = _num(s)
    return int(v) if v is not None else None


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _section(md: str, heading: str) -> list[str]:
    """Table body lines (header and separator removed) under `## <heading>`."""
    m = re.search(rf"^## {re.escape(heading)}.*?$", md, re.M)
    if not m:
        return []
    rest = md[m.end():]
    nxt = re.search(r"^## ", rest, re.M)
    body = rest[: nxt.start()] if nxt else rest
    rows = [ln for ln in body.splitlines() if ln.strip().startswith("|")]
    return rows[2:]


# ---------------------------------------------------------------- markdown -> dict
def parse_markdown(md: str) -> dict[str, Any]:
    """HIERARCHY.md -> {generated_at, meta, ranked, not_predictive, companies, definitions}. No company display data."""
    meta: dict[str, Any] = {"customers": None, "controls": None, "window_days": None, "credits": None, "note": None}
    generated_at = None
    hm = re.search(r"^Generated (\S+) \| customers (\d+) \| controls (\d+) \| window (\d+) days.*?credits this run: ([\d.]+)", md, re.M)
    if hm:
        generated_at = hm.group(1)
        meta.update(customers=int(hm.group(2)), controls=int(hm.group(3)), window_days=int(hm.group(4)), credits=float(hm.group(5)))
    nm = re.search(r"^\*\*Note:\*\* (.+)$", md, re.M)
    if nm:
        meta["note"] = nm.group(1).strip()

    definitions: dict[str, str] = {}
    for dm in re.finditer(r"^- `([a-z_]+)`(?: \(class `[a-z_]+`\))?: (.+)$", md, re.M):
        definitions[dm.group(1)] = dm.group(2).strip()

    def feat(feature: str, cls: str, pc: str, pk: str, lift: str, sup: str, fp: str, lead: str | None, label: str, rank: int | None) -> dict:
        row = {"feature": feature, "class": None if cls in ("-", "") else cls, "p_customer": _num(pc), "p_control": _num(pk),
               "lift": _num(lift), "support": _int(sup) or 0, "fisher_p": _num(fp),
               "median_lead_days": _int(lead) if lead is not None else None, "label": label,
               "definition": definitions.get(feature)}
        if rank is not None:
            row = {"rank": rank, **row}
        return row

    ranked = []
    for ln in _section(md, "Ranked"):
        c = _cells(ln)
        if len(c) >= 10 and c[1] != "none":
            ranked.append(feat(c[1], c[2], c[3], c[4], c[5], c[6], c[7], c[8], c[9], _int(c[0])))
    not_predictive = []
    for ln in _section(md, "Not predictive"):
        c = _cells(ln)
        if len(c) >= 8:
            not_predictive.append(feat(c[0], c[1], c[2], c[3], c[4], c[5], c[6], None, c[7], None))

    companies = []
    for ln in _section(md, "Companies"):
        c = _cells(ln)
        if len(c) < 6:
            continue
        slug, cust, conv, cid, present, err = c[:6]
        is_customer = cust == "yes"
        companies.append({
            "slug": slug, "is_customer": is_customer, "paired_with": None, "conversion_date": conv,
            "crustdata_id": _int(cid), "domain": None if is_customer else (slug.split(":", 1)[1] if slug.startswith("ctrl:") else None),
            "features_present": [] if present in ("-", "") else [f.strip() for f in present.split(",") if f.strip()],
            "error": err or None,
        })
    pair_controls(companies)
    return {"generated_at": generated_at, "meta": meta, "ranked": ranked, "not_predictive": not_predictive,
            "companies": companies, "definitions": definitions}


# ---------------------------------------------------------------- Crustdata company display data
def _cache_path(out_dir: Path) -> Path:
    return Path(out_dir) / CACHE_NAME


def _read_cache(out_dir: Path) -> dict[str, Any]:
    p = _cache_path(out_dir)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"fetches": [], "companies": {}}


def load_company_info(ids: list[int], out_dir: Path = SIGNALS_DIR, fetch: bool = True) -> tuple[dict[int, dict], float]:
    """crustdata_company_id -> raw company row. Missing ids are fetched in ONE company_search (when fetch=True).
    Returns (rows by id, credits spent by this call)."""
    cache = _read_cache(out_dir)
    have = {int(k): v for k, v in (cache.get("companies") or {}).items()}
    missing = sorted({int(i) for i in ids if i} - set(have))
    spent = 0.0
    if missing and fetch:
        from ara.adapters.crustdata import get_crustdata, in_
        cd = get_crustdata()
        before = cd.ledger.crustdata_credits
        res = cd.company_search(in_("crustdata_company_id", missing), fields=COMPANY_FIELDS, limit=max(25, len(missing)))
        spent = cd.ledger.crustdata_credits - before
        for row in res.get("companies") or []:
            if row.get("crustdata_company_id"):
                have[int(row["crustdata_company_id"])] = row
        cache.setdefault("fetches", []).append({
            "fetched_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "endpoint": "/company/search",
            "fields": COMPANY_FIELDS, "ids": missing, "returned": len(res.get("companies") or []),
            "total_count": res.get("total_count"), "credits": round(spent, 4)})
        cache["companies"] = {str(k): have[k] for k in sorted(have)}
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        _cache_path(out_dir).write_text(json.dumps(cache, indent=1, ensure_ascii=False), encoding="utf-8")
        log.info("company_search %d ids -> %d rows, %.2f credits", len(missing), len(res.get("companies") or []), spent)
    return have, spent


def _display(raw: dict | None) -> dict[str, Any]:
    raw = raw or {}
    bi = raw.get("basic_info") or {}
    loc = raw.get("locations") or {}
    hc = (raw.get("headcount") or {}).get("total")
    industry = (raw.get("taxonomy") or {}).get("professional_network_industry")
    if not industry:
        inds = bi.get("industries") or []
        industry = inds[0] if isinstance(inds, list) and inds else None
    return {"name": bi.get("name") or None, "domain": (bi.get("primary_domain") or "").lower() or None,
            "logo_url": bi.get("logo_permalink") or None, "industry": industry or None, "country": loc.get("country") or None,
            "headcount": int(hc) if isinstance(hc, (int, float)) else None, "linkedin_url": bi.get("professional_network_url") or None}


def _customer_domains() -> dict[str, dict]:
    """slug -> customers.yaml entry (the domain the rest of the console uses for a customer)."""
    import yaml
    p = settings.context_dir / "customers.yaml"
    if not p.exists():
        return {}
    data = yaml.safe_load(p.read_text()) or {}
    return {c["slug"]: c for c in data.get("customers", []) if c.get("slug")}


def _attach(companies: list[dict[str, Any]], info: dict[int, dict]) -> list[str]:
    """Fill display fields in place; return slugs Crustdata could not resolve."""
    custs = _customer_domains()
    unresolved = []
    out = []
    for c in companies:
        raw = info.get(c["crustdata_id"]) if c.get("crustdata_id") else None
        d = _display(raw)
        if raw is None:
            unresolved.append(c["slug"])
        known = custs.get(c["slug"], {})
        # Keep the console's domain for a customer (logos and dossiers are keyed on it); controls use their slug's domain.
        domain = (known.get("domain") or c.get("domain") or d["domain"] or None)
        name = d["name"] or known.get("name") or domain or c["slug"]
        out.append({"slug": c["slug"], "is_customer": c["is_customer"], "paired_with": c.get("paired_with"),
                    "conversion_date": c["conversion_date"], "crustdata_id": c.get("crustdata_id"), "name": name,
                    "domain": domain, "logo_url": d["logo_url"], "industry": d["industry"], "country": d["country"],
                    "headcount": d["headcount"], "linkedin_url": d["linkedin_url"],
                    "features_present": c.get("features_present") or [], "error": c.get("error")})
    companies[:] = out
    return unresolved


# ---------------------------------------------------------------- builders
def from_markdown(md: str, out_dir: Path = SIGNALS_DIR, fetch: bool = True) -> dict[str, Any]:
    doc = parse_markdown(md)
    info, spent = load_company_info([c["crustdata_id"] for c in doc["companies"] if c.get("crustdata_id")], out_dir, fetch)
    unresolved = _attach(doc["companies"], info)
    doc["meta"]["company_info_credits"] = round(spent, 4)
    doc["meta"]["company_info_source"] = f"context/signals/{CACHE_NAME} (Crustdata /company/search by crustdata_company_id)"
    doc["meta"]["unresolved"] = unresolved
    doc.pop("definitions", None)
    return doc


def from_stats(stats: dict[str, dict[str, Any]], rows: list[Any], spent: float, note: str | None, window_days: int,
               features: dict[str, tuple[str | None, str]], out_dir: Path = SIGNALS_DIR, fetch: bool = True,
               generated_at: str | None = None) -> dict[str, Any]:
    """Structured hierarchy from a live backtest run (rows are backtest.CompanyRow)."""
    order = sorted(stats.items(), key=lambda kv: (-(kv[1]["lift"] or 0), kv[1]["p_value"] if kv[1]["p_value"] is not None else 1.0))

    def r2(v: Any, nd: int = 4) -> Any:
        return round(v, nd) if isinstance(v, float) else v

    ranked, notp = [], []
    for k, v in order:
        row = {"feature": k, "class": v["class"], "p_customer": r2(v["p_customer"]), "p_control": r2(v["p_control"]),
               "lift": r2(v["lift"]), "support": v["support"], "fisher_p": r2(v["p_value"]), "median_lead_days": v["median_lead_days"],
               "label": label_for(v["support"], v["lift"], v["p_value"]), "definition": features.get(k, (None, None))[1]}
        if (v["lift"] or 0) > 1.0:
            ranked.append({"rank": len(ranked) + 1, **row})
        else:
            notp.append(row)
    companies = [{"slug": r.slug, "is_customer": r.is_customer, "paired_with": getattr(r, "paired_with", None),
                  "conversion_date": r.conversion_date.isoformat(), "crustdata_id": r.company_id,
                  "domain": r.domain, "features_present": [k for k, ok in r.features.items() if ok], "error": r.error} for r in rows]
    pair_controls(companies)
    try:
        info, extra = load_company_info([c["crustdata_id"] for c in companies if c["crustdata_id"]], out_dir, fetch)
    except Exception as e:  # noqa: BLE001
        log.warning("company display data unavailable: %s", e)
        info, extra = {}, 0.0
    unresolved = _attach(companies, info)
    return {"generated_at": generated_at or datetime.now().replace(microsecond=0).isoformat(),
            "meta": {"customers": sum(1 for r in rows if r.is_customer and not r.error),
                     "controls": sum(1 for r in rows if not r.is_customer and not r.error),
                     "window_days": window_days, "credits": round(spent, 2), "note": note,
                     "company_info_credits": round(extra, 4),
                     "company_info_source": f"context/signals/{CACHE_NAME} (Crustdata /company/search by crustdata_company_id)",
                     "unresolved": unresolved},
            "ranked": ranked, "not_predictive": notp, "companies": companies}


def write_json(doc: dict[str, Any], out_dir: Path = SIGNALS_DIR) -> Path:
    p = Path(out_dir) / "hierarchy.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Rebuild context/signals/hierarchy.json from HIERARCHY.md (no backtest rerun).")
    ap.add_argument("--dir", type=Path, default=SIGNALS_DIR)
    ap.add_argument("--no-fetch", action="store_true", help="use only the cached Crustdata company rows")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    doc = from_markdown((a.dir / "HIERARCHY.md").read_text(encoding="utf-8"), a.dir, fetch=not a.no_fetch)
    p = write_json(doc, a.dir)
    print(f"wrote {p}: {len(doc['ranked'])} ranked, {len(doc['not_predictive'])} not predictive, {len(doc['companies'])} companies; "
          f"company info credits {doc['meta']['company_info_credits']}; unresolved {doc['meta']['unresolved']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
