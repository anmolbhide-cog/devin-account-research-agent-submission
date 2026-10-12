# Modal (modal.com)

Industry AI infrastructure / Software Development; size 51-200; conversion proxy 2025-11-15; window from 2024-11-15; first public Devin mention 2026-08-05; credits 11.15

## Why they bought

Modal adopted Devin late, by its own account, because generic AI coding tools didn't fit its distributed-systems codebase. It moved to day-to-day use roughly six months before the case study, once Devin was good enough for systems work. The strongest evidence is operational: alert/incident triage in Slack [f478697b9a570ad2] and support investigations, where Datadog MCP plus code tracing saves hours of context gathering daily [c9f8545b2ecd31d1][0d0cc108e8b31445]. CI flakiness [0a467dda816ba1e0] and docs upkeep [9b5882073610607e] add to this. Engineering headcount doubling (27->54) just before conversion [a58669328c6a9139][6339bcccd27a67ba] plausibly raised the triage load. The pre-conversion LinkedIn 'mandate' posts are mostly generic AI-infra marketing and are weak signals. The conversion date is a proxy.

Buying center: Championed bottom-up by the Head of Support Engineering, members of technical staff, and a GTM engineer (per case study). No economic buyer is named in the case study; the Co-Founder & CTO is the likely signer (fit 0.91) but this is unconfirmed. No blocker is documented, though a competing AI review bot was displaced on PRs. Current VP-level sales/marketing titles have low fit and no evidence of involvement.

Approach order for a lookalike: Head of Support Engineering / support engineers -> Members of technical staff owning CI and on-call -> GTM / DevRel engineer -> Co-Founder & CTO (economic buyer)

## From their case study

Champions: Head of Support Engineering, member of technical staff, GTM engineer
Pains before: Modal's distributed-systems complexity meant tools built for web application code were not a good fit, so it adopted AI coding tools later than most companies its size; Flaky tests and environmental failures stalled the merge queue; Fixing broken documentation examples landed on DevRel and cost roughly half a day a week; Support engineers spent hours gathering context on customer problems; Another AI review bot ran alongside Devin on pull requests and was turned off because engineers found Devin's reviews more useful
Prior tools tried: Another AI review bot (alongside Devin on pull requests, turned off)
> The combination of Datadog MCP + code tracing + user steering is very effective for understanding what's happened, what should have happened, and if there's an issue. It saves me multiple hours of context gathering every day.

## Signal timeline (days before conversion)

