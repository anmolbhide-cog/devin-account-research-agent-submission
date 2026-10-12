"""Confidence and reconciliation. Deterministic. A model never writes a confidence number.

c = min(1, w_tier * f_fresh * (1 + 0.15*(n_agree-1)) * (1 - 0.4*n_conflict))
w_tier = {1: .95, 2: .80, 3: .60, 4: .35}; freshness decays linearly 1.0 -> 0.6 over 365 days, then holds.
Thresholds: >= .80 state as fact; .60-.79 hedge; < .60 shown to rep, never written into outreach.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any

from ara.schemas import Agreement, Evidence, Fact, stable_id

TIER_WEIGHT = {1: 0.95, 2: 0.80, 3: 0.60, 4: 0.35}
STATE_AS_FACT = 0.80
HEDGE = 0.60


def _days_old(observed_at: str | None, retrieved_at: str | None) -> float:
    for s in (observed_at, retrieved_at):
        if not s:
            continue
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if d.tzinfo is None:
                d = d.replace(tzinfo=timezone.utc)
            return max(0.0, (datetime.now(timezone.utc) - d).total_seconds() / 86400)
        except ValueError:
            try:
                d2 = date.fromisoformat(s[:10])
                return max(0.0, (date.today() - d2).days)
            except ValueError:
                continue
    return 365.0  # unknown date treated pessimistically


def freshness(days: float) -> float:
    days = max(0.0, float(int(days)) - 1.0)  # whole days with a one-day grace so 'observed today' scores 1.0
    if days <= 0:
        return 1.0
    if days >= 365:
        return 0.6
    return 1.0 - 0.4 * (days / 365.0)


def confidence(evidence: list[Evidence], n_agree: int, n_conflict: int) -> float:
    if not evidence:
        return 0.0
    best = min(evidence, key=lambda e: e.tier)
    newest_days = min(_days_old(e.observed_at, e.retrieved_at) for e in evidence)
    c = TIER_WEIGHT[best.tier] * freshness(newest_days) * (1 + 0.15 * max(0, n_agree - 1)) * (1 - 0.4 * n_conflict)
    return round(max(0.0, min(1.0, c)), 3)


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.replace(",", "").replace("$", "").strip().lower()
        m = re.search(r"(-?\d+(?:\.\d+)?)\s*(billion|million|thousand|bn|b|mm|m|k)?\b", s)
        if not m:
            return None
        mult = {"billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mm": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}.get(m.group(2) or "", 1.0)
        return float(m.group(1)) * mult
    return None


def values_agree(a: Any, b: Any, tolerance: float = 0.05) -> bool:
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None:
        if na == nb:
            return True
        return abs(na - nb) / max(abs(na), abs(nb), 1e-9) <= tolerance
    return str(a).strip().lower() == str(b).strip().lower()


def reconcile(entity_id: str, field: str, candidates: list[tuple[Any, Evidence]], unit: str | None = None,
              tolerance: float = 0.05, prefer_fresh_over_tier1: bool = False) -> Fact | None:
    """candidates: [(value, evidence)]. Returns a Fact with the winning value and a computed confidence.

    Rules, in order: Tier 1 wins for company-controlled facts unless prefer_fresh_over_tier1 (headcount);
    freshness wins among same-tier; agreement raises confidence, conflict lowers it and is surfaced.
    """
    cands = [(v, e) for v, e in candidates if v not in (None, "", [], {})]
    if not cands:
        return None

    def sort_key(c: tuple[Any, Evidence]) -> tuple:
        v, e = c
        days = _days_old(e.observed_at, e.retrieved_at)
        if prefer_fresh_over_tier1:
            return (days, e.tier)
        return (e.tier, days)

    cands.sort(key=sort_key)
    winner_value, winner_ev = cands[0]
    agree_ev = [winner_ev]
    conflicts: list[Any] = []
    for v, e in cands[1:]:
        if values_agree(winner_value, v, tolerance):
            agree_ev.append(e)
        else:
            conflicts.append({"value": v, "source": e.source, "url": e.url, "observed_at": e.observed_at})
    # independent sources only: collapse same source name
    independent = {e.source.split(":")[0] for e in agree_ev}
    n_agree = len(independent)
    n_conflict = min(2, len({str(c["value"]) for c in conflicts}))
    agreement: Agreement = "single"
    if n_agree > 1 and not conflicts:
        agreement = "agree" if all(values_agree(winner_value, v, 1e-9) for v, _ in cands) else "agree_within_tolerance"
    elif conflicts:
        agreement = "conflict"
    c = confidence(agree_ev, n_agree, n_conflict)
    rationale = f"{n_agree} independent source(s) agree" + (f", {len(conflicts)} conflict(s)" if conflicts else "")
    rationale += f"; best tier {min(e.tier for e in agree_ev)}; newest evidence {int(min(_days_old(e.observed_at, e.retrieved_at) for e in agree_ev))} days old."
    as_of = winner_ev.observed_at or winner_ev.retrieved_at[:10]
    return Fact(id=stable_id(entity_id, field), entity_id=entity_id, field=field, value=winner_value, unit=unit,
                as_of=as_of, evidence=[e for _, e in cands], agreement=agreement, confidence=c,
                rationale=rationale, conflicts=conflicts)


def hedge_for(conf: float) -> str:
    """Phrase to use in a draft for a fact at this confidence. Empty string = state plainly."""
    if conf >= STATE_AS_FACT:
        return ""
    if conf >= HEDGE:
        return "it looks like "
    return "__DO_NOT_USE__"
