# Devin / Cognition positioning research notes (collected 2026-10-08 from cognition.com, devin.ai, docs.devin.ai; ~90 pages)
Use these as the SEED for the positioning KB. Every claim below has a URL; keep the URL with the claim.

## Company
- Series E 2026-09-08: >$2B at $48B valuation (a16z, Accel). Run-rate "$492M (May) to almost $900M (Sep)". https://cognition.com/blog/series-e
- Crossed $1B annualized run rate 2026-09-25. https://cognition.com/blog/1b-run-rate
- Series D 2026-05-27: >$1B at $26B; "enterprise usage grew more than 10x since the start of the year"; Devin commits 89% of Cognition's own code. https://cognition.com/blog/series-d
- Windsurf acquired 2025-07-14; one-year post: products "unified under one brand with the launch of Devin Desktop... your home for software engineering"; "Devin is now available on every surface with any agent and any model". https://cognition.com/blog/one-year-of-building-together
- Self-description: "an independent agent lab"; "the Switzerland of AI" (model-agnostic). https://cognition.com/

## Exact positioning phrases (allowed in outreach, cite the page)
- devin.ai hero: "Meet Devin, your team's autonomous software engineer"; "runs in the cloud or on your machine, tests in its own browser, and won't stop until the PR is ready to merge"; "Your teammate's favorite teammate"; "Keeps working when your laptop is closed"; "Stop deprioritizing" / "Do it all with Devin". https://devin.ai/
- devin.ai/cloud: "Close your laptop. Come back to finished PRs."; "Model-agnostic by design". https://devin.ai/cloud
- devin.ai/enterprise: "Meet Devin, the AI software engineer built for the entire software lifecycle"; "Understand, plan, code, review, and automate all within one platform." https://devin.ai/enterprise
- cognition.com: "the first autonomous software engineer"; "exponential collaborator"; "plans, writes, tests, and ships production code on its own". https://cognition.com/
- Series E: "engineers should operate more like architects"; "the self-driving software era". Series D: "army of Devins".
- Government page: migrations "5-40x faster than human engineers". https://cognition.com/blog/cognition-for-government
- Guarantee: "AI should earn its keep"; "if Devin delivers less engineering value than you're paying for, Cognition will fund your usage up to $10M until it does". https://cognition.com/blog/ai-guarantee ; estimator method https://cognition.com/blog/ai-productivity ; https://devin.ai/guarantee
- Framing: 2025 performance review: "Devin is senior-level at codebase understanding but junior at execution"; "Junior execution at infinite scale"; "Senior intelligence on demand"; PR merge rate 34% -> 67%; 4x faster, 2x more resource-efficient YoY; security fixes ~30 min human vs 1.5 min Devin; Java upgrade 14x less time per repo; test coverage 50-60% -> 80-90%. https://cognition.com/blog/devin-annual-performance-review-2025
- Docs rule of thumb: "if a task would take you three hours or less, Devin can most likely do it". https://docs.devin.ai/essential-guidelines/when-to-use-devin.md
- Docs ROI line: "Our customers achieve 6-12x efficiency gains". https://docs.devin.ai/use-cases/index.md

