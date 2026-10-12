# Cog web console

Next.js 15 (app router, TypeScript, Tailwind v4, shadcn/ui) front end for the Account Research Agent (the `ara` package; the product name in the UI is **Cog**). It renders exactly the models in `ara/schemas.py` and reads through the FastAPI backend in `ara/api.py`, or, in static mode, through a JSON export of the same responses.

## Run (live mode)

```bash
# 1. API (from the repo root)
.venv/bin/uvicorn ara.api:app --port 8787 --reload

# 2. UI
cd web
npm install
npm run dev          # http://localhost:3000
```

`NEXT_PUBLIC_API_URL` overrides the API base (default `http://localhost:8787`). Put it in `web/.env.local` if the API runs elsewhere.

```bash
npm run build        # production build, zero type errors expected
npm run lint
```

## Static data mode (no Python API)

The Vercel deployment has no Python process, so the client can read a JSON export of the API responses instead. Export from the repo root:

```bash
.venv/bin/python -m ara.export_static        # writes web/public/data/ (about 3.4 MB, 30 files)
```

It writes, mirroring the GET endpoints one to one: `accounts.json`, `accounts/<domain>/brief.json` and `brief.md` (the run named in `samples/<domain>/summary.json`), `runs/<run_id>.json` and `runs/<run_id>/events.json`, `signals/hierarchy.json`, `reps/<rep_id>.json`, `positioning.json` plus `positioning/kb/<name>.json`, `customers.json`, `customer-graph.json` (CUSTOMER_GRAPH.md plus every dossier keyed by slug), `archetypes.json`, `reps/index.json` and `reps/<rep_id>/background.json` (rep backgrounds; placeholders are labelled `placeholder: true`) and a `manifest.json`. **`web/public/data/` is committed** so a Git-triggered deploy ships the data; re-run the export and commit after a new sample run.

Company logos live next to the data. `npm run logos` (`scripts/fetch-logos.mjs`) reads every domain in `accounts.json`, `customers.json` and `accounts/*/`, downloads an icon for each into `web/public/logos/<domain>.<ext>` (Google's favicon service at 128px, then DuckDuckGo, then the site's own touch icon; the `www.` host is tried when the apex does not resolve) and regenerates `lib/logos.generated.ts`, which lists the domains that have a local file and those that had none anywhere. `components/company-logo.tsx` renders the local file when there is one, falls back to the favicon service for accounts researched since the last run, and shows the first letter of the name when neither resolves. **`web/public/logos/` is committed**; re-run `npm run logos` after the export when new domains appear (`--force` refetches everything).

The client (`lib/api.ts`) picks the source per call:

- `NEXT_PUBLIC_DATA_MODE=static` forces reads from `/data/...`.
- Otherwise it tries the live API first and, on a network error (API unreachable), switches the whole session to `/data/...`.
- In static mode the mutations (start run, feedback, regenerate, mark sent) are no-ops that show the toast "Read-only demo: connect the API to act", the run console replays `events.json` instead of opening the SSE stream, and a "read-only demo" pill appears in the sidebar and the mobile header.

## Rep logins

`middleware.ts` protects every route, including `/data/*`, except `/login`, `/api/login`, `/api/logout`, `/_next/*` and `/favicon*`. Pages redirect to `/login?next=...`; `/data/*` and `/api/*` answer `401`. Each rep signs in with their rep id (or email) and their own password; the middleware forwards the verified rep id to pages and route handlers as the `x-cog-rep` header.

