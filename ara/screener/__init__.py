"""Signal screener: run the five backtested signals (context/signals/HIERARCHY.md) over a universe of companies for a
time window the rep picks, and rank the companies that match.

  catalog.py     the five signals as a rep reads them, their hierarchy numbers, windows, and the measured cost model
  detectors.py   one detector per signal; batched Crustdata calls (many companies per call), verbatim quotes
  universe.py    fortune1000 | tracked | researched, resolved to Crustdata ids and names (free identify, persisted)
  rank.py        the ranking rule (hierarchy lift x recency x count x breadth), code only
  runs.py        async runs with progress, a hard credit cap, per (signal, window, window_end, company) result cache,
                 persisted under context/screener/runs/
  routes.py      GET /screener/signals, POST /screener/estimate, POST /screener/runs, GET /screener/runs[/{id}]
  cli.py         `ara screen ...`
"""
from __future__ import annotations

__all__: list[str] = []
