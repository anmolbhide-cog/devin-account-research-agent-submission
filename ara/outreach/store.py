"""Outreach status docs: one JSON file per loop under context/outreach/<outreach_id>.json.

Sources: none. Costs: none. Inferred: nothing. The directory is symlinked onto the persistent disk by
deploy/start-api.sh so a redeploy keeps the loops. `OUTREACH_DIR` is read at call time so tests can point it elsewhere.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any

from ara.config import settings
from ara.schemas import now_iso, stable_id

log = logging.getLogger(__name__)

__all__ = ["doc_path", "find_contact", "list_docs", "load_doc", "new_id", "outreach_dir", "save_doc", "update_contact"]

_lock = threading.Lock()
_ID = re.compile(r"^[a-z0-9]{6,40}$")


def outreach_dir() -> Path:
    return settings.context_dir / "outreach"


def new_id(domain: str, rep: str) -> str:
    return stable_id("outreach", domain, rep, now_iso(), time.time_ns())[:12]


def doc_path(outreach_id: str) -> Path:
    if not _ID.match(outreach_id or ""):
        raise ValueError(f"invalid outreach id {outreach_id!r}")
    return outreach_dir() / f"{outreach_id}.json"


def save_doc(doc: dict[str, Any]) -> Path:
    p = doc_path(doc["outreach_id"])
    doc["updated_at"] = now_iso()
    with _lock:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        tmp.replace(p)
    return p


def load_doc(outreach_id: str) -> dict[str, Any] | None:
    try:
        p = doc_path(outreach_id)
    except ValueError:
        return None
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        log.warning("outreach doc %s unreadable: %s", p.name, exc)
        return None


def list_docs(rep: str | None = None, domain: str | None = None) -> list[dict[str, Any]]:
    """Newest first."""
    d = outreach_dir()
    if not d.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for p in d.glob("*.json"):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if rep and doc.get("rep") != rep:
            continue
        if domain and doc.get("domain") != domain:
            continue
        out.append(doc)
    out.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return out


def find_contact(doc: dict[str, Any], contact_id: str) -> dict[str, Any] | None:
    return next((c for c in doc.get("contacts") or [] if c.get("contact_id") == contact_id), None)


def update_contact(outreach_id: str, contact_id: str, **fields: Any) -> dict[str, Any] | None:
    """Re-read, patch one contact row, save. Returns the doc or None when missing."""
    doc = load_doc(outreach_id)
    if doc is None:
        return None
    c = find_contact(doc, contact_id)
    if c is None:
        return None
    c.update(fields)
    save_doc(doc)
    return doc