| Variable | Where | Purpose |
| --- | --- | --- |
| `COG_REPS` | server | the rep registry: a JSON array of `{id, name, email?, salt, hash}` with `hash = scrypt(password, salt)` (N=16384, r=8, p=1, keylen 32, hex; salt hex). Produced by `ara reps env` / `ara reps vercel-sync` from `context/reps/registry.json` |
| `COG_PASSWORD` | server | fallback shared password; signs in as rep `admin` when the rep id is left empty (or is `admin`). Keeps the original deploy working |
| `COG_SESSION_SECRET` | server | 32 random bytes (hex); the cookie value is `<rep_id>.<HMAC-SHA256(secret, rep_id + "|cog-v2")>` |
| `NEXT_PUBLIC_DATA_MODE` | build | `static` on Vercel; unset locally for live mode |
| `NEXT_PUBLIC_API_URL` | build | live API base, local only (also used server side by `/api/login` and `/api/me` to ask the API for the rep's background) |

Cookies: `cog_session` (httpOnly, Secure in production, SameSite=Lax, 30 days), `cog_onboard` (set by `/api/login` when the rep still needs onboarding) and `cog_onboarded` (set by "Looks right" on `/onboarding`; survives logout so onboarding runs once per browser). `/api/login` runs on the Node runtime (scrypt via `node:crypto`), is rate limited in memory to 5 attempts per minute per IP (per instance) and answers `401 {"error":"Invalid rep id or password"}` for a bad login, `429` when limited; unknown ids still pay a scrypt so the registry cannot be enumerated by timing. `/api/logout` (GET or POST) clears the session. `GET /api/me` returns `{id, name, has_background, placeholder, onboarded, mode}`. `POST /api/onboarded` marks onboarding done (`DELETE` resets it). Rotating `COG_SESSION_SECRET` signs everyone out. The edge middleware only verifies the HMAC; it never sees passwords or hashes.

Managing reps (from the repo root; passwords are never stored, only salted scrypt hashes in `context/reps/registry.json`):

```bash
printf '%s' "$PASSWORD" | .venv/bin/ara reps add anmol --name "Anmol Bhide" --email anmol@example.com --password-stdin
.venv/bin/ara reps list                       # ids, names, emails
.venv/bin/ara reps env                        # prints the COG_REPS JSON (hashes, no passwords) to paste into Vercel
.venv/bin/ara reps vercel-sync                # replaces COG_REPS on the Vercel project; prints nothing sensitive
```

Locally, with all three server variables unset, the gate is off in development (`npm run dev`) and every request is treated as rep `admin` (override with `COG_DEV_REP=anmol`); in a production build the gate fails closed (`503`) until the secret is set. To try it locally:

```bash
COG_REPS="$(.venv/bin/ara reps env)" COG_SESSION_SECRET=$(openssl rand -hex 32) npm run build && npm run start
```

No password lives in the repo. The generated credentials are in `out/cog-credentials.txt` (gitignored).

## Onboarding and the rep background

After the first login a rep without a LinkedIn background is redirected once to `/onboarding` (one step: paste your LinkedIn URL). In live mode the page calls `POST /reps/<id>/linkedin` on the API, which builds the background through Crustdata (`person_enrich` + the last 10 posts, about 11 credits, cached) and one Claude summary, stores it in `context/reps/<id>/background.json`, and seeds the rep's style card from their own posts when there is no sent-mail corpus. In static mode the page shows the exported background (`/data/reps/<id>/background.json`) when it exists, or a clear message that the live API is needed; placeholders are labelled. "Looks right" sets `cog_onboarded` and goes Home. The background renders through `components/rep/background-card.tsx` (`RepBackgroundCard` for a loaded background, `RepBackgroundPanel` for a rep id) around the 21st.dev `ProfileCard`: name, headline, top posting themes, connection count, summary, schools and a past-companies timeline.

Who decides whether onboarding is needed: in static mode the middleware reads `public/data/reps/index.json` (bundled at build time; written by `ara.export_static` as `{reps: [{id, name, has_background, placeholder}]}`); in live mode `/api/login` asks the API (`404` on `/reps/<id>/background` means not built). `admin` never onboards. The background also feeds `shared_background` warm paths (`ara/reps/overlap.py`): people at the account who share a past employer or school with the rep.

## Deploy (Vercel, project `cog`, personal team only)

`web/` deploys as a standalone Next.js project (`web/vercel.json`); the repo root is not a Vercel project. Every command runs under the personal team scope so the site never appears in the Crustdata workspace.

```bash
cd web
npx vercel link --scope anmol-s-projects23 --project cog --yes
printf '%s' "$PASSWORD" | npx vercel env add COG_PASSWORD production --scope anmol-s-projects23
printf '%s' "$SECRET"   | npx vercel env add COG_SESSION_SECRET production --scope anmol-s-projects23
printf '%s' static      | npx vercel env add NEXT_PUBLIC_DATA_MODE production --scope anmol-s-projects23
npx vercel --prod --yes --scope anmol-s-projects23
```

Redeploy after changing any env var: `COG_*` are read at request time, `NEXT_PUBLIC_DATA_MODE` is baked in at build time. For Git-triggered deploys set the project's Root Directory to `web`.

## Pages

The rep nav is three screens (Watchlist, Accounts, My network); everything else sits under a collapsed **More** row in the sidebar and in the Cmd/Ctrl+K palette. The rep screens live in `components/focus/*`.

| Route | What it shows |
| --- | --- |
| `/` (also `/watchlist`) | **Watchlist**, two tabs. **Find companies** (`components/focus/screener.tsx`): the five deal signals as toggle cards (plain line, "1.5x more often at customers", lead time, Weak/Hypothesis), timeframe (`7d`..`365d`), Match any/all, universe (Fortune 1000 / I track / I researched), the credit estimate (`POST /screener/estimate`) on the Run button, progress (`POST /screener/runs`, polls `GET /screener/runs/{id}`), ranked result cards (signal chips with counts, latest hit with source and person, "You know N people there", Research/Open plan, Track) and recent searches (`GET /screener/runs?rep=`, `?run=<id>`). Until a search is run it shows the weekly efficiency-pressure ranking (`GET /watchlist`). **Tracking** (`components/focus/tracking.tsx`, `?tab=tracking&company=<domain>`): tracked companies with "N new" and the top update; each company's feed (`GET /tracker/companies/{domain}/updates?window=`, 7d/30d/90d) with "Why this matters" from `relevance.reasons`, a collapsed "Filtered out (N)" list with reasons, Check now, Stop tracking, and a "What counts as relevant" popover (`RELEVANCE_RULES` in `lib/screener.ts`). |
| `/accounts` | Researched accounts, each with Open plan, plus the research box. |
| `/accounts/[domain]` | **Break-in plan** (`GET /accounts/{domain}/plan?rep=`, static `/data/accounts/<domain>/plan.json`): summary, why-now chips with sources, one card per person (face, route warm/cold, what to ask the connector, past touches, next step, drafts with Copy, "in your voice"), and a day-by-day checklist (ticks kept in the browser). Regenerate calls `POST /accounts/{domain}/plan/regenerate?rep=`. "Full research" (`?view=research`, and old `?tab=` / `?run_id=` links) opens the full brief below. |
| `/reps/[id]/network` | **My network**: drop LinkedIn's Connections.csv (parsed in the browser, sent to the API when live, kept in localStorage when static), stats, "Your ways in" (per researched account and watchlist company: people there now, then alumni, with who each can introduce you to from the plans), and a searchable list by company. `/reps/[id]/network/map` keeps the old canvas. |
| `/research` (More) | The original accounts table and run form. |
| `/runs/[id]` | Run console: SSE event stream grouped by stage (static mode: the exported event list), elapsed/credits/LLM-spend ticker, errors and notes, link to the brief. |
| `/accounts/[domain]?view=research` | Account brief with tabs: Overview, Buying map, Signals, Warm paths (+ Relationships), Touch map, Messages, Conversations. `?run_id=` picks an older run, `?tab=` deep-links a tab. `brief.md` downloads the Markdown rendering. |
| `/customers` | The 46 named Devin customers from `context/customers.yaml`: name, industry and group, conversion date proxy, dossier event count, source link. Group quick-filter and search. |
| `/customers/[slug]` | The customer's dossier markdown (`context/signals/customers/<slug>.md`): why they bought, buying center, signal timeline. Prev/next through the list. |
| `/archetypes` | `context/archetypes/README.md` plus each group's YAML rendered as a definition list (confidence, sources, champion / economic buyer / blocker title patterns with weights and examples). |
| `/signals` | `context/signals/HIERARCHY.md` rendered plus the `weights.yaml` table and the taxonomy. |
| `/reps/[id]` | Feedback summary markdown, active rules, style card JSON, recent feedback. |
| `/positioning` | KB manifest, file list and a Markdown viewer; proposed refresh diff and banned words when present. |
| `/login` | Rep login (rep id or email + password; empty id + shared password = admin). |
| `/onboarding` | First-login step: paste your LinkedIn URL, review the background, "Looks right". |

Evidence is the hero: every number, quote, contact and warm path shows a confidence chip (>= .80 solid, .60-.79 outlined, < .60 muted). Hovering the chip opens the evidence card with source, tier, published date, retrieved date and the link.

## Layout

- `lib/api.ts` typed client, schema types and the live/static data-source switch; `lib/use-api.ts` data hook and `useDataMode`; `lib/format.ts` formatting helpers; `lib/toast.ts` the toast store; `lib/session.ts` the cookie HMAC helpers shared by the middleware and the auth routes.
- `middleware.ts` the rep login gate; `app/login`, `app/api/login`, `app/api/logout`, `app/api/me`, `app/api/onboarded` the auth surface; `lib/me.ts` (`useMe`, `getRep`, `fetchBackground`, `submitLinkedIn`); `app/onboarding` and `components/rep/background-card.tsx` the rep background.
- Design notes and the before/after critique live in `DESIGN_NOTES.md`; `.design-shots/shoot.sh <dir>` screenshots every route at 1440 and 390 with the `chrome-devtools` CLI.
- `components/` shared pieces (confidence chip, evidence popover, badges, stat tiles, page header, empty states, markdown, command palette, app shell, toaster, run form, run console).
- `lib/screener.ts` the screener and tracker client: live endpoints first; in static mode, or while the API answers 404/405/5xx for them, the same calls run in the browser over the fixtures in `public/data/screener/` (`signals.json`, `pool.json`, `runs/example.json`) and `public/data/tracker/` (`companies.json`, `updates/<domain>.json`), all `"fixture": true`, with tracked companies and past searches in localStorage per rep. `lib/use-tracker.ts` is the shared tracked list behind every Track button (`components/focus/track-button.tsx`: watchlist and result cards, the plan header, Your ways in) and the new-updates count on the Watchlist nav row.
- `components/brief/*` the seven tabs of the account brief.
- `components/pages/*` client page bodies for the simpler routes (accounts, customers, customer dossier, archetypes, signals, positioning, rep).
- `components/ui/*` shadcn primitives plus the 21st.dev components: `sidebar` (wensity), `data-table` (arihantcodes), `segmented-control` (ddoemonn), `kbd-combo` (ai2), `cnippet-empty` (cnippet-dev).

Dark mode is class based (`next-themes`); toggle in the sidebar footer. Cmd/Ctrl+K opens the command palette; `G` then `A/C/T/S/P/R` jumps between pages.
