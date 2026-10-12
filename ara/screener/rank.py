"""Screener ranking, by rule in code. No model touches these numbers.

For each chosen signal a company matched:
    points = weight x recency x count_factor x presence
      weight        catalog.signal_weight(): hierarchy lift shrunk toward 1 when support < 6
                    (new leader 1.46, AI-first 1.40, platform/devex 1.27, applied AI 1.21, efficiency 1.33)
      recency       0.5 + 0.5 x (1 - age / window_days) for the newest dated hit (undated: 0.75)
      count_factor  1 + 0.25 x min(count - 1, 4): more leaders / posts count, up to 2x
      presence      0.5 when every hit is "already_present" (a standing team, not news), else 1
    breadth = 1 + 0.25 x (signals matched - 1): matching more of the chosen signals ranks higher
    score   = round(100 x sum(points) x breadth / max_possible), max_possible = sum(2 x weight) x (1 + 0.25 x (n - 1))
match "all" keeps only companies that matched every chosen signal; "any" keeps companies with at least one.
Ties: more signals matched, then Fortune rank.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from ara.screener import catalog

__all__ = ["matched_entry", "rank_rows", "score_company"]


def _age(d: str | None, end: date) -> int | None:
    try:
        return (end - date.fromisoformat(str(d)[:10])).days
    except (TypeError, ValueError):
        return None


def _recency(hits: list[dict[str, Any]], end: date, days: int) -> float:
    ages = [a for a in (_age(h.get("date"), end) for h in hits) if a is not None]
    if not ages:
        return 0.75
    a = max(0, min(ages))
    return 0.5 + 0.5 * max(0.0, 1 - a / max(1, days))


def _count(signal: str, hits: list[dict[str, Any]]) -> int:
    if signal == "ai_native_mandate":
        return max([int((h.get("meta") or {}).get("posts_in_window") or 0) for h in hits] + [len(hits)])
    return len(hits)


def signal_points(signal: str, hits: list[dict[str, Any]], end: date, days: int) -> float:
    if not hits:
        return 0.0
    w = catalog.signal_weight(signal)
    n = _count(signal, hits)
    count_factor = 1 + 0.25 * min(max(n - 1, 0), 4)
    presence = 0.5 if all(h.get("status") == "already_present" for h in hits) else 1.0
    return w * _recency(hits, end, days) * count_factor * presence


def _max_possible(signals: list[str]) -> float:
    n = len(signals)
    return sum(2 * catalog.signal_weight(s) for s in signals) * (1 + 0.25 * max(n - 1, 0)) or 1.0


def score_company(hits_by_signal: dict[str, list[dict[str, Any]]], signals: list[str], end: date, days: int) -> int:
    matched = [s for s in signals if hits_by_signal.get(s)]
    if not matched:
        return 0
    raw = sum(signal_points(s, hits_by_signal[s], end, days) for s in matched)
    breadth = 1 + 0.25 * (len(matched) - 1)
    return int(round(100 * raw * breadth / _max_possible(signals)))


def matched_entry(signal: str, hits: list[dict[str, Any]], max_hits: int = 5) -> dict[str, Any]:
    dates = [h.get("date") for h in hits if h.get("date")]
    return {"signal": signal, "label": catalog.SIGNALS[signal]["label"], "count": _count(signal, hits),
            "latest_date": max(dates) if dates else None, "hits": hits[:max_hits]}


def rank_rows(targets: list[Any], hits: dict[str, dict[str, list[dict[str, Any]]]], signals: list[str], match: str,
              end: date, days: int, researched: set[str] | None = None, tracked: set[str] | None = None) -> list[dict[str, Any]]:
    """hits: signal -> domain -> [Hit]. Returns result rows sorted by score."""
    researched, tracked = researched or set(), tracked or set()
    rows = []
    for t in targets:
        per = {s: (hits.get(s) or {}).get(t.domain) or [] for s in signals}
        matched = [s for s in signals if per[s]]
        if not matched or (match == "all" and len(matched) < len(signals)):
            continue
        rows.append({"fortune_rank": t.rank, "name": t.name, "domain": t.domain, "industry": t.industry,
                     "score": score_company(per, signals, end, days),
                     "matched": [matched_entry(s, per[s]) for s in signals if per[s]],
                     "researched": t.domain in researched, "tracked": t.domain in tracked})
    rows.sort(key=lambda r: (-r["score"], -len(r["matched"]), r["fortune_rank"] or 10_000, r["domain"]))
    return rows
