"""Efficiency pressure watcher: which Fortune 1000 companies are ripe for Devin outreach right now.

Devin's pitch here is "hold or raise output with flat engineering headcount", so the watcher ranks the universe in
`context/watchlist/fortune1000.csv` by efficiency pressure: total headcount falling (the backtest's
`hiring_freeze_or_cut` proxy), engineering headcount falling, and dated, quoted news or SEC filings about layoffs,
hiring freezes and cost discipline (taxonomy class `efficiency_pressure`).

  universe.py  load the Fortune 1000 CSV
  pipeline.py  stage 1 (indexed company search, every company) and stage 2 (enrich + news + filings, top ~100)
  scoring.py   0-100 score and hot/warm/watch tier, by rule in code
  store.py     context/watchlist/latest.json (+ dated snapshots) and the GET /watchlist payload
  routes.py    FastAPI router: GET /watchlist, POST /watchlist/refresh, GET /watchlist/status
  cli.py       `ara watch refresh|list`
"""
from __future__ import annotations

__all__: list[str] = []
