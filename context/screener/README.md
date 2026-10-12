# Signal screener

Find companies showing the five backtested buying signals (`context/signals/HIERARCHY.md`) in a window a rep picks
(7, 30, 90, 180 or 365 days), over the Fortune 1000, the rep's tracked companies, or every researched account.
Code: `ara/screener/`. API: `GET /screener/signals`, `POST /screener/estimate`, `POST /screener/runs`,
`GET /screener/runs[/{id}]`. CLI: `ara screen signals|estimate|run|show|list`.

## Files

| path | what |
| --- | --- |
| `companies.json` | universe domain -> Crustdata id, Crustdata's company name, LinkedIn page (free identify; persisted) |
| `runs/<run_id>.json` | one document per run: params, status, progress, credits (total and per signal), ranked results |
| `cache/<window_end>/<window>/<signal>.json` | detector results per company for that day (gitignored); a re-run the same day is free |

## Signals and their definitions

| signal | rep label | hit when (inside the window) |
| --- | --- | --- |
| `new_leader_champion_role` | New engineering leader | a CXO / VP / Director in Engineering & Technology started the role |
| `ai_native_mandate` | AI-first mandate | 2+ LinkedIn posts by employees (people, not the company page) say "AI-first", "coding agents" or "AI-native"; the quote is cut from a post and verified verbatim |
| `devex_platform_org` | Platform or developer experience team | a CXO / VP / Director with Platform Engineering, Developer Experience, Developer Productivity... in headline or title started the role ("new in window"); for 180d / 365d also one already in the role ("already present", half weight; checked only for companies matched by another chosen signal) |
| `applied_ai_team` | Applied AI team | the same rule with Applied AI, AI Engineering, AI CoE, Enterprise AI... |
| `efficiency_pressure` | Efficiency pressure | total headcount fell more than 3%: 90/180/365d from Crustdata's indexed 3/6/12-month growth, 7/30d from the weekly series (only for companies whose 1-month growth is already below -3%); the watcher's engineering-size gate applies |

Role start dates are month-precise on LinkedIn, so a role counts when its start month overlaps the window.

## Ranking (code: `ara/screener/rank.py`)

Per matched signal: weight (hierarchy lift, shrunk toward 1 when support < 6) x recency (0.5 to 1 across the
window) x count (1 to 2 for more leaders or posts) x presence (0.5 when only "already present"). The sum is
multiplied by a breadth bonus (+25% per extra matched signal) and scaled to 0-100 against the best possible score
for the chosen signals. `match: all` keeps only companies matching every chosen signal.

## Cost model (Crustdata credits, measured 2026-10-10)

Measuring sample first (17.2 credits): 8 companies (Intuit, Crown Castle, CrowdStrike, Ford, Capital One,
Salesforce, JPMorgan, Target) per signal, three 50-company Fortune slices with count-only calls, and a 10-company
end-to-end run (7.4 credits). Then the full Fortune 1000 run below. Per-company averages over the Fortune 1000:

| signal | path | 7d | 30d | 90d | 180d | 365d |
| --- | --- | --- | --- | --- | --- | --- |
| new engineering leader | person_search, 50 companies/call, 0.03 per leader returned | 0.010 | 0.021 | 0.049 | 0.091 | 0.177 |
| AI-first mandate | post count free (limit 0), 0.5 per quote post for companies with 2+ posts | 0.009 | 0.035 | 0.093 | 0.159 | 0.253 |
| platform / devex | person_search, 0.03 per leader; + 0.03 present check (180d+) | 0.0004 | 0.001 | 0.002 | 0.019 | 0.022 |
| applied AI | as above | 0.003 | 0.005 | 0.012 | 0.037 | 0.058 |
| efficiency pressure | company_search 0.03/company; + 2 per weekly series (7d/30d, 1-month decliners) | 0.11 | 0.11 | 0.03 | 0.03 | 0.03 |

Fortune 1000, all five signals: about 130 (7d), 170 (30d), 185 (90d), 335 (180d), 540 (365d) credits uncached.
Rows per company scale with size, so the model is banded by Fortune rank (`ara/screener/catalog.py`, `COST_SAMPLE`).

## The live run (2026-10-10, Fortune 1000, all five signals, 90 days)

`runs/scr_20261010153845_914de4.json` (static copy: `web/public/data/screener/runs/example.json`).
Estimate before the run: 281 credits (first-sample model). Spent: **180.5 credits** (efficiency 29.1, new leader
46.6, applied AI 12.2, platform / devex 2.1, AI-first 90.5). 997 companies, 456 matched at least one signal
(238 one, 110 two, 80 three, 28 four). Hits: new leader 403 companies, AI-first 189, applied AI 152,
platform / devex 45, efficiency pressure 21. Wall time 49 minutes (the post counts run at the 30 rpm
search limit).

Top 10: Mastercard, Citigroup, Wells Fargo, Alphabet, Oracle, JPMorgan Chase, Dell Technologies, Salesforce,
BlackRock, IBM. Large companies dominate a 90-day screen because they hire more leaders and have more employees
posting; filter with `match: all` or a shorter window for sharper lists.
