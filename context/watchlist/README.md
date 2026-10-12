# Efficiency pressure watchlist

Which Fortune 1000 companies are ripe for Devin outreach right now because of efficiency pressure (headcount cuts,
hiring freezes, cost-discipline language). Devin's angle: hold or raise engineering output with flat headcount.
Code: `ara/watcher/`. API: `GET /watchlist`, `POST /watchlist/refresh`. CLI: `ara watch refresh|list`.

## Files

| file | what |
| --- | --- |
| `fortune1000.csv` | the universe: `rank, name, domain, industry, ticker` (997 rows) |
| `latest.json` | the newest refresh: every scored company plus a `run` block (stats, credits, tiers) |
| `snapshots/<date>.json` | one dated copy per refresh day |

## Source of the universe

- **List:** Fortune 1000, **2024** edition (Fortune's June 2024 ranking; revenue for fiscal 2023).
- **Downloaded from:** <https://raw.githubusercontent.com/skim-miks/earnings_data_predictions/main/reference/fortune1000_2024.csv>
  (a public GitHub copy of the Kaggle dataset "2024 Fortune 1000 Companies",
  <https://www.kaggle.com/datasets/jeannicolasduval/2024-fortune-1000-companies>). It was the most recent complete
  public Fortune 1000 CSV with company websites found on 2026-10-10; no public 2025 Fortune 1000 CSV with domains was found.
- **Columns kept:** Rank, Company, Industry, Ticker, and the domain taken from Website.
- **Rows:** 997. Ranks 408, 436, 522, 716 and 842 are absent in the source because of ties (two companies at 407 and 521).
- **Domain fixes** (the source lists investor-relations hosts for some companies; replaced with the corporate domain):
  stock.walmart.com -> walmart.com, investor.fb.com -> meta.com, investors.nike.com -> nike.com,
  investors.bestbuy.com -> bestbuy.com, investors.lithiadriveway.com -> lithia.com, investor.mcdonalds.com -> mcdonalds.com,
  corporate.carrier.com -> carrier.com, ir.yumchina.com -> yumchina.com, ir.doordash.com -> doordash.com,
  investor.knight-swift.com -> knight-swift.com, about.underarmour.com -> underarmour.com, investors.evergy.com -> evergy.com,
  corporate.televisaunivision.com -> televisaunivision.com, investor.lyft.com -> lyft.com,
  investors.websterbank.com -> websterbank.com, investor.pinterestinc.com -> pinterest.com, corp.roblox.com -> roblox.com,
  ir.skylinechampion.com -> skylinechampion.com, abc.xyz -> google.com (Alphabet's operating company on LinkedIn/Crustdata),
  dxc.technology -> dxc.com.

## How a refresh works (and what it costs)

Stage 1, every company: Crustdata `company_identify` by domain (free) then `company_search` by id for
`headcount.total` and `growth_percent` 3m/6m/12m. ~0.03 credits per company (the headcount group is free on this key).

Stage 2, top 100 by stage-1 pressure: `company_enrich` with the headcount timeseries and by-function timeseries
(2 credits per company), news through `ara.adapters.web` (Parallel/Exa key when present, else Crustdata web search +
fetch at 1 credit each), and SEC EDGAR full-text search for RIF / workforce reduction / hiring freeze / restructuring
language in 8-K and 10-Q filings (free). Every news or filing item carries a URL, a date inside the last 180 days and a
quote that `ara.researchers.signals.verify_quote` finds verbatim on the page.

Measured on the live 10-company run (2026-10-10): 0.03 credits/company for stage 1 and 2.0 credits/company for stage 2.
Projected full weekly refresh: ~30 + 200 = ~230 Crustdata credits with a Parallel or Exa key, ~530 on the Crustdata
web-search fallback. A refresh stops stage 2 at `ARA_WATCH_CREDIT_BUDGET` (default 1200).

## Score (code, `ara/watcher/scoring.py`)

| component | max | rule |
| --- | --- | --- |
| total headcount decline, ~180 days | 40 | 5 points per point of decline |
| Engineering + IT headcount decline | 25 | 2.5 points per point of decline; halved when the by-function series ends > 180 days ago |
| news with a verified quote | 24 | 12 per item <= 90 days old, 8 per item 91-180 days; at most 3 items |
| SEC filing with a verified quote | 11 | any 8-K / 10-Q in the last 180 days |

Tiers: hot >= 55, warm >= 30, watch otherwise. A model (Claude Haiku) writes `why_now` and `devin_angle` for warm and hot
companies from the evidence only; output that adds a number not in the evidence, an em dash or a banned word falls back
to a deterministic template.

Known data limits: Crustdata's by-function headcount series on this key often ends months before the total series
(e.g. 2025-11 while totals run to 2026-09); the evidence text always states the window, and the score halves stale
engineering declines. Function-level 6-month hiring growth in `company_search` is plan-gated on this key.
