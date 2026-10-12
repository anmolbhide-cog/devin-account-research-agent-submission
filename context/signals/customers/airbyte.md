# Airbyte (airbyte.com)

Industry data infrastructure / Software Development; size 51-200; conversion proxy 2025-12-01; window from 2024-12-01; first public Devin mention 2025-08-04; credits 1.5

## Why they bought

Core pain was connector maintenance: 700+ third-party integrations that 'could break at any time' [31ce7bcdd441a85f], plus support and docs backlogs. Adoption looks bottom-up: a Staff Software Engineer was already using Devin and publishing reusable tooling by Sept 2025 [6c84b66cffe1f586]. Pre-conversion headcount shows an engineering cut (56->46) [3c0b36f4e2cff9e1] and a new CTO [9e662f76b2c24689]. The cut implies capacity pressure, but causation is unproven. Stated uses are connector bug triage [b72cafa7380bb091], Zendesk support [0328696903132180], docs [87ad8e4c6b7c954c] and on-call pre-investigation [e2fab10e5e6ad521]. CEO AI posts mostly market Airbyte's own product, so they are weak signals. Dates conflict: the case-study timeline cites 2026 rollout dates, after the conversion proxy.

Buying center: Champions were practitioners: the Staff Software Engineer, a Software Engineer, and the Head of Technical Writing (case study). No economic buyer is named. The CTO, newly in seat Nov 2025, is the most plausible signer, but that is an inference, not evidence. The CEO publicly endorsed Devin only after conversion [3383d4057176fab7]. No blocker appears in the data. The Demand Gen manager's Devin mention [3be5f243c1348317] is noise.

Approach order for a lookalike: Staff/Senior Software Engineer owning connectors or integrations -> Head of Technical Writing / Docs lead -> Support engineering lead -> CTO -> CEO/Co-founder

## From their case study

Champions: staff software engineer, software engineer, head of technical writing
Pains before: Third-party APIs change, deprecate endpoints, and alter behavior, requiring constant connector updates across 700+ integrations; Only one person dedicated full-time to documentation for roughly 600–700 frequently changing connectors; Roughly 50% of support tickets received a first response within 24 business hours before rollout; Support investigations waited for regional teams to come online; Engineers spent significant time on easier, trivial, or recurring issues
> "We have 700 things that could break at any time, even if they were working yesterday,"
>  "It shortens the amount of time that they have to spend looking at easier or more trivial or more recurring kinds of issues,"
> "and really focus more of their time on the more complex issues that are harder to reproduce or actually need more engineering time."
> "essentially no way"

## Signal timeline (days before conversion)

