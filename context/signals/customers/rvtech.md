# RV Tech (Rivian and VW Group Technologies) (rivian.com)

Industry automotive software / Motor Vehicle Manufacturing; size 10001+; conversion proxy 2026-03-01; window from 2025-03-01; first public Devin mention 2026-07-11; credits 4.0

## Why they bought

Thin pre-sale evidence; most events are Rivian-parent signals, not RV Tech-specific. The strongest driver is the case study's stated pain: vehicle-access ticket triage and requirements-to-test traceability consumed engineers, with outcomes of 3-4 engineers redirected and 10-15x test generation [67b913740952e319][9e5bf62d76ea7c63]. Context includes repeated reduction-in-force mentions in 10-Qs [50bd40a8cf46969b][8dce0648aeca24ec] and roughly flat headcount [9619281f26b92c8a], which together suggest pressure for capacity without hiring. AI readiness shows in a CISO-built Azure OpenAI environment [eaccb2685368c6b3] and 8-K AI/software-development language [67fa4cabaa9b6816]. The stated reason they chose Devin was culture fit and partnership [54326c344ba4763b]. That is soft, and it is unclear what Devin beat besides retained Windsurf.

Buying center: Per the case study, adoption was championed bottom-up by the VP of Infotainment & Connectivity, the Engineering Manager of the Vehicle Access team, and the Dynamics and propulsion controls team lead, and signed off by the Co-CEO & CTO. No blocker is documented. The likely gatekeepers are the CISO, who owns the internal Azure OpenAI guardrails [eaccb2685368c6b3], and privacy/compliance, given the Director of Privacy's post on agent compliance [82657b0f125d4795]; this is inferred, not confirmed. The CIO hire [f1f152686e744c8d] and Senior Director of Enterprise Systems hire [263e3df3bd40c430] are not linked to the deal in the data.

Approach order for a lookalike: Engineering Manager owning a ticket-heavy vehicle software team (e.g., Vehicle Access) -> Controls/SIL test team lead -> VP of Infotainment & Connectivity (or equivalent vehicle software VP) -> CISO / security review -> Co-CEO & CTO or Chief Software Officer as signer

## From their case study

Champions: VP of Infotainment & Connectivity, Engineering Manager, Vehicle Access team, Dynamics and propulsion controls team lead
Economic buyers: Co-CEO & CTO
Pains before: Manual triage of customer-reported vehicle access issues consumed full capacity of multiple engineers each sprint; Time-sensitive tickets required on-call engineers; Brute-force meetings to enforce requirements-to-code-to-test traceability; Limited capacity to investigate fleet-wide failures customers never report; Need for enterprise-grade AI tooling with IDE support, large legacy codebase context, security, and dedicated support
Prior tools tried: Several AI coding tools adopted across workflows before evaluation, Windsurf (retained alongside Devin for interactive coding)
> The first thing that really piqued our interest was the culture match with Cognition. We're a very fast-moving team—we're lean, very practical, product-focused, and customer-focused.
> It's not a vendor-customer relationship. It's a true partnership, where we feel that our requests are heard and we're really at the forefront of what the technology can offer today.

## Signal timeline (days before conversion)

