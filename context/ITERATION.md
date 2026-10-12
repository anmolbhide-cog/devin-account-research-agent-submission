# The iterative customer loop

Every signed contract teaches ARA who the buyer was, which signals preceded the buy, and what order to approach a
lookalike in. A Fortune 100 car company and a Fortune 100 bank do not buy through the same people, so the lesson is
kept per industry group (`context/archetypes/<group>.yaml`) and applied to the next account in that group.

## What a signed contract does

```
CRM closed-won webhook            one-line YAML edit
POST /customers/closed-won        ara customers add <domain> --name --industry --date --source
  {domain, name, industry,          (or edit context/customers.yaml by hand)
   closed_at, source, token}                 |
          |                                  |
          v                                  v
  context/customers.yaml  <--- appended idempotently by domain (re-posting is safe)
          |
          | push to main touching context/customers.yaml (or workflow_dispatch)
          v
  ci/customer-graph.workflow.yml (install into .github/workflows/)
     ara customers graph --new-only      -> context/signals/customers/<slug>.json + .md   (dossier: 365 days of
                                            dated, cited events before conversion, buying center snapshot,
                                            case-study champions, narrative + approach order)
                                         -> context/signals/customers/CUSTOMER_GRAPH.md (aggregate)
     ara customers archetypes --backtest -> context/archetypes/<group>.yaml + README.md   (who to talk to, in
                                            what order, per industry group; evidence vs seed labelled)
                                         -> context/signals/HIERARCHY.md + weights.yaml  (signal backtest)
          |
          v
  pull request (peter-evans/create-pull-request) with the regenerated context
          |
          v
  a person reviews and merges                 <- the only write to main
          |
          v
  next `ara research <domain>`:
     ara.researchers.org.map_buying_center -> apply_archetype(): titles matching the group's champion /
       economic-buyer / blocker patterns get persona_fit x (1 + 0.3 x weight), tier-4 evidence `archetype:<group>`
     ara.researchers.org.approach_order_for(account) -> the order the drafter and AE brief recommend
     ara.researchers.signals -> weights.yaml from the refreshed backtest
```

## The three entry points

1. **Webhook** (`ara/api.py`, `POST /customers/closed-won`): body `{domain, name, industry, closed_at, source, token}`.
   `token` must equal the `ARA_WEBHOOK_TOKEN` environment variable (503 when unset, 401 when wrong). The handler
   appends to `customers.yaml` and starts a background thread: `build_customer` -> `aggregate` -> `build_archetypes`
   -> `backtest` (each step best effort; progress at `GET /customers`). It does not commit; the YAML edit is what the
   GitHub Action reacts to once pushed.
2. **CLI** (`ara customers add`, `list`, `graph`, `archetypes`): the same append, then the same steps, run locally.
3. **GitHub Action** (`ci/customer-graph.workflow.yml (install into .github/workflows/)`): on push to `main` touching `context/customers.yaml`
   or on `workflow_dispatch`, Python 3.12 via `uv`, secrets `CRUSTDATA_API_KEY`, `ANTHROPIC_API_KEY`,
   `PARALLEL_API_KEY` as env, the `.cache/` directory restored so replays cost nothing, then a PR.

## Why a PR and not a direct commit

The archetype changes how the next account is ranked and who the drafter writes to first. A reviewer checks three
things before merging: the new dossier's narrative actually cites events (not a guess), the archetype row that moved is
backed by evidence rather than seed, and the hierarchy's lead signals still make sense. The YAML labels each row
`evidence`, `seed` or `evidence+seed` precisely so this review takes a minute.

## Seed versus evidence

`fixtures/deals/*.json` are synthetic closed-won deals (fictional companies, `source: "synthetic seed"`) that encode
how automotive, financial services, insurance, healthcare and industrial deals are expected to run before enough real
dossiers exist. They count 0.5 of a real customer, are reported in separate `n_synthetic` columns, and are never shown
as evidence. As real customers land in a group, the seed's share of the weight falls automatically; delete the fixture
files for a group when its confidence reaches `high`.

## Local run

```
ara customers add acme-motors.com --name "Acme Motors" --industry automotive --date 2026-10-01 --source "crm:0061234"
ara customers graph --new-only
ara customers archetypes            # add --backtest to refresh HIERARCHY.md (spends credits)
ara contacts ford.com               # the archetype now boosts matching titles; see evidence archetype:automotive_and_mobility
```
