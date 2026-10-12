# Nubank (nubank.com.br)

Industry fintech / Financial Services; size 5001-10000; conversion proxy 2025-06-01; window from 2024-06-01; first public Devin mention none found; credits 0.0

## Why they bought

Core driver was one painful migration: splitting an 8-year-old, 6M-line ETL monolith into sub-modules [24749a683ff91a56] and refactoring ~100k data class implementations [5599043a1b318e30]. The work was scoped at 1,000+ engineers over 18 months and was too varied to script. Devin turned it into review-and-merge work [e92e480decaaf5f8]. Context: a public push to apply LLMs to engineering workflows four months earlier [7bcf7e73c9e631a2], and engineering headcount up 13% [128410ab06afe597], which raised the cost of manual toil. Most 'GenAI mandate' posts are generic or likely misattributed (PicPay earnings, COBOL trivia) and add little signal. No economic buyer is documented. The date is a case-study publish proxy, so timing is approximate.

Buying center: Champion per the case study: a Senior Product Manager who owned the data/ETL migration program. A new Senior Director of Engineering hire four months before conversion [3ac380215e3a1d66] is a plausible engineering sponsor, but this is unconfirmed. Signer: unknown, since the case study lists no economic buyer. The CEO and Founder appearing as economic buyer is a model inference, not evidence. Blocker: none documented. A Chief Risk Officer, International was hired [84b793089a6690c3], which is relevant in a regulated fintech. The CISO listed has a 2026 start date, after conversion, so that person was not part of this deal. Several buying-center entries are post-conversion and should be ignored for this deal.

Approach order for a lookalike: Product/program owner of a large internal migration (e.g., Senior Product Manager, data platform) -> Senior Director / Director of Engineering owning the affected platform -> Risk/Security leadership (CRO, CISO) for code-access and compliance review -> Executive economic buyer (CTO/CEO) only if spend requires it

## From their case study

Champions: Senior Product Manager
Pains before: Entangled, behemoth ETL monolith with countless cross-dependencies and no clear path to scale; Business-critical data transformations taking increasingly long to run, with dependency chains as deep as 70; Insufficient formal agreements on who was responsible for maintaining what; Repetitive, tedious manual migration work that was too complex to script but high-volume; Migration scope of more than 1,000 engineers moving about 100,000 data class implementations over an expected 18-month timeline
Prior tools tried: Manual code changes performed by engineers, since no scripting approach fit the discretionary, multi-variation migration work
> Devin provided an easy way to reduce the number of engineering hours for the migration, in a way that was more stable and less prone to human error. Rather than engineers having to work across several files and complete an entire migration task 100%, they could just review Devin’s changes, make minor adjustments, then merge their PR

## Signal timeline (days before conversion)

