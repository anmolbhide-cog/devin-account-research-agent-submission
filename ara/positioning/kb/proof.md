# Customer proof points

Built from context/positioning/research_notes.md (collected 2026-10-08). Nothing here is invented; every row has the page it came from.
The loader parses the first table into KB.proof_points keyed by slug. Metrics may be quoted in outreach with the customer named.

| slug | customer | industry | use_case | metric | url |
|---|---|---|---|---|---|
| nubank | Nubank | fintech | split 6M+ LOC ETL monolith; ~100k data-class migrations; fine-tuned Devin | 8-12x eng-hours efficiency; >20x cost savings; "years to weeks" | https://devin.ai/customers/nubank/ |
| itau | Itau Unibanco | bank | 300k+ repos documented; .NET->Java (59 services->9); SQL Server 800 objects; COBOL tax-ID compliance; SonarQube/Fortify/Veracode remediation; first-pass PR review | 6x faster/5x cheaper .NET->Java; 70% vulns auto-fixed; coverage 50->90%+; 20-30% throughput; ~75% of teams | https://devin.ai/customers/itau |
| mercedes | Mercedes-Benz | automotive | Devin + Windsurf across global R&D/IT; COBOL analysis 200k+ lines | "eight months to eight days"; 4-week pilot | https://cognition.com/blog/mercedes-benz-cognition |
| cobol_automaker | unnamed top-10 automaker | automotive | 25k-line COBOL customs workflow -> Python on AWS Lambda | 73% lower migration cost | https://cognition.com/blog/how-devin-is-modernizing-cobol-at-fortune-500-companies |
| rvtech | RV Tech (Rivian-VW) | automotive software | vehicle-access ticket triage via Slackbot; SIL test generation | 10-15x test gen velocity; 3-4 engineers redirected | https://devin.ai/customers/rvtech |
| geaerospace | GE Aerospace | aerospace | legacy modernization; feature requests -> user stories; dev->test->DevOps | ~2x user-story capacity in 3 months | https://devin.ai/customers/geaerospace |
| ramp | Ramp | fintech | tech debt: feature-flag removal, Airflow fixes, slow tests, endpoint docs | 80 PRs/week; 10,000+ hrs/month; 150 flags in a month; 8-min bug-to-PR | https://devin.ai/customers/ramp/ |
| bilt | Bilt | fintech | Java upgrade, GCP log DevOps, Figma->code, multi-repo features | 800+ PRs merged; 117 PRs/week; >50% acceptance; "work of 10 engineers/week" | https://devin.ai/customers/bilt |
| angellist | AngelList | fintech | Redshift->Snowflake BI migration, 14k Metabase cards | 5.2x faster; 20 agents in parallel; avoided 3-4 hires | https://devin.ai/customers/angellist |
| ebanx | EBANX | payments | payment-provider integrations, API modernization, framework migrations | 92% of merged PRs by Devin; 6-week integration in ~12 h | https://devin.ai/customers/ebanx |
| ripple | Ripple Treasury | fintech | multi-agent bug triage (playbooks), Windows repro, Q&A for 70+ non-engineers | 75% backlog reduction; 3x fixes/day; ~2,300 hrs saved | https://devin.ai/customers/ripple |
| fefundinfo | FE fundinfo | financial data | playbooks across 1,800 repos; dependency upgrades; test gen; security | +10% capacity now, 2-4x projected | https://devin.ai/customers/fefundinfo |
| comarch | Comarch | ERP | rebuild 10M-line 20-yr Clarion ERP -> C#/web | 5 yrs -> 18 months; merged PRs 2.8x; epic cycle 80.5->13.5 days; coverage 60->~100% | https://devin.ai/customers/comarch |
| litera | Litera | legal tech | QE: test strategy/automation, Jira auto-feed, 32->64-bit | +40% coverage; 93% faster regression; 90+ users in 30 days | https://devin.ai/customers/litera |
| evinova | Evinova (AstraZeneca) | health | GxP docs, nightly AutoFixer on Jira, TS/Next.js migration, Playwright | 8x faster docs; 66% bugs autonomous; >60% tickets via Devin | https://devin.ai/customers/evinova |
| wpp | WPP Enterprise Solutions | services | Halfords e-com rebuild; Selenium->Playwright; docs/test cases | 25% faster delivery; 80->99% coverage; 80 person-days->8 | https://devin.ai/customers/wpp-enterprise-solutions |
| ahead | AHEAD | services | Terraform/Snowflake/Go/Salesforce/MuleSoft/dbt playbooks | 8-40x; 3 APIs in 1 day vs 4 weeks | https://devin.ai/customers/ahead |
| endava | Endava | services | Dava.Flow methodology; 2,000+ provisioned | ~30% productivity; 78% PR merge via Devin Cloud | https://devin.ai/customers/endava |
| odyssey | Odyssey Logistics (via Cognizant) | logistics | MS Access/VBA -> cloud-native TMS | 37% net cost saving; throughput +1/3 | https://news.cognizant.com/2026-09-23-Cognizant-and-Cognition-put-autonomous-AI-engineering-into-production-at-Odyssey-Logistics,-with-a-37-percent-net-cost-saving |
| citation | The Citation Group | compliance SaaS | .NET Framework/AngularJS -> .NET Core/React 18; BA self-serve | 271 PRs/3 mo, 80% merge; 85% faster legacy refresh | https://devin.ai/customers/thecitationgroup |
| airbyte | Airbyte | data infra | issue triage/fix/verify loop; Zendesk support; 700+ connector docs | 990 issues triaged/90 days; 62% docs auto-merged | https://devin.ai/customers/airbyte |
| modal | Modal | AI infra | incident auto-triage via Slack+Datadog MCP; CI; docs; Devin Review sole reviewer | useful investigation on ~80% of incidents; CI 80->95% | https://devin.ai/customers/modal |
| rohlik | Rohlik Group | grocery | ~90% agent-generated code; AutoStore integration | 2x throughput; 4x faster automation rollout | https://devin.ai/customers/rohlikgroup |
| eightsleep | Eight Sleep | hardware | data analyst / data requests | "ships 8x more"; 3x data features | https://devin.ai/customers/eight-sleep |
| gumroad | Gumroad | commerce | company-wide incl. support/marketing | 1,583 PRs/4 mo, 85% merge | https://devin.ai/customers/gumroad |
| finch | Finch Legal | legal | Slack->Linear->PR | 3,000 PRs; 20 months saved | https://devin.ai/customers/finch |
| crosby | Crosby | law firm | Sentry/bug triage first pass | 50% alert noise cut; 1-2 h/day on-call saved | https://devin.ai/customers/crosby |
| hippo | Hippo | insurance | 50-state compliance build/test | qualitative | https://devin.ai/customers/hippo |

## Logo-only customers (may be named as customers, never with numbers)
Citi, Goldman Sachs (CIO Marco Argenti: "Devin is going to be like our new employee", https://www.ibm.com/think/news/goldman-sachs-first-ai-employee-devin), Santander, Lowe's, Palantir, MongoDB, Cisco, ServiceNow, Hertz, Cloudflare, Elevance Health, Fox, OpenRouter, Gamma, Mercor, Exa, NVIDIA, Modal, AT&T, Profound, Wayfair, Dell, U.S. Army, U.S. Navy, GE Aerospace, Treasury, NASA-JPL, DeNA, Mizuho Securities, Natura.

## Anonymized metrics (https://devin.ai/customers; cite as "a financial institution" etc., never attach to a logo)
- 8-12x on a 100,000+ dataset migration (financial institution)
- 10,000+ hrs/yr saved on Angular upgrades (consulting firm)
- 16x on a Databricks data-infra migration
- 70% less time on a .NET migration
- 22x cost-effective Jupyter migration
- 8x efficiency to maintain >90% test coverage
