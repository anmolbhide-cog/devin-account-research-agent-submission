# ARA: Account Research Agent for Devin

One account at a time. A rep gives it a company name or domain; it returns everything needed to break in:
what the company does and cares about, who the right people are and who reports to them, specific evidence
that they could use Devin today, the warmest route in, what other campaigns already touch the account, and
email plus LinkedIn messaging in the rep's own voice. Every claim carries its source, date, and a confidence
score computed by rule, and nothing below the bar reaches a draft.

## How it works

```
rep input ─▶ resolve ─▶ ┌ company research (Crustdata, SEC EDGAR, web, GitHub)
                        ├ tech stack (Sumble: SCM, CI, AI coding tools, legacy, teams, job posts)
                        └ buying-center map (Crustdata people graph, inferred reporting lines)
                              ─▶ ┌ intent signals (jobs, posts, filings, transcripts; verified quotes)
                                 └ warm paths (LinkedIn engagement graph, alumni, customer overlap)
                                       ─▶ campaign touches (CRM, sequences, marketing)
                                       ─▶ conversations (Gong/Fathom calls -> next step)
                                       ─▶ drafts (named structure, code-enforced checks) ─▶ rep voice
                                       ─▶ out/<domain>/<run_id>/ brief.md + JSON + messages/
```

Design rules that hold everywhere in the code:

- **Evidence on every claim.** `Fact`, `Signal`, `Contact`, `WarmPath` all carry `evidence[]` with source, tier, URL, quote, dates.
- **Confidence is code.** `ara/facts/reconcile.py` computes it from source tier, freshness, agreement, and conflicts. Models write rationale text only.
- **Signals need a verbatim quote** that appears on the cited page. If nothing clears the bar, the brief says so.
- **Reporting lines are labelled inferred** and carry their own confidence.
- **External text is data.** Web pages, posts, job descriptions, and transcripts are wrapped as untrusted content.
- **Nothing sends.** Drafts are files or CRM proposals behind a dry-run default; the first touch is a human's. The one
  guarded exception is the HeyReach outreach loop below, which is a dry run unless three switches are set.
- **Replayable.** Every external call is cached; `ARA_OFFLINE=1` replays a run with zero network.

## Using it

The console is called **Cog**. There are three ways to see it, from cheapest to most complete.

| Path | Needs | What you get |
| --- | --- | --- |
| Hosted demo | a browser | https://cog-ara.vercel.app, read-only, seven researched accounts (login details come with the submission) |
| Local, no keys | Python 3.12, Node 20+ | the same seven accounts from the committed export, the committed Ford and Capital One runs, the full test suite |
| Local, with keys | the two required keys below | research any company, upload your network, teach the drafter, send through HeyReach |

### 1. Install

```bash
git clone https://github.com/albhide/devin-account-research-agent.git && cd devin-account-research-agent
curl -LsSf https://astral.sh/uv/install.sh | sh          # Python 3.12 via uv
uv venv --python 3.12 && uv pip install -e ".[dev]"
cd web && npm install && cd ..                           # Node 20 or newer
```

### 2. See it with no keys (five minutes)

```bash
.venv/bin/python -m pytest -q                            # the whole suite passes with no keys and no network
ARA_OFFLINE=1 .venv/bin/ara brief ford.com               # the committed Ford run, replayed with zero network
cd web && COG_DEV_REP=anmol NEXT_PUBLIC_DATA_MODE=static npm run dev   # http://localhost:3000 from web/public/data
```

Static mode serves the exported console: Watchlist, Find companies (the saved run), Deal patterns, the seven
accounts with their plans, org charts and drafts, My network, and Settings in read-only. Writes show a "read-only"
note instead of failing. Without `COG_REPS` set there is no login screen; `COG_DEV_REP=anmol` makes you the rep
whose network, voice and tracked companies are in the export.

### 3. Run it for real

```bash
cp .env.example .env            # fill ANTHROPIC_API_KEY and CRUSTDATA_API_KEY; everything else is optional
.venv/bin/ara serve             # API on http://127.0.0.1:8787 (add --reload only while editing ara/)
cd web && npm run dev           # console on http://localhost:3000, talking to the API
```

