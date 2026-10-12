"""Company tracker: a rep tracks companies and gets the relevant signal updates from a recent window (default 30d).

  store.py       context/tracker/<rep>/companies.json and checks/<domain>.json (latest check + shown-id history)
  updates.py     gather candidate updates: the five screener detectors + jobs, news and SEC filings for other
                 taxonomy classes; then relevance; then persist
  relevance.py   the rule-based relevance score, suppression reasons and threshold (plain English twin:
                 context/tracker/RELEVANCE.md)
  routes.py      /tracker/companies[...], /tracker/companies/{domain}/updates|check, /tracker/check-all
  cli.py         `ara track ...`
"""
from __future__ import annotations

__all__: list[str] = []
