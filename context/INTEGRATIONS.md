# ARA enterprise integrations

ARA reads from the systems a sales team already runs and writes back only things a human can accept or ignore:
proposals (Tasks), notes, and Slack messages. It never overwrites a CRM field. Every integration is optional and
env-gated; without keys the same code runs on fixtures and every write is a dry run.

> **The one integration that sends: HeyReach (`ara/adapters/heyreach.py`, `ara/outreach/`).** A LinkedIn message
> leaves ARA only when `HEYREACH_API_KEY` is set **and** `ARA_SEND_LIVE=1` **and** the recipient's LinkedIn URL is on
> `ARA_SEND_ALLOWLIST` (comma list or `*`; unset means nobody). Otherwise the call is a dry run and its exact payload
> is stored under `out/heyreach/dry_runs/` and on the outreach doc. ARA never starts, resumes or pauses a campaign and
> never uses the inbox send endpoint. Setup, endpoints, payloads and open questions: `context/HEYREACH.md`.

Code: `ara/adapters/{hubspot,salesforce,gong,calls,outreach,salesloft,slack,crm_common}.py`, `ara/webhooks.py`,
`ara/cli_sync.py`. Tests: `tests/test_integrations.py` (offline, recorded payloads in `fixtures/integrations/`).
Vendor doc URLs each module was verified against are in its docstring.

## The loop (why this is iterative)

```
Gong / Fathom ──new call──▶ POST /webhooks/gong|fathom ──▶ ingest ──▶ extract (Claude) ──▶ next step (rule table)
                                                                      │                      │
                                                                      ▼                      ├──▶ CRM Task "ARA proposal" (dry run unless ARA_CRM_WRITE=1)
                                                                 fact store                  └──▶ Slack post to the rep
HubSpot / Salesforce ──deal closed-won──▶ POST /webhooks/hubspot | /webhooks/crm/closed-won ──▶ context/customers.yaml
                                                                                             └──▶ customer signal graph (ara.signals.customer_graph) ──▶ signal weights
HubSpot ──contact/company changed──▶ POST /webhooks/hubspot ──▶ check_touches(account) ──▶ touch map refreshed (CRM + Outreach/Salesloft)
cron ──▶ ara sync calls / crm / digest ──▶ same pipeline, pull instead of push ──▶ Slack digest per rep
```

Sequence, one new call:

```
Gong            ARA API (/webhooks/gong)        Gong API              Fact store        CRM             Slack
 │ automation rule fires                            │                    │               │               │
 │──POST {callData{metaData,parties}, isTest}──▶    │                    │               │               │
 │                 │ X-ARA-Token check              │                    │               │               │
 │                 │──POST /v2/calls/extensive ────▶│                    │               │               │
 │                 │◀─ parties, brief, keyPoints ───│                    │               │               │
 │                 │──POST /v2/calls/transcript ───▶│                    │               │               │
 │                 │◀─ monologues (speakerId) ──────│                    │               │               │
 │                 │ map parties -> rep/prospect; Interaction + Utterances                │               │
 │                 │──put_interaction ──────────────────────────────────▶│               │               │
 │                 │ extract_call (Claude, cites utterance ids)          │               │               │
 │                 │ propose_next_step (rule table)                      │               │               │
 │                 │──propose_update(Task "ARA proposal: NextStep") ────────────────────▶│ (dry run / Task)
 │                 │──post_next_step ───────────────────────────────────────────────────────────────────▶│
 │◀── 200 {interaction_id, next_step, crm_task, slack} ─│                │               │               │
```

Every route requires `X-ARA-Token: $ARA_WEBHOOK_TOKEN` when that variable is set. Vendor signatures are checked in
addition when their secrets are set (`FATHOM_WEBHOOK_SECRET`, `HUBSPOT_CLIENT_SECRET`). `GET /webhooks/health`
lists what is configured.

## Env vars