| Days before | Class | Source | Event | Quote | Link |
| --- | --- | --- | --- | --- | --- |
| 107 | ai_native_mandate | posts | employee post by Akshat Bubna (Co-Founder & CTO) | We built the prototype for Modal Sandboxes in late 2023, when the first wave of "AI agents" started cropping up. | [link](https://www.linkedin.com/posts/akshat-bubna-188885103_modal-sandboxes-are-generally-available-activity-7287549347855020032-ULUx) |
| 107 | ai_native_mandate | posts | employee post by Tom Elliott (Member of Technical Staff) | Finished Ian Nowland and Camille Fournier's Platform Engineering book over the holiday. | [link](https://www.linkedin.com/posts/telliott1984_finished-ian-nowland-and-camille-fourniers-activity-7269727169512148994-A7ro) |
| 104 | ai_native_mandate | posts | company page post by Modal () | The #IA40 are the top private companies building with #AI and #GenAI that will shape our future. | [link](https://www.linkedin.com/posts/modal-labs_ia40-ai-genai-activity-7238935665697075201-0mkG) |
| 104 | ai_native_mandate | posts | employee post by Eric Hansander (Member of Technical Staff) | Three years ago, Rebecka Storm and I set out to build a data platform with a developer experience so seamless that it le | [link](https://www.linkedin.com/posts/erichansander_thrilled-to-announce-that-twirl-has-been-activity-7333555920544714757-AM8L) |
| 101 | ai_native_mandate | posts | employee post by Rebecka Storm (Member of Technical Staff) | They care about developer experience just as much as we do, and from the very first conversations with Erik Bernhardsson | [link](https://www.linkedin.com/posts/rebeckastorm_big-news-twirl-has-been-acquired-by-modal-activity-7333556026044010499-Pamr) |
| 101 | ai_native_mandate | posts | employee post by Rebecka Storm (Member of Technical Staff) | The best lawyers suggest ways to limit risk, and the best IT departments boost developer productivity by asking what the | [link](https://www.linkedin.com/posts/rebeckastorm_i-think-data-teams-can-learn-a-lot-from-hr-activity-7228724450005811201-aTEu) |
| 101 | efficiency_pressure | posts | employee post by Rebecka Storm (Member of Technical Staff) | We're obviously very proud of this — reducing the number of rows in your codebase makes a huge difference for efficiency | [link](https://www.linkedin.com/posts/rebeckastorm_dataengineering-codeefficiency-activity-7230171421958635520-PZxi) |
| 94 | ai_native_mandate | posts | employee post by Charles Frye (Member of Technical Staff) | The message is clear: NVIDIA recognizes that accessibility and developer experience are now as important as raw performa | [link](https://www.linkedin.com/posts/charles-frye-38654abb_cuda-python-gpu-activity-7310026345479131136-yQRC) |
| 35 | ai_native_mandate | posts | employee post by Adam Azzam (Member of Product Staff) | - MCP's reality: AI agents are everywhere, with dynamic addresses | [link](https://www.linkedin.com/posts/adam-azzam_why-mcp-bet-on-dynamic-client-registration-activity-7370863263380832256-efKA) |
| 32 | ai_native_mandate | posts | company page post by Modal () | Just a regular Thursday powering AI at Meta's containerized execution environments for agentic RL 🫡 | [link](https://www.linkedin.com/posts/modal-labs_just-a-regular-thursday-powering-ai-at-metas-activity-7377007592436322304-MxcU) |
| 14 | eng_headcount_acceleration | headcount | Engineering headcount 27 -> 54 (+100.0%) |  |  |
| 5 | headcount_acceleration | headcount | Headcount 65 -> 108 (+66.2%) over the window |  |  |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | The combination of Datadog MCP + code tracing + user steering is very effective for understanding what's happened, what  | [link](https://devin.ai/customers/modal) |
| 0 | stated_use_case | case_study | Use case: Triaging incoming alerts in Slack and investigating incidents before an engineer |  | [link](https://devin.ai/customers/modal) |
| 0 | stated_use_case | case_study | Use case: Support investigations of customer problems |  | [link](https://devin.ai/customers/modal) |
| 0 | stated_use_case | case_study | Use case: Hardening CI by reviewing failures and opening draft PRs to fix flaky tests |  | [link](https://devin.ai/customers/modal) |
| 0 | stated_use_case | case_study | Use case: Keeping runnable documentation code examples working |  | [link](https://devin.ai/customers/modal) |
| 0 | stated_use_case | case_study | Use case: Reviewing pull requests and finding niche bugs |  | [link](https://devin.ai/customers/modal) |
| 0 | stated_use_case | case_study | Use case: Answering technical questions for sales opportunities using codebase context |  | [link](https://devin.ai/customers/modal) |
| 0 | stated_use_case | case_study | Use case: Updating landing pages, in-app upsell workflows, and conference website |  | [link](https://devin.ai/customers/modal) |
| 0 | stated_use_case | case_study | Use case: Querying CRM over MCP for operational questions |  | [link](https://devin.ai/customers/modal) |
| -263 | devin_mention | devin_mention | Modal () mentions Devin | Co-founder and CEO of Cognition, Scott Wu, is taking the stage for a keynote at Runtime. | [link](https://www.linkedin.com/posts/modal-labs_co-founder-and-ceo-of-cognition-scott-wu-ugcPost-7490424641862221824--v-r) |
| -267 | devin_mention | devin_mention | Modal () mentions Devin | Cognition's Devin is no different. | [link](https://www.linkedin.com/posts/modal-labs_every-engineer-needs-a-devbox-tailor-made-activity-7485437725505007616-tf-k) |
| -274 | devin_mention | devin_mention | Lucy Zhang (Applied AI Architect) mentions Devin | You set up Devin for your team; productivity quickly goes up. | [link](https://www.linkedin.com/posts/lucy-zhang1_its-time-to-give-your-agent-a-gpu-you-activity-7485474301316468736-ETyR) |

## Buying center today (persona fit)

| Name | Title | Role | Fit | Since |
| --- | --- | --- | --- | --- |
| [Akshat Bubna](https://www.linkedin.com/in/akshat-bubna-188885103) | Co-Founder & CTO | economic_buyer | 0.91 | 2021-08-01 |
| [Erik Bernhardsson](https://www.linkedin.com/in/erikbern) | CEO | economic_buyer | 0.31 | 2021-01-01 |
| [Hugh Killingbeck-Jones](https://www.linkedin.com/in/hughkj) | VP International | champion | 0.28 | 2026-07-01 |
| [David Dorman](https://www.linkedin.com/in/davedorman) | VP Marketing / Growth | champion | 0.09 | 2025-11-01 |
| [Justin Dignelli](https://www.linkedin.com/in/justindignelli) | Vice President of Sales | champion | 0.08 | 2025-06-01 |