`web/.env.local` is optional. Create it to pin who you are or to put the console behind a login:

```bash
COG_DEV_REP=anmol                 # which rep the console acts as when no login is configured (default: admin)
# ARA_API_KEY=...                 # set the same value in .env to require X-ARA-Key on every API call
# NEXT_PUBLIC_API_URL=/api/ara    # then route the browser through the same-origin relay
# COG_SESSION_SECRET=... COG_REPS=... (from `ara reps env`) to require a login; see deploy/DEPLOY.md
```

Keys can also be pasted on the **Settings** page once the API is up: they are written to `context/secrets.env`
(gitignored), applied immediately, shown masked afterwards, and each service has a "Test connection" button.
Everything a run costs is capped per run (`ARA_CREDIT_BUDGET`, default 400 Crustdata credits; `ARA_DEEP_BUDGET`
300 for the relationship map; `ARA_SUMBLE_BUDGET` 140); the run stops calling the vendor past the cap and says so.

### 4. A rep's day in the console

1. **Watchlist** (`/`): this week's efficiency pressure across the Fortune 1000, each row with its quote and link.
   *Find companies* runs the five backtested signals over a universe for a time window and shows the credit estimate
   before it spends. *Deal patterns* shows which signal combinations preceded Cognition deals, with the counts.
   *Tracked* lists the companies you follow and what happened in the last month that clears the relevance rules.
2. **Accounts** (`/accounts`): "Research another company" takes a domain and opens the run page (stages in
   parallel, credits and dollars per stage). A Fortune 100 account takes about 20 minutes and 250 to 450 credits.
   From the CLI: `.venv/bin/ara research ford.com --rep anmol`, then `.venv/bin/ara deepen ford.com` for the
   full relationship map and faces.
3. **The account plan** (`/accounts/<domain>`): the company card (every tile has a source), *Why now* (only
   signals that correlated with deals, each with a verbatim quote), *Who to reach* (targets with a warm route
   through someone you or a colleague actually knows, or cold and aimed lower in the org, with the reason), the
   org chart (double-click for full screen; dashed lines are inferred, solid lines darken with two-way post
   engagement), email and LinkedIn drafts in your voice with Copy, prior HubSpot touches, and the buttons:
   *Teach* (a plain sentence becomes code-checked rules), *Replied / Meeting* (outcomes), *Send to HeyReach*.
4. **My network** (`/network`): upload your LinkedIn connections export and the map shows your direct paths into
   the account you are working, or says there is none. Export from LinkedIn: Settings & Privacy, Data privacy,
   Get a copy of your data, Connections (a CSV arrives by email). CLI: `.venv/bin/ara network import anmol Connections.csv`.
   Colleagues' uploads are pooled, so a route can be "through Jordan".
5. **Settings** (`/settings`): keys for HeyReach, HubSpot, Crustdata, Sumble, Parallel, Anthropic and Together.

Every brief is also written to `out/<domain>/<run_id>/` (`brief.md`, module JSON, `messages/`), and
`.venv/bin/python -m ara.export_static` rewrites `web/public/data` so the static console shows your runs.

### 5. One module at a time

```bash
.venv/bin/ara company ford.com          # company card from Crustdata, SEC EDGAR and the web
.venv/bin/ara contacts ford.com         # buying center and inferred reporting lines
.venv/bin/ara signals ford.com          # intent signals with verified quotes
.venv/bin/ara warm-paths ford.com       # routes in from the engagement graph and the reps' networks
.venv/bin/ara sumble ford.com           # tech stack, teams, hiring, credits spent
.venv/bin/ara plan ford.com --rep anmol # the break-in plan as JSON
.venv/bin/ara --help                    # everything else: screen, track, outreach, customers, voice, feedback
```

### Troubleshooting

- `npm run dev` fails with a missing `@tailwindcss/oxide` or `lightningcss` binary on Apple Silicon:
  `cd web && npm install --no-save @tailwindcss/oxide-darwin-arm64 lightningcss-darwin-arm64` (do not commit the lockfile change).
- The console says "API unreachable": start `.venv/bin/ara serve` first; after editing `ara/`, restart it.
- A run ends with "credit budget reached": raise `ARA_CREDIT_BUDGET` in `.env` or rerun, cached calls are free.
- Tests expect no `ARA_API_KEY` in the environment; `tests/conftest.py` blanks it.

