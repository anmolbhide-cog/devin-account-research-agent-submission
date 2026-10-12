# Enterprise and security facts (for blocker personas: security, governance, procurement)

## Deployment models (https://docs.devin.ai/enterprise/deployment/overview.md)
- Enterprise Cloud: multi-tenant, each session in its own isolated VM.
- Customer Dedicated: single-tenant VPC, connected via AWS PrivateLink or IPSec.
- Enterprise Assured: Customer Dedicated plus customer managed keys.
- AWS Strategic Collaboration Agreement, 2026-09-15: Devin on AWS Marketplace; single-tenant dedicated VPC in the customer's region (https://cognition.com/blog/aws-sca).

## Identity and controls (https://devin.ai/enterprise)
- Okta, Entra ID, SAML 2.0, OIDC, SCIM (GA), IdP groups, custom roles, IP access lists, audit logs.
- "Zero data retention enforced with model providers"
- "Inputs and outputs are always your IP"
- "Every session runs in its own VM"
- "Access to multiple frontier models through one contract"
- Org-level ACU limits and per-user caps via usage tiers (https://docs.devin.ai/admin/billing/enterprise.md)

## Certifications and public sector
- SOC 2 Type 2, ISO/IEC 27001:2022, CCPA (https://trust.cognition.ai/)
- FedRAMP High In-Process, 2026-07-13; Windsurf lineage FedRAMP High / IL4-6; Devin in AWS GovCloud (https://cognition.com/blog/cognition-for-government)

## Rollout support (https://devin.ai/enterprise)
- "Forward Deployed Engineers for white-glove deployment, employee training, and use-case selection"
- "Dashboards tracking usage efficiency and productive engineering hours per session"
- "$10M AI Productivity Guarantee" (see roi.md)

## Source control and tooling reach (https://docs.devin.ai/llms.txt)
GitHub and GitHub Enterprise Server, GitLab, Bitbucket Data Center, Azure DevOps, Perforce, Gerrit; Jira, Linear, PagerDuty, Slack, Teams; Terraform provider; v3 API and Python SDK.

## Proof for an enterprise reader
- Itau Unibanco: 300k+ repos documented, ~75% of teams (https://devin.ai/customers/itau)
- Mercedes-Benz: Devin and Devin Desktop across global R&D and IT after a 4-week pilot (https://cognition.com/blog/mercedes-benz-cognition)
- Endava: 2,000+ provisioned (https://devin.ai/customers/endava)
- GE Aerospace, Goldman Sachs, Citi, Santander: named customers (logo-only for Citi, Goldman Sachs, Santander; numbers only for GE Aerospace per proof.md)
