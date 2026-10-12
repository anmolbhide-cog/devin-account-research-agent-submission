# Running ARA on Cognition's own stack (Devin Playbooks, Knowledge, Automations)

ARA is a Python package with a CLI, an API, and an MCP server. On a team that already runs GTM Ops on Devin,
each module maps to a Devin primitive, and the human gates become pull requests on this repo.

| ARA module | Devin primitive | Trigger | Output lands in |
| --- | --- | --- | --- |
| `ara research <domain>` (full loop) | Playbook "Research account" | Slack: `@Devin research ford.com for jordan` (Automation) | `context/accounts/<domain>/brief.md` as a PR; summary posted back to the Slack thread |
| `ara signals` on a watchlist | Scheduled Devin (nightly) + Crustdata discovery watches (new champion hire, job posts matching the taxonomy, posts mentioning migration terms) | Watch webhook -> Automation | Per-rep digest channel; Signal object proposals in the CRM |
| `ara contacts` + warm paths | Playbook "Map buying center" | On demand from Slack or the MCP tool | `contacts.json`, `warm_paths.json`, rendered in the brief |
| Drafting and voice | Playbook "Draft outreach" (reads `ara/positioning/kb` as Devin Knowledge/Skills, rep rules from `context/reps/`) | After the plan gate PR is approved | `messages/*.md` in the account folder; Gmail drafts when `--send gmail-draft` |
| Conversations and next step | Automation on new Gong/Fathom recording for a tracked account | Webhook | `next_step.md` + proposed CRM task (proposal, not a write) |
| Positioning refresh | Scheduled Devin weekly: `ara positioning refresh` | Cron | `context/positioning/proposed_diff.md` as a PR; a person merges |
| Signal backtest | Scheduled Devin monthly, or on new customer | Cron / CRM closed-won webhook | `context/signals/HIERARCHY.md` + `weights.yaml` as a PR |

Guardrails that stay on in every mode: every CRM change is a proposal with a quote and timestamp; writes use a
separate credential and a snapshot; sends are dry-run unless a rep flips the flag for a named contact list;
the agent alerts on missing output (zero signals or contacts for an account that previously had them).

MCP registration for a rep's own agent:

```bash
claude mcp add ara -- /path/to/.venv/bin/python -m ara.mcp_server
```

Tools exposed: research_account, get_brief, research_company, map_buying_center, find_signals, find_warm_paths,
check_touches, draft_messages, prep_meeting, record_feedback, signal_hierarchy.