## Product family (2026)
Devin Cloud (async agents in VMs), Devin Desktop (ex-Windsurf IDE, renamed 2026-06-02, https://cognition.com/blog/introducing-devin-desktop), Devin CLI (2026-04-27), Devin Review (2026-01-21, works on any public/private GitHub PR; swap github->devinreview in URL; https://cognition.com/blog/devin-review), Devin Security Swarm (2026-07-01), Automations / Auto-Triage (2026-05-18, https://cognition.com/blog/auto-triage), DeepWiki / Devin Wiki, Ask Devin (app.devin.ai/search), Managed Devins (parent coordinates child sessions in parallel, 2026-03, https://cognition.com/blog/devin-can-now-manage-devins), Scheduled Devins, Playbooks, Knowledge -> Skills (2026-09-18), SWE-2 (2026-09-10), Devin 2.2 (2026-02-24, own Linux desktop for E2E testing, Review Autofix, https://cognition.com/blog/introducing-devin-2-2), Devin Fusion ("Frontier Performance at 60% Lower Cost", 2026-06-29), Jira native agent (2026-09-30), PagerDuty integration (2026-09-11), 57 hosted MCPs (2026-09-25).
Integrations: Slack, Teams, GitHub/GHES, GitLab, Bitbucket DC, Azure DevOps, Perforce, Gerrit, Linear, Jira, PagerDuty, Databricks, MongoDB, Datadog/Sentry/Figma/Grafana via MCP, Terraform provider, v3 API + Python SDK. https://docs.devin.ai/llms.txt

## Pricing (https://devin.ai/pricing ; https://docs.devin.ai/admin/billing/self-serve.md ; https://docs.devin.ai/admin/billing/enterprise.md)
Free $0; Pro $20/mo; Max $200/mo; Teams $80/mo min + $40/mo per full seat (up to 200 users); Enterprise custom, billed in ACUs ("stricter adherence to task planning and end-to-end testing"), org-level ACU limits and per-user caps via usage tiers. Legacy Core/Team retired 2026-04-14 (https://cognition.com/blog/new-self-serve-plans-for-devin). DO NOT cite per-ACU dollar prices or "1 ACU = 15 minutes": not on official pages.

## Enterprise / security (for blocker personas)
Deployment: Enterprise Cloud (multi-tenant, session per isolated VM); Customer Dedicated (single-tenant VPC via AWS PrivateLink or IPSec); Enterprise Assured (+ customer managed keys). https://docs.devin.ai/enterprise/deployment/overview.md
AWS Strategic Collaboration Agreement 2026-09-15: Devin on AWS Marketplace; single-tenant dedicated VPC in customer's region. https://cognition.com/blog/aws-sca
Identity: Okta, Entra ID, SAML 2.0, OIDC, SCIM GA, IdP groups, custom roles, IP access lists, audit logs; "Zero data retention enforced with model providers"; "Inputs and outputs are always your IP"; "Every session runs in its own VM". https://devin.ai/enterprise
Trust: SOC 2 Type 2, ISO/IEC 27001:2022, CCPA (https://trust.cognition.ai/); FedRAMP High In-Process (2026-07-13); Windsurf FedRAMP High / IL4-6; Devin in AWS GovCloud (https://cognition.com/blog/cognition-for-government).
Enterprise page: "Forward Deployed Engineers for white-glove deployment, employee training, and use-case selection"; "Dashboards tracking usage efficiency and productive engineering hours per session"; "Access to multiple frontier models through one contract"; "$10M AI Productivity Guarantee".

## Use-case taxonomy (https://docs.devin.ai/use-cases/index.md)
Java 8->17, Python 2->3, PHP 7->8, Angular 16->18, React 16->18, Spring Boot 2->3, .NET Framework->.NET 6/7/8, JS->TS, SAS/COBOL->Python/Java, PySpark conversions, AWS<->Azure/GCP, MongoDB->PostgreSQL, SOAP->REST, stored procs->app layer, monorepo->submodules, vulnerability remediation from scan reports, i18n, test generation, PR review, docs, feature-flag cleanup, "Use Devin as a backend for internal agents". Docs say autonomous *transactional* COBOL migration is not yet reliable.

## Customer proof points (slug | customer | industry | use case | metric | url)
nubank | Nubank | fintech | split 6M+ LOC ETL monolith; ~100k data-class migrations; fine-tuned Devin | 8-12x eng-hours efficiency; >20x cost savings; "years to weeks" | https://devin.ai/customers/nubank/
itau | Itau Unibanco | bank | 300k+ repos documented; .NET->Java (59 services->9); SQL Server 800 objects; COBOL tax-ID compliance; SonarQube/Fortify/Veracode remediation; first-pass PR review | 6x faster/5x cheaper .NET->Java; 70% vulns auto-fixed; coverage 50->90%+; 20-30% throughput; ~75% of teams | https://devin.ai/customers/itau
mercedes | Mercedes-Benz | automotive | Devin + Windsurf across global R&D/IT; COBOL analysis 200k+ lines | "eight months to eight days"; 4-week pilot | https://cognition.com/blog/mercedes-benz-cognition
cobol_automaker | unnamed top-10 automaker | automotive | 25k-line COBOL customs workflow -> Python on AWS Lambda | 73% lower migration cost | https://cognition.com/blog/how-devin-is-modernizing-cobol-at-fortune-500-companies
rvtech | RV Tech (Rivian-VW) | automotive software | vehicle-access ticket triage via Slackbot; SIL test generation | 10-15x test gen velocity; 3-4 engineers redirected | https://devin.ai/customers/rvtech
geaerospace | GE Aerospace | aerospace | legacy modernization; feature requests -> user stories; dev->test->DevOps | ~2x user-story capacity in 3 months | https://devin.ai/customers/geaerospace
ramp | Ramp | fintech | tech debt: feature-flag removal, Airflow fixes, slow tests, endpoint docs | 80 PRs/week; 10,000+ hrs/month; 150 flags in a month; 8-min bug-to-PR | https://devin.ai/customers/ramp/
bilt | Bilt | fintech | Java upgrade, GCP log DevOps, Figma->code, multi-repo features | 800+ PRs merged; 117 PRs/week; >50% acceptance; "work of 10 engineers/week" | https://devin.ai/customers/bilt
angellist | AngelList | fintech | Redshift->Snowflake BI migration, 14k Metabase cards | 5.2x faster; 20 agents in parallel; avoided 3-4 hires | https://devin.ai/customers/angellist
ebanx | EBANX | payments | payment-provider integrations, API modernization, framework migrations | 92% of merged PRs by Devin; 6-week integration in ~12 h | https://devin.ai/customers/ebanx
ripple | Ripple Treasury | fintech | multi-agent bug triage (playbooks), Windows repro, Q&A for 70+ non-engineers | 75% backlog reduction; 3x fixes/day; ~2,300 hrs saved | https://devin.ai/customers/ripple
fefundinfo | FE fundinfo | financial data | playbooks across 1,800 repos; dependency upgrades; test gen; security | +10% capacity now, 2-4x projected | https://devin.ai/customers/fefundinfo
comarch | Comarch | ERP | rebuild 10M-line 20-yr Clarion ERP -> C#/web | 5 yrs -> 18 months; merged PRs 2.8x; epic cycle 80.5->13.5 days; coverage 60->~100% | https://devin.ai/customers/comarch
litera | Litera | legal tech | QE: test strategy/automation, Jira auto-feed, 32->64-bit | +40% coverage; 93% faster regression; 90+ users in 30 days | https://devin.ai/customers/litera
evinova | Evinova (AstraZeneca) | health | GxP docs, nightly AutoFixer on Jira, TS/Next.js migration, Playwright | 8x faster docs; 66% bugs autonomous; >60% tickets via Devin | https://devin.ai/customers/evinova
wpp | WPP Enterprise Solutions | services | Halfords e-com rebuild; Selenium->Playwright; docs/test cases | 25% faster delivery; 80->99% coverage; 80 person-days->8 | https://devin.ai/customers/wpp-enterprise-solutions
ahead | AHEAD | services | Terraform/Snowflake/Go/Salesforce/MuleSoft/dbt playbooks | 8-40x; 3 APIs in 1 day vs 4 weeks | https://devin.ai/customers/ahead
endava | Endava | services | Dava.Flow methodology; 2,000+ provisioned | ~30% productivity; 78% PR merge via Devin Cloud | https://devin.ai/customers/endava
odyssey | Odyssey Logistics (via Cognizant) | logistics | MS Access/VBA -> cloud-native TMS | 37% net cost saving; throughput +1/3 | https://news.cognizant.com/2026-09-23-Cognizant-and-Cognition-put-autonomous-AI-engineering-into-production-at-Odyssey-Logistics,-with-a-37-percent-net-cost-saving
citation | The Citation Group | compliance SaaS | .NET Framework/AngularJS -> .NET Core/React 18; BA self-serve | 271 PRs/3 mo, 80% merge; 85% faster legacy refresh | https://devin.ai/customers/thecitationgroup
airbyte | Airbyte | data infra | issue triage/fix/verify loop; Zendesk support; 700+ connector docs | 990 issues triaged/90 days; 62% docs auto-merged | https://devin.ai/customers/airbyte
modal | Modal | AI infra | incident auto-triage via Slack+Datadog MCP; CI; docs; Devin Review sole reviewer | useful investigation on ~80% of incidents; CI 80->95% | https://devin.ai/customers/modal
rohlik | Rohlik Group | grocery | ~90% agent-generated code; AutoStore integration | 2x throughput; 4x faster automation rollout | https://devin.ai/customers/rohlikgroup
eightsleep | Eight Sleep | hardware | data analyst / data requests | "ships 8x more"; 3x data features | https://devin.ai/customers/eight-sleep
gumroad | Gumroad | commerce | company-wide incl. support/marketing | 1,583 PRs/4 mo, 85% merge | https://devin.ai/customers/gumroad
finch | Finch Legal | legal | Slack->Linear->PR | 3,000 PRs; 20 months saved | https://devin.ai/customers/finch
crosby | Crosby | law firm | Sentry/bug triage first pass | 50% alert noise cut; 1-2 h/day on-call saved | https://devin.ai/customers/crosby
hippo | Hippo | insurance | 50-state compliance build/test | qualitative | https://devin.ai/customers/hippo
Logo-only (no published outcomes; may be named as customers, never with numbers): Citi, Goldman Sachs (CIO Marco Argenti: "Devin is going to be like our new employee", https://www.ibm.com/think/news/goldman-sachs-first-ai-employee-devin), Santander, Lowe's, Palantir, MongoDB, Cisco, ServiceNow, Hertz, Cloudflare, Elevance Health, Fox, OpenRouter, Gamma, Mercor, Exa, NVIDIA, Modal, AT&T, Profound, Wayfair, Dell, U.S. Army, U.S. Navy, GE Aerospace, Treasury, NASA-JPL, DeNA, Mizuho Securities, Natura.
Anonymized metrics on https://devin.ai/customers: 8-12x on 100,000+ dataset migration (financial institution); 10,000+ hrs/yr saved on Angular upgrades (consulting firm); 16x on Databricks data-infra migration; 70% less time on .NET migration; 22x cost-effective Jupyter migration; 8x efficiency to maintain >90% test coverage.

## Banned claims (never in a draft)
Nasdaq as a customer (no evidence); Citi "40,000 developers" (vendor page only); any per-ACU dollar price; "1 ACU = 15 minutes"; Windsurf acquisition price; headcount of Cognition; any ROI number not in the proof table above; "Windsurf" as a current product name (it is Devin Desktop).

## Competitors (how they position; where Devin wins/loses)
Cursor: "your coding agent for building ambitious software", "Trusted by over half of the Fortune 500", IDE-first (https://cursor.com/). Claude Code: "Hand Claude a bug fix, test, or multi-day migration" (https://claude.com/product/claude-code). GitHub Copilot: cloud agent, Business $19 / Enterprise $39 (https://github.com/features/copilot). Factory: "Build Your Software Factory" (https://factory.com/). Augment: Cosmos. Replit: non-engineer builders.
Devin wins: long-running, context-heavy, parallelizable async work ("class of its own for long-running, context-heavy tasks", Eight Sleep); codebase understanding on large legacy estates (FE fundinfo); enterprise deployment (FDEs, VPC/CMK, FedRAMP path, SI channel, guarantee, dashboards). Criticisms: ambiguous greenfield work, hard to steer mid-task, ACU cost predictability; Answer.AI Jan 2025 review (pre-2.0, dated) https://www.answer.ai/posts/2025-01-08-devin.html

## Partners / channels
Cognizant (3,000+ trained; https://cognition.com/blog/cognizant-cognition), Infosys (MSP model; https://cognition.com/blog/infosys-cognition), LTM (BFSI cyber; https://cognition.com/blog/ltm-cognition-partnership), Endava, WPP (joint GTM), AHEAD, ULS Consulting (Japan), AWS (SCA + Marketplace).

## Freshness sources (sitemaps have lastmod; no RSS)
https://cognition.com/sitemap.xml (115 URLs) ; https://devin.ai/sitemap.xml (334 URLs, 35 /customers/*) ; https://docs.devin.ai/sitemap.xml (4,768) ; https://docs.devin.ai/release-notes/2026 ; https://docs.devin.ai/desktop/changelog ; https://devin.ai/pricing ; https://devin.ai/customers ; Ashby jobs JSON https://api.ashbyhq.com/posting-api/job-board/cognition ; https://docs.devin.ai/llms.txt
