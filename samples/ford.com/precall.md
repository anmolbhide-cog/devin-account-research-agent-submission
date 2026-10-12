# Pre-call brief: Ford Motor Company

## Last conversation (2026-10-02, call)

Ford platform engineering must upgrade about 120 services from Java 8 to 17 before base images drop Java 8 at end of Q1. A prior AI assistant showed no gain. Security questions on VPC deployment and training on code are gating. Jordan owes a scoped estimate and security packet by Friday the ninth; Kishore sends inventory Monday.

**Pains they named**
- Java 8 to 17 upgrade across roughly 120 services, some untouched for four years, with a hard deadline because container base images drop Java 8 at end of Q1 and InfoSec flagged the EOL runtime.
- Pilot of eight services took about a week and a half each due to poorly understood test suites and dependency conflicts; at that rate they miss the date.
- About a third of services have test suites failing on main before changes, so triaging real failures ate days.
- Upgrade touches teams that do not report to Kishore, creating coordination challenges.

**Objections**
- Tried an AI code assistant last year; high adoption but no measurable gain in cycle time or PR volume after six months.
- Strict rules about code leaving network; need to know where it runs and whether VPC supports AWS org with private subnets and no public egress.
- Legal and AI governance will ask whether Devin trains on their code.

**Commitments**
- Send architecture doc for deployment options including VPC
- Confirm in writing with solutions team whether VPC deployment supports AWS org with private subnets and no public egress
- Provide data handling and training policy with contract language in security packet written for AppSec reader
- Deliver scoped estimate for Java 8 to 17 upgrade including pilot outline
- Send sanitized service inventory of the 120 services from service catalog
- Introduce Vivek (AppSec lead) if VPC and training answers hold up

**They asked for**
- Scoped estimate for the whole Java upgrade: services per week, cost, and team requirements
- Confirm VPC deployment supports AWS org with private subnets and no public egress
- Does Devin train on our code
- What a pilot looks like: duration, number of services, staffing

## MEDDPICC (pre-filled; blanks are blanks)

| Field | Value | Confidence |
| --- | --- | --- |
| metrics | Services migrated per week; target two days per service instead of ten; prior measures were cycle time and PR volume per developer | 0.70 |
| economic_buyer | Suresh Kandula (Chief Technology Officer, Integrated Services) | 0.50 |
| decision_criteria | Measurable throughput gain on real services, code stays in network (VPC, no public egress), no training on code, multi-repo capability | 0.60 |
| decision_process | Kishore sees pilot output, Parshuram brings numbers to Hadi; AI items route through Hadi and governance; AppSec (Vivek) sign-off required | 0.60 |
| paper_process |  | 0.00 |
| identified_pain | Java 8 to 17 upgrade across 120 services with Q1 EOL deadline; current pace misses date | 0.90 |
| champion | Hadi Saab (Sr. Director, Enterprise AI Transformation Management) | 0.50 |
| competition | GitHub Copilot agent mode evaluated; prior unnamed AI code assistant | 0.80 |

## Open signals to raise

- Modernization program: Job post 'Software Engineering Manager' mentions mainframe. Named program COSMOS 'replaces six legacy mainframe applications with a cloud-native solution built on Java and GCP'—specific, current migration. [https://in.indeed.com/viewjob?jk=05570818674eb432]
- Developer experience or platform org: Parshuram Limaye is SVP - Global Head of Cloud Transformation, SRE and Developer Experience (started 2023-09-01). "SVP - Global Head of Cloud Transformation, SRE and Developer Experience" is a named DevEx leader who also owns cloud migration. [https://www.linkedin.com/in/parshuramlimaye]
- Modernization program: Job post 'Principal AI Architect' mentions mainframe. Role guides 'modernization of legacy, mainframe, on-premises' systems to support 'AI-assisted and agentic change safely'—explicit agentic modernization intent. [https://www.indeed.com/viewjob?jk=88e6c38248b39ab6]
- AI coding tools required in jobs: Job post 'Platform Engineering Engineer 3' mentions Cursor. Platform engineering post expects 'AI coding assistants (Claude Code, Copilot, Cursor) integrated into IaC/pipeline workflows'. [https://in.indeed.com/viewjob?jk=b12d78338f47c571]
- AI-native engineering mandate: Job post 'Software Engineer (III) - Core Engineer III' mentions AI-native. Core software engineer job requires experience "w/ AI-native coding tool (Copilot/Cursor/Claude Code)", showing coding-agent adoption in engineering hiring. [https://in.indeed.com/viewjob?jk=fe4f29eed5aaa604]

## Likely objections and the positioning answer

- (prior_tool) Tried an AI code assistant last year; high adoption but no measurable gain in cycle time or PR volume after six months.
  Answer: WPP rolled out an assistant to 500 engineers with no measurable gain before Devin; Modal turned off a prior review bot.
- (security) Strict rules about code leaving network; need to know where it runs and whether VPC supports AWS org with private subnets and no public egress.
  Answer: Customer Dedicated VPC via PrivateLink, customer-managed keys, zero data retention with model providers, SOC 2 Type 2 and ISO 27001.
- (security) Legal and AI governance will ask whether Devin trains on their code.
  Answer: Customer Dedicated VPC via PrivateLink, customer-managed keys, zero data retention with model providers, SOC 2 Type 2 and ISO 27001.

## Questions to ask

- Which team owns the modernization backlog, and what is the next dated milestone?
- Who signs for developer tooling, and what did the last AI tool evaluation measure?
- What would a two-week pilot need to show for it to expand?