| Days before | Class | Source | Event | Quote | Link |
| --- | --- | --- | --- | --- | --- |
| 220 | data_platform_migration | jobs | Job post: Technical Support Engineer | Java, Kotlin, CI/CD pipelines, Github, ELT workflows, data orchestration tools (e.g., Apache Airflow, Dagster), and obse | [link](https://www.linkedin.com/jobs/view/4217622070) |
| 220 | oncall_toil | jobs | Job post: Technical Support Engineer | workflows, data orchestration tools (e.g., Apache Airflow, Dagster), and observability tools (e.g., Datadog, Prometheus, | [link](https://www.linkedin.com/jobs/view/4217622070) |
| 121 | efficiency_pressure | posts | employee post by Michel Tricot (Co-Founder & CEO) | Looking forward to discussing real-world examples of how AI boosts efficiency and innovation by automating routine tasks | [link](https://www.linkedin.com/posts/micheltricot_airbyte-activity-7226549748684460033-VULW) |
| 120 | ai_native_mandate | posts | employee post by Michel Tricot (Co-Founder & CEO) | - "Utilizing Generative AI to Improve Soft Skils" | [link](https://www.linkedin.com/posts/micheltricot_movedata-speakers-ugcPost-7307508743410241536-VvZf) |
| 119 | ai_native_mandate | posts | employee post by Tanmay Sarkar (Senior Manager - Demand Generation) | It is about how humans use GenAI and not how machines talk to machines. | [link](https://www.linkedin.com/posts/tanmay-sarkar_geo-activity-7348387935370518529-JUjk) |
| 119 | devin_mention | devin_mention | Tanmay Sarkar (Senior Manager - Demand Generation) mentions Devin | Got the Claude access by joining Devin. | [link](https://www.linkedin.com/posts/tanmay-sarkar_plot-twist-of-the-year-cognition-just-acquired-activity-7350594879153991680-zl2B) |
| 118 | ai_native_mandate | posts | employee post by Michel Tricot (Co-Founder & CEO) | This week's acquisition is a continuation of Salesforce’s focus on generative AI. | [link](https://www.linkedin.com/posts/micheltricot_salesforce-just-dropped-8b-on-informatica-activity-7333912163104829440-kD66) |
| 118 | ai_native_mandate | posts | employee post by Michel Tricot (Co-Founder & CEO) | Building AI agents? | [link](https://www.linkedin.com/posts/micheltricot_building-ai-agents-you-shouldnt-say-no-activity-7345878339905110018-c1VY) |
| 110 | oncall_toil | posts | company page post by Airbyte () | Join other data-driven companies like Datadog, TUI, Perplexity.ai, Monday, and Calendly who trust Airbyte for mission-cr | [link](https://www.linkedin.com/posts/airbytehq_dataengineering-airbyte-opensource-activity-7244359980219293696-wG5t) |
| 99 | ai_native_mandate | posts | company page post by Airbyte () | 👉 Developer Experience | [link](https://www.linkedin.com/posts/airbytehq_were-hiring-current-open-roles-in-developer-activity-7346976359664992256-n1s9) |
| 95 | ai_native_mandate | posts | company page post by Airbyte () | 👷 How to build the right data infrastructure for GenAI | [link](https://www.linkedin.com/posts/airbytehq_dataaisummit-activity-7335745353956184064-80Ee) |
| 83 | ai_native_mandate | posts | company page post by Airbyte () | Building AI agents that can securely make requests on behalf of your customers is a game-changer. | [link](https://www.linkedin.com/posts/airbytehq_building-ai-agents-that-can-securely-make-activity-7365764916974075906-dd0D) |
| 83 | ai_native_mandate | posts | employee post by Michel Tricot (Co-Founder & CEO) | Everyone's racing to deploy AI agents everywhere. | [link](https://www.linkedin.com/posts/micheltricot_everyones-racing-to-deploy-ai-agents-everywhere-activity-7369040485371285506-96JW) |
| 77 | devin_mention | devin_mention | Aaron ("AJ") Steers (Staff Software Engineer) mentions Devin | Any other Devin.ai users out there? | [link](https://www.linkedin.com/posts/aaronsteers_github-aaronsteersdevin-action-a-reusable-activity-7362277213099978752-P21z) |
| 75 | ai_native_mandate | posts | employee post by Michel Tricot (Co-Founder & CEO) | Data sovereignty isn’t optional for agentic AI. | [link](https://www.linkedin.com/posts/micheltricot_dataweek-2025-activity-7368681928838762498-RjQW) |
| 46 | ai_native_mandate | posts | company page post by Airbyte () | In a world of AI agents, we're putting the power of data movement directly into your LLM workflows. | [link](https://www.linkedin.com/posts/airbytehq_one-more-exciting-thing-from-airbyte-activity-7378807105392185344-EEJ6) |
| 30 | eng_headcount_cut | headcount | Engineering headcount 56 -> 46 (-17.9%) |  |  |
| 30 | eng_headcount_acceleration | headcount | Information Technology headcount 15 -> 23 (+53.3%) |  |  |
| 30 | new_cto_cio | hires | Davin Chia: Chief Technology Officer | Chief Technology Officer | [link](https://www.linkedin.com/in/davin-chia) |
| 26 | ai_native_mandate | posts | employee post by Michel Tricot (Co-Founder & CEO) | AgentKit, Sora 2, Apps in ChatGPT - we’re getting closer to the promise of a fully agentic world!!! | [link](https://www.linkedin.com/posts/micheltricot_openai-is-having-its-app-store-moment-activity-7381724402897485824-XeoK) |
| 20 | ai_native_mandate | posts | employee post by Michel Tricot (Co-Founder & CEO) | They’ve established Infrastructure that connects legacy systems to agentic workflows. | [link](https://www.linkedin.com/posts/micheltricot_large-companies-have-increased-productivity-activity-7389333617371668480-EJr7) |
| 17 | ai_native_mandate | posts | employee post by Michel Tricot (Co-Founder & CEO) | Movement, activation, agentic data integration, all built from one codebase. | [link](https://www.linkedin.com/posts/micheltricot_theres-been-some-very-interesting-ma-activity-activity-7383579031486615552-_a-c) |
| 9 | ai_native_mandate | posts | company page post by Airbyte () | As enterprises deploy AI agents across systems, three things matter most: | [link](https://www.linkedin.com/posts/airbytehq_ai-without-trust-is-just-noise-airbyte-activity-7392227803624235008-ydmk) |
| 0 | headcount_flat | headcount | Headcount 140 -> 139 (-0.7%) over the window |  |  |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | "We have 700 things that could break at any time, even if they were working yesterday," | [link](https://devin.ai/customers/airbyte) |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin |  "It shortens the amount of time that they have to spend looking at easier or more trivial or more recurring kinds of is | [link](https://devin.ai/customers/airbyte) |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | "and really focus more of their time on the more complex issues that are harder to reproduce or actually need more engin | [link](https://devin.ai/customers/airbyte) |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | "essentially no way" | [link](https://devin.ai/customers/airbyte) |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | "Devin, here's a hard problem, let's talk about it," | [link](https://devin.ai/customers/airbyte) |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin |  "And within a day I generally have a PR that either does the thing, or does 50 or 70 percent of the thing and then find | [link](https://devin.ai/customers/airbyte) |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | "The way that I find out what I don't know is just try to have Devin build it and see where it gets stuck," | [link](https://devin.ai/customers/airbyte) |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | "Sometimes the cool features we can ship are actually low hanging," | [link](https://devin.ai/customers/airbyte) |
| 0 | stated_use_case | case_study | Use case: Automated bug triage, fix, and verification for engineering issues on connectors |  | [link](https://devin.ai/customers/airbyte) |
| 0 | stated_use_case | case_study | Use case: Support ticket classification, deduplication, and technical investigation inside |  | [link](https://devin.ai/customers/airbyte) |
| 0 | stated_use_case | case_study | Use case: Keeping customer-facing connector documentation up to date as APIs change |  | [link](https://devin.ai/customers/airbyte) |
| 0 | stated_use_case | case_study | Use case: Monitoring third-party providers for API deprecations |  | [link](https://devin.ai/customers/airbyte) |
| 0 | stated_use_case | case_study | Use case: Exploratory prototyping of feature work to surface blockers before committing en |  | [link](https://devin.ai/customers/airbyte) |
| 0 | stated_use_case | case_study | Use case: Early investigation of issues before engineers pick them up for on-call |  | [link](https://devin.ai/customers/airbyte) |
| -96 | devin_mention | devin_mention | Michel Tricot (Co-Founder & CEO) mentions Devin | Every weekday morning, a GitHub Actions workflow kicks off a Devin session that reads through all the previous day's com | [link](https://www.linkedin.com/posts/micheltricot_our-codebase-moves-fast-really-fast-christo-activity-7432107048097501185-QJfV) |

## Buying center today (persona fit)

| Name | Title | Role | Fit | Since |
| --- | --- | --- | --- | --- |
| [Davin Chia](https://www.linkedin.com/in/davin-chia) | Chief Technology Officer | economic_buyer | 0.91 | 2025-11-01 |
| [Michel Tricot](https://www.linkedin.com/in/micheltricot) | Co-Founder & CEO | economic_buyer | 0.31 | 2020-01-01 |
| [Jean Lafleur](https://www.linkedin.com/in/jeanhenrilafleur) | Co-founder & COO | economic_buyer | 0.31 | 2020-01-01 |
| [Michel Tricot](https://www.linkedin.com/in/michel-tricot-a48918332) | CEO & Co-Founder | economic_buyer | 0.31 | 2020-01-01 |
| [Ally Olney](https://www.linkedin.com/in/ally-olney-3312603a) | VP, People | champion | 0.31 | 2025-11-01 |
| [Michel Tricot](https://www.linkedin.com/in/michel-tricot-a86744383) | Co-Founder & CEO | economic_buyer | 0.31 | 2020-01-01 |
| [Michel Tricot](https://www.linkedin.com/in/michel-tricot-540a46382) | Co-Founder & CEO | economic_buyer | 0.31 | 2020-01-01 |
| [Jean Lafleur](https://www.linkedin.com/in/jean-lafleur-294083185) | Co-founder & COO | economic_buyer | 0.28 | 2019-12-01 |
| [Mario Moscatiello](https://www.linkedin.com/in/mmoscatiello) | VP of Marketing | champion | 0.09 | 2024-12-01 |
