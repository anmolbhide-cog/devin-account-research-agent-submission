"""The five screener signals, as a rep reads them, with their numbers from context/signals/hierarchy.json, the
windows a rep can pick, and the credit cost model measured live on 2026-10-10.

Cost model (Crustdata, measured; see COST_SAMPLE for the raw counts):
  person_search      0.03 credits per returned profile (every premium group is 0 on this key; a call returning
                     nothing costs nothing). One call covers up to 50 companies (`current.company_id in [...]`), so
                     cost scales with the number of matching leaders, not with the number of companies.
  social_post_search 0.5 credits per returned post; `limit: 0` returns total_count for free. The ai_native_mandate
                     detector counts posts per company for free and pays 0.5 for one quote post per company that
                     clears the hit bar (>= 2 matching posts in the window).
  company_search     0.03 credits per returned company (headcount growth 1m/3m/6m/12m included), 50 ids per call.
  company_enrich     2 credits per company; only for 7d windows (weekly series) on companies whose 1-month growth is
                     already below -3%, and for 30d confirmation of the same.
  company_identify   free (names and ids for the universe; persisted).

Rows per company scale with company size, so the model is banded by Fortune rank (A <= 100, B 101-500, C > 500) and
scaled by window length. "New in window" counts at month precision (LinkedIn start dates are months), so a window of
d days covers about (d + 15) / 30 months of starts.
"""
from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from ara.config import settings

__all__ = ["COST_SAMPLE", "SIGNALS", "SIGNAL_KEYS", "WINDOWS", "band", "credits_per_company", "hierarchy_row",
           "signal_weight", "signals_payload", "window_days"]

WINDOWS: dict[str, int] = {"7d": 7, "30d": 30, "90d": 90, "180d": 180, "365d": 365}
SIGNAL_KEYS = ["new_leader_champion_role", "ai_native_mandate", "devex_platform_org", "applied_ai_team", "efficiency_pressure"]

# key -> how a rep reads it. `feature` is the hierarchy.json feature that backs it.
SIGNALS: dict[str, dict[str, str]] = {
    "new_leader_champion_role": {
        "feature": "new_leader_champion_role", "label": "New engineering leader",
        "plain": "A new VP, Director or C-level engineering leader started"},
    "ai_native_mandate": {
        "feature": "ai_native_mandate", "label": "AI-first mandate",
        "plain": "Employees are posting about going AI-first, AI-native or using coding agents"},
    "devex_platform_org": {
        "feature": "devex_platform_org", "label": "Platform or developer experience team",
        "plain": "A leader runs developer experience, platform engineering or engineering productivity"},
    "applied_ai_team": {
        "feature": "applied_ai_team", "label": "Applied AI team",
        "plain": "A leader runs an applied AI, AI engineering or AI center of excellence team"},
    "efficiency_pressure": {
        "feature": "hiring_freeze_or_cut", "label": "Efficiency pressure",
        "plain": "Total headcount fell more than 3% (hiring freeze or cuts)"},
}

# Measured on the live Fortune 1000 run of 2026-10-10 (window 90d, 997 companies, 180.5 credits; per signal:
# efficiency 29.1, new leader 46.6, applied AI 12.2, platform/devex 2.1, AI-first 90.5). Values are matching rows
# (leaders returned, or companies paying for a quote post) per company in a 90-day window, by Fortune band.
# The first sample (8 companies + three 50-company slices, 17 credits) gave 5.3 / 0.6 / 0.3 new-leader rows.
COST_SAMPLE: dict[str, dict[str, float]] = {
    "new_leader_rows": {"A": 6.72, "B": 1.73, "C": 0.54},
    "applied_ai_new_rows": {"A": 1.91, "B": 0.36, "C": 0.12},
    "devex_new_rows": {"A": 0.25, "B": 0.08, "C": 0.02},
    # share of companies with >= 2 matching employee posts in 90 days (each pays one 0.5-credit quote post)
    "ai_quote_share": {"A": 0.59, "B": 0.18, "C": 0.11},
    # share of companies whose 1-month growth is below -3% (7d/30d windows enrich these for the weekly series);
    # not measured yet, set from the 90d decline share (2%) with headroom
    "decline_1m_share": {"A": 0.04, "B": 0.04, "C": 0.04},
}
PERSON_ROW = 0.03
POST_ROW = 0.5
COMPANY_ROW = 0.03
ENRICH = 2.0
PRESENT_CHECK = 0.03  # one limit-1 person_search for "already present" (180d/365d, companies matched elsewhere)


