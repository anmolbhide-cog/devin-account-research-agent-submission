# Deal patterns (combinations that precede a Devin purchase)

Generated 2026-10-10T16:57:43 | customers 64 (44 with a firm date) | controls 15 | window 180 days before the conversion proxy | ordered patterns allow 90 days between the two events | support >= 3 customers

Built offline from the dated, cited dossiers in `customers/` and `controls/` by `ara/signals/patterns.py`. Precision = P(customer | pattern) under the 1:1 industry-and-size matched design; recall = share of customers showing the pattern; lift and Fisher p as in HIERARCHY.md. `firm` repeats precision over customers whose conversion date is not approximate (logo-page dates).

## How to read the labels

- **strong pattern**: Fisher p < 0.05, precision >= 70%, at least 5 customers. Lead with it.
- **promising**: p < 0.20, precision >= 60%, at least 4 customers. Worth tracking; the gap could still be chance.
- **hypothesis**: everything else that at least 3 customers showed. A story, not evidence.

With 64 customers and 15 controls most combinations cannot reach p < 0.05; the table reports them anyway, with their uncertainty, rather than hiding them.

## Ranked patterns

Ranked by label (how sure we are), then precision, then recall. `paired` = customers with a matched control that show the pattern: precision, lift and p rest on those and on the controls; `customers` and recall count every customer. `firm` = precision over firm-dated paired customers (paired customers with / controls with).

| # | pattern | customers | paired | controls | precision | firm | recall | lift | Fisher p | median lead (days) | label |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Fast headcount growth, then ai-first post within 90 days | 9/64 | 3/15 | 0/15 | 100% | 100% (3/0) | 14% | 7.0 | 0.112 | 56 | promising |
| 2 | AI-first post, then new engineering leader within 90 days | 30/64 | 8/15 | 4/15 | 67% | 67% (8/4) | 47% | 1.889 | 0.132 | 85 | promising |
| 3 | New engineering leader, then technology in public messaging within 90 days | 12/64 | 2/15 | 0/15 | 100% | 100% (2/0) | 19% | 5.0 | 0.241 | 88 | hypothesis |
| 4 | Applied AI team + Technology in public messaging | 10/64 | 2/15 | 0/15 | 100% | 100% (2/0) | 16% | 5.0 | 0.241 | 96 | hypothesis |
| 5 | New engineering leader + Efficiency pressure | 8/64 | 2/15 | 0/15 | 100% | 100% (2/0) | 12% | 5.0 | 0.241 | 103 | hypothesis |
| 6 | AI-first post, then efficiency pressure within 90 days | 8/64 | 2/15 | 0/15 | 100% | 100% (2/0) | 12% | 5.0 | 0.241 | 67 | hypothesis |
| 7 | New security or risk leader + Technology in public messaging | 8/64 | 1/15 | 0/15 | 100% | 100% (1/0) | 12% | 3.0 | 0.500 | 82 | hypothesis |
| 8 | New security or risk leader + Efficiency pressure | 6/64 | 2/15 | 0/15 | 100% | 100% (2/0) | 9% | 5.0 | 0.241 | 35 | hypothesis |
| 9 | Applied AI team + Efficiency pressure | 6/64 | 1/15 | 0/15 | 100% | 100% (1/0) | 9% | 3.0 | 0.500 | 45 | hypothesis |
| 10 | New engineering leader + Fast headcount growth + Technology in public messaging | 5/64 | 1/15 | 0/15 | 100% | 100% (1/0) | 8% | 3.0 | 0.500 | 6 | hypothesis |
| 11 | Legacy modernization push + Efficiency pressure | 4/64 | 1/15 | 0/15 | 100% | 100% (1/0) | 6% | 3.0 | 0.500 | 39 | hypothesis |
| 12 | New CTO or CIO + Efficiency pressure | 4/64 | 1/15 | 0/15 | 100% | 100% (1/0) | 6% | 3.0 | 0.500 | 68 | hypothesis |
| 13 | New CTO or CIO, then technology in public messaging within 90 days | 4/64 | 1/15 | 0/15 | 100% | 100% (1/0) | 6% | 3.0 | 0.500 | 43 | hypothesis |
| 14 | New CTO or CIO + Headcount cut | 3/64 | 1/15 | 0/15 | 100% | 100% (1/0) | 5% | 3.0 | 0.500 | 30 | hypothesis |
| 15 | Legacy modernization push, then new security or risk leader within 90 days | 3/64 | 1/15 | 0/15 | 100% | 100% (1/0) | 5% | 3.0 | 0.500 | 92 | hypothesis |
| 16 | Fast headcount growth + Technology in public messaging | 8/64 | 3/15 | 1/15 | 75% | 75% (3/1) | 12% | 2.333 | 0.299 | 6 | hypothesis |
| 17 | AI-first post, then applied ai team within 90 days | 14/64 | 4/15 | 2/15 | 67% | 67% (4/2) | 22% | 1.8 | 0.326 | 87 | hypothesis |
| 18 | New engineering leader + Technology in public messaging | 13/64 | 2/15 | 1/15 | 67% | 67% (2/1) | 20% | 1.667 | 0.500 | 104 | hypothesis |
| 19 | AI-first post, then technology in public messaging within 90 days | 12/64 | 2/15 | 1/15 | 67% | 67% (2/1) | 19% | 1.667 | 0.500 | 38 | hypothesis |
| 20 | Applied AI team, then fast headcount growth within 90 days | 10/64 | 4/15 | 2/15 | 67% | 67% (4/2) | 16% | 1.8 | 0.326 | 6 | hypothesis |
| 21 | AI-first post + Efficiency pressure | 9/64 | 2/15 | 1/15 | 67% | 67% (2/1) | 14% | 1.667 | 0.500 | 86 | hypothesis |
| 22 | Fast headcount growth, then applied ai team within 90 days | 7/64 | 2/15 | 1/15 | 67% | 67% (2/1) | 11% | 1.667 | 0.500 | 14 | hypothesis |
| 23 | AI-first post + Large, mixed code estate | 3/64 | 2/15 | 1/15 | 67% | 67% (2/1) | 5% | 1.667 | 0.500 | 94 | hypothesis |
| 24 | Efficiency pressure + Fast headcount growth | 3/64 | 2/15 | 1/15 | 67% | 67% (2/1) | 5% | 1.667 | 0.500 | 92 | hypothesis |
| 25 | New CTO or CIO, then ai-first post within 90 days | 16/64 | 5/15 | 3/15 | 62% | 62% (5/3) | 25% | 1.571 | 0.341 | 79 | hypothesis |
| 26 | AI-first post, then new cto or cio within 90 days | 12/64 | 5/15 | 3/15 | 62% | 62% (5/3) | 19% | 1.571 | 0.341 | 85 | hypothesis |
| 27 | New engineering leader + New CTO or CIO | 20/64 | 6/15 | 4/15 | 60% | 60% (6/4) | 31% | 1.444 | 0.350 | 118 | hypothesis |
| 28 | New CTO or CIO + AI-first post | 18/64 | 6/15 | 4/15 | 60% | 60% (6/4) | 28% | 1.444 | 0.350 | 87 | hypothesis |
| 29 | AI-first post, then new security or risk leader within 90 days | 17/64 | 3/15 | 2/15 | 60% | 60% (3/2) | 27% | 1.4 | 0.500 | 61 | hypothesis |
| 30 | New engineering leader, then ai-first post within 90 days | 35/64 | 8/15 | 6/15 | 57% | 57% (8/6) | 55% | 1.308 | 0.358 | 105 | hypothesis |
| 31 | New engineering leader + New security or risk leader + Fast headcount growth | 14/64 | 4/15 | 3/15 | 57% | 57% (4/3) | 22% | 1.286 | 0.500 | 4 | hypothesis |
| 32 | New engineering leader + AI-first post | 36/64 | 9/15 | 7/15 | 56% | 56% (9/7) | 56% | 1.267 | 0.358 | 110 | hypothesis |
| 33 | New security or risk leader + Fast headcount growth | 15/64 | 5/15 | 4/15 | 56% | 56% (5/4) | 23% | 1.222 | 0.500 | 2 | hypothesis |
| 34 | Applied AI team + Fast headcount growth | 14/64 | 5/15 | 4/15 | 56% | 56% (5/4) | 22% | 1.222 | 0.500 | 6 | hypothesis |
| 35 | New engineering leader + Applied AI team | 26/64 | 6/15 | 5/15 | 55% | 55% (6/5) | 41% | 1.182 | 0.500 | 134 | hypothesis |
| 36 | New engineering leader, then fast headcount growth within 90 days | 20/64 | 6/15 | 5/15 | 55% | 55% (6/5) | 31% | 1.182 | 0.500 | 6 | hypothesis |
| 37 | New engineering leader + Fast headcount growth | 24/64 | 6/15 | 6/15 | 50% | 50% (6/6) | 38% | 1.0 | 0.645 | 12 | hypothesis |
| 38 | Applied AI team + AI-first post | 22/64 | 5/15 | 5/15 | 50% | 50% (5/5) | 34% | 1.0 | 0.650 | 111 | hypothesis |
| 39 | New engineering leader + New security or risk leader | 22/64 | 4/15 | 4/15 | 50% | 50% (4/4) | 34% | 1.0 | 0.659 | 89 | hypothesis |
| 40 | AI-first post + Technology in public messaging | 15/64 | 2/15 | 2/15 | 50% | 50% (2/2) | 23% | 1.0 | 0.701 | 72 | hypothesis |

