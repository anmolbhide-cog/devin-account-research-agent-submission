# Ramp (ramp.com)

Industry fintech / Financial Services; size 1001-5000; conversion proxy 2025-05-01; window from 2024-05-01; first public Devin mention 2024-08-03; credits 0.0

## Why they bought

Ramp bought to clear rote technical debt. Feature-flag removal took days per flag and resisted scripting [decad20fd05b647b][0ccf38fc62f15c15]. Platform Engineering hand-debugged Airflow errors every morning [2321fd31ef8058f9], and slow tests dragged velocity [9bb2ecb9fb57d2d7]. Pre-purchase evidence is thin. There is an Applied AI function [93441ffb4db81f2c]. The Co-CEO publicly praised an ex-Ramp engineer joining Cognition [823af2f2482a0cf8], a warm relationship rather than a buying signal. Engineering grew 32% [f7b6b8180ae56316]. The 'outsourcing' tag is a false positive, matching 'cognizant decisions' [d0cc31ac4d5e484f]. The Snowflake job posts are generic [02869f5c23e65b96]. The total headcount jump looks like a data error [289d4cc34a42fbfa]. All outcome figures are vendor case-study claims.

Buying center: Champions were hands-on engineers: a Software Engineer and a Staff Software Engineer, likely in Platform Engineering given the Airflow use case. The signer was the Head of Applied AI. The data names no blocker. The Co-CEO's public tie to a Cognition engineer suggests executive goodwill, but there is no evidence of executive sign-off. The current buying-center list has start dates after conversion and does not explain the purchase.

Approach order for a lookalike: Staff Software Engineer (Platform/Infra) -> Software Engineer owning tech-debt backlog -> Head of Applied AI -> CTO / Director of Engineering

## From their case study

Champions: Software Engineer, Staff Software Engineer
Economic buyers: Head of Applied AI
Pains before: Technical debt accumulation took engineering time away from product execution; Feature flag removal takes several days per flag and is hard to script; Platform Engineering manually debugged a handful of Airflow errors every morning; Slow test suite reduced developer velocity; Backlog of over 100 slow tests and over 500 undocumented endpoints
Prior tools tried: Scripting feature flag removal, Experimentation before adopting Devin (unspecified)
> It can take several days to remove a single feature flag. We've tried scripting it in the past, but only Devin can comprehensively remove the feature flag PLUS fix any breaking tests or other dependencies. In the past month alone this has saved us over 1000 engineering hours.
> Having Devin be the first eyes on every Airflow error is a massive time-saver. Half of the time we can merge Devin's PR as-is, which saves hours of debugging. Even when the solution isn't perfect, Devin's change almost always brings us to the solution much faster anyway.
> Devin helped automate the process of reducing our test suite local runtime by an entire minute. For every single engineer on the team, that's up to 20 minutes of dev time back every single day.

## Signal timeline (days before conversion)

