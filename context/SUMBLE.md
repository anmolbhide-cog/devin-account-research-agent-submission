# Sumble in ARA

Sumble (https://sumble.com) builds company data from job posts and people profiles: a confirmed-used tech stack, teams
extracted from postings, job posts with extracted technologies, and people with LinkedIn URLs. ARA uses it to answer
"what do they run, who builds it, and is anything Devin-shaped in flight" with counts and links a rep can check.

- Client: `ara/adapters/sumble.py` (cached through `ara/adapters/cache.py`, budgeted, credit-logged).
- Research step: `ara/researchers/sumble.py` (graph node `sumble`, parallel to company and org, before signals).
- CLI: `ara sumble <domain> [--export] [--json] [--budget N]`.
- Docs read 2026-10-10: https://docs.sumble.com/llms.txt and every API page it links; OpenAPI at
  `https://api.sumble.com/openapi.json?version=v9`. Base URL `https://api.sumble.com/v9`, `Authorization: Bearer`.

## Endpoints, cost, and what this key can do

Every response carries `credits_used` and `credits_remaining`. Measured costs are from live calls on 2026-10-10.

| Endpoint | Returns | Credit cost (docs) | This key | Measured |
| --- | --- | --- | --- | --- |
| `POST /organizations` (match or filter) | firmographics; per-entity metrics (`job_post_count`, `people_count`, `team_count`, growth) for a technology, category, job function, project or query | 1 per org + 1 per paid attribute + 1 per entity metric (exploded categories x techs). `id/slug/name/url/sumble_url` free but only returned when asked for | works | resolve (free attrs) 1; 5 attributes + 10 tech metrics 16 |
| `GET /organizations/{id}/techs` | confirmed-used stack by business function and category; primary techs plus the full `evidence` list with `job_post_used_count` | 1 per primary technology returned (evidence free) | works | Ford 82, Capital One 71 |
| `GET /organizations/{id}/signals` | champion moves, new hires, tech mentions, projects, trends | 1 per signal | HTTP 200 but empty (signals need a paid plan with signal configs) | 0 |
| `POST /signals` | signal search across the feed (last 60 days) | 1 per signal | HTTP 200, always empty (no configs on the plan) | 0 |
| `POST /signals/priority` | AI digest of priority signals | 1 per item | HTTP 200, empty | 0 |
| `POST /signals/configs` | standing signal rules | free | "No signal configs are visible... Signals are available on paid Sumble plans" | 0 |
| `POST /signals/priority/{id}/relevance` | feedback on a priority signal | free | not used | - |
| `GET /organizations/{id}/intelligence-brief` | AI account brief (202 while generating) | 50 per completed brief | **HTTP 403** "No company research found for your domain. Contact support to set up your account." | 0 |
| `POST /jobs` (ids or filter) | title, description, location, posted date, extracted technologies (`used` flag), teams, functions, levels, projects, related people | per job: 1 + 1 per paid attribute (`title` free but must be asked for) + 1 per related person | works | 4 jobs x (1 + description, posted_date, technologies, teams) = 20; titles by id 4 |
| `POST /teams` | teams from job posts: breadcrumbs, jobs_count, technology_list, functions, locations, related people, job posts | per team: 1 + 1 per paid attribute + 1 per person + 1 per job post | works | 5 teams x (1 + jobs_count, technology_list) = 15 |
| `POST /people` (async: start, then poll `request_id`) | name, LinkedIn, title, function, level, location, experience, summary; email 10 / phone 80 extra | per person: 1 + 1 per paid attribute (`name` free but must be asked for) + 1 per related person | works | 5 x (1 + linkedin_url, job_title) = 15; names by id 2 (Ford) / 5 (Capital One) |
| `POST /technologies/lookup` | canonical slugs and categories | 1 per 100 matched | works | 68 names = 1 |
| `POST /technologies/find`, `/technologies/categories/lookup`, `/projects/lookup`, `/jobs/title-lookup`, `/locations/find` | lookups | 1 if found / 1 per 100 matched | wrapped, not needed at run time | - |
| `GET /organization-lists`, `GET /organization-lists/{id}` | saved lists | 1 per list or member returned | works (one empty "Starred Accounts" list) | 1 |
| `GET /contact-lists`, `GET /contact-lists/{id}` | saved people lists | 1 per list or person returned | wrapped, not called | - |
| `POST /organization-lists`, `.../organizations`, `/name`, `/deleted`, `/signals`; `POST /contact-lists`, `.../people` | create and edit lists | free | create/add wrapped; research never writes | - |
| `GET /documentation/search`, `POST /support`, `POST /support/data-quality` | docs search, support tickets | free | docs search wrapped; support not used | - |

Advanced query syntax (string): `technology IN ('github-copilot', 'cobol') AND hiring_period EQ '6mo'`,
`job_function IN ('Software Engineer', 'Platform Engineer') AND job_level_min EQ 'Director'`. Job functions use display
names, not slugs (the API suggests the right spelling on a 400). `hiring_period EQ '1y'` matched nothing; `'6mo'` works.

## Per-account cost (what `ara sumble` / the `sumble` graph step spends)

| Step | Ford (org 142) | Capital One (org 26) |
| --- | --- | --- |
| resolve | 1 | 1 |
| tech stack | 82 | 71 |
| tool counts (attributes + 10 tech metrics) | 16 | 16 |
| job posts (4, with description) + titles | 24 | 24 |
| teams (5) | 15 | 15 |
| people (5) + names of the leaders | 17 | 20 |
| org signals | 0 (empty) | skipped by budget |
| total | **155** | **147** |

Balance: 500 at the start of the integration, 186 after it (314 spent: 155 Ford, 147 Capital One, 12 on discovery
and query-syntax checks). The cache makes every rerun free; `ARA_OFFLINE=1 ara sumble ford.com` replays with zero calls.

Controls: `ARA_SUMBLE_BUDGET` (per-run cap, default 140; a step whose worst-case estimate would cross it is skipped and
listed under `skipped`), `ARA_SUMBLE_MIN_BALANCE` (default 25), `ARA_SUMBLE_JOBS/TEAMS/PEOPLE` (page sizes, default
4/5/5), `ARA_SUMBLE_BRIEF=1` (ask for the 50-credit brief; 403 on this key). Never call paid endpoints in loops over
many companies: the tech-stack call alone is 70-80 credits for a large enterprise.

## How the data is used

- **Tech stack** (`company.tech_stack`, `company.stack.<group>` facts, tier 2): every confirmed-used technology is put in
  a Devin group by a fixed table (`DEVIN_GROUPS`): source control (Devin-native vs needs a mirror), CI/CD, AI coding
  tools (displacement / expansion, and Windsurf = existing footprint), legacy and mainframe, languages, cloud and IaC,
  observability, code quality and security, AI/ML platforms, data platform. Coding agents, GitHub Enterprise, GitLab,
  Perforce, mainframe and COBOL get job-post counts from the organizations endpoint because the stack endpoint only
  shows the top five categories per function.
- **Job posts** with descriptions become signal candidates (`source: sumble.jobs`, tier 1): the quote is cut from the
  description by code, verified verbatim, and judged like every other candidate (`ai_tooling_in_jobs`,
  `modernization_program`, `devex_platform_org`, `security_backlog`, `existing_devin_footprint`, ...).
- **Teams** and **people** go into the brief's "What they run" section; people are deduped against the buying map by
  LinkedIn slug, then exact name. In the break-in plan, a contact Sumble's engineering-leadership search also returns
  gets a small rank bonus (never above route strength) and a one-line evidence note on the target card.
- **Why now** in the plan: verified signals first; empty slots are filled with the newest Sumble job posts that name
  Devin-relevant tools (dated, linked).
