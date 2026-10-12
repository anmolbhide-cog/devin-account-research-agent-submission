# HeyReach: the one place ARA sends from

HeyReach is a LinkedIn outreach tool: a workspace connects one or more LinkedIn sender accounts, a **campaign** holds
a sequence of steps (connection request with a note, message, follow-ups), and leads enter a campaign through a
**list**. ARA adds leads to a list and to a running campaign, with the message it wrote for each person carried as a
custom variable, and reads replies back. ARA never starts, resumes or pauses a campaign and never sends a free-form
message through the inbox API. A person creates and starts the campaign in HeyReach.

Code: `ara/adapters/heyreach.py` (client + guard), `ara/outreach/` (the loop), `tests/test_outreach.py`.

## WHAT MAKES IT LIVE (read this twice)

Nothing reaches HeyReach unless **all three** hold at the moment of the call:

| | Variable | Meaning |
| --- | --- | --- |
| 1 | `HEYREACH_API_KEY` | the workspace API key (HeyReach -> Settings -> Integrations -> API). Never expires; rotate deliberately. |
| 2 | `ARA_SEND_LIVE=1` | the global switch. Anything else (unset, `0`, `true`) is a dry run. |
| 3 | `ARA_SEND_ALLOWLIST` | comma-separated LinkedIn URLs or `/in/` slugs that may receive a message, or `*` for everyone. Unset = nobody. |

A refused write is logged as `heyreach DRY RUN POST /path (<reason>)`, the exact method, path and JSON body are written
to `out/heyreach/dry_runs/<ts>_<path>.json`, and the caller gets a `DryRunWrite` with the same payload. The outreach
status doc embeds every payload under `heyreach.calls[]` so a rep can read exactly what would have gone out.

`POST /accounts/{domain}/outreach` with `dry_run: true` (the UI's default until the rep unticks it, and the CLI without
`--live`) forces a dry run even when the three conditions hold. In a loop where some targets are on the allowlist and
others are not, the allowlisted ones go live and the rest are recorded as dry runs; one person off the list never
blocks the others and never gets a message.

Recommended trial: `ARA_SEND_LIVE=1`, `ARA_SEND_ALLOWLIST=https://www.linkedin.com/in/<your own profile>`, and a
campaign whose only sender is your own LinkedIn account. Add yourself as a target (or a colleague who agreed) and
watch the message arrive.

## Going live: what to do in HeyReach

1. **API key**: Settings -> Integrations -> API -> create a key. Put it in `.env` as `HEYREACH_API_KEY`.
2. **Sender**: connect the rep's LinkedIn account (HeyReach does this; ARA never touches LinkedIn credentials or cookies).
   Find its id with `ara outreach status` (lists `li_account/GetAll`) or in the campaign page URL. Optional:
   `HEYREACH_LINKEDIN_ACCOUNT_ID=<id>`; without it ARA uses the campaign's first assigned account.
3. **Campaign**: create a campaign in HeyReach with the sender assigned, the sequence below, an **empty list** as its
   lead source, and start it. Copy its id (campaign page URL or `ara outreach status`) into `HEYREACH_CAMPAIGN_ID`
   or pass `campaign_id` per loop. The campaign must be `IN_PROGRESS`; ARA refuses to resume one.
   Sequence that uses ARA's text:
   - Step 1 "Send connection request", note = `{{ara_note}}` (<= 300 characters; ARA trims the message to whole sentences).
   - Step 2 "Send message" (after acceptance, delay >= 3 hours) = `{{ara_message}}`.
   - Optional follow-up written in HeyReach.
   `ara_note`, `ara_message`, `ara_outreach_id` and `ara_contact_id` arrive as custom user fields on each lead
   (`customUserFields[].name` must be alphanumeric/underscore, which these are).
4. **Webhook** (replies in real time): Settings -> Integrations -> Webhooks -> create, event `MESSAGE_REPLY_RECEIVED`
   (or `EVERY_MESSAGE_REPLY_RECEIVED` for every reply in the thread), campaigns = the one above, URL
   `https://<ara host>/webhooks/heyreach?secret=<HEYREACH_WEBHOOK_SECRET>`. Set the same value in `.env`. HeyReach
   does not sign webhooks, so the secret in the URL (or header `X-HeyReach-Secret`) is the only check; `ARA_WEBHOOK_TOKEN`
   in `X-ARA-Token` works too. Without a webhook, `ara outreach sync` (cron every 15 min) polls the inbox.
5. **Try it**: `ara outreach run ford.com --rep <you> --contacts <id> --live`, then `ara outreach report <id>`.

## Endpoints used (base `https://api.heyreach.io/api/public`, header `X-API-KEY`, 300 requests/minute shared)