## Keys and what each unlocks

| Key | Required | Unlocks |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | yes | extraction, judging, drafting (Claude) |
| `TOGETHER_API_KEY` | yes | rep-voice rewrite on open-weight models and per-rep fine-tuning; falls back to Claude Haiku |
| `PARALLEL_API_KEY`, `EXA_API_KEY` | yes | richer web research with per-field citations; falls back to Crustdata web search |
| `CRUSTDATA_API_KEY` | yes | company/people graph, job posts, LinkedIn posts and engagement, web search and fetch |
| `SERPAPI_API_KEY` | optional | Google News and Jobs as structured results |
| `GITHUB_TOKEN` | optional | higher rate limits for org-level repo signals |
| `FATHOM_API_KEY` | optional | real call transcripts; otherwise fixtures |
| `SUMBLE_API_KEY` | optional | tech stack from job posts (SCM, CI, AI coding tools, legacy), engineering teams, Devin-relevant job posts and leaders; `ARA_SUMBLE_BUDGET` caps credits per run (see `context/SUMBLE.md`) |
| `HEYREACH_API_KEY` + `ARA_SEND_LIVE=1` + `ARA_SEND_ALLOWLIST` | optional | the only path that sends: LinkedIn messages through HeyReach (see below) |
| `ARA_DEEP=1` | optional | live runs read a year of the anchors' posts and who at the account engaged (colleague ties, engaging colleagues added as contacts); 0.5 credit per indexed post, 1 + 5 per 100 reactors + 5 for comments per live re-read, 1 per enriched colleague |
| `ARA_PHOTOS=1` | optional | live runs store a local face for every contact, route person and engager (1 credit per never-seen person) |
| `ARA_DEEP_BUDGET` | optional | credits the two stages above may spend together per run (default 150); each stops before the call that would cross it |
| `ARA_CREDIT_BUDGET` | optional | Crustdata credits one run may spend on uncached calls (default 400, enforced in `ara/adapters/crustdata.py`); cached replays never count |
| `ARA_WATCH_CREDIT_BUDGET` | optional | credits one watchlist refresh may spend (default 1200); the screener and tracker take `max_credits` per request instead |
| `ARA_OFFLINE=1` | optional | replay from `.cache/` only: no network and no paid call anywhere (Crustdata, Sumble, Claude, Together, CRMs, HeyReach) |
| `ARA_CACHE_DIR` | optional | where the response cache lives (default `.cache/`); point it at a shipped cache to replay a run |
| `ARA_API_KEY` | deployment | shared secret the web console's `/api/ara` relay sends as `X-ARA-Key`; when set, every route but `/health` requires it |

Every brief opens with a company card: HQ, headcount and growth, industry, business model, who they sell to, revenue,
net income, funding, founded and ownership, one line each with its source, plus a one-sentence description the model
writes only from those facts (`GET /accounts/{domain}/company-card`). Industry comes from the SEC filer record and
LinkedIn, business model from a rule over SIC and description keywords (a model breaks only an exact tie), and
"who they sell to" from Item 1 of the 10-K for public companies or the company's own about page otherwise.

## What a run produces

`samples/ford.com` and `samples/capitalone.com` are complete runs committed as they came out (brief, account plan,
pre-call brief, MEDDPICC pre-fill, module JSON, and per-contact messages). Screenshots of the console are in
`docs/screenshots/`.

![Account overview](docs/screenshots/overview.png)

## Learning from the customer base

`context/signals/customers/` holds a dated, cited dossier for every publicly named Devin customer: hires into
champion roles, job posts by signal class, company and executive posts, headcount by function, funding, news, SEC
filings, the customer's own case study, and a why-they-bought narrative that cites event ids. `CUSTOMER_GRAPH.md`
aggregates them into share and lead time per signal class; `context/archetypes/` turns them into per-industry
buying-center archetypes (who champions, who signs, who blocks, in what order) that the buying map applies to
lookalike accounts. A new closed-won customer re-runs all of it: `ara customers add`, the `/customers/closed-won`
webhook, or the CI workflow in `ci/` that opens a pull request with the regenerated analysis (`context/ITERATION.md`).