| Days before | Class | Source | Event | Quote | Link |
| --- | --- | --- | --- | --- | --- |
| 355 | applied_ai_team | jobs | Job post: Senior Product Designer / Applied AI | Senior Product Designer / Applied AI | [link](https://www.linkedin.com/jobs/view/senior-product-designer-applied-ai-at-ramp-3923217102) |
| 287 | data_platform_migration | jobs | Job post: Senior Analytics Engineer | Strong knowledge of SQL (preferably Redshift, Snowflake, BigQuery) and how to write efficient SQL queriesFamiliarity wit | [link](https://www.linkedin.com/jobs/view/senior-analytics-engineer-at-ramp-3976015170) |
| 281 | outsourcing_spend | jobs | Job post: Senior Business Systems Engineer (Salesforce) | Design, develop, test, and deploy applications on the Salesforce platformMake cognizant decisions on utilizing out-of-th | [link](https://www.linkedin.com/jobs/view/senior-business-systems-engineer-salesforce-at-ramp-3961365394) |
| 281 | repo_estate_multi_scm | jobs | Job post: Senior Business Systems Engineer (Salesforce) | and working knowledge of synchronous/asynchronous methods, streaming APIs, and publish/subscribe design patterns and arc | [link](https://www.linkedin.com/jobs/view/senior-business-systems-engineer-salesforce-at-ramp-3961365394) |
| 280 | data_platform_migration | jobs | Job post: Staff Data Scientist / Product | applications of ML techniques to business problemsStrong knowledge of SQL (preferably Redshift, Snowflake, BigQuery)Prov | [link](https://www.linkedin.com/jobs/view/staff-data-scientist-product-at-ramp-3984232804) |
| 273 | ai_native_mandate | posts | employee post by Nicolas Machado (Product) | This is a prime example of how customer feedback shapes our developer experience. | [link](https://www.linkedin.com/posts/machado-nicolas_ycombinator-datamapping-etl-activity-7224808789810585602-HZSa) |
| 271 | devin_mention | devin_mention | Eric Glyman (Co-Founder, Co-CEO) mentions Devin | A subtly profound line from Jiro Dreams of Sushi stuck with the Ramp team: “To make delicious food, you must eat delicio | [link](https://www.linkedin.com/posts/eglyman_a-subtly-profound-line-from-jiro-dreams-of-activity-7174484035501522944-IQJV) |
| 260 | data_platform_migration | jobs | Job post: Staff Applied Scientist / Credit Risk | working with large datasets in Python, Strong knowledge of SQL (preferably Redshift, Snowflake, BigQuery)Strong python e | [link](https://www.linkedin.com/jobs/view/staff-applied-scientist-credit-risk-at-ramp-4001754915) |
| 230 | devin_mention | devin_mention | Edward Li (Software Engineering Intern) mentions Devin | (Think Devin, but for generating functional mockups and prototypes) 🚀 | [link](https://www.linkedin.com/posts/edwardjxli_produhacks-ubcbiztech-entrepreneurship-activity-7181304477428117505-NcAu) |
| 3 | headcount_acceleration | headcount | Headcount 919 -> 6317 (+587.4%) over the window |  |  |
| 0 | eng_headcount_acceleration | headcount | Engineering headcount 247 -> 326 (+32.0%) |  |  |
| 0 | eng_headcount_acceleration | headcount | Information Technology headcount 58 -> 80 (+37.9%) |  |  |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | It can take several days to remove a single feature flag. We've tried scripting it in the past, but only Devin can compr | [link](https://devin.ai/customers/ramp/) |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | Having Devin be the first eyes on every Airflow error is a massive time-saver. Half of the time we can merge Devin's PR  | [link](https://devin.ai/customers/ramp/) |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | Devin helped automate the process of reducing our test suite local runtime by an entire minute. For every single enginee | [link](https://devin.ai/customers/ramp/) |
| 0 | stated_use_case | case_study | Use case: Feature flag removal |  | [link](https://devin.ai/customers/ramp/) |
| 0 | stated_use_case | case_study | Use case: Automated Airflow error resolution |  | [link](https://devin.ai/customers/ramp/) |
| 0 | stated_use_case | case_study | Use case: Slow test optimization |  | [link](https://devin.ai/customers/ramp/) |
| 0 | stated_use_case | case_study | Use case: Legacy endpoint documentation |  | [link](https://devin.ai/customers/ramp/) |
| 0 | stated_use_case | case_study | Use case: Backlog technical debt tasks |  | [link](https://devin.ai/customers/ramp/) |
| -90 | devin_mention | devin_mention | Ian Tracey (Senior Staff Software Engineer, Applied AI) mentions Devin | After spending a month with Devin, one of the most hyped AI tools in agentic development, here are my thoughts. | [link](https://www.linkedin.com/posts/itracey_is-ai-going-to-take-your-dev-job-after-activity-7285471304265170944-jgjV) |

## Buying center today (persona fit)

| Name | Title | Role | Fit | Since |
| --- | --- | --- | --- | --- |
| [Arman Vaziri](https://www.linkedin.com/in/armanvaziri) | Director of Engineering | champion | 0.91 | 2026-09-01 |
| [Rahul Sengottuvelu](https://www.linkedin.com/in/rahul-gs) | CTO | economic_buyer | 0.91 | 2026-06-01 |
| [Marc Atiyeh](https://www.linkedin.com/in/marcatiyeh) | Head of AI Partnerships | champion | 0.4 | 2026-08-01 |
| [Karim Atiyeh](https://www.linkedin.com/in/karimatiyeh) | Co-Founder, Co-CEO Ramp | economic_buyer | 0.31 | 2019-03-01 |
| [William Petrie](https://www.linkedin.com/in/william-petrie-595b943a) | Chief Financial Officer | economic_buyer | 0.31 | 2025-01-01 |
| [Melissa Montgomery](https://www.linkedin.com/in/melissa-montgomery-8a36b08) | VP, Controller | champion | 0.31 | 2025-07-01 |
| [Ian Macomber](https://www.linkedin.com/in/ian-macomber) | VP, Data | champion | 0.31 | 2026-03-01 |
| [Diego Zaks](https://www.linkedin.com/in/diegozaks) | VP Design | champion | 0.31 | 2023-04-01 |
| [Colin Kennedy](https://www.linkedin.com/in/colinkennedypartnerships) | Chief Business Officer | economic_buyer | 0.31 | 2021-02-01 |
| [Jacob Wallenberg](https://www.linkedin.com/in/jacob-wallenberg-3485a446) | VP, International | champion | 0.31 | 2025-06-01 |
| [George Bonaci](https://www.linkedin.com/in/georgebonaci) | VP of Growth & Demand Gen | champion | 0.31 | 2024-11-01 |
| [Michael Cohen](https://www.linkedin.com/in/mbcohen) | VP of Partnerships | champion | 0.31 | 2021-11-01 |