| Call | Used for | Body / notes |
| --- | --- | --- |
| `GET /auth/CheckApiKey` | `ara outreach status` | 200 = valid |
| `POST /campaign/GetAll` | pick/validate the campaign | `{offset, limit, keyword?, statuses?: [DRAFT, IN_PROGRESS, PAUSED, FINISHED, CANCELED, FAILED, STARTING], accountIds?}` -> `{totalCount, items[{id, name, status, campaignAccountIds?, progressStats}]}` |
| `GET /campaign/GetById?campaignId=` | the campaign's sender account ids | same item shape |
| `GET /li_account/GetAll` | sender ids for the operator | array of connected accounts |
| `POST /list/CreateEmptyList` | one list per loop (`ARA <account> <rep> <date>`, name <= 50 chars) | `{name, type: "USER_LIST"}` -> list id (the docs say "returns the list id"; ARA accepts an int or `{id|listId}`) |
| `POST /list/AddLeadsToListV2` | the targets with their messages | `{listId, leads[{firstName, lastName, profileUrl, emailAddress?, companyName?, position?, location?, customUserFields[{name, value}]}]}` -> `{addedLeadsCount, updatedLeadsCount, failedLeadsCount}`; max 100 leads per call |
| `POST /campaign/AddLeadsToCampaignV2` | queue them in the running campaign | `{campaignId, accountLeadPairs[{linkedInAccountId, lead{...same lead...}}]}` -> the same counts; max 100 per call. ARA never sets `resumePausedCampaign` / `resumeFinishedCampaign`. |
| `POST /inbox/GetConversationsV2` | replies without a webhook (`ara outreach sync`) | `{filters{campaignIds?, linkedInAccountIds?, leadProfileUrl?, leadLinkedInId?, searchString?, seen?}, offset, limit<=100}` -> `{totalCount, items[...]}` |
| `GET /inbox/GetChatroom/{accountId}/{conversationId}` | a full thread when a conversation item has no messages | per the n8n node |
| `POST /webhooks/GetAllWebhooks`, `POST /webhooks/CreateWebhook` | register the reply webhook from code (optional) | `{webhookName (3-25 chars), webhookUrl, eventType, campaignIds?}` |

Not used, on purpose: `campaign/StartCampaign`, `campaign/Resume`, `campaign/Pause`, `inbox/SendMessage`,
`li_account/Connect*`. Email steps are not available through HeyReach's API (HeyReach offloads email to other tools),
which is why the loop's email channel ends in a CRM task proposal rather than a send.

Rate limit: 300 requests/minute for the whole workspace; the client paces at 250/minute and retries 429 with
`Retry-After`. Lead batches are 100 per call. Custom field names: `[A-Za-z0-9_]+`.

## What the docs were unclear about (and what ARA does)

- **Webhook payload.** HeyReach's help centre and blog describe the fields (event type, timestamp, campaign, sender,
  lead with profile URL, the latest message text, conversation id) but print no JSON. Integrators show a flattened
  shape (`event_type`, `lead_profile_url`, `lead_first_name`, `campaign_id`, `message`, `conversation_id`, `timestamp`,
  `correlation_id`). `ara.outreach.replies.parse_reply_event` accepts both that and a nested shape
  (`lead.profileUrl`, `message.text`, `campaign.id`). Non-reply events are answered `{"ignored": true}`. Check
  `out/` logs on the first real reply and tighten the parser if a field is named differently.
- **Conversation item shape.** `GetConversationsV2` items carry `lastMessageText`, `lastMessageAt`,
  `correspondentProfile{firstName, lastName, profileUrl}` and sometimes `messages[]`. Whether the last message came
  from the lead is read from `messages[].isFromMe == false` (or a sender field naming the lead), else from
  `isLastMessageFromMe` / `lastMessageSender`. If neither is present ARA records nothing rather than guessing.
- **Webhook route name.** HeyReach's n8n node uses `/webhooks/CreateWebhook` (and `PATCH /webhooks/UpdateWebhook`);
  one third-party summary spells it `/webhook/`. ARA uses `/webhooks/`.
- **List id return shape.** The reference says CreateEmptyList "returns the list id"; ARA accepts a bare integer or
  an object with `id` / `listId` and skips the leads (status `skipped`, reason recorded) if neither is present.
- **Per-lead ids.** AddLeads* return counts only, so `contacts[].heyreach_lead_id` stays null; the list id is kept.
- **Campaign account ids.** `GetById` may expose the senders as `campaignAccountIds`; ARA also accepts
  `linkedInAccountIds`, and `HEYREACH_LINKEDIN_ACCOUNT_ID` overrides both.

## Data handling

Only what the rep already sees on the plan goes to HeyReach: name, LinkedIn URL, work email when the research found
one, company, title, and the message. No Crustdata-derived enrichment fields, no notes from the CRM. Replies are
stored verbatim on the outreach doc (`contacts[].reply.text`) and quoted (first 240 characters) in the Feedback row;
the classification label is a model inference and is marked as such (`reply.model`).