| Days before | Class | Source | Event | Quote | Link |
| --- | --- | --- | --- | --- | --- |
| 309 | modernization_program | posts | company page post by Nubank () | Você sabe o que o 1º computador a ser comercializado nos EUA e a linguagem de programação COBOL, usada em produtos e ser | [link](https://www.linkedin.com/posts/nubank_base-da-linguagem-cobol-voc%C3%AA-sabem-quem-activity-7183818511964651520-0v2Y) |
| 307 | ai_native_mandate | posts | employee post by Leonardo Neves (Senior Staff Machine Learning Engineer (IC8)) | I set my success metrics to be leading increasingly larger teams and influencing the direction of research in NLP in thi | [link](https://www.linkedin.com/posts/lrmneves_aidevs2watch-snap-nlp-activity-7148021881646821376-UqfK) |
| 304 | ai_native_mandate | posts | employee post by Gustavo Beltrami (Technical Product Leader) | 2) AWS is expanding its generative AI offerings across all three layers of the stack, with new capabilities for customiz | [link](https://www.linkedin.com/posts/gustavo-beltrami_amazon-announced-today-that-it-will-invest-activity-7112059940239794177-pJYB) |
| 304 | ai_native_mandate | posts | employee post by Felipe Lamounier (AI/ML Strategist) | A Visa e o This Week in Fintech criaram em conjunto um white paper sobre o potencial revolucionário da #GenAI para servi | [link](https://www.linkedin.com/posts/lamounier_genai-activity-7183527108156006401-WXFD) |
| 303 | ai_native_mandate | posts | employee post by Rodrigo Oliveira (Transformation Office Lead) | Reforço que, por mais poderosa que seja, GenAI ainda será um meio para o fim. | [link](https://www.linkedin.com/posts/rodrigo-oliveira-4483a1126_csc-gbs-lideranaexa-activity-7198246078238879744-PMJH) |
| 303 | ai_native_mandate | posts | employee post by Rodrigo Oliveira (Transformation Office Lead) | Em um cenário cada vez mais focado na inteligência artificial (GenAI), o futuro ainda reside no poder de transformar dad | [link](https://www.linkedin.com/posts/rodrigo-oliveira-4483a1126_inteligenciaartificial-genai-transformaaexaetodigital-activity-7201167186390880256-uFUq) |
| 303 | ai_native_mandate | posts | employee post by Milton Gama Neto (Senior Data Scientist) | Gostaria de compartilhar o artigo que publiquei no Medium do Data Hackers falando sobre RAG (Retrieve Augmented Generati | [link](https://www.linkedin.com/posts/milton-gama-neto_construindo-aplica%C3%A7%C3%B5es-personalizadas-com-activity-7158795460915126272-wg35) |
| 301 | ai_native_mandate | posts | employee post by Letticia Nicoli (Engineering Manager (Coding Experience)) | With 150+ speakers, and 30,000 people attending virtually, PlatformCon 2024 is the world’s largest platform engineering  | [link](https://www.linkedin.com/posts/letticia-nicoli_platformcon2024-activity-7201576781345132545-U8Q3) |
| 297 | ai_native_mandate | posts | employee post by Patricia Whitaker (General Manager) | Desde o ano passado, lideramos o uso de GenAI no mercado financeiro. | [link](https://www.linkedin.com/posts/patricia-whitaker-439b9a39_picpay-tem-primeiro-lucro-anual-e-chega-a-activity-7178919124540997632-4vSX) |
| 291 | ai_native_mandate | posts | employee post by Gabriel Brasileiro (Lead Software Engineer) | Agora faltando apenas 5 dias gostaria de anunciar que estarei lá no Roga Developer Experience no dia 7. | [link](https://www.linkedin.com/posts/gabrielbrasileiro_maceio-software-engineering-activity-7114760360586338304-qVtT) |
| 262 | ai_native_mandate | posts | employee post by João Vítor Franco (Lead Machine Learning Engineer) | You'll work on problems like demand forecasting, route optimization, resource allocation, product recommendation, causal | [link](https://www.linkedin.com/posts/joaovitorfranco_datascience-remotework-ai-activity-7199470833625419776-66Ri) |
| 257 | ai_native_mandate | posts | employee post by Karen Rebello (Product Operations Senior Manager & Developer Experience S | Nos últimos 02 anos, temos testemunhado uma revolução no gerenciamento de produtos graças à GenAI. | [link](https://www.linkedin.com/posts/karenrebello_genai-productmanagement-inovaaexaeto-activity-7183780762289135616-BXpS) |
| 151 | new_blocker_role | hires | Caio Banti: Chief Risk Officer, International | Chief Risk Officer, International | [link](https://www.linkedin.com/in/caio-banti-b004538) |
| 120 | new_leader_champion_role | hires | Bruno Simioni: Senior Director of Engineering | Senior Director of Engineering | [link](https://www.linkedin.com/in/brunosimioni) |
| 104 | earnings_tech_forward | news | Enhancing engineering workflows with AI: a real-world experience - Building Nubank | # Enhancing engineering workflows with AI: a real-world experience  How Nubank uses AI to revolutionize engineering work | [link](https://building.nubank.com/enhancing-engineering-workflows-with-ai-a-real-world-experience) |
| 61 | applied_ai_team | hires | Aman Gupta: Principal Machine Learning Scientist (Director-level) | Principal Machine Learning Scientist (Director-level) | [link](https://www.linkedin.com/in/aman-gupta1) |
| 11 | data_platform_migration | jobs | Job post: Senior/Staff Software Engineer (Infrastructure) | a plus.Experience writing ETL pipelines (experience with Spark or BigQuery is preferred)Experience with ML infrastructur | [link](https://www.linkedin.com/jobs/view/4234726773) |
| 6 | headcount_acceleration | headcount | Headcount 9002 -> 9987 (+10.9%) over the window |  |  |
| 0 | eng_headcount_acceleration | headcount | Information Technology headcount 792 -> 856 (+8.1%) |  |  |
| 0 | eng_headcount_acceleration | headcount | Engineering headcount 2408 -> 2722 (+13.0%) |  |  |
| 0 | customer_why_quote | case_study | Customer on why they chose Devin | Devin provided an easy way to reduce the number of engineering hours for the migration, in a way that was more stable an | [link](https://devin.ai/customers/nubank/) |
| 0 | stated_use_case | case_study | Use case: Migration of a monolithic 8-year-old ETL repository (over 6 million lines of cod |  | [link](https://devin.ai/customers/nubank/) |
| 0 | stated_use_case | case_study | Use case: Refactoring of data class implementations from one architecture to another, incl |  | [link](https://devin.ai/customers/nubank/) |

## Buying center today (persona fit)

| Name | Title | Role | Fit | Since |
| --- | --- | --- | --- | --- |
| [Mike Rosenberg](https://www.linkedin.com/in/mike-rosenberg-48171a5) | Senior Director Of Engineering | champion | 0.91 | 2022-04-01 |
| [Cat Swetel](https://www.linkedin.com/in/catswetel) | General Manager and Senior Director of Engineering | champion | 0.91 | 2023-02-01 |
| [Vitor Monteiro Puente](https://www.linkedin.com/in/vitor-monteiro-puente-42617023) | Director Of Engineering | champion | 0.91 | 2022-07-01 |
| [Bruno Simioni](https://www.linkedin.com/in/brunosimioni) | Senior Director of Engineering | champion | 0.91 | 2025-02-01 |
| [Parth Shah](https://www.linkedin.com/in/parthshahus) | Director of Software Engineering, Conversation Platform | champion | 0.91 | 2026-06-01 |
| [Bruno Ferreira da Silva](https://www.linkedin.com/in/brunoferreirasilva) | Director of Engineering | champion | 0.91 | 2026-01-01 |
| [John Walton](https://www.linkedin.com/in/john-walton-6960341) | CISO | blocker | 0.91 | 2026-06-01 |
| [Aman Gupta](https://www.linkedin.com/in/aman-gupta1) | Principal Machine Learning Scientist (Director-level) | champion | 0.4 | 2025-04-01 |
| [David Vélez](https://www.linkedin.com/in/david-v%C3%A9lez-1004875) | Founder and CEO | economic_buyer | 0.31 | 2013-05-01 |
| [Gt Nitro](https://www.linkedin.com/in/gt-nitro-56554b2a5) | Chief Executive Officer | economic_buyer | 0.31 |  |
| [Livia Chanes](https://www.linkedin.com/in/livia-chanes-1b147a4) | CEO Nubank Latin America | economic_buyer | 0.31 | 2026-07-01 |
| [Rob Livingston](https://www.linkedin.com/in/rob-livingston-4a8924) | Chief Financial Officer | economic_buyer | 0.31 | 2026-07-01 |
