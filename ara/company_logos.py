"""Sharper company logos from Crustdata for the domains whose favicon is missing or tiny.

web/scripts/fetch-logos.mjs (npm run logos) saves a favicon for every domain the console shows. Some sites only
publish a 16 or 32 px icon, which looks smudged in a 36 px tile, and some publish none. For those domains this module
takes Crustdata's company logo instead:
  1. logo_permalink rows already in .cache and context/signals/companies.crustdata.json (free);
  2. ONE company_search on basic_info.primary_domain in [...] for the rest (~0.03 credits per company found).
Raw rows are kept in fixtures/live/company_logos.json (gitignored). Each logo replaces web/public/logos/<domain>.*;
run `cd web && npm run logos` afterwards so lib/logos.generated.ts picks up the new file extension.

CLI: .venv/bin/python -m ara.company_logos [--min-px 48] [--no-fetch] [--domain d ...]
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ara.config import settings

log = logging.getLogger(__name__)

__all__ = ["low_res_domains", "cached_logos", "run", "main"]

LOGOS = settings.root / "web" / "public" / "logos"
GENERATED = settings.root / "web" / "lib" / "logos.generated.ts"
LEDGER = settings.fixtures_dir / "live" / "company_logos.json"
FIELDS = ["crustdata_company_id", "basic_info"]


def _width(p: Path) -> int | None:
    if not shutil.which("sips"):
        return None
    out = subprocess.run(["sips", "-g", "pixelWidth", str(p)], capture_output=True, text=True).stdout
    m = re.search(r"pixelWidth: (\d+)", out)
    return int(m.group(1)) if m else None


def low_res_domains(min_px: int) -> list[str]:
    """Domains with a saved logo narrower than `min_px`, plus the ones the favicon script found nothing for."""
    out = []
    for f in sorted(LOGOS.iterdir()) if LOGOS.is_dir() else []:
        w = _width(f)
        if w is not None and w < min_px:
            out.append(f.name.rsplit(".", 1)[0])
    if GENERATED.exists():
        block = GENERATED.read_text(encoding="utf-8").split("NO_LOGO", 1)[-1].split("]);", 1)[0]
        out += re.findall(r'"([a-z0-9.-]+\.[a-z]{2,})"', block)
    return sorted(set(out))


def _norm(d: str | None) -> str:
    return (d or "").strip().lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").split("/")[0]


def _score(domain: str, name: str | None) -> int:
    """How surely a company row is the domain's own company, not a subsidiary or an acquisition sharing the domain."""
    n = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    stem = re.sub(r"[^a-z0-9]", "", domain.split(".")[0])
    low = (name or "").lower()
    school = bool(re.search(r"\.edu$|\.edu\.[a-z]{2}$|\.ac\.[a-z]{2}$", domain))
    if re.search(r"acquired|a .* company|\bby\b|recruiting|israel|analytics|\.org", low) or ("university" in low and not school):
        return 0
    if n == stem or n == stem + "inc" or n.startswith(stem):
        return 3
    return 2 if stem in n else 1


def cached_logos(domains: set[str]) -> dict[str, str]:
    """domain -> logo permalink from the best-named company row Crustdata has for it (cache, backtest file, ledger)."""
    best: dict[str, tuple[int, str]] = {}

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            logo = x.get("logo_permalink")
            if isinstance(logo, str) and logo:
                doms = {_norm(x.get("primary_domain"))} | {_norm(d) for d in (x.get("all_domains") or []) if isinstance(d, str)}
                for d in doms & domains:
                    sc = _score(d, x.get("name")) - (0 if _norm(x.get("primary_domain")) == d else 1)
                    if sc > 0 and (d not in best or sc > best[d][0]):
                        best[d] = (sc, logo)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    for f in sorted(Path(settings.cache_dir).glob("crustdata.company.*/*.json")):
        try:
            walk(json.loads(f.read_text(encoding="utf-8")).get("response"))
        except (OSError, ValueError, AttributeError):
            continue
    extra = settings.context_dir / "signals" / "companies.crustdata.json"
    if extra.exists():
        walk(json.loads(extra.read_text(encoding="utf-8")))
    if LEDGER.exists():
        walk(json.loads(LEDGER.read_text(encoding="utf-8")).get("companies"))
    # employer and school logos carried on the sample contacts' careers (person_enrich / company identify permalinks)
    for f in sorted((settings.root / "samples").glob("*/contacts.json")):
        try:
            rows = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for c in rows:
            bg = c.get("background") or {}
            for r in (bg.get("roles") or []) + (bg.get("schools") or []):
                d, logo = _norm(r.get("domain")), r.get("logo_url")
                if d in domains and isinstance(logo, str) and logo and d not in best:
                    best[d] = (1, logo)
    return {d: v[1] for d, v in best.items()}


def _search(domains: list[str]) -> tuple[dict[str, str], float]:
    from ara.adapters.crustdata import get_crustdata, in_
    cd = get_crustdata()
    before = cd.ledger.crustdata_credits
    res = cd.company_search(in_("basic_info.primary_domain", domains), fields=FIELDS, limit=max(25, len(domains)))
    spent = round(cd.ledger.crustdata_credits - before, 4)
    rows = res.get("companies") or []
    led = json.loads(LEDGER.read_text(encoding="utf-8")) if LEDGER.exists() else {"companies": [], "fetches": []}
    led["companies"] = (led.get("companies") or []) + rows
    led["fetches"].append({"at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "endpoint": "/company/search",
                           "filter": "basic_info.primary_domain in [...]", "domains": domains, "returned": len(rows), "credits": spent})
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(led, indent=1, ensure_ascii=False), encoding="utf-8")
    return cached_logos(set(domains)), spent


def _save(domain: str, url: str) -> str | None:
    import httpx
    try:
        r = httpx.get(url, timeout=20, follow_redirects=True)
    except httpx.HTTPError:
        return None
    b = r.content
    ext = "jpg" if b[:3] == b"\xff\xd8\xff" else "png" if b[:8] == b"\x89PNG\r\n\x1a\n" else None
    if r.status_code != 200 or not ext or len(b) < 200:
        return None
    for old in LOGOS.glob(f"{domain}.*"):
        old.unlink()
    (LOGOS / f"{domain}.{ext}").write_bytes(b)
    return ext


def run(domains: list[str], fetch: bool) -> dict[str, Any]:
    want = set(domains)
    found = cached_logos(want)
    spent = 0.0
    rest = sorted(want - set(found))
    if fetch and rest:
        got, spent = _search(rest)
        found.update(got)
    saved = {d: _save(d, found[d]) for d in sorted(found)}
    return {"asked": len(want), "from_cache": len(want) - len(rest), "credits": spent,
            "saved": sorted(d for d, e in saved.items() if e), "still_low_res": sorted(want - {d for d, e in saved.items() if e})}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--min-px", type=int, default=48, help="replace saved logos narrower than this (default 48)")
    ap.add_argument("--domain", action="append", help="only these domains")
    ap.add_argument("--no-fetch", action="store_true", help="cache only; spend nothing")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    domains = [_norm(d) for d in args.domain] if args.domain else low_res_domains(args.min_px)
    print(json.dumps(run(domains, not args.no_fetch), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