def window_days(window: str) -> int:
    if window not in WINDOWS:
        raise ValueError(f"window must be one of {list(WINDOWS)}")
    return WINDOWS[window]


def band(rank: int | None) -> str:
    """Cost band by Fortune rank. Companies outside the Fortune list (tracked, researched) are priced as band B."""
    if rank is None:
        return "B"
    return "A" if rank <= 100 else ("B" if rank <= 500 else "C")


def _month_scale(days: int) -> float:
    return (days + 15) / 105.0  # relative to the 90d sample at month precision


def credits_per_company(signal: str, window: str, rank: int | None = None) -> float:
    """Expected Crustdata credits per company for one signal and window (uncached)."""
    d = window_days(window)
    b = band(rank)
    s = COST_SAMPLE
    if signal == "new_leader_champion_role":
        return round(s["new_leader_rows"][b] * _month_scale(d) * PERSON_ROW, 4)
    if signal in ("devex_platform_org", "applied_ai_team"):
        key = "devex_new_rows" if signal == "devex_platform_org" else "applied_ai_new_rows"
        present = PRESENT_CHECK * 0.5 if d >= 180 else 0.0  # about half the companies get the present check
        return round(s[key][b] * _month_scale(d) * PERSON_ROW + present, 4)
    if signal == "ai_native_mandate":
        p90 = s["ai_quote_share"][b]
        p = 1 - (1 - p90) ** (d / 90.0)
        return round(p * POST_ROW, 4)
    if signal == "efficiency_pressure":
        extra = ENRICH * s["decline_1m_share"][b] if d <= 30 else 0.0
        return round(COMPANY_ROW + extra, 4)
    raise ValueError(f"unknown signal {signal}")


@lru_cache(maxsize=1)
def _hierarchy() -> dict[str, Any]:
    p = settings.context_dir / "signals" / "hierarchy.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def hierarchy_row(signal: str) -> dict[str, Any]:
    feature = SIGNALS[signal]["feature"]
    h = _hierarchy()
    for row in (h.get("ranked") or []) + (h.get("not_predictive") or []):
        if row.get("feature") == feature:
            return row
    return {}


def _counts(signal: str) -> tuple[int, int, int, int]:
    """(customers_seen, customers_total, lookalikes_seen, lookalikes_total) from the backtest companies."""
    feature = SIGNALS[signal]["feature"]
    rows = [c for c in (_hierarchy().get("companies") or []) if not c.get("error")]
    cust = [c for c in rows if c.get("is_customer")]
    ctrl = [c for c in rows if not c.get("is_customer")]
    seen = lambda lst: sum(1 for c in lst if feature in (c.get("features_present") or []))  # noqa: E731
    return seen(cust), len(cust), seen(ctrl), len(ctrl)


def signal_weight(signal: str) -> float:
    """Ranking weight: the hierarchy lift, shrunk toward 1 when support is thin (support < 6 is a hypothesis).
    weight = 1 + (lift - 1) * min(1, support / 6). efficiency_pressure (lift 3.0, support 1) -> 1.33."""
    row = hierarchy_row(signal)
    lift = float(row.get("lift") or 1.0)
    support = float(row.get("support") or 0)
    return round(1 + (lift - 1) * min(1.0, support / 6.0), 3)


def strength_label(signal: str) -> str:
    row = hierarchy_row(signal)
    return str(row.get("label") or "hypothesis")


def signals_payload() -> list[dict[str, Any]]:
    """GET /screener/signals."""
    out = []
    for key in SIGNAL_KEYS:
        row = hierarchy_row(key)
        cs, ct, ls, _lt = _counts(key)
        out.append({
            "key": key, "label": SIGNALS[key]["label"], "plain": SIGNALS[key]["plain"],
            "strength": strength_label(key), "lift": row.get("lift"),
            "customers_seen": cs, "customers_total": ct, "lookalikes_seen": ls,
            "lead_days": row.get("median_lead_days"), "windows": list(WINDOWS),
            "credits_per_company": fortune_average(key, "90d"),
            "credits_per_company_by_window": {w: fortune_average(key, w) for w in WINDOWS},
        })
    return out


def fortune_average(signal: str, window: str) -> float:
    """Average credits per company over the Fortune 1000 (100 band A, 400 band B, 500 band C)."""
    return round((100 * credits_per_company(signal, window, 1) + 400 * credits_per_company(signal, window, 200)
                  + 500 * credits_per_company(signal, window, 900)) / 1000, 4)

