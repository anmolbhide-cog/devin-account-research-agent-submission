"""Watchlist persistence and the GET /watchlist payload.

  context/watchlist/latest.json               the newest refresh (full company list + a `run` block with stats)
  context/watchlist/snapshots/<date>.json     one dated copy per refresh day

`researched` is recomputed at read time from the facts store (an ARA run exists for the domain).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ara.config import settings

__all__ = ["COMPANY_KEYS", "LATEST_PATH", "SNAPSHOT_DIR", "load_latest", "save_latest", "watchlist_payload"]

WATCH_DIR = settings.context_dir / "watchlist"
LATEST_PATH = WATCH_DIR / "latest.json"
SNAPSHOT_DIR = WATCH_DIR / "snapshots"
COMPANY_KEYS = ("fortune_rank", "name", "domain", "industry", "score", "tier", "headcount", "evidence", "why_now",
                "devin_angle", "researched")
HEADCOUNT_KEYS = ("now", "d180_pct", "eng_now", "eng_d180_pct")
EVIDENCE_KEYS = ("kind", "text", "quote", "url", "date")
TIERS = ("hot", "warm", "watch")


def load_latest(path: Path | None = None) -> dict[str, Any] | None:
    p = Path(path or LATEST_PATH)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_latest(doc: dict[str, Any], path: Path | None = None, snapshot_dir: Path | None = None) -> Path:
    p = Path(path or LATEST_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, indent=1, ensure_ascii=False, default=str)
    p.write_text(text + "\n", encoding="utf-8")
    snap_dir = Path(snapshot_dir or (p.parent / "snapshots"))
    snap_dir.mkdir(parents=True, exist_ok=True)
    (snap_dir / f"{str(doc.get('refreshed_at') or '')[:10] or 'undated'}.json").write_text(text + "\n", encoding="utf-8")
    return p


def _researched_domains(domains: list[str]) -> set[str]:
    try:
        from ara.facts.store import get_store
        store = get_store()
        return {d for d in domains if store.latest_run_id(d)}
    except Exception:  # noqa: BLE001
        return set()


def _shape_company(c: dict[str, Any], researched: bool) -> dict[str, Any]:
    out = {k: c.get(k) for k in COMPANY_KEYS}
    hc = c.get("headcount") or {}
    out["headcount"] = {k: hc.get(k) for k in HEADCOUNT_KEYS}
    out["evidence"] = [{k: e.get(k) for k in EVIDENCE_KEYS} for e in (c.get("evidence") or [])]
    out["researched"] = researched
    return out


def watchlist_payload(limit: int | None = 50, tier: str | None = None, doc: dict[str, Any] | None = None) -> dict[str, Any]:
    """Exactly {refreshed_at, universe, count, credits_used, companies[...]}; companies sorted by score desc, rank asc."""
    doc = doc if doc is not None else (load_latest() or {})
    rows = list(doc.get("companies") or [])
    if tier:
        rows = [c for c in rows if c.get("tier") == tier]
    rows.sort(key=lambda c: (-(c.get("score") or 0), c.get("fortune_rank") or 10_000))
    if limit is not None and limit >= 0:
        rows = rows[:limit]
    done = _researched_domains([c.get("domain") or "" for c in rows])
    companies = [_shape_company(c, (c.get("domain") in done) or bool(c.get("researched"))) for c in rows]
    return {"refreshed_at": doc.get("refreshed_at"), "universe": doc.get("universe") or "fortune1000",
            "count": len(companies), "credits_used": doc.get("credits_used") or 0, "companies": companies}
