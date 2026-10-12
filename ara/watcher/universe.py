"""The watcher's universe: context/watchlist/fortune1000.csv (rank, name, domain, industry, ticker).

Source and year are recorded in context/watchlist/README.md. Nothing here calls the network.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from ara.config import settings

__all__ = ["UNIVERSE_PATH", "Company", "load_universe"]

UNIVERSE_PATH = settings.context_dir / "watchlist" / "fortune1000.csv"


@dataclass(frozen=True)
class Company:
    rank: int
    name: str
    domain: str
    industry: str
    ticker: str = ""


def load_universe(path: Path | None = None, limit: int | None = None) -> list[Company]:
    """Rows sorted by Fortune rank; `limit` keeps the first N (the top of the list)."""
    p = Path(path or UNIVERSE_PATH)
    out: list[Company] = []
    seen: set[str] = set()
    with p.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            domain = (row.get("domain") or "").strip().lower()
            if not domain or domain in seen:
                continue
            seen.add(domain)
            out.append(Company(rank=int(row["rank"]), name=(row.get("name") or "").strip(), domain=domain,
                               industry=(row.get("industry") or "").strip(), ticker=(row.get("ticker") or "").strip()))
    out.sort(key=lambda c: c.rank)
    return out[:limit] if limit else out