## The strongest patterns, with the dated events

### 1. Fast headcount growth, then ai-first post within 90 days

Total or engineering headcount grew more than 8% over the window, and within 90 days employees or the company posted about going AI-first, AI-native or using coding agents.

9 of 64 customers (3 of the 15 with a matched control) and 0 of 15 controls; precision 100%, recall 14%, Fisher p 0.112; label **promising**. Customers: ahead, evinova, exa, fefundinfo, hippo, mizuho, openrouter, rohlik, rvtech.

- **AHEAD** (conversion 2026-04-01; pattern complete 143 days before)
  - 2025-11-01 Fast headcount growth: Information Technology headcount 811 -> 938 (+15.7%) (headcount)
  - 2025-11-09 AI-first post: employee post by David Dowsett (Senior Vice President, AI & Agentic Engineering) [posts](https://www.linkedin.com/posts/david-dowsett_ai-digitaltransformation-leadership-activity-7383637589620342784-BeoA)
- **RV Tech (Rivian and VW Group Technologies)** (conversion 2026-03-01; pattern complete 117 days before)
  - 2025-11-01 Fast headcount growth: Information Technology headcount 956 -> 1037 (+8.5%) (headcount)
  - 2025-11-04 AI-first post: 8-K mentions "artificial intelligence" "software development" [filings](https://www.sec.gov/Archives/edgar/data/1874178/000187417825000051/ex-991pressrelease3q25earn.htm)
- **Hippo** (conversion 2026-03-01; pattern complete 109 days before)
  - 2025-11-01 Fast headcount growth: Information Technology headcount 29 -> 37 (+27.6%) (headcount)
  - 2025-11-12 AI-first post: company page post by Hippo Insurance () [posts](https://www.linkedin.com/posts/hippo-insurance_heres-how-insurers-are-using-gen-ai-really-activity-7389417356839796736-SbUP)
- **Mizuho Securities** (conversion 2026-01-27; pattern complete 56 days before)
  - 2025-11-01 Fast headcount growth: Engineering headcount 409 -> 456 (+11.5%) (headcount)
  - 2025-12-02 AI-first post: company page post by Mizuho () [posts](https://www.linkedin.com/posts/mizuho_gregg-moskowitz-mizuho-senior-enterprise-activity-7392198828579475457-JIj3)

### 2. AI-first post, then new engineering leader within 90 days

Employees or the company posted about going ai-first, ai-native or using coding agents, and within 90 days a new VP, Director or C-level engineering leader started.

30 of 64 customers (8 of the 15 with a matched control) and 4 of 15 controls; precision 67%, recall 47%, Fisher p 0.132; label **promising**. Customers: ahead, airbyte, att, cisco, cloudflare, cognizant, comarch, dell, ebanx, elevance, endava, exa, fiserv, fox, geaerospace, goldman, hippo, ifood, itau, litera, lowes, mercedes, mizuho, nvidia, ocbcbank, openrouter, rvtech, santander, servicenow, wpp.

- **GE Aerospace** (conversion 2026-02-01; pattern complete 153 days before)
  - 2025-08-07 AI-first post: company page post by GE Aerospace () [posts](https://www.linkedin.com/posts/geaerospace_artificialintelligence-ai-geaerospaceinindia-ugcPost-7244188116759011328-xHYs)
  - 2025-09-01 New engineering leader: Shyamala Grover: Senior Director, Technical Product Management - Direct Sourcing, Supplier Experience and Analytics [hires](https://www.linkedin.com/in/shyamala-grover)
- **RV Tech (Rivian and VW Group Technologies)** (conversion 2026-03-01; pattern complete 151 days before)
  - 2025-09-16 AI-first post: employee post by Radhika Ravindra (Business Analyst) [posts](https://www.linkedin.com/posts/radhika-ravindra_ai-hackathons-hackathon-activity-7367349473951301632-B_Me)
  - 2025-10-01 New engineering leader: Khaled Bahei-eldin: Director, Charging & Energy Engineering [hires](https://www.linkedin.com/in/khaled-bahei-eldin-30601447)
- **Cognizant** (conversion 2026-01-28; pattern complete 149 days before)
  - 2025-08-02 AI-first post: employee post by Deepasha Shukla (Programmer Analyst) [posts](https://www.linkedin.com/posts/deepashashukla_opensource-oscode-github-activity-7312190382275010561-2wQD)
  - 2025-09-01 New engineering leader: Yann Le Gouic: Chief Technology Officer - IOA [hires](https://www.linkedin.com/in/yannlegouic)
- **Mizuho Securities** (conversion 2026-01-27; pattern complete 148 days before)
  - 2025-07-31 AI-first post: employee post by Smita Sonawane (VP - Global Transaction Banking and Payments) [posts](https://www.linkedin.com/posts/smita-sonawane_im-happy-to-share-that-ive-obtained-a-new-activity-7224355923643760640-_C2J)
  - 2025-09-01 New engineering leader: David A.: Vice President of AI, Analytics and Automation Support [hires](https://www.linkedin.com/in/davidaufox)

### 3. New engineering leader, then technology in public messaging within 90 days

A new vp, director or c-level engineering leader started, and within 90 days earnings calls, filings or news put technology and productivity up front.

12 of 64 customers (2 of the 15 with a matched control) and 0 of 15 controls; precision 100%, recall 19%, Fisher p 0.241; label **hypothesis**. Customers: cisco, dell, elevance, fiserv, hertz, ifood, lowes, mercedes, nubank, nvidia, ocbcbank, openrouter.

- **OCBC Bank** (conversion 2026-04-29; pattern complete 174 days before)
  - 2025-11-01 New engineering leader: Yanhui Chen: Executive Director, AI Engineering [hires](https://www.linkedin.com/in/yanhui-chen-1110a717)
  - 2025-11-06 Technology in public messaging: OCBC engineers the bank of the future with AI and quantum [news](https://www.theedgesingapore.com/sff/singapore-fintech-festival-2025/ocbc-engineers-bank-future-ai-and-quantum)
- **Fiserv** (conversion 2026-05-28; pattern complete 140 days before)
  - 2026-01-01 New engineering leader: Michael Wynston: Senior Director / Cloud Network Engineering, Operations & Architecture [hires](https://www.linkedin.com/in/michaelwynston)
  - 2026-01-08 Technology in public messaging: Fiserv Collaborates with Microsoft to Accelerate AI-Driven Innovation - Fiserv, Inc. [news](https://investors.fiserv.com/news-releases/news-release-details/fiserv-collaborates-microsoft-accelerate-ai-driven-innovation)
- **Nubank** (conversion 2025-06-01; pattern complete 104 days before)
  - 2025-02-01 New engineering leader: Bruno Simioni: Senior Director of Engineering [hires](https://www.linkedin.com/in/brunosimioni)
  - 2025-02-17 Technology in public messaging: Enhancing engineering workflows with AI: a real-world experience - Building Nubank [news](https://building.nubank.com/enhancing-engineering-workflows-with-ai-a-real-world-experience)
- **Mercedes-Benz** (conversion 2026-04-27; pattern complete 4 days before)
  - 2026-04-01 New engineering leader: Eva Greiner: Chief Engineer [hires](https://www.linkedin.com/in/eva-greiner-3716b6291)
  - 2026-04-23 Technology in public messaging: Mercedes-Benz taps Liquid AI for on-device in-car AI / Automotive World [news](https://www.automotiveworld.com/news/mercedes-benz-taps-liquid-ai-for-on-device-in-car-ai)

### 4. Applied AI team + Technology in public messaging

All of these inside the same six months: a leader runs an applied AI, AI engineering or AI center of excellence team; earnings calls, filings or news put technology and productivity up front.

10 of 64 customers (2 of the 15 with a matched control) and 0 of 15 controls; precision 100%, recall 16%, Fisher p 0.241; label **hypothesis**. Customers: bilt, cisco, dell, elevance, fiserv, hertz, lowes, nubank, nvidia, ocbcbank.

- **OCBC Bank** (conversion 2026-04-29; pattern complete 174 days before)
  - 2025-11-01 Applied AI team: Yanhui Chen: Executive Director, AI Engineering [hires](https://www.linkedin.com/in/yanhui-chen-1110a717)
  - 2025-11-06 Technology in public messaging: OCBC engineers the bank of the future with AI and quantum [news](https://www.theedgesingapore.com/sff/singapore-fintech-festival-2025/ocbc-engineers-bank-future-ai-and-quantum)
- **Fiserv** (conversion 2026-05-28; pattern complete 140 days before)
  - 2026-01-01 Applied AI team: Ambrish Verma: Senior Vice President, Head of AI and Data Products [hires](https://www.linkedin.com/in/ambrishverma)
  - 2026-01-08 Technology in public messaging: Fiserv Collaborates with Microsoft to Accelerate AI-Driven Innovation - Fiserv, Inc. [news](https://investors.fiserv.com/news-releases/news-release-details/fiserv-collaborates-microsoft-accelerate-ai-driven-innovation)
- **Nubank** (conversion 2025-06-01; pattern complete 61 days before)
  - 2025-04-01 Applied AI team: Aman Gupta: Principal Machine Learning Scientist (Director-level) [hires](https://www.linkedin.com/in/aman-gupta1)
  - 2025-02-17 Technology in public messaging: Enhancing engineering workflows with AI: a real-world experience - Building Nubank [news](https://building.nubank.com/enhancing-engineering-workflows-with-ai-a-real-world-experience)
- **Bilt** (conversion 2024-12-01; pattern complete 6 days before)
  - 2024-11-25 Applied AI team: Job post: AI Platform Engineer [jobs](https://www.linkedin.com/jobs/view/4082686091)
  - 2024-08-02 Technology in public messaging: employee post by Miles Love (Director of Technical Recruiting) [posts](https://www.linkedin.com/posts/miles-love-75987418a_mondo-unveils-industry-defining-trends-and-activity-7150880405024305155-xPQ8)

### 5. New engineering leader + Efficiency pressure

All of these inside the same six months: a new VP, Director or C-level engineering leader started; news, posts or filings talk about layoffs, hiring freezes or cost discipline.

8 of 64 customers (2 of the 15 with a matched control) and 0 of 15 controls; precision 100%, recall 12%, Fisher p 0.241; label **hypothesis**. Customers: cisco, fiserv, geaerospace, lowes, nvidia, ocbcbank, rvtech, wayfair.

- **GE Aerospace** (conversion 2026-02-01; pattern complete 136 days before)
  - 2025-09-01 New engineering leader: Shyamala Grover: Senior Director, Technical Product Management - Direct Sourcing, Supplier Experience and Analytics [hires](https://www.linkedin.com/in/shyamala-grover)
  - 2025-09-18 Efficiency pressure: Ge Aerospace Layoffs Impact Industry Growth and Job Markets [news](https://www.cgaa.org/article/ge-aerospace-layoffs)
- **RV Tech (Rivian and VW Group Technologies)** (conversion 2026-03-01; pattern complete 117 days before)
  - 2025-10-01 New engineering leader: Khaled Bahei-eldin: Director, Charging & Energy Engineering [hires](https://www.linkedin.com/in/khaled-bahei-eldin-30601447)
  - 2025-11-04 Efficiency pressure: 10-Q mentions "reduction in force" [filings](https://www.sec.gov/Archives/edgar/data/1874178/000187417825000052/rivn-20250930.htm)
- **Fiserv** (conversion 2026-05-28; pattern complete 32 days before)
  - 2026-01-01 New engineering leader: Michael Wynston: Senior Director / Cloud Network Engineering, Operations & Architecture [hires](https://www.linkedin.com/in/michaelwynston)
  - 2026-04-26 Efficiency pressure: Fiserv Solutions Layoffs 2026 / Layoff Today [news](https://layoff.today/company/fiserv-solutions)
- **OCBC Bank** (conversion 2026-04-29; pattern complete 6 days before)
  - 2025-11-01 New engineering leader: Yanhui Chen: Executive Director, AI Engineering [hires](https://www.linkedin.com/in/yanhui-chen-1110a717)
  - 2026-04-23 Efficiency pressure: DBS, OCBC, UOB shed nearly 3,000 jobs in 2025 amid restructuring, productivity push - The Business Times [news](https://www.businesstimes.com.sg/companies-markets/dbs-ocbc-uob-shed-nearly-3000-jobs-2025-amid-restructuring-productivity-push)

### 6. AI-first post, then efficiency pressure within 90 days

Employees or the company posted about going ai-first, ai-native or using coding agents, and within 90 days news, posts or filings talk about layoffs, hiring freezes or cost discipline.

8 of 64 customers (2 of the 15 with a matched control) and 0 of 15 controls; precision 100%, recall 12%, Fisher p 0.241; label **hypothesis**. Customers: cisco, fiserv, geaerospace, lowes, natura, ocbcbank, rvtech, wayfair.

- **GE Aerospace** (conversion 2026-02-01; pattern complete 136 days before)
  - 2025-08-07 AI-first post: company page post by GE Aerospace () [posts](https://www.linkedin.com/posts/geaerospace_artificialintelligence-ai-geaerospaceinindia-ugcPost-7244188116759011328-xHYs)
  - 2025-09-18 Efficiency pressure: Ge Aerospace Layoffs Impact Industry Growth and Job Markets [news](https://www.cgaa.org/article/ge-aerospace-layoffs)
- **RV Tech (Rivian and VW Group Technologies)** (conversion 2026-03-01; pattern complete 117 days before)
  - 2025-09-16 AI-first post: employee post by Radhika Ravindra (Business Analyst) [posts](https://www.linkedin.com/posts/radhika-ravindra_ai-hackathons-hackathon-activity-7367349473951301632-B_Me)
  - 2025-11-04 Efficiency pressure: 10-Q mentions "reduction in force" [filings](https://www.sec.gov/Archives/edgar/data/1874178/000187417825000052/rivn-20250930.htm)
- **Fiserv** (conversion 2026-05-28; pattern complete 32 days before)
  - 2026-02-19 AI-first post: 10-K mentions "artificial intelligence" "software development" [filings](https://www.sec.gov/Archives/edgar/data/798354/000079835426000009/fi-20251231.htm)
  - 2026-04-26 Efficiency pressure: Fiserv Solutions Layoffs 2026 / Layoff Today [news](https://layoff.today/company/fiserv-solutions)
- **Natura** (conversion 2026-09-22; pattern complete 21 days before)
  - 2026-07-12 AI-first post: employee post by Alexandre Lima (Digital Product Lead) [posts](https://www.linkedin.com/posts/alexandrelimaa_forumecommercebrasil-ecommerce-ia-activity-7480214045539749888-tIq3)
  - 2026-09-01 Efficiency pressure: Natura announces change in leadership as part of restructuring [news](https://valorinternational.globo.com/business/news/2026/09/01/natura-announces-change-in-leadership-as-part-of-restructuring.ghtml)

### 7. New security or risk leader + Technology in public messaging

All of these inside the same six months: a new CISO, security, risk or governance leader started; earnings calls, filings or news put technology and productivity up front.

8 of 64 customers (1 of the 15 with a matched control) and 0 of 15 controls; precision 100%, recall 12%, Fisher p 0.500; label **hypothesis**. Customers: cisco, dell, elevance, fiserv, hertz, lowes, nubank, nvidia.

- **Fiserv** (conversion 2026-05-28; pattern complete 140 days before)
  - 2025-12-01 New security or risk leader: Vandana D.: Director, Cyber Network Security [hires](https://www.linkedin.com/in/vandana-dhillon)
  - 2026-01-08 Technology in public messaging: Fiserv Collaborates with Microsoft to Accelerate AI-Driven Innovation - Fiserv, Inc. [news](https://investors.fiserv.com/news-releases/news-release-details/fiserv-collaborates-microsoft-accelerate-ai-driven-innovation)
- **Nubank** (conversion 2025-06-01; pattern complete 104 days before)
  - 2025-01-01 New security or risk leader: Caio Banti: Chief Risk Officer, International [hires](https://www.linkedin.com/in/caio-banti-b004538)
  - 2025-02-17 Technology in public messaging: Enhancing engineering workflows with AI: a real-world experience - Building Nubank [news](https://building.nubank.com/enhancing-engineering-workflows-with-ai-a-real-world-experience)
- **Hertz** (conversion 2026-06-01, approximate; pattern complete 138 days before)
  - 2026-01-01 New security or risk leader: Jessica De Bella: Vice President, Chief Counsel - Mobility & Privacy [hires](https://www.linkedin.com/in/jessicadebella)
  - 2026-01-14 Technology in public messaging: Hertz drives process automation & AI innovation [news](https://www.processexcellencenetwork.com/automation/news/hertz-drives-process-automation-ai-innovation-with-microsoft-power-platform)
- **Elevance Health** (conversion 2026-06-01, approximate; pattern complete 92 days before)
  - 2026-03-01 New security or risk leader: Jerome Pickett: VP, Chief Security & Real Estate Officer [hires](https://www.linkedin.com/in/jerome-pickett)
  - 2025-12-10 Technology in public messaging: 8-K mentions "technology investments" [filings](https://www.sec.gov/Archives/edgar/data/1156039/000115603925000142/final_aschulmanxpressrelea.htm)

### 8. New security or risk leader + Efficiency pressure

All of these inside the same six months: a new CISO, security, risk or governance leader started; news, posts or filings talk about layoffs, hiring freezes or cost discipline.

6 of 64 customers (2 of the 15 with a matched control) and 0 of 15 controls; precision 100%, recall 9%, Fisher p 0.241; label **hypothesis**. Customers: cisco, fiserv, geaerospace, lowes, nvidia, rvtech.

- **RV Tech (Rivian and VW Group Technologies)** (conversion 2026-03-01; pattern complete 59 days before)
  - 2026-01-01 New security or risk leader: Felipe Freitas: Director of Procurement - Raw Materials, Chassis and Structures [hires](https://www.linkedin.com/in/freitas-felipe)
  - 2025-11-04 Efficiency pressure: 10-Q mentions "reduction in force" [filings](https://www.sec.gov/Archives/edgar/data/1874178/000187417825000052/rivn-20250930.htm)
- **Fiserv** (conversion 2026-05-28; pattern complete 32 days before)
  - 2025-12-01 New security or risk leader: Vandana D.: Director, Cyber Network Security [hires](https://www.linkedin.com/in/vandana-dhillon)
  - 2026-04-26 Efficiency pressure: Fiserv Solutions Layoffs 2026 / Layoff Today [news](https://layoff.today/company/fiserv-solutions)
- **GE Aerospace** (conversion 2026-02-01; pattern complete 0 days before)
  - 2026-02-01 New security or risk leader: Jennifer Rayman: CFO, Indirect Procurement [hires](https://www.linkedin.com/in/jenniferrayman)
  - 2025-09-18 Efficiency pressure: Ge Aerospace Layoffs Impact Industry Growth and Job Markets [news](https://www.cgaa.org/article/ge-aerospace-layoffs)
- **Lowe's** (conversion 2026-06-01, approximate; pattern complete 92 days before)
  - 2026-03-01 New security or risk leader: Erika Lopez-Tello: Corporate Board Liaison / Executive Support to SVP, Corporate Governance & Chief Compliance Officer [hires](https://www.linkedin.com/in/elopeztello)
  - 2026-02-13 Efficiency pressure: Lowe's cuts 600 corporate jobs in restructuring - Charlotte Business Journal [news](https://www.bizjournals.com/charlotte/news/2026/02/13/lowes-layoffs-jobs-technology-retail.html)

## Single signals (baseline)

| feature | customers | controls | precision | recall | lift | Fisher p | median lead (days) |
|---|---|---|---|---|---|---|---|
| Technology in public messaging (`earnings_tech_forward`) | 18/64 | 2/15 | 67% | 28% | 1.8 | 0.326 | 81 |
| Efficiency pressure (`efficiency_pressure`) | 9/64 | 1/15 | 67% | 14% | 1.667 | 0.500 | 102 |
| Large, mixed code estate (`repo_estate_multi_scm`) | 3/64 | 1/15 | 67% | 5% | 1.667 | 0.500 | 94 |
| Testing and quality push (`test_quality_push`) | 2/64 | 1/15 | 67% | 3% | 1.667 | 0.500 | 150 |
| New CTO or CIO (`new_cto_cio`) | 20/64 | 4/15 | 60% | 31% | 1.444 | 0.350 | 118 |
| Applied AI team (`applied_ai_team`) | 27/64 | 5/15 | 58% | 42% | 1.364 | 0.355 | 121 |
| New engineering leader (`new_leader_champion_role`) | 42/64 | 8/15 | 56% | 66% | 1.235 | 0.355 | 149 |
| New security or risk leader (`new_blocker_role`) | 23/64 | 5/15 | 50% | 36% | 1.0 | 0.650 | 92 |
| On-call and maintenance load (`oncall_toil`) | 6/64 | 2/15 | 50% | 9% | 1.0 | 0.701 | 100 |
| Data platform migration (`data_platform_migration`) | 4/64 | 2/15 | 50% | 6% | 1.0 | 0.701 | 131 |
| Security remediation backlog (`security_backlog`) | 1/64 | 1/15 | 50% | 2% | 1.0 | 0.759 | 107 |
| AI-first post (`ai_native_mandate`) | 50/64 | 12/15 | 48% | 78% | 0.92 | 0.805 | 121 |
| Fast headcount growth (`headcount_growth`) | 38/64 | 11/15 | 48% | 59% | 0.913 | 0.786 | 6 |
| Headcount cut (`headcount_cut`) | 5/64 | 2/15 | 33% | 8% | 0.6 | 0.888 | 30 |
| Legacy modernization push (`modernization_program`) | 6/64 | 3/15 | 25% | 9% | 0.429 | 0.950 | 111 |
| Platform or developer experience team (`devex_platform_org`) | 11/64 | 1/15 | 0% | 17% | 0.333 | 1.000 | 106 |
| New funding (`funding_event`) | 7/64 | 1/15 | 0% | 11% | 0.333 | 1.000 | 45 |
| Outsourced engineering spend (`outsourcing_spend`) | 4/64 | 0/15 | 0% | 6% | 1.0 | 1.000 | 73 |
| AI coding tools in job posts (`ai_tooling_in_jobs`) | 1/64 | 1/15 | 0% | 2% | 0.333 | 1.000 | 140 |
| Regulatory code change (`regulatory_code_change`) | 0/64 | 0/15 | 0% | 0% | 1.0 | 1.000 | n/a |
| Version upgrade wave (`version_upgrade_wave`) | 0/64 | 0/15 | 0% | 0% | 1.0 | 1.000 | n/a |

## Caveats

- Conversion dates are proxies (case-study or announcement dates), so a lead time of 30 days may be 6 months of real sales cycle.
- Customers were found through public case studies and announcements; companies that buy quietly are missing, which biases toward firms that talk about AI.
- Post-derived features are capped at 3 most-reacted posts per actor type, because the first dossier batch fetched 12 quote posts and later ones 6.
- Controls share the customer's Crustdata industry and employee range at the same date, but not its geography or ownership.
- Only 15 customers have a matched control (credit budget), so precision, lift and p rest on 15 pairs; the other customers add recall and examples, not evidence against lookalikes. Build more controls with `ara signals controls` to tighten this.
- Features are the dossier builders' keyword classifications. An 'AI-first post' can be a job post or an employee's hackathon post, not only a CTO mandate; a headcount change needs at least 20 people at the start to count. Read the examples, not just the numbers.
- 87 patterns were tested; with that many comparisons a p of 0.05 will appear by chance about 4 times.

## Universe

| slug | customer | conversion | firm date | paired with | industry | features in window |
|---|---|---|---|---|---|---|
| ahead | yes | 2026-04-01 | yes | - | IT Services and IT Consulting | ai_native_mandate, applied_ai_team, devex_platform_org, headcount_growth, new_blocker_role, new_cto_cio, new_leader_champion_role |
| airbyte | yes | 2025-12-01 | yes | - | Software Development | ai_native_mandate, headcount_cut, new_cto_cio, new_leader_champion_role, oncall_toil |
| angellist | yes | 2025-08-01 | yes | - | Technology, Information and Internet | oncall_toil |
| att | yes | 2026-06-01 | no | - | Telecommunications | ai_native_mandate, applied_ai_team, headcount_growth, new_blocker_role, new_leader_champion_role |
| b3 | yes | 2026-09-22 | no | - | Financial Services | ai_native_mandate, headcount_growth, new_leader_champion_role |
| belluna | yes | 2025-10-01 | yes | - | Retail | headcount_growth |
| bilt | yes | 2024-12-01 | yes | - | Financial Services | applied_ai_team, data_platform_migration, earnings_tech_forward, headcount_growth, oncall_toil, security_backlog |
| cisco | yes | 2026-06-01 | no | - | Software Development | ai_native_mandate, applied_ai_team, devex_platform_org, earnings_tech_forward, efficiency_pressure, new_blocker_role, new_cto_cio, new_leader_champion_role |
| citation | yes | 2026-01-01 | yes | - | Legal Services | headcount_cut |
| citi | yes | 2025-07-27 | yes | - | Financial Services | ai_native_mandate, applied_ai_team, new_cto_cio, new_leader_champion_role |
| cloudflare | yes | 2026-02-25 | yes | - | Computer and Network Security | ai_native_mandate, devex_platform_org, headcount_growth, new_blocker_role, new_leader_champion_role |
| cognizant | yes | 2026-01-28 | yes | - | IT Services and IT Consulting | ai_native_mandate, applied_ai_team, devex_platform_org, headcount_growth, new_blocker_role, new_cto_cio, new_leader_champion_role, outsourcing_spend |
| comarch | yes | 2026-03-01 | yes | - | Software Development | ai_native_mandate, headcount_cut, new_cto_cio, new_leader_champion_role |
| crosby | yes | 2026-01-01 | yes | - | Software Development | ai_native_mandate, ai_tooling_in_jobs |
| crossmint | yes | 2025-01-14 | yes | - | Software Development | ai_native_mandate, headcount_growth |
| curaihealth | yes | 2026-01-31 | no | - | Hospitals and Health Care | ai_native_mandate, headcount_cut |
| dell | yes | 2026-05-27 | no | - | Computer Hardware Manufacturing | ai_native_mandate, applied_ai_team, earnings_tech_forward, new_blocker_role, new_cto_cio, new_leader_champion_role |
| dena | yes | 2025-07-01 | yes | - | Software Development | applied_ai_team, headcount_growth, new_leader_champion_role |
| ebanx | yes | 2026-07-22 | yes | - | Financial Services | ai_native_mandate, headcount_growth, new_blocker_role, new_cto_cio, new_leader_champion_role |
| eightsleep | yes | 2025-09-01 | yes | - | Consumer Electronics | headcount_growth |
| elevance | yes | 2026-06-01 | no | - | Hospitals and Health Care | ai_native_mandate, applied_ai_team, earnings_tech_forward, modernization_program, new_blocker_role, new_leader_champion_role |
| endava | yes | 2025-11-15 | yes | - | IT Services and IT Consulting | ai_native_mandate, applied_ai_team, devex_platform_org, headcount_growth, new_cto_cio, new_leader_champion_role |
| evinova | yes | 2026-02-01 | yes | - | Software Development | ai_native_mandate, applied_ai_team, headcount_growth, new_leader_champion_role |
| exa | yes | 2026-05-27 | no | - | Software Development | ai_native_mandate, earnings_tech_forward, funding_event, headcount_growth, new_leader_champion_role |
| fefundinfo | yes | 2026-01-01 | yes | - | Financial Services | ai_native_mandate, earnings_tech_forward, headcount_growth, repo_estate_multi_scm, test_quality_push |
| finch | yes | 2025-10-01 | yes | - | Software Development | ai_native_mandate, funding_event |
| fiserv | yes | 2026-05-28 | yes | - | IT Services and IT Consulting | ai_native_mandate, applied_ai_team, devex_platform_org, earnings_tech_forward, efficiency_pressure, modernization_program, new_blocker_role, new_cto_cio, new_leader_champion_role |
| fox | yes | 2026-06-01 | no | - | Broadcast Media Production and Distribution | ai_native_mandate, applied_ai_team, new_blocker_role, new_cto_cio, new_leader_champion_role |
| geaerospace | yes | 2026-02-01 | yes | - | Aviation and Aerospace Component Manufacturing | ai_native_mandate, efficiency_pressure, headcount_growth, modernization_program, new_blocker_role, new_cto_cio, new_leader_champion_role |
| goldman | yes | 2025-07-11 | yes | - | Financial Services | ai_native_mandate, headcount_growth, new_blocker_role, new_cto_cio, new_leader_champion_role |
| gumroad | yes | 2024-12-01 | yes | - | Consumer Services | ai_native_mandate, headcount_growth |
| hertz | yes | 2026-06-01 | no | - | Travel Arrangements | ai_native_mandate, applied_ai_team, earnings_tech_forward, new_blocker_role, new_leader_champion_role |
| hippo | yes | 2026-03-01 | yes | - | Insurance | ai_native_mandate, headcount_growth, new_leader_champion_role |
| ifood | yes | 2026-09-22 | no | - | Software Development | ai_native_mandate, earnings_tech_forward, headcount_growth, new_leader_champion_role |
| infosys | yes | 2025-07-07 | yes | - | IT Services and IT Consulting | headcount_growth, new_blocker_role, new_leader_champion_role |
| itau | yes | 2025-09-01 | yes | - | Banking | ai_native_mandate, applied_ai_team, new_cto_cio, new_leader_champion_role |
| linktree | yes | 2025-02-13 | yes | - | Software Development | headcount_growth |
| litera | yes | 2025-11-01 | yes | - | Artificial Intelligence | ai_native_mandate, applied_ai_team, headcount_growth, new_leader_champion_role, test_quality_push |
| lowes | yes | 2026-06-01 | no | - | Retail | ai_native_mandate, applied_ai_team, devex_platform_org, earnings_tech_forward, efficiency_pressure, modernization_program, new_blocker_role, new_leader_champion_role |
| lumos | yes | 2026-01-31 | no | - | Software Development | ai_native_mandate, headcount_growth, oncall_toil, repo_estate_multi_scm |
| mercadolibre | yes | 2025-09-08 | yes | - | Internet Publishing | ai_native_mandate, data_platform_migration, headcount_growth, new_leader_champion_role, oncall_toil |
| mercedes | yes | 2026-04-27 | yes | - | Motor Vehicle Manufacturing | ai_native_mandate, earnings_tech_forward, new_cto_cio, new_leader_champion_role, repo_estate_multi_scm |
| mizuho | yes | 2026-01-27 | yes | - | Financial Services | ai_native_mandate, applied_ai_team, devex_platform_org, headcount_growth, new_blocker_role, new_leader_champion_role |
| modal | yes | 2025-11-15 | yes | - | Software Development | ai_native_mandate, headcount_growth |
| mongodb | yes | 2026-06-01 | no | - | Software Development | applied_ai_team, new_blocker_role, new_leader_champion_role, outsourcing_spend |
| natura | yes | 2026-09-22 | yes | - | Personal Care Product Manufacturing | ai_native_mandate, earnings_tech_forward, efficiency_pressure, funding_event |
| nubank | yes | 2025-06-01 | yes | - | Financial Services | applied_ai_team, data_platform_migration, earnings_tech_forward, headcount_growth, new_blocker_role, new_leader_champion_role |
| nvidia | yes | 2026-09-08 | no | - | Computer Hardware Manufacturing | ai_native_mandate, applied_ai_team, devex_platform_org, earnings_tech_forward, efficiency_pressure, funding_event, headcount_growth, new_blocker_role, new_cto_cio, new_leader_champion_role |
| ocbcbank | yes | 2026-04-29 | yes | - | Banking | ai_native_mandate, applied_ai_team, devex_platform_org, earnings_tech_forward, efficiency_pressure, new_leader_champion_role |
| odyssey | yes | 2026-09-23 | yes | - | Transportation, Logistics, Supply Chain and Storage | ai_native_mandate, data_platform_migration |
| openrouter | yes | 2026-05-27 | no | - | Software Development | ai_native_mandate, earnings_tech_forward, funding_event, headcount_growth, new_leader_champion_role, oncall_toil |
| opensea | yes | 2026-01-31 | no | - | Software Development | ai_native_mandate, headcount_growth |
| palantir | yes | 2026-06-01 | no | - | Software Development | ai_native_mandate, earnings_tech_forward, headcount_growth, outsourcing_spend |
| pia | yes | 2025-03-01 | yes | - | Entertainment Providers | earnings_tech_forward |
| ramp | yes | 2025-05-01 | yes | - | Financial Services | headcount_growth |
| ripple | yes | 2025-10-01 | yes | - | Technology, Information and Internet | ai_native_mandate, headcount_growth, new_blocker_role |
| rohlik | yes | 2026-02-01 | yes | - | Food and Beverage Services | ai_native_mandate, headcount_growth |
| rvtech | yes | 2026-03-01 | yes | - | Motor Vehicle Manufacturing | ai_native_mandate, applied_ai_team, efficiency_pressure, headcount_growth, new_blocker_role, new_leader_champion_role |
| santander | yes | 2025-11-01 | no | - | Banking | ai_native_mandate, applied_ai_team, headcount_growth, new_blocker_role, new_leader_champion_role |
| servicenow | yes | 2026-06-01 | no | - | Software Development | ai_native_mandate, applied_ai_team, devex_platform_org, funding_event, headcount_growth, modernization_program, new_blocker_role, new_cto_cio, new_leader_champion_role, outsourcing_spend |
| suntoryholdings | yes | 2026-07-16 | yes | - | Food and Beverage Services | new_cto_cio, new_leader_champion_role |
| visma | yes | 2025-05-29 | yes | - | Software Development | applied_ai_team, headcount_cut, new_cto_cio, new_leader_champion_role |
| wayfair | yes | 2026-06-01 | no | - | Retail | ai_native_mandate, efficiency_pressure, funding_event, modernization_program, new_leader_champion_role |
| wpp | yes | 2026-05-01 | yes | - | Advertising Services | ai_native_mandate, applied_ai_team, new_cto_cio, new_leader_champion_role |
| ctrl-66degrees-com | control | 2025-11-01 | yes | litera | Artificial Intelligence | ai_native_mandate, applied_ai_team, data_platform_migration, headcount_growth, modernization_program, new_cto_cio, new_leader_champion_role, oncall_toil, repo_estate_multi_scm, test_quality_push |
| ctrl-airbnb-com | control | 2026-03-01 | yes | comarch | Software Development | ai_native_mandate, applied_ai_team, headcount_growth, new_blocker_role, new_cto_cio, new_leader_champion_role |
| ctrl-arihantcapital-com | control | 2024-12-01 | yes | bilt | Capital Markets | headcount_growth |
| ctrl-axis-bank-in | control | 2026-07-22 | yes | ebanx | Banking | ai_native_mandate, earnings_tech_forward, efficiency_pressure, headcount_growth |
| ctrl-dlink-com | control | 2026-02-01 | yes | evinova | Computer Networking Products | ai_native_mandate |
| ctrl-gm-com | control | 2026-04-27 | yes | mercedes | Motor Vehicle Manufacturing | ai_native_mandate, applied_ai_team, devex_platform_org, headcount_cut, new_blocker_role, new_leader_champion_role |
| ctrl-hdfc-bank-in | control | 2025-09-01 | yes | itau | Banking | ai_native_mandate, applied_ai_team, headcount_growth, modernization_program, new_blocker_role, new_leader_champion_role |
| ctrl-hdfc-com | control | 2026-01-01 | yes | fefundinfo | Financial Services | ai_native_mandate, headcount_growth, oncall_toil |
| ctrl-hike-in | control | 2025-08-01 | yes | angellist | Technology, Information and Internet | ai_native_mandate, ai_tooling_in_jobs, data_platform_migration, headcount_cut, headcount_growth, security_backlog |
| ctrl-iciciprulife-com | control | 2025-05-01 | yes | ramp | Insurance | funding_event |
| ctrl-infoedge-in | control | 2025-10-01 | yes | ripple | Technology, Information and Internet | ai_native_mandate, applied_ai_team, headcount_growth, new_leader_champion_role |
| ctrl-phonepe-com | control | 2025-06-01 | yes | nubank | Financial Services | headcount_growth, new_leader_champion_role |
| ctrl-publicismedia-at | control | 2026-05-01 | yes | wpp | Advertising Services | ai_native_mandate, earnings_tech_forward, new_cto_cio, new_leader_champion_role |
| ctrl-safran-group-com | control | 2026-02-01 | yes | geaerospace | Aviation and Aerospace Component Manufacturing | ai_native_mandate, headcount_growth, modernization_program, new_blocker_role, new_cto_cio, new_leader_champion_role |
| ctrl-tatamotors-com | control | 2026-03-01 | yes | rvtech | Motor Vehicle Manufacturing | ai_native_mandate, headcount_growth, new_blocker_role |

## Kept with a note

- ctrl-phonepe-com (control): a passing Devin / Cognition mention inside the window; kept as a control https://www.linkedin.com/posts/sarthak2004_job-tech-ai-activity-7176549260237176832-xVao
- ctrl-publicismedia-at (control): a passing Devin / Cognition mention inside the window; kept as a control https://www.linkedin.com/posts/activity-7273012351656706050-NyAG