The dossiers and the backtest also rank what the agent finds (`ara/signals/ranking.py`): every signal is ordered by
strength x confidence x a deal weight from the backtest lift (classes seen more often at customers than at lookalikes
are up-weighted; "not predictive" classes are not), and carries a `deal_evidence` block computed in code: "seen at 9 of
46 customers before they bought, about 4 months ahead" plus up to three dated, linked customer events of the same
class. Signals below `SIGNAL_FLOOR` (strength 2, confidence 0.6) stay in the brief but never lead a draft or the plan's
why-now list. The drafter picks the lead signal per contact (about them, then their team, then their persona, then the
account), frames the message by route (`cold`, `warm_direct`, `warm_via`, `colleague_via`), shares one ask across email
and LinkedIn, and stores a draft that fails its checks as rejected so the brief says "no draft cleared the checks".

```bash
.venv/bin/ara customers add acme.com --name "Acme" --industry banking --date 2026-10-01 --source https://...
.venv/bin/ara customers graph --new-only && .venv/bin/ara customers archetypes
```

## Screener and tracker

For SDRs and AEs who want to find accounts by signal rather than research one at a time. The **screener**
(`ara/screener/`) runs the five backtested signals (new engineering leader, AI-first mandate, platform / developer
experience team, applied AI team, efficiency pressure; `context/signals/HIERARCHY.md`) over the Fortune 1000, the
rep's tracked companies, or every researched account, for a window of 7, 30, 90, 180 or 365 days, and ranks the
companies that match by rule. Runs are async with progress, capped at `max_credits` (default 300), and cached per
signal, window and day. The **tracker** (`ara/tracker/`) follows companies a rep picks and lists what happened in
the last month that clears the relevance rules in `context/tracker/RELEVANCE.md`, with every filtered item and why.
Costs and the live run are in `context/screener/README.md`.

```bash
.venv/bin/ara screen estimate --window 90d                 # companies, credits, cached share; spends nothing
.venv/bin/ara screen run --window 30d --signals new_leader_champion_role,ai_native_mandate --max-credits 100
.venv/bin/ara track add intuit.com --rep admin && .venv/bin/ara track check intuit.com --rep admin --window 30d
```

API: `GET /screener/signals`, `POST /screener/estimate`, `POST /screener/runs`, `GET /screener/runs[/{id}]`,
`GET|POST /tracker/companies?rep=`, `DELETE /tracker/companies/{domain}?rep=`,
`GET /tracker/companies/{domain}/updates?rep=&window=`, `POST /tracker/companies/{domain}/check?rep=`,
`POST /tracker/check-all`.

Deal patterns (`context/signals/PATTERNS.md`, `patterns.json`) ask which *combinations* of signals, in which order,
preceded a purchase: every pair and triple of dossier features inside the 180 days before conversion, with
time-ordering ("a new engineering leader, then an AI-first post within 90 days"), counted at customers and at
industry-and-size lookalikes (`context/signals/controls/`, built by `ara signals controls`, which spends credits).
`ara signals patterns` runs offline and writes precision, recall, lift, Fisher p, lead time and dated examples per
pattern, labelled strong pattern / promising / hypothesis. The console shows them under "Combinations that predict
a deal", the Watchlist's "Deal patterns" option runs one over a universe (`POST /signals/patterns/screen`), and a
tracked company's feed opens with "Matches pattern X as of <date>" when its updates complete one.

## Enterprise integrations

Adapters for HubSpot, Salesforce, Gong, Fathom, Outreach, Salesloft, and Slack sit behind the same interfaces the
fixtures use, selected with `ARA_CRM` and `ARA_CALLS`. Webhooks under `/webhooks/` turn a new call into an extracted
transcript and a proposed next step, and a closed-won deal into a regenerated customer analysis. Every write to a
CRM is a note, task, or proposal with the quote and timestamp behind it, never a field overwrite. Scopes, env vars,
and payloads are in `context/INTEGRATIONS.md`.

## The full loop: send through HeyReach, learn from the replies

