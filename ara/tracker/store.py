"""Tracker persistence (persisted on the deployed disk; see deploy/start-api.sh).

  context/tracker/<rep>/companies.json         [{domain, name, crustdata_company_id, cd_name, linkedin_url, fortune_rank,
                                                  industry, tracked_at}]
  context/tracker/<rep>/checks/<domain>.json   {latest: <check doc>, history: [{checked_at, window, shown_ids}] (last 12)}
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from ara.config import settings
from ara.schemas import now_iso

__all__ = ["TRACKER_DIR", "add_tracked", "check_rep", "list_reps", "list_tracked", "load_check", "previous_shown_ids",
           "remove_tracked", "save_check"]

TRACKER_DIR = settings.context_dir / "tracker"
_REP = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")
_DOMAIN = re.compile(r"^[a-z0-9][a-z0-9.-]{0,252}\.[a-z]{2,}$")
_lock = threading.Lock()
HISTORY = 12


def check_rep(rep: str) -> str:
    if not _REP.match(rep or ""):
        raise ValueError("invalid rep id")
    return rep


def clean_domain(domain: str) -> str:
    d = (domain or "").strip().lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").split("/")[0]
    if not _DOMAIN.match(d):
        raise ValueError(f"invalid domain {domain!r}")
    return d


def _root() -> Path:
    return Path(TRACKER_DIR)


def _companies_path(rep: str) -> Path:
    return _root() / check_rep(rep) / "companies.json"


def _check_path(rep: str, domain: str) -> Path:
    return _root() / check_rep(rep) / "checks" / f"{clean_domain(domain)}.json"


def _read(p: Path, default: Any) -> Any:
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(p: Path, data: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    tmp.replace(p)


def list_reps() -> list[str]:
    root = _root()
    return sorted(p.name for p in root.iterdir() if p.is_dir() and (p / "companies.json").exists()) if root.is_dir() else []


def list_tracked(rep: str) -> list[dict[str, Any]]:
    return list(_read(_companies_path(rep), []))


def get_tracked(rep: str, domain: str) -> dict[str, Any] | None:
    d = clean_domain(domain)
    return next((c for c in list_tracked(rep) if c["domain"] == d), None)


def add_tracked(rep: str, row: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        rows = list_tracked(rep)
        d = clean_domain(row["domain"])
        existing = next((c for c in rows if c["domain"] == d), None)
        if existing:
            existing.update({k: v for k, v in row.items() if v is not None and k != "tracked_at"})
            out = existing
        else:
            out = {**row, "domain": d, "tracked_at": row.get("tracked_at") or now_iso()}
            rows.append(out)
        _write(_companies_path(rep), rows)
        return out


def remove_tracked(rep: str, domain: str) -> bool:
    with _lock:
        d = clean_domain(domain)
        rows = list_tracked(rep)
        keep = [c for c in rows if c["domain"] != d]
        if len(keep) == len(rows):
            return False
        _write(_companies_path(rep), keep)
        p = _check_path(rep, d)
        if p.exists():
            p.unlink()
        return True


def load_check(rep: str, domain: str) -> dict[str, Any] | None:
    return (_read(_check_path(rep, domain), {}) or {}).get("latest")


def previous_shown_ids(rep: str, domain: str) -> set[str]:
    """Ids shown to the rep in any earlier check (so `new` means not shown before)."""
    blob = _read(_check_path(rep, domain), {}) or {}
    return {i for h in blob.get("history") or [] for i in h.get("shown_ids") or []}


def save_check(rep: str, domain: str, doc: dict[str, Any]) -> None:
    with _lock:
        p = _check_path(rep, domain)
        blob = _read(p, {}) or {}
        hist = list(blob.get("history") or [])
        hist.append({"checked_at": doc.get("checked_at"), "window": doc.get("window"),
                     "shown_ids": [u["id"] for u in doc.get("updates") or []]})
        _write(p, {"latest": doc, "history": hist[-HISTORY:]})
