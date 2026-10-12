# Product family (2026)

Source index: https://docs.devin.ai/llms.txt and the cognition.com blog. Dates are announcement dates.

| product | what it is | launched | url |
|---|---|---|---|
| Devin Cloud | async agents, each session in its own VM; "Close your laptop. Come back to finished PRs." | - | https://devin.ai/cloud |
| Devin Desktop | the IDE formerly Windsurf, renamed 2026-06-02 | 2026-06-02 | https://cognition.com/blog/introducing-devin-desktop |
| Devin CLI | terminal agent | 2026-04-27 | https://docs.devin.ai/llms.txt |
| Devin Review | code review on any public or private GitHub PR; swap github -> devinreview in the PR URL | 2026-01-21 | https://cognition.com/blog/devin-review |
| Devin Security Swarm | parallel security remediation | 2026-07-01 | https://docs.devin.ai/llms.txt |
| Automations / Auto-Triage | event-driven Devins (incidents, tickets, alerts) | 2026-05-18 | https://cognition.com/blog/auto-triage |
| DeepWiki / Devin Wiki | generated, searchable documentation of a repo; public repos at https://deepwiki.com/<org>/<repo> | - | https://docs.devin.ai/llms.txt |
| Ask Devin | codebase Q&A at app.devin.ai/search | - | https://docs.devin.ai/llms.txt |
| Managed Devins | a parent Devin coordinates child sessions in parallel | 2026-03 | https://cognition.com/blog/devin-can-now-manage-devins |
| Scheduled Devins, Playbooks, Skills (Knowledge renamed 2026-09-18) | reusable task recipes and org knowledge | 2026-09-18 | https://docs.devin.ai/llms.txt |
| SWE-2 | Cognition's own model | 2026-09-10 | https://docs.devin.ai/llms.txt |
| Devin 2.2 | own Linux desktop for E2E testing, Review Autofix | 2026-02-24 | https://cognition.com/blog/introducing-devin-2-2 |
| Devin Fusion | "Frontier Performance at 60% Lower Cost" | 2026-06-29 | https://docs.devin.ai/llms.txt |
| Jira native agent | Devin as a Jira agent | 2026-09-30 | https://docs.devin.ai/llms.txt |
| PagerDuty integration | incident-driven sessions | 2026-09-11 | https://docs.devin.ai/llms.txt |
| 57 hosted MCPs | hosted MCP servers | 2026-09-25 | https://docs.devin.ai/llms.txt |

## Integrations (https://docs.devin.ai/llms.txt)
Slack, Microsoft Teams, GitHub and GitHub Enterprise Server, GitLab, Bitbucket Data Center, Azure DevOps, Perforce, Gerrit, Linear, Jira, PagerDuty, Databricks, MongoDB; Datadog, Sentry, Figma and Grafana via MCP; a Terraform provider; v3 API and a Python SDK.

## Offers the agent can produce (used by the drafter)
- A DeepWiki of a named public repo of theirs: https://deepwiki.com/<org>/<repo>
- A Devin Review on one of their public PRs (swap github.com -> devinreview.com in the PR URL, https://cognition.com/blog/devin-review)
- A scoped estimate for the migration or upgrade named in a signal, using the estimator method at https://cognition.com/blog/ai-productivity