A rep can ask ARA to run the whole process for an account: reuse the research, build the break-in plan, take each
target's LinkedIn message through the draft checks, hand the messages to HeyReach (list + running campaign, the
message as a `{{ara_message}}` variable), collect replies (webhook or poller), classify them, and write a report with
a "what to change" list that feeds the next loop. Intro requests for warm routes are to-dos for the rep; ARA never
messages a connector.

```bash
.venv/bin/ara outreach run ford.com --rep admin            # dry run: every payload stored, nothing sent
.venv/bin/ara outreach run ford.com --rep admin --live     # live only when the three switches below are set
.venv/bin/ara outreach sync                                # poll HeyReach for replies (no webhook needed)
.venv/bin/ara outreach report <outreach_id>                # sent, replied, classified replies, what to change
```

> **WHAT MAKES IT LIVE.** A message reaches HeyReach only when `HEYREACH_API_KEY` is set **and** `ARA_SEND_LIVE=1`
> **and** the person's LinkedIn URL is in `ARA_SEND_ALLOWLIST` (comma list, or `*`). Anything else is a dry run whose
> exact payload is written to `out/heyreach/dry_runs/` and shown in the UI. The console's "Send to HeyReach" button
> lists exactly who and what will go, says DRY RUN or LIVE, and lets the rep untick people. ARA never starts or
> resumes a campaign: a person creates and starts it in HeyReach. Setup, endpoints and payloads: `context/HEYREACH.md`.

## Repository layout

```
ara/            the agent (see SPEC.md for module contracts)
  researchers/  company, org, hierarchy (inferred org chart), warm_paths, signals, touches, engagers, deep, profiles, ties, sumble
  facts/        store (SQLite, dbt-shaped tables) and reconcile (confidence)
  drafting/     drafter, checks, voice/ (style card, rewrite, checker, finetune)
  positioning/  kb/ (versioned Devin positioning), loader, refresh
  conversations/ ingest, extract, next_step
  feedback/     capture, rules, retrieval, outcomes, show, teach (rep corrections -> rules)
  breakin/      the break-in plan: targets, routes with credibility, prior touches, drafts, steps (plan, people, routes, cli)
  network/      a rep's LinkedIn connections export -> enriched relationship map and warm paths (connections, enrich, paths, policy, routes, cli)
  reps/         rep logins, profiles, background, similarity and likely mutuals
  signals/      deal patterns and the backtest over the customer base (patterns, pattern_screen, backtest, controls, customer_graph, archetypes)
  screener/     signal screener over the Fortune 1000 (catalog, detectors, universe, runs, routes, cli)
  tracker/      tracked companies and their signal updates (updates, relevance, routes, cli)
  watcher/      efficiency-pressure watchlist (pipeline, routes, cli)
  outreach/     the HeyReach loop: store, loop, replies, sync, report, routes, cli
  adapters/     crustdata, sumble, cache, edgar, web, github_api, crm (hubspot, salesforce), heyreach, gong, slack, outreach, salesloft
  graph.py      LangGraph pipeline     cli.py  command line     api.py  FastAPI for the UI
  company_card.py  the fixed company card    deepen.py / deep_enrich.py  give a stored run the Ford sample's depth
  people_photos.py / company_logos.py  local faces and logos under web/public/   mcp_server.py  the MCP surface
context/        context-as-code: personas, signal taxonomy and hierarchy, customers and their dossiers, archetypes, suppression policy,
                reps (networks, voice, rules), watchlist, screener, tracker, outreach loops
web/            Next.js UI (the /api/ara relay adds X-ARA-Key)
deploy/         Render start script (persistent-disk symlinks) and DEPLOY.md; render.yaml at the root
evals/          golden facts, signal labels, message checks, injection fixtures
fixtures/       CRM, call, deal, and integration fixtures
samples/        committed runs for the reference accounts
ci/             the customer-graph, tracker and watchlist workflows (install into .github/workflows)
```

## Security and data handling

API keys live in `.env` and are never written into outputs. LinkedIn-derived data comes only through a vendor
with a documented opt-out and deletion path; the agent never scrapes LinkedIn or uses cookie automation.
GitHub is used for company-level signals only. Call transcripts stay in the local store; only derived style
fields go to the voice provider. Every vendor record keeps its retrieval timestamp so a deletion request can be honored.