| Days before | Class | Source | Event | Quote | Link |
| --- | --- | --- | --- | --- | --- |
| 365 | new_cto_cio | hires | Gerard Dwyer: Chief Information Officer | Chief Information Officer | [link](https://www.linkedin.com/in/gerard-dwyer-5819832) |
| 361 | version_upgrade_wave | jobs | Job post: Staff PLM Solutions Engineer - Web Applications | Platform upgrade: Part experience in 3DEXPERIENCE upgrade to newer versions. | [link](https://www.linkedin.com/jobs/view/4173339003) |
| 355 | repo_estate_multi_scm | jobs | Job post: Sr. Autonomy Software Engineer, Tooling | You'll take ownership of building a robust CI/CD pipeline for our internal data acquisition and analysis repositories, w | [link](https://www.linkedin.com/jobs/view/4181668723) |
| 353 | data_platform_migration | jobs | Job post: Staff Thermal Attributes Engineer | end airflow, coolant loops, cabin and heat pump systems including | [link](https://www.linkedin.com/jobs/view/4179954942) |
| 352 | repo_estate_multi_scm | jobs | Job post: Staff PLM Technical Analyst | performance tuning.Experience with PLM production support management, troubleshooting and license management.Experience  | [link](https://www.linkedin.com/jobs/view/4181372658) |
| 348 | repo_estate_multi_scm | jobs | Job post: Android Developer, Mapping | and Android Jetpack APIs, including knowledge of Android NDK and JNIKnowledge of Android design principles and applicati | [link](https://www.linkedin.com/jobs/view/4185906702) |
| 334 | new_leader_champion_role | hires | Kamlesh Rao: Sr Director - Global IT Infrastructure & Cloud Operations | Sr Director - Global IT Infrastructure & Cloud Operations | [link](https://www.linkedin.com/in/kamlesh-rao-9553971) |
| 299 | efficiency_pressure | filings | 10-Q mentions "reduction in force" |  | [link](https://www.sec.gov/Archives/edgar/data/1874178/000187417825000026/rivn-20250331.htm) |
| 243 | new_leader_champion_role | hires | Sri Allaparthi: Senior Director, Software Engineering -Enterprise Systems | Senior Director, Software Engineering -Enterprise Systems | [link](https://www.linkedin.com/in/sriallaparthi) |
| 217 | ai_native_mandate | posts | employee post by Dejan Vukmirovic (Director of Engineering) | Nice thing that happened is that one of my posts was picked up by the "Generative AI" publication! | [link](https://www.linkedin.com/posts/dejanvukmirovic_dejan-vukmirovi%C4%87-medium-activity-7271241594496827393-WU7Y) |
| 211 | ai_native_mandate | posts | employee post by Arunava Seal (Sr. Lead Software Engineer, ML Applications, Autonomy) | We're also expanding our capabilities in Generative AI for exciting new applications. | [link](https://www.linkedin.com/posts/arunava-seal_sr-software-engineer-ml-applications-autonomy-activity-7337885430232530944-xbpx) |
| 209 | ai_native_mandate | posts | employee post by Darshit Shah (AI Technical Lead) | 🎉 I’m happy to share that this Fall 2024, I’ll be working as a Teaching Assistant for the course "Generative AI with App | [link](https://www.linkedin.com/posts/darshit131998_generativeai-dataengineering-aiineducation-activity-7244486780932997121-vNgf) |
| 208 | ai_native_mandate | posts | employee post by Dragan Gajic (Director of Engineering, Commercial Tech) | 🌟 Thrilled to join the generative AI hackathon as a mentor! | [link](https://www.linkedin.com/posts/gajic-dragan_dragan-is-an-og-of-the-serbian-tech-scene-activity-7256389634065137665-LrpP) |
| 208 | ai_native_mandate | posts | employee post by Mike Johnson (CISO) | To enable teams to use generative AI, we built an environment in Azure OpenAI and wired it up with infrastructure as cod | [link](https://www.linkedin.com/posts/mikevj_how-is-a-powerful-question-when-a-stakeholder-activity-7280629390474944514-ruh-) |
| 208 | efficiency_pressure | filings | 10-Q mentions "reduction in force" |  | [link](https://www.sec.gov/Archives/edgar/data/1874178/000187417825000036/rivn-20250630.htm) |
| 207 | ai_native_mandate | posts | employee post by Emily N. (Head of Product Management, Enterprise Data & AI Productivity) | #GleanGo conference in San Fran this week, exploring the future of Ai and the agentic space. | [link](https://www.linkedin.com/posts/ugcPost-7330722710936780800-3AnD) |
| 202 | ai_native_mandate | posts | employee post by Arunava Seal (Sr. Lead Software Engineer, ML Applications, Autonomy) | We're also expanding our capabilities in Generative AI for exciting new applications. | [link](https://www.linkedin.com/posts/arunava-seal_were-hiring-im-looking-for-software-activity-7295226219715862528-gU4I) |
| 166 | ai_native_mandate | posts | employee post by Radhika Ravindra (Business Analyst) | Excited to build more scalable and production-ready AI agents that can reshape the way we work, one workflow at a time! | [link](https://www.linkedin.com/posts/radhika-ravindra_ai-hackathons-hackathon-activity-7367349473951301632-B_Me) |
| 151 | new_leader_champion_role | hires | Khaled Bahei-eldin: Director, Charging & Energy Engineering | Director, Charging & Energy Engineering | [link](https://www.linkedin.com/in/khaled-bahei-eldin-30601447) |
| 120 | eng_headcount_flat | headcount | Engineering headcount 3110 -> 3275 (+5.3%) |  |  |
| 120 | eng_headcount_acceleration | headcount | Information Technology headcount 956 -> 1037 (+8.5%) |  |  |
| 120 | new_leader_champion_role | hires | Mark Ostin: Director - Technical Program Management | Director - Technical Program Management | [link](https://www.linkedin.com/in/mark-ostin-7a21814) |
| 117 | efficiency_pressure | filings | 10-Q mentions "reduction in force" |  | [link](https://www.sec.gov/Archives/edgar/data/1874178/000187417825000052/rivn-20250930.htm) |
| 117 | ai_native_mandate | filings | 8-K mentions "artificial intelligence" "software development" |  | [link](https://www.sec.gov/Archives/edgar/data/1874178/000187417825000051/ex-991pressrelease3q25earn.htm) |
| 59 | new_blocker_role | hires | Felipe Freitas: Director of Procurement - Raw Materials, Chassis and Structures | Director of Procurement - Raw Materials, Chassis and Structures | [link](https://www.linkedin.com/in/freitas-felipe) |
| 59 | applied_ai_team | hires | James Philbin: SVP, Autonomy & AI | SVP, Autonomy & AI | [link](https://www.linkedin.com/in/james-philbin-3a816114) |
| 46 | ai_native_mandate | posts | employee post by Kinjal Singh (AI Engineer) | From the keynote by Matt Garman, it became obvious that the focus is no longer on isolated AI features, but on agentic s | [link](https://www.linkedin.com/posts/kinjal-singh-uiuc_awsreinvent-aws-abw-activity-7408907861805674496-p0a3) |
| 44 | ai_native_mandate | posts | employee post by T. Reeves, CIPP/G, CIPM (Director of Privacy) | With the rise of autonomous AI agents, "checklist compliance" is no longer enough. | [link](https://www.linkedin.com/posts/activity-7416479169540329472-i_54) |
| 17 | ai_native_mandate | filings | 8-K mentions "artificial intelligence" "software development" |  | [link](https://www.sec.gov/Archives/edgar/data/1874178/000187417826000007/ex-991pressrelease4q25earn.htm) |
| 17 | ai_native_mandate | filings | 8-K mentions "artificial intelligence" "software development" |  | [link](https://www.sec.gov/Archives/edgar/data/1874178/000187417826000007/ex-9924q25shareholderletter.htm) |
| 6 | headcount_flat | headcount | Headcount 11506 -> 11800 (+2.6%) over the window |  |  |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | The first thing that really piqued our interest was the culture match with Cognition. We're a very fast-moving team—we'r | [link](https://devin.ai/customers/rvtech) |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | It's not a vendor-customer relationship. It's a true partnership, where we feel that our requests are heard and we're re | [link](https://devin.ai/customers/rvtech) |
| 0 | stated_use_case | case_study | Use case: Customer-reported vehicle access ticket triage |  | [link](https://devin.ai/customers/rvtech) |
| 0 | stated_use_case | case_study | Use case: Proactive fleet monitoring |  | [link](https://devin.ai/customers/rvtech) |
| 0 | stated_use_case | case_study | Use case: SIL test case generation |  | [link](https://devin.ai/customers/rvtech) |
| 0 | stated_use_case | case_study | Use case: Autonomous background engineering tasks |  | [link](https://devin.ai/customers/rvtech) |
| -132 | devin_mention | devin_mention | Teodora Popović (Recruiter) mentions Devin | If you’re passionate about Python, SQL, and dbt, and want to leverage cutting-edge AI tools (Gemini, Claude, Devin) to e | [link](https://www.linkedin.com/posts/teodora-popovic_senior-cloud-engineer-data-platforms-in-activity-7470788508077441024-ruQD) |
| -139 | devin_mention | devin_mention | Teodora Popović (Recruiter) mentions Devin | If you’re passionate about cloud infrastructure, Python/SQL, and want to leverage cutting-edge AI tools (Gemini, Claude, | [link](https://www.linkedin.com/posts/teodora-popovic_senior-cloud-engineer-data-platforms-activity-7483791230456307712-2hTN) |

## Buying center today (persona fit)

| Name | Title | Role | Fit | Since |
| --- | --- | --- | --- | --- |
| [Chris Mandich](https://www.linkedin.com/in/chrismandich) | Director, Cybersecurity Operations | blocker | 1.0 | 2022-12-01 |
| [Wassym Bensaid](https://www.linkedin.com/in/wassymbensaid) | Chief Software Officer | economic_buyer | 1.0 | 2024-01-01 |
| [Keith Kelly](https://www.linkedin.com/in/keith-kelly-31b29211) | Director of Engineering | champion | 0.91 | 2024-11-01 |
| [Sri Allaparthi](https://www.linkedin.com/in/sriallaparthi) | Senior Director, Software Engineering -Enterprise Systems | champion | 0.91 | 2025-07-01 |
| [Sidharth Balasubramaniam](https://www.linkedin.com/in/sidharth-balasubramaniam-a0301718) | Director of Engineering | champion | 0.91 | 2026-08-01 |
| [Mike Johnson](https://www.linkedin.com/in/mikevj) | CISO | blocker | 0.91 | 2023-04-01 |
| [Gerard Dwyer](https://www.linkedin.com/in/gerard-dwyer-5819832) | Chief Information Officer | economic_buyer | 0.88 | 2025-03-01 |
| [Mark Jaffe](https://www.linkedin.com/in/markjaffe) | Chief Ethics, Compliance and Privacy Officer | blocker | 0.76 | 2021-03-01 |
| [James Philbin](https://www.linkedin.com/in/james-philbin-3a816114) | SVP, Autonomy & AI | champion | 0.4 | 2026-01-01 |
| [Matt Rosa](https://www.linkedin.com/in/matt-a-rosa) | Director, Service Applied Intelligence | champion | 0.4 | 2026-08-01 |
| [Naveed Ahmad](https://www.linkedin.com/in/naveed-ahmad-5ba192317) | Global Technical Director – Future Mobility | champion | 0.4 | 2020-01-01 |
| [Senthilkumar Murugesan](https://www.linkedin.com/in/senthilkumar-murugesan-1570095) | Director ASIC Product Development | champion | 0.33 | 2026-08-01 |