| Var | Used by | Meaning |
| --- | --- | --- |
| `ARA_CRM` | `ara.adapters.crm.get_crm` | `hubspot`, `salesforce` or `fake` (default). A named CRM without keys falls back to fake. |
| `HUBSPOT_ACCESS_TOKEN` | hubspot | Private app token (Bearer). |
| `HUBSPOT_CLIENT_SECRET` | webhooks | Verifies `X-HubSpot-Signature-v3` on `POST /webhooks/hubspot`. |
| `ARA_HUBSPOT_SIGNAL_OBJECT` | hubspot | Optional custom object name to mirror signals into (properties `name, signal_class, quote, url, strength, confidence, account_domain`). |
| `ARA_HUBSPOT_LINKEDIN_PROPERTY` | hubspot | Contact property holding the LinkedIn URL (default `hs_linkedin_url`). |
| `ARA_HUBSPOT_PRODUCT_USER_PROPERTY` | hubspot | Boolean contact property marking product users (lifecyclestage customer/evangelist always counts). |
| `SALESFORCE_INSTANCE_URL`, `SALESFORCE_ACCESS_TOKEN` | salesforce | `https://<MyDomain>.my.salesforce.com` and an OAuth access token. |
| `SALESFORCE_API_VERSION` | salesforce | Default `68.0`. |
| `SALESFORCE_LINKEDIN_FIELD`, `SALESFORCE_PRODUCT_USER_FIELD` | salesforce | Custom field names (defaults `LinkedIn_URL__c`, `Product_User__c`); missing fields are dropped automatically. |
| `ARA_CRM_WRITE` | hubspot, salesforce | `1` lets ARA create Tasks/Notes. Otherwise every write returns a `DryRunProposal(dry_run=True)` and is logged to `out/crm_proposals/<provider>.json`. |
| `ARA_CALLS` | `ara.adapters.calls` | `gong`, `fathom` or `fixtures`. Default: gong if Gong keys, else fathom if `FATHOM_API_KEY`, else fixtures. |
| `GONG_ACCESS_KEY`, `GONG_ACCESS_KEY_SECRET`, `GONG_BASE_URL` | gong | Basic auth key pair; base defaults to `https://api.gong.io`. |
| `FATHOM_API_KEY` | fathom | Already supported; `FATHOM_WEBHOOK_SECRET` (`whsec_...`) verifies `POST /webhooks/fathom`. |
| `OUTREACH_TOKEN` | outreach | OAuth access token with `prospects.read`, `sequenceStates.read`. |
| `SALESLOFT_API_KEY` | salesloft | API key (Bearer). |
| `SLACK_BOT_TOKEN` + `SLACK_CHANNEL_ID`, or `SLACK_WEBHOOK_URL` | slack | Bot token needs `chat:write`. |
| `ARA_WEBHOOK_TOKEN` | webhooks | Shared secret for `X-ARA-Token`. |
| `ARA_UI_URL` | slack | Link target in messages (default `http://localhost:3000`). |
| `HEYREACH_API_KEY` | heyreach | Workspace API key (`X-API-KEY`). Without it every HeyReach write is a dry run. |
| `ARA_SEND_LIVE` | heyreach | Exactly `1` allows live sends. |
| `ARA_SEND_ALLOWLIST` | heyreach | LinkedIn URLs / slugs that may receive a message, comma-separated, or `*`. Unset = nobody. |
| `HEYREACH_CAMPAIGN_ID`, `HEYREACH_LINKEDIN_ACCOUNT_ID` | heyreach | The running campaign ARA adds leads to and the sender account (default: the campaign's first). |
| `HEYREACH_WEBHOOK_SECRET` | outreach webhook | Shared secret for `POST /webhooks/heyreach` (`?secret=` or `X-HeyReach-Secret`; `ARA_WEBHOOK_TOKEN` also accepted). |
| `ARA_CUSTOMER_GRAPH_ON_CLOSED_WON` | webhooks | `0` disables the background customer-graph build on closed-won. |

## Per system

### HubSpot (`ara/adapters/hubspot.py`, `HubSpotCRM`)

Reads
- Contact by email, LinkedIn URL (CONTAINS_TOKEN on the slug, then exact normalised match) or first+last name
  (`POST /crm/v3/objects/contacts/search`). Properties: owner (`hubspot_owner_id` resolved through `GET /crm/v3/owners/{id}`),
  `hs_email_optout` (+reason), `notes_last_contacted`, `hs_last_sales_activity_timestamp`, `hs_sales_email_last_replied`,
  `hs_email_last_send_date`, `hs_sequences_is_enrolled`, `hs_sequences_enrolled_count`, `hs_latest_sequence_enrolled`,
  `hs_latest_sequence_enrolled_date`, `lifecyclestage`, `hs_linkedin_url`. Only properties that exist in the portal
  (`GET /crm/v3/properties/contacts`) are requested.
- Sequence enrollment detail `GET /automation/sequences/2026-09/enrollments/contact/{id}` (falls back to
  `/automation/v4/...`, then to the contact properties) when the token has `automation.sequences.read`.
- List memberships `GET /crm/v3/lists/records/0-1/{id}/memberships` (contacts) and `/0-2/{id}/memberships`
  (companies) + `GET /crm/v3/lists/{listId}` for names: these become marketing campaigns / ABM lists.
- Company by `domain` (then `website`), deals via `associations.company` search, open vs closed-lost
  (`hs_is_closed`, `hs_is_closed_lost`, `dealstage`), tier from `hs_ideal_customer_profile_tier`, named account from
  `hs_target_account`, product users = contacts at the company with lifecyclestage customer/evangelist or the
  configured boolean property.
- `closed_won_deals(since)`: `hs_is_closed_won = true` (or `dealstage = closedwon`) with `closedate >= since`, plus
  the associated company domain.

Writes (additive only, dry run unless `ARA_CRM_WRITE=1`; the record is snapshotted to `out/crm_snapshots/` first)
- `propose_update` -> `POST /crm/v3/objects/tasks` subject "ARA proposal: <entity>.<field>", body with current ->
  proposed, the quote and source URL, `hs_task_status NOT_STARTED`, associated to the contact (204) or company (192).
- `write_signal` -> `POST /crm/v3/objects/notes` on the company (190) with class, quote, url; optional custom object.
- `write_touch` -> Note on the contact (202) or company.

Scopes for the private app: `crm.objects.contacts.read`, `crm.objects.companies.read`, `crm.objects.deals.read`,
`crm.objects.owners.read`, `crm.lists.read`, `crm.schemas.contacts.read` (properties), and for writes
`crm.objects.contacts.write`, `crm.objects.companies.write` (tasks and notes are created under those object
scopes). Optional: `automation.sequences.read` (user-level token only), custom-object scopes.

Rate limits: 100 requests / 10 s per private app (190 on Pro/Enterprise), search 5 / s. The client enforces both and
retries 429 honouring `Retry-After` / `X-HubSpot-RateLimit-Interval-Milliseconds`.

Webhook to register (private app -> Webhooks, target `https://<ara>/webhooks/hubspot?token=...` or header):
`deal.propertyChange` on `dealstage` and `hs_is_closed_won`, `contact.propertyChange` (any property that affects
touches: `hubspot_owner_id`, `hs_sequences_is_enrolled`, `hs_email_optout`, `notes_last_contacted`),
`company.propertyChange` (`hubspot_owner_id`, `hs_target_account`). Payload: JSON array of events
`{objectId, propertyName, propertyValue, subscriptionType, portalId, occurredAt, eventId, subscriptionId, appId,
attemptNumber, changeSource}`. ARA resolves the company domain through the API (needs the token); an event may also
carry `domain` directly (handy for relays and tests).

### Salesforce (`ara/adapters/salesforce.py`, `SalesforceCRM`)

Reads (SOQL via `GET /services/data/v68.0/query`, paged with `nextRecordsUrl`)
- Contact by `Email`, by the LinkedIn custom field (`LIKE %slug%` then exact), or by `Name` (unique match only):
  `Owner.Email`, `HasOptedOutOfEmail`, `DoNotCall`, `LastActivityDate`, last email Task (`TaskSubtype = 'Email'`).
- `ActionCadenceTracker` (`State` Running/Paused/Complete/Error, `ActionCadence.Name`, `Owner.Email`) when Sales
  Engagement is on; the query is wrapped and an org without the object yields no cadences.
- `CampaignMember` with `Campaign.{Name, Type, Status, IsActive, StartDate, EndDate, Owner.Email}` for the contact
  (marketing campaigns) and for the account (`Contact.AccountId`) as ABM campaigns.
- Account by `Website` (normalised domain match), Opportunities (`IsClosed`, `IsWon`, `CloseDate`, `Loss_Reason__c`),
  product users (`Product_User__c = true` contacts), `Tier__c`, `Named_Account__c`, `Restrictions__c` when present.
- `closed_won_deals(since)`: `IsWon = true AND CloseDate >= since` with `Account.Website`.

Writes: `snapshot(entity, id)` stores the record under `out/crm_snapshots/<ts>_<id>.json` before anything;
without `ARA_CRM_WRITE=1` a `DryRunProposal` is returned. Live writes are `POST /sobjects/Task/`
("ARA proposal: ...", `WhoId` contact / `WhatId` account or opportunity), signals as `ARA_Signal__c`
(`Name, Class__c, Quote__c, URL__c, Strength__c, Confidence__c, Observed_At__c, Account__c`) when the object exists
(`GET /sobjects/ARA_Signal__c/describe`), else a completed Task on the Account; touches as completed Tasks.

Permissions: API Enabled user; read on Contact, Account, Opportunity, Campaign, CampaignMember, Task, User;
read on ActionCadence / ActionCadenceTracker (Sales Engagement); create on Task (and ARA_Signal__c if used).

Webhook: Salesforce has no built-in outbound webhook; use a Flow with an HTTP callout or an Outbound Message
relay that POSTs `{"domain": "<Account.Website>", "name": "<Account.Name>", "closed_at": "<CloseDate>"}` to
`POST /webhooks/crm/closed-won`. The pull path (`ara sync crm`) works without it.

### Gong (`ara/adapters/gong.py`, `GongClient`)

Reads: `GET /v2/calls?fromDateTime&toDateTime` (cursor paged), `POST /v2/calls/extensive` with
`contentSelector.exposedFields{parties, content{brief, keyPoints, topics, callOutcome}, interaction{speakers}}`,
`POST /v2/calls/transcript` (monologues keyed by `speakerId`, joined to `parties[].speakerId`). A call belongs to the
account whose domain appears in an External party's email. Mapping: one Utterance per monologue, `speaker_side`
rep when `affiliation = Internal`, prospect when External; `Interaction(kind="call", source="gong", url=metaData.url,
rep_id = primary user's email)`. Everything cached under `.cache/gong.*`.

Writes: none. Scopes: `api:calls:read:basic`, `api:calls:read:extensive`, `api:calls:read:transcript`, `api:users:read`
(for `sync status`). Limits 3 req/s, 10k/day; the client paces at 3/s and honours `Retry-After`.

Webhook to register (Admin Center -> Ecosystem -> Automation Rules -> rule on "call recorded/processed" -> action
"Fire webhook" -> `https://<ara>/webhooks/gong?token=...`): payload `{"callData": {"metaData": {...}, "parties": [...],
"content": {...}}, "isTest": bool}`. ARA takes `callData.metaData.id`, fetches the transcript through the API (keys
required; without them the call is stored without utterances and the response says so), and runs the loop.

### Fathom (`ara/conversations/ingest.py`, `ara/adapters/calls.FathomCalls`)

Reads: `GET /external/v1/meetings?include_transcript=true&calendar_invitees_domains[]=<domain>&created_after=...`
(header `X-Api-Key`), response `items[]` / `next_cursor`; the existing field mapping (`recording_id`, `title`, `url`,
`share_url`, `calendar_invitees[].{name,email,email_domain,is_external}`, `transcript[].{speaker{display_name,
matched_calendar_invitee_email}, text, timestamp}`) matched the current reference, so only the server-side domain
filter was added. `GET /external/v1/recordings/{id}/transcript` fills a webhook payload that omitted the transcript.

Webhook: `POST /external/v1/webhooks {"destination_url": "https://<ara>/webhooks/fathom?token=...", "triggered_for":
["my_recordings", "shared_team_recordings"], "include_transcript": true, "include_summary": true}` (or Settings ->
Manage -> Add Webhook). Save the returned `secret` as `FATHOM_WEBHOOK_SECRET`. Payload: the Meeting object; headers
`webhook-id`, `webhook-timestamp`, `webhook-signature` (`v1,<base64 HMAC-SHA256>` over `id.timestamp.body`).

### Outreach (`ara/adapters/outreach.py`) and Salesloft (`ara/adapters/salesloft.py`), read-only

`active_sequences(email) -> list[SequenceEnrollment]`. Outreach: `GET /api/v2/prospects?filter[emails]=` then
`GET /api/v2/sequenceStates?filter[prospect][id]=&include=sequence,mailbox`; states Finished / Opted-Out are dropped,
Active/Pending -> active, Paused/Disabled -> paused, Failed/Bounced -> failed. Salesloft:
`GET /v2/people.json?email_addresses[]=` then `GET /v2/cadence_memberships.json?person_id=` (+ cadence and user names);
`current_state` processing/staged/active/scheduled/pending -> active, completed/removed/... -> dropped.

`check_touches(..., sequencers=[...])` merges these into `ContactStatus.active_sequences`, so the same suppression
rules fire ("in Sam's sequence since ..."). With no argument the sequencers whose keys are set are used; with no
keys nothing changes. Scopes: Outreach `prospects.read`, `sequenceStates.read`, `sequences.read`, `mailboxes.read`;
Salesloft API key (people, cadences, cadence memberships, users read).

### Slack (`ara/adapters/slack.py`)

`post(text, blocks, channel)` through `chat.postMessage` (bot token, `chat:write`) or an incoming webhook URL.
`post_brief(domain, run_id)` (top signals, who, next step, link to the UI), `post_next_step(step, domain)`,
`post_digest(rep, changes, since)`. Used by the webhook handlers and `ara sync digest`. Nothing posts unless
configured; callers get `{"ok": false, "skipped": "slack not configured"}` and print instead.

### HeyReach (`ara/adapters/heyreach.py`, `HeyReachClient`) and the outreach loop (`ara/outreach/`)

Reads: `POST /campaign/GetAll`, `GET /campaign/GetById`, `GET /li_account/GetAll`, `POST /list/GetAll`,
`POST /inbox/GetConversationsV2` (filters `leadProfileUrl`, `campaignIds`), `GET /inbox/GetChatroom/{account}/{conv}`,
`POST /webhooks/GetAllWebhooks`. Writes (all behind the guard above): `POST /list/CreateEmptyList`,
`POST /list/AddLeadsToListV2`, `POST /campaign/AddLeadsToCampaignV2` (the plan's LinkedIn message rides as the custom
variables `ara_message` and `ara_note`), `POST /webhooks/CreateWebhook`. Never: StartCampaign, Resume, Pause,
inbox/SendMessage. Limits: 300 requests/minute per workspace (client paces at 250), 100 leads per call.

The loop (`POST /accounts/{domain}/outreach {rep, contact_ids?, channel, campaign_id?, dry_run?, research?}`):
research reused -> break-in plan -> each target's LinkedIn draft through `ara.drafting.checks` -> HeyReach list +
campaign (dry run unless the guard passes) -> `context/outreach/<id>.json`. Email channel: no sender exists, so the
email draft becomes a CRM task proposal (dry run unless `ARA_CRM_WRITE=1`) with status `handoff`. Intro requests for
warm routes are to-dos for the rep. Replies: `POST /webhooks/heyreach` (event `MESSAGE_REPLY_RECEIVED`, secret in
`?secret=` or `X-HeyReach-Secret`) or `ara outreach sync` polling; each reply is matched to the draft by LinkedIn URL,
classified (positive | neutral | negative | out_of_office, Haiku with a rule fallback, quote kept verbatim) and
recorded as Feedback `replied` (and `meeting` when the rep marks it) so `ara.feedback.outcomes` counts it.
`GET /outreach/{id}/report` computes reply rates by route type, strength, buying role and signal class across the
rep's loops and a "what to change" list from threshold rules, plus one grounded paragraph. Full detail:
`context/HEYREACH.md`.

## CLI

```
ara outreach run ford.com --rep admin [--contacts a,b] [--channel linkedin|email] [--campaign 123] [--live]
ara outreach sync [--rep admin] [--days 30]        poll HeyReach conversations, record replies
ara outreach report <outreach_id> [--json]         sent, replied, classified replies, what to change
ara outreach list | status
ara sync status                                   configured + reachable (one cheap authenticated call each)
ara sync calls --domain ford.com --since 2026-09-01 [--source gong|fathom|fixtures] [--slack]
ara sync crm --domain ford.com [--rep jordan.lee]   refresh touches from CRM + sequencers
ara sync digest --rep jordan.lee [--since ...]      what changed since the last digest (marker in out/digests/), Slack post
```

Cron example: `*/30 * * * * cd /opt/ara && .venv/bin/ara sync calls --domain ford.com && .venv/bin/ara sync crm --domain ford.com`
and `0 8 * * 1-5 .venv/bin/ara sync digest --rep jordan.lee`.

## Guardrails

- Writes are proposals: Tasks/Notes titled "ARA ...", never a field write; `ARA_CRM_WRITE=1` required, else dry run.
- Every Salesforce/HubSpot record ARA proposes about is snapshotted first (`out/crm_snapshots/`).
- Every read is cached (`.cache/<vendor>.*`); `ARA_OFFLINE=1` replays and refuses writes.
- Webhooks: shared token plus vendor signatures; unknown event types are ignored, not errors.
- Rate limits enforced client-side (HubSpot 100/10 s and 5/s search, Gong 3/s, Slack 1/s); 429 retried with Retry-After.
