# Signal hierarchy (backtest)

Generated 2026-10-08T19:11:48 | customers 14 | controls 14 | window 180 days before conversion proxy | Crustdata credits this run: 42.11

Lift = smoothed P(feature | customer) / P(feature | control). Fisher exact is one-sided (greater). Rows with support < 6 are labelled *hypothesis*: not enough observations to rank on.

## Ranked (lift > 1)

| rank | feature | class | p_customer | p_control | lift | support | fisher p | median lead (days) | label |
|---|---|---|---|---|---|---|---|---|---|
| 1 | hiring_freeze_or_cut | efficiency_pressure | 0.07 | 0.00 | 3.00 | 1 | 0.500 | n/a | hypothesis |
| 2 | new_leader_champion_role | new_leader_champion_role | 0.64 | 0.43 | 1.46 | 15 | 0.225 | 123 | weak |
| 3 | ai_native_mandate | ai_native_mandate | 0.71 | 0.50 | 1.40 | 17 | 0.220 | 102 | weak |
| 4 | devex_platform_org | devex_platform_org | 0.64 | 0.50 | 1.27 | 16 | 0.352 | 213 | weak |
| 5 | applied_ai_team | applied_ai_team | 0.79 | 0.64 | 1.21 | 20 | 0.339 | 73 | weak |

## Not predictive (lift <= 1 or no data)

| feature | class | p_customer | p_control | lift | support | fisher p | label |
|---|---|---|---|---|---|---|---|
| headcount_acceleration | - | 0.43 | 0.43 | 1.00 | 12 | 0.648 | not predictive |
| modernization_program | modernization_program | 0.21 | 0.29 | 0.78 | 7 | 0.808 | not predictive |
| funding_event | - | 0.00 | 0.10 | 0.28 | 1 | 1.000 | hypothesis |

## Feature definitions

- `new_leader_champion_role` (class `new_leader_champion_role`): VP/Director/CXO in Engineering & Technology started inside the window
- `devex_platform_org` (class `devex_platform_org`): leader with Developer Experience / Platform Engineering / Productivity in headline present by conversion
- `applied_ai_team` (class `applied_ai_team`): leader with Applied AI / AI Engineering / AI CoE in headline present by conversion
- `headcount_acceleration`: total headcount grew more than 5% over the 180 days before conversion
- `hiring_freeze_or_cut` (class `efficiency_pressure`): total headcount fell more than 3% over the 180 days before conversion (proxy for efficiency pressure)
- `funding_event`: last fundraise date inside the window
- `ai_native_mandate` (class `ai_native_mandate`): employee LinkedIn post inside the window matching AI-first / coding agents / AI-native keywords
- `modernization_program` (class `modernization_program`): employee LinkedIn post inside the window matching COBOL / mainframe / modernization keywords

## Companies

| slug | customer | conversion proxy | id | features present | error |
|---|---|---|---|---|---|
| nubank | yes | 2025-06-01 | 673667 | new_leader_champion_role, devex_platform_org, applied_ai_team, headcount_acceleration |  |
| ctrl:phonepe.com | control | 2025-06-01 | 5729 | devex_platform_org, applied_ai_team, headcount_acceleration |  |
| itau | yes | 2025-09-01 | 1035913 | new_leader_champion_role, devex_platform_org, applied_ai_team, ai_native_mandate, modernization_program |  |
| ctrl:hdfc.bank.in | control | 2025-09-01 | 1914 | new_leader_champion_role, devex_platform_org, applied_ai_team, ai_native_mandate |  |
| mercedes | yes | 2026-04-27 | 719991 | new_leader_champion_role, devex_platform_org, applied_ai_team, ai_native_mandate, modernization_program |  |
| ctrl:gm.com | control | 2026-04-27 | 5722 | new_leader_champion_role, devex_platform_org, applied_ai_team, headcount_acceleration, ai_native_mandate, modernization_program |  |
| rvtech | yes | 2026-03-01 | 631519 | new_leader_champion_role, devex_platform_org, applied_ai_team, ai_native_mandate |  |
| ctrl:tatamotors.com | control | 2026-03-01 | 5038 | devex_platform_org, applied_ai_team, headcount_acceleration, ai_native_mandate, modernization_program |  |
| geaerospace | yes | 2026-02-01 | 1137033 | new_leader_champion_role, devex_platform_org, applied_ai_team, ai_native_mandate |  |
| ctrl:safran-group.com | control | 2026-02-01 | 923300 | new_leader_champion_role, devex_platform_org, ai_native_mandate |  |
| ramp | yes | 2025-05-01 | 689494 | applied_ai_team, headcount_acceleration |  |
| ctrl:iciciprulife.com | control | 2025-05-01 | 2043 | funding_event |  |
| bilt | yes | 2024-12-01 | 633062 | headcount_acceleration |  |
| ctrl:arihantcapital.com | control | 2024-12-01 | 339 | - |  |
| angellist | yes | 2025-08-01 | 631372 | - |  |
| ctrl:hike.in | control | 2025-08-01 | 5740 | applied_ai_team |  |
| ebanx | yes | 2026-07-22 | 6034174 | new_leader_champion_role, headcount_acceleration, ai_native_mandate |  |
| ctrl:axis.bank.in | control | 2026-07-22 | 492 | applied_ai_team, headcount_acceleration |  |
| ripple | yes | 2025-10-01 | 629266 | devex_platform_org, applied_ai_team, headcount_acceleration, ai_native_mandate |  |
| ctrl:infoedge.in | control | 2025-10-01 | 2196 | new_leader_champion_role, devex_platform_org, applied_ai_team, ai_native_mandate |  |
| fefundinfo | yes | 2026-01-01 | 6036739 | applied_ai_team, ai_native_mandate, modernization_program |  |
| ctrl:hdfc.com | control | 2026-01-01 | 1912 | - |  |
| comarch | yes | 2026-03-01 | 822049 | new_leader_champion_role, devex_platform_org, applied_ai_team, hiring_freeze_or_cut, ai_native_mandate |  |
| ctrl:airbnb.com | control | 2026-03-01 | 631480 | new_leader_champion_role, devex_platform_org, applied_ai_team, headcount_acceleration, ai_native_mandate, modernization_program |  |
| litera | yes | 2025-11-01 | 703956 | new_leader_champion_role, devex_platform_org, applied_ai_team, ai_native_mandate |  |
| ctrl:66degrees.com | control | 2025-11-01 | 1105720 | new_leader_champion_role, applied_ai_team, headcount_acceleration, modernization_program |  |
| evinova | yes | 2026-02-01 | 1930052 | new_leader_champion_role, devex_platform_org, applied_ai_team, headcount_acceleration, ai_native_mandate |  |
| ctrl:dlink.com | control | 2026-02-01 | 1097 | ai_native_mandate |  |
