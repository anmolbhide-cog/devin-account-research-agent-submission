# Use-case taxonomy

Source: https://docs.devin.ai/use-cases/index.md ("Our customers achieve 6-12x efficiency gains").

## Language and framework upgrades
- Java 8 -> 17 (proof: bilt, framing: 14x less time per repo in the 2025 review)
- Python 2 -> 3
- PHP 7 -> 8
- Angular 16 -> 18 (anonymized: 10,000+ hrs/yr saved on Angular upgrades at a consulting firm, https://devin.ai/customers)
- React 16 -> 18 (proof: citation)
- Spring Boot 2 -> 3
- .NET Framework -> .NET 6/7/8 (proof: citation, itau)
- JavaScript -> TypeScript (proof: evinova)

## Platform and data migrations
- SAS / COBOL -> Python or Java (proof: mercedes, cobol_automaker, itau). Autonomous transactional COBOL migration is not yet reliable per the docs.
- PySpark conversions
- AWS <-> Azure / GCP
- MongoDB -> PostgreSQL
- Redshift -> Snowflake (proof: angellist)
- Databricks data-infra migration (anonymized 16x, https://devin.ai/customers)
- SOAP -> REST
- stored procedures -> application layer (proof: itau)
- monorepo -> submodules
- MS Access / VBA -> cloud-native (proof: odyssey)
- Clarion ERP -> C# / web (proof: comarch)

## Quality, security, and operations
- Vulnerability remediation from scan reports (SonarQube, Fortify, Veracode; proof: itau, fefundinfo)
- Test generation and coverage (proof: rvtech, litera, wpp, comarch)
- PR review (Devin Review; proof: modal, itau)
- Documentation (DeepWiki; proof: itau, airbyte, evinova)
- Feature-flag cleanup and tech debt (proof: ramp)
- Incident and bug triage (proof: modal, ripple, crosby, airbyte)
- Internationalization (i18n)

## Platform teams and internal agents
- "Use Devin as a backend for internal agents" (docs use-case index; proof: rvtech Slackbot, ripple playbooks)
- Playbooks across many repos (proof: fefundinfo across 1,800 repos, ahead)

## Mapping signal classes to use cases (used by proof_for)
| signal / theme | use case | first proof slugs |
|---|---|---|
| java upgrade, spring boot | Java upgrade | bilt, mercedes |
| .net, angular, react, legacy web | framework migration | citation, itau |
| cobol, mainframe | COBOL analysis and migration | mercedes, cobol_automaker, itau |
| data platform, redshift, snowflake, databricks | data migration | angellist, nubank |
| devex platform org, sre, developer experience | tech debt, test coverage, triage | ramp, bilt, modal |
| security, vulnerability, scan backlog | vulnerability remediation | itau, fefundinfo |
| on-call, incidents, observability | incident auto-triage | modal, crosby, ripple |
| test automation, QE | test generation | litera, rvtech, wpp |
| documentation, onboarding, many repos | DeepWiki, Playbooks | itau, fefundinfo, airbyte |
| systems integrator, consulting | partner delivery | endava, ahead, wpp, odyssey |
