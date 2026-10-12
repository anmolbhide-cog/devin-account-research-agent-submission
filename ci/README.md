# CI workflows

`customer-graph.workflow.yml` regenerates the customer dossiers, archetypes and signal hierarchy whenever
`context/customers.yaml` changes, and opens a pull request with the result (see `context/ITERATION.md`).

Install it with:

```bash
mkdir -p .github/workflows && cp ci/customer-graph.workflow.yml .github/workflows/customer-graph.yml
```

A copy is installed at `.github/workflows/customer-graph.yml`; this folder keeps the source. Pushing workflow files needs a GitHub token with the
`workflow` scope (`gh auth refresh -s workflow`). Add the `CRUSTDATA_API_KEY`, `ANTHROPIC_API_KEY` and
`PARALLEL_API_KEY` repository secrets before enabling it.

`watchlist.workflow.yml` (installed as `.github/workflows/watchlist.yml`) runs the weekly efficiency pressure refresh over
the Fortune 1000 (`ara watch refresh`, about 230 Crustdata credits, capped by `ARA_WATCH_CREDIT_BUDGET`) and opens a pull
request with `context/watchlist/latest.json`, its dated snapshot and `web/public/data/watchlist.json`. It can also be run by
hand with a `limit`, or as a dry run that only prints the planned calls and estimated credits.

`tracker.workflow.yml` (install as `.github/workflows/tracker.yml`) checks every rep's tracked companies weekly
(`ara track check-all --window 30d`, about 1-6 Crustdata credits per company, capped at 15) and opens a pull request with
`context/tracker/<rep>/checks/` and `web/public/data/tracker/`. The deployed API does the same from the Render cron job
`ara-tracker-weekly` in `render.yaml`, which calls `POST /tracker/check-all`.
