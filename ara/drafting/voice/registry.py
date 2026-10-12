"""Per-rep adapter registry: context/reps/<rep>/adapters.json.

Each row: {version, job_id, output_name, base, trained_at, rows_sft, rows_dpo, eval, status: candidate|active|rolled_back,
stage: sft|dpo, endpoint}. Exactly one row is active at a time; `active(rep)` is what rewrite_in_voice passes as the
Together `model`. promote() flips candidate -> active (the previous active becomes rolled_back-able history);
rollback() reverts to the newest previous active. No network, no model calls.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from ara.config import settings
from ara.schemas import now_iso

log = logging.getLogger(__name__)

__all__ = ["Adapter", "active", "add_candidate", "load", "promote", "registry_path", "rollback", "save", "set_eval", "set_status"]


class Adapter(BaseModel):
    version: int
    job_id: str | None = None
    output_name: str | None = Field(default=None, description="Together model name of the adapter once the job completed")
    base: str = "Qwen/Qwen3.5-9B"
    stage: Literal["sft", "dpo"] = "sft"
    from_checkpoint: str | None = None
    trained_at: str = Field(default_factory=now_iso)
    rows_sft: int = 0
    rows_dpo: int = 0
    rows_total_at_train: int = Field(default=0, description="sft + dpo rows available when this version was trained (for the >= 25 new rows rule)")
    eval: dict[str, Any] = Field(default_factory=dict, description="ara voice eval output: voice_score, rubric, pass_rate, holdout_win_rate")
    status: Literal["candidate", "active", "rolled_back", "failed", "retired"] = "candidate"
    endpoint: str | None = Field(default=None, description="dedicated LoRA endpoint id the adapter is attached to")
    note: str = ""


def registry_path(rep_id: str) -> Path:
    return settings.context_dir / "reps" / rep_id / "adapters.json"


def load(rep_id: str) -> list[Adapter]:
    p = registry_path(rep_id)
    if not p.exists():
        return []
    try:
        return [Adapter.model_validate(x) for x in json.loads(p.read_text())]
    except Exception as e:  # noqa: BLE001
        log.warning("bad adapter registry for %s: %s", rep_id, e)
        return []


def save(rep_id: str, rows: list[Adapter]) -> Path:
    p = registry_path(rep_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps([r.model_dump() for r in rows], indent=1))
    return p


def active(rep_id: str) -> Adapter | None:
    rows = [r for r in load(rep_id) if r.status == "active" and r.output_name]
    return max(rows, key=lambda r: r.version) if rows else None


def latest(rep_id: str) -> Adapter | None:
    rows = load(rep_id)
    return max(rows, key=lambda r: r.version) if rows else None


def add_candidate(rep_id: str, **fields: Any) -> Adapter:
    rows = load(rep_id)
    version = (max((r.version for r in rows), default=0)) + 1
    row = Adapter(version=version, **fields)
    rows.append(row)
    save(rep_id, rows)
    log.info("adapter %s v%d registered as candidate (%s)", rep_id, version, row.output_name or row.job_id)
    return row


def _get(rows: list[Adapter], version: int) -> Adapter:
    for r in rows:
        if r.version == version:
            return r
    raise KeyError(f"adapter version {version} not found")


def set_status(rep_id: str, version: int, status: str, **fields: Any) -> Adapter:
    rows = load(rep_id)
    row = _get(rows, version)
    row.status = status  # type: ignore[assignment]
    for k, v in fields.items():
        setattr(row, k, v)
    save(rep_id, rows)
    return row


def set_eval(rep_id: str, version: int, ev: dict[str, Any]) -> Adapter:
    rows = load(rep_id)
    row = _get(rows, version)
    row.eval = ev
    save(rep_id, rows)
    return row


def promote(rep_id: str, version: int) -> Adapter:
    """candidate -> active; the previous active is kept as rolled_back history."""
    rows = load(rep_id)
    row = _get(rows, version)
    if not row.output_name:
        raise ValueError(f"adapter v{version} has no output_name yet (job {row.job_id} not finished)")
    for r in rows:
        if r.status == "active" and r.version != version:
            r.status = "rolled_back"
    row.status = "active"
    save(rep_id, rows)
    log.info("adapter %s v%d promoted to active", rep_id, version)
    return row


def rollback(rep_id: str) -> Adapter | None:
    """Deactivate the active adapter; the newest earlier rolled_back one (if any) becomes active again.
    Returns the new active adapter, or None when the rep is back on the base model."""
    rows = load(rep_id)
    cur = next((r for r in rows if r.status == "active"), None)
    if cur is None:
        return None
    cur.status = "retired"
    prev = [r for r in rows if r.status == "rolled_back" and r.version < cur.version and r.output_name]
    nxt = max(prev, key=lambda r: r.version) if prev else None
    if nxt is not None:
        nxt.status = "active"
    save(rep_id, rows)
    log.info("adapter %s v%d retired; active is now %s", rep_id, cur.version, f"v{nxt.version}" if nxt else "base model")
    return nxt
