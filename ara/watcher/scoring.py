"""Efficiency pressure score (0-100) and tier, by rule. No model touches these numbers.

Components (max points):
  total headcount decline over ~180 days   40   5 pts per point of decline (-3% -> 15, -8% or worse -> 40)
  engineering headcount decline            25   2.5 pts per point of decline (-10% or worse -> 25); halved when the
                                                 by-function series ends more than 180 days ago (stale)
  corroborating news (verified quote)      24   12 per item dated <= 90 days ago, 8 per item 91-180 days; max 3 items
  SEC filing (verified quote)              11   any 8-K / 10-Q in the last 180 days quoting RIF / restructuring language
Size gate: the headcount and engineering points are multiplied by min(1, engineering headcount / 150) (total / 2,000
when the by-function series is missing). A Fortune 1000 company whose page shows a handful of engineers is either a
mismatched page or not a Devin buyer, and "2 -> 1 engineers" is a -50% that means nothing. News and filings are
not gated.
Tiers: hot >= 55, warm >= 30, watch otherwise.

The stage-1 pressure used to pick which companies get stage 2 is the headcount component alone, from the indexed
6-month growth (tie-break: the 3-month growth, more negative first).
"""
from __future__ import annotations

from datetime import date
from typing import Any

__all__ = ["HOT", "WARM", "days_old", "pressure", "score", "size_factor", "tier"]

HOT = 55
WARM = 30
HC_PER_PT, HC_MAX = 5.0, 40.0
ENG_PER_PT, ENG_MAX = 2.5, 25.0
NEWS_FRESH, NEWS_OLD, NEWS_MAX_ITEMS = 12.0, 8.0, 3
FILING_PTS = 11.0
STALE_DAYS = 180
ENG_FULL, TOTAL_FULL = 150.0, 2000.0
WINDOW_DAYS = 180


def days_old(d: str | None, today: date | None = None) -> int | None:
    if not d:
        return None
    try:
        return ((today or date.today()) - date.fromisoformat(str(d)[:10])).days
    except ValueError:
        return None


def _decline_pts(pct: float | None, per_pt: float, cap: float) -> float:
    if pct is None or pct >= 0:
        return 0.0
    return min(cap, -pct * per_pt)


def pressure(d180_pct: float | None, d90_pct: float | None = None) -> tuple[float, float]:
    """Sort key for stage-1 selection (higher first): (headcount points, -3m growth)."""
    return (_decline_pts(d180_pct, HC_PER_PT, HC_MAX), -(d90_pct or 0.0))


def size_factor(headcount: dict[str, Any]) -> float:
    """0..1: how much a headcount move at this company can be believed and matters for Devin."""
    eng, now = headcount.get("eng_now"), headcount.get("now")
    if isinstance(eng, (int, float)):
        return max(0.0, min(1.0, eng / ENG_FULL))
    if isinstance(now, (int, float)):
        return max(0.0, min(1.0, now / TOTAL_FULL))
    return 0.0


def score(headcount: dict[str, Any], evidence: list[dict[str, Any]], eng_as_of: str | None = None,
          today: date | None = None) -> tuple[int, dict[str, float]]:
    """Return (score 0-100, component breakdown)."""
    parts: dict[str, float] = {"headcount": _decline_pts(headcount.get("d180_pct"), HC_PER_PT, HC_MAX)}
    eng = _decline_pts(headcount.get("eng_d180_pct"), ENG_PER_PT, ENG_MAX)
    age = days_old(eng_as_of, today)
    if eng and age is not None and age > STALE_DAYS:
        eng /= 2
    parts["engineering"] = eng
    f = size_factor(headcount)
    parts["headcount"] *= f
    parts["engineering"] *= f
    news_pts: list[float] = []
    filing = 0.0
    for ev in evidence:
        a = days_old(ev.get("date"), today)
        if a is None or a < 0 or a > WINDOW_DAYS or not ev.get("quote") or not ev.get("url"):
            continue
        if ev.get("kind") in ("news", "post"):
            news_pts.append(NEWS_FRESH if a <= 90 else NEWS_OLD)
        elif ev.get("kind") == "filing":
            filing = FILING_PTS
    parts["news"] = sum(sorted(news_pts, reverse=True)[:NEWS_MAX_ITEMS])
    parts["filing"] = filing
    total = int(round(min(100.0, sum(parts.values()))))
    return total, {k: round(v, 1) for k, v in parts.items()}


def tier(s: int) -> str:
    return "hot" if s >= HOT else ("warm" if s >= WARM else "watch")
