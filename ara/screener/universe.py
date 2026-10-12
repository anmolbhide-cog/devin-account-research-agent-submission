"""Screener universes, resolved to Crustdata ids and names.

  fortune1000  context/watchlist/fortune1000.csv; ids from the watcher's latest.json (its stage 1 already resolved
               them), names from context/screener/companies.json, filled by the free company_identify when missing
  tracked      the rep's tracked companies (context/tracker/<rep>/companies.json)
  researched   accounts with at least one ARA run in the facts store

`cd_name` is the company name as Crustdata stores it; the post detector filters `actor.company_name` on it, so it
must be Crustdata's spelling ("Ford Motor Company", "JPMorganChase"), not the Fortune list's.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ara.config import settings

log = logging.getLogger(__name__)

__all__ = ["COMPANIES_PATH", "Target", "load_universe", "resolve_domain", "resolve_targets"]

COMPANIES_PATH = settings.context_dir / "screener" / "companies.json"
UNIVERSES = ("fortune1000", "tracked", "researched")
_lock = threading.Lock()


@dataclass
class Target:
    domain: str
    name: str
    rank: int | None = None
    industry: str = ""
    company_id: int | None = None
    cd_name: str | None = None
    linkedin_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _load_map(path: Path | None = None) -> dict[str, dict[str, Any]]:
    p = Path(path or COMPANIES_PATH)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_map(m: dict[str, dict[str, Any]], path: Path | None = None) -> None:
    p = Path(path or COMPANIES_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dict(sorted(m.items())), indent=0, ensure_ascii=False) + "\n", encoding="utf-8")


def _watcher_ids() -> dict[str, int]:
    try:
        from ara.watcher.store import load_latest
        doc = load_latest() or {}
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for c in doc.get("companies") or []:
        cid = ((c.get("_detail") or {}).get("crustdata_company_id"))
        if c.get("domain") and cid:
            out[c["domain"]] = int(cid)
    return out


def resolve_targets(targets: list[Target], cd: Any = None, persist: bool = True) -> list[Target]:
    """Fill company_id / cd_name / linkedin_url from the persisted map, then the free company_identify
    (by crustdata id for names, by domain for ids). Mutates and returns the list."""
    with _lock:
        m = _load_map()
        changed = False
        for t in targets:
            row = m.get(t.domain) or {}
            t.company_id = t.company_id or row.get("company_id")
            t.cd_name = t.cd_name or row.get("name")
            t.linkedin_url = t.linkedin_url or row.get("linkedin_url")
        need_id = [t for t in targets if not t.company_id]
        need_name = [t for t in targets if t.company_id and not t.cd_name]
        if not need_id and not need_name:
            return targets
        from ara.adapters.crustdata import get_crustdata
        from ara.watcher.pipeline import _pick_match
        cd = cd or get_crustdata()
        for i in range(0, len(need_id), 20):
            chunk = need_id[i:i + 20]
            try:
                rows = cd.identify_by("domains", [t.domain for t in chunk])
            except Exception as e:  # noqa: BLE001
                log.warning("identify by domain failed: %s", e)
                continue
            by_dom = {str(r.get("matched_on") or "").lower().removeprefix("www."): r for r in rows or []}
            for t in chunk:
                r = by_dom.get(t.domain)
                if not r:
                    continue
                cid = _pick_match(t.domain, r.get("matches") or [])
                if not cid:
                    continue
                t.company_id = cid
                for mm in r.get("matches") or []:
                    cdata = mm.get("company_data") or {}
                    if int(cdata.get("crustdata_company_id") or 0) == cid:
                        bi = cdata.get("basic_info") or {}
                        t.cd_name = bi.get("name") or t.cd_name
                        t.linkedin_url = bi.get("professional_network_url") or t.linkedin_url
                if not t.cd_name:
                    need_name.append(t)
        for i in range(0, len(need_name), 20):
            chunk = need_name[i:i + 20]
            try:
                rows = cd.identify_by("crustdata_company_ids", [t.company_id for t in chunk])
            except Exception as e:  # noqa: BLE001
                log.warning("identify by id failed: %s", e)
                continue
            by_id: dict[int, dict[str, Any]] = {}
            for r in rows or []:
                for mm in r.get("matches") or []:
                    cdata = mm.get("company_data") or {}
                    cid = int(cdata.get("crustdata_company_id") or 0)
                    if cid and cid not in by_id:
                        by_id[cid] = cdata.get("basic_info") or {}
            for t in chunk:
                bi = by_id.get(int(t.company_id or 0))
                if bi:
                    t.cd_name = bi.get("name") or t.cd_name
                    t.linkedin_url = bi.get("professional_network_url") or t.linkedin_url
        for t in targets:
            if t.company_id:
                new = {"company_id": t.company_id, "name": t.cd_name, "linkedin_url": t.linkedin_url}
                if m.get(t.domain) != new:
                    m[t.domain] = new
                    changed = True
        if changed and persist:
            _save_map(m)
    return targets


def _fortune(limit: int | None = None) -> list[Target]:
    from ara.watcher.universe import load_universe as load_f1000
    ids = _watcher_ids()
    return [Target(domain=c.domain, name=c.name, rank=c.rank, industry=c.industry, company_id=ids.get(c.domain))
            for c in load_f1000(limit=limit)]


def _fortune_index() -> dict[str, Target]:
    return {t.domain: t for t in _fortune()}


def _tracked(rep: str | None) -> list[Target]:
    if not rep:
        return []
    from ara.tracker.store import list_tracked
    f = _fortune_index()
    out = []
    for c in list_tracked(rep):
        base = f.get(c["domain"])
        out.append(Target(domain=c["domain"], name=c.get("name") or (base.name if base else c["domain"]),
                          rank=base.rank if base else None, industry=(base.industry if base else c.get("industry") or ""),
                          company_id=c.get("crustdata_company_id"), cd_name=c.get("cd_name"), linkedin_url=c.get("linkedin_url")))
    return out


def _researched() -> list[Target]:
    try:
        from ara.facts.store import get_store
        store = get_store()
        accounts = store.list_accounts()
    except Exception:  # noqa: BLE001
        return []
    f = _fortune_index()
    out = []
    for a in accounts:
        d = (a.domain or "").lower()
        if not d or not store.latest_run_id(d):
            continue
        base = f.get(d)
        out.append(Target(domain=d, name=a.name or (base.name if base else d), rank=base.rank if base else None,
                          industry=base.industry if base else "", company_id=a.crustdata_company_id or (base.company_id if base else None)))
    return out


def load_universe(universe: str = "fortune1000", rep: str | None = None, limit: int | None = None,
                  resolve: bool = True, cd: Any = None) -> list[Target]:
    """Targets for a universe, sorted by Fortune rank (unranked last). `limit` keeps the first N."""
    if universe not in UNIVERSES:
        raise ValueError(f"universe must be one of {list(UNIVERSES)}")
    if universe == "fortune1000":
        rows = _fortune(limit)
    elif universe == "tracked":
        rows = _tracked(rep)
    else:
        rows = _researched()
    rows.sort(key=lambda t: (t.rank is None, t.rank or 0, t.domain))
    if limit:
        rows = rows[:limit]
    if resolve:
        resolve_targets(rows, cd=cd)
    return rows


def resolve_domain(domain: str, name: str | None = None, cd: Any = None) -> Target:
    d = domain.strip().lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").split("/")[0]
    base = _fortune_index().get(d)
    t = Target(domain=d, name=name or (base.name if base else d), rank=base.rank if base else None,
               industry=base.industry if base else "", company_id=base.company_id if base else None)
    resolve_targets([t], cd=cd)
    if t.name == d and t.cd_name:
        t.name = t.cd_name
    return t
