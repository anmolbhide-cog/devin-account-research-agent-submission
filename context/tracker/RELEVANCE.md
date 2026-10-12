# What counts as a relevant update (tracker)

Rules version **2026-10-10.1**. The code is `ara/tracker/relevance.py`; this page says the same thing in plain
English. Change both together and bump the version.

When a rep tracks a company, the tracker looks at a recent window (30 days by default) and collects candidate
updates: new engineering leaders, platform or applied AI leaders, employee posts about going AI-first, headcount
falls, layoff or cost-cutting news, SEC filings with restructuring language, and job posts for a few other signal
classes. Each candidate gets a relevance score from fixed rules. Only candidates scoring **50 or more** are shown.
Everything else is listed under "suppressed" with the reason, so a rep can see what was filtered and why.

A model never sets a score. Titles are templates.

## The score

Start from how much the signal predicted a Devin deal in the backtest (`context/signals/HIERARCHY.md`):

| signal | base |
|---|---|
| New engineering leader | 44 |
| AI-first mandate | 42 |
| Efficiency pressure | 40 |
| Platform or developer experience team | 38 |
| Applied AI team | 36 |
| any other signal class (from `taxonomy.yaml`) | 6 x the class ceiling (18 to 30) |

The base is 30 x the signal's weight, and the weight is the backtest lift shrunk toward 1 when the backtest saw
it fewer than 6 times (efficiency pressure was seen once, so its lift of 3.0 counts as 1.33). The lift-based base
applies only to the form the backtest measured: a leader in the role (the three leader signals), an employee post
(AI-first) or a headcount fall (efficiency). A job post, news story or filing about the same class is weaker
evidence and starts from the taxonomy base like any other class (efficiency news: 24; a platform job post: 30).

Then add:

- **Seniority** of the person: C-level +20, VP or "head of" +12, Director +5.
- **Function**: the person's title is about engineering, AI, platform, data, security or IT: +8.
- **Recency**: up to +10, falling to 0 at the start of the window. Headcount data reaches Crustdata with a lag of
  up to about six weeks, so a headcount change counts as fresh for 45 days after its latest data point.
- **Verified quote**: the quote appears word for word in the source. From a first-party source (an employee's
  own post, an SEC filing) +10; from the company's job post +5 (job descriptions are mostly boilerplate); from a
  tier-1 outlet (Reuters, Bloomberg, WSJ, FT, CNBC, press wires and similar) +6; from any other outlet +2.
- **Corroboration**: another candidate for the same signal from a different source or a different person: +10.
- **Size of the move**: headcount down 10% or more +10, 5% or more +5. Three or more different employees posting
  about AI-first: +10.

The score is capped at 100.

## What is never shown

- **Outside the window.** Dated before the window or in the future. Leader start dates are month-precise, so a role
  that started in the window's first month counts (31 days of slack); a headcount change gets 45 days of slack
  for the data lag.
- **A job post for a non-engineering role.** The job title has to name an engineering, software, data, AI,
  platform, security or IT role. A sales intern or a business analyst posting that mentions Copilot says little
  about how engineering works.
- **More than one job post per signal.** The best-scoring posting is shown and says how many more there were; the
  rest are listed as counted under it.
- **Undated text.** A news item, post, filing or job post with no date cannot be placed in the window.
- **No quote, or the quote is not on the page.** For posts, news, filings and job posts, we need the exact words.
- **A denial.** "No layoffs are planned" is not evidence of layoffs, however verbatim.
- **Not an engineering role.** A new VP of Sales or Finance, even when the data provider files it under technology.
- **Below Director** for the leader signals.
- **Already in the role before the window.** A standing platform team is context, not news.
- **Duplicates.** The same person or the same link already shown.
- **Generic marketing posts.** Company-page posts, webinars, "register now", hiring blasts.
- **One individual contributor's AI-first post.** A single engineer's opinion is not a mandate. It shows when
  several employees post (two or more authors, or three or more posts in the window) or when the author is a
  Director or above.
- **Score below 50.** One job post never clears the bar alone: a fresh platform-engineering posting scores
  30 + 10 + 5 = 45, and shows only when a second, differently titled posting or a leader corroborates it (+10).
  The same title posted in several cities counts once. Classes with a lower ceiling (Copilot in a job post, base
  24) stay below the bar even when corroborated.

## "New"

An update is marked **new** when it was not shown to this rep in any earlier check of the same company (the last
12 checks are remembered in `context/tracker/<rep>/checks/<domain>.json`).
