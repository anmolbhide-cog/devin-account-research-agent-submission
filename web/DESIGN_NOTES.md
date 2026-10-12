# ARA console: design critique and plan

Audience: enterprise AEs and GTM ops at Cognition working Fortune 1000 accounts. Reference bar: Linear, Attio, the Vercel dashboard. Calm, dense, precise. Evidence is the product; the chrome should disappear.

Screenshots taken before any change live in `.design-shots/before/` (1440 light, 390 light, 1440 dark). After-shots in `.design-shots/after/`. `.design-shots/shoot.sh <dir>` re-runs the sweep.

## Critique of the starting point

### Spacing rhythm
- Mixed scale: `space-y-5`, `space-y-6`, `p-4`, `py-2.5`, `gap-1.5`, `pt-2`. No single unit. Sections sit at 24px, cards at 16px, rows at 10px; nothing lines up vertically across tabs.
- The brief header is five stacked rows (crumbs, title, domain line, industries line, badges row, actions row) and costs 180px before the tabs. On a 900px viewport that is 20% of the screen on every tab.
- Stat tiles are 84px tall for a single number. Six of them in a row is 500px of border for 24 characters of information.

### Type scale
- `html` is 13.5px, then components set their own px sizes (10.5, 11, 11.5, 12, 12.5, 13, 13.5, 14, 16, 20). Ten sizes within 10px. There is no scale, only drift.
- Body copy inside the point of view runs at 14px across the full 1150px column: a 170-character measure. Unreadable for a paragraph that is the whole point of the page.
- Uppercase 11px tracking-wide labels appear on stat tiles, fact cards, table headers, section eyebrows and the sidebar. Overuse makes them wallpaper.

### Hierarchy
- Section titles (14px semibold) are smaller than the stat tile numbers (20px) and barely larger than body. The eye lands on numbers that do not matter ("Accounts 1").
- The point of view, the single most important block, sits in a bordered card like every other block. It should read as prose, not as a widget.
- Facts are 4-up cards with the value at 16px bold; a date fact and a 190k headcount fact get the same weight. A definition list reads faster and ranks nothing falsely.
- Messages stack every contact's full reader vertically; the second contact starts 700px down. Nothing tells the rep which of the 3 contacts is clear to send.

### Color
- Accent (indigo) is used for: confidence chips, role badge, warm path badge, class badge, links, focus rings, running state, mode chip, score bars. It no longer means anything.
- Green/amber/red appear as both badge fills and text, with soft backgrounds that read as pastel in light mode.
- Dark mode is a faithful inversion but chips with `bg-brand` solid fill glow against the dark card.

### Density
- Buying map rows wrap to two or three lines because posting-theme tags are inline; 102 contacts means 300+ lines and the hierarchy is invisible (20px indent, no connectors). Everything is expanded by default.
- Touch map table has 314 rows with a wrapping Reason column and horizontal scroll at 1440.
- Run console timeline shows raw JSON summaries (`seconds: 147.5 · cost: {"crustdata_credits":0,...}`) as the event title. That is log output, not a console.

### Empty states
- All empty states are dashed boxes with centered text. Fine, but the copy is sometimes a paragraph with a bulleted list inside a centered box (signals), which is awkward.
- No empty state for "no draft selected" because there is no selection model.

### Hover and evidence affordances
- Confidence chips open the evidence hover card. Good. But nothing on the chip says it is interactive: no cursor change, no underline, no affordance.
- Fact ids and signal ids in a draft are truncated hex chips (`d54a7196…`) with no way to see what they are.
- Role badges, strength dots and score bars have title tooltips only.

### Mobile (390)
- Brief header stacks to ~330px before the tabs. Tabs scroll horizontally, which is right.
- Stat tiles stack 2-up and push content below the fold on every page.
- Messages: variant tabs overflow, action bar wraps to two rows, body is readable.
- Buying map: rows wrap to 4 lines; the tree is unusable.
- Run console: stage list and timeline stack; fine.

## Plan (in priority order)

1. Overview: point of view as a prose hero with a 64ch measure and a hairline rule, facts as a two-column definition grid (label, value, confidence chip right-aligned, evidence on hover), missing fields as a muted list.
2. Buying map: real org tree with connector lines, collapsed below anchors by default, role badges in one palette, persona fit as a 48px bar, inferred reporting lines dashed with "inferred 0.46".
3. Signals: strength meter (5 segments), class badge, verified check, blockquote with source domain and date, use case and proof point as labeled chips, filter row (class, strength >= n, need/timing).
4. Messages: two-pane split (contacts left with status and draft count; reader right with variant tabs, email-style header, 65ch body, fact and signal chips with evidence popovers, compact checks, sticky action bar, voiced/pre-voice toggle).
5. Run console: stage-grouped timeline with duration and cost per stage, progress rail, explicit done state linking to the brief.
6. Accounts: command bar for the run form, Fortune-1000 table (name, domain, industry, employees, last run, signals, drafts, cost), subtle row hover, sortable columns.
7. Global: 13px base and 11px meta, 8px rhythm, one accent, neutral grays, tabular numerals, visible focus rings, kbd shortcuts in the palette, dark parity, no gradients or glow.

## Decisions

- Type scale: 11 (meta), 12 (secondary), 13 (body), 14 (section), 16 (prose hero), 18 (page title). Nothing else.
- Spacing: 4/8/12/16/24/32. Page sections separated by 24px, blocks within a section by 12px, rows 8px.
- Accent is reserved for: interactive (links, focused ring, selected row, primary action) and the >= .80 confidence band. Roles, statuses and classes use neutral outlines plus a small colored dot, so one hue never competes with the accent.
- Numbers always `tabular-nums`.
- 21st.dev components kept: `segmented-control` (ddoemonn, retokened to theme variables), `kbd-combo` (ai2), `cnippet-empty` (cnippet-dev). Dropped after review: `status-badge` (serafimcloud, depends on Tremor classes and remixicon). The 21st `timeline` is replaced by a stage-grouped console because the generic feed hid stage structure. No 21st org chart with connectors fit; connectors are CSS.

## After: what changed, per page

Screenshots in `.design-shots/after/` (same sweep; brief routes pinned to the finished full run `9fffcaa1ff858694` because a newer watch run was started mid-session and is still at the org stage).

- **Accounts** (`components/pages/accounts-page.tsx`, `run-form.tsx`, `accounts-table.tsx`): the run form is a one-row command bar (domain, Full/Watch/AE segmented control, rep, Run) with the mode hint in a 24px footer. Six stat tiles replaced by an inline metric strip. Table gains Industry and Employees columns, ticker under the domain, a letter avatar, cost as `credits · $usd`; all columns sortable, stage quick-filter, row hover and keyboard cursor from the 21st DataTable.
- **Brief header** (`components/brief/account-brief.tsx`): three rows instead of five; description is one wrapped meta line; actions are 28px; tabs are a flat 36px line with counts.
- **Overview** (`components/brief/overview-tab.tsx`): point of view is a left-ruled prose block at 15.5px/1.65 with a 64ch measure, its confidence chip and source count in the eyebrow. Facts are a two-column definition grid (label, value, confidence chip right) with evidence on hover; list facts render as tags (short strings), lines with date and host (news, roles), or title plus muted quote (earnings themes, engineering culture); money compacts to `$187.3B`. Missing fields are a two-column muted mono list.
- **Buying map** (`components/brief/buying-map-tab.tsx`): real org tree. Anchors are roots, reports nest under their inferred manager, collapsed by default with a count; CSS connectors (solid vertical rail, dashed stubs for inferred lines) plus an `inferred 0.46` label per report. One line per contact: name, title, role chip, 48px persona-fit bar, start month, confidence chip. Posting themes moved into the evidence popover. Wider net (no inferred manager among anchors) is a collapsed group. Flat list is now a sortable DataTable with a role quick-filter. The 21st `tree-view` was removed.
- **Signals** (`components/brief/signals-tab.tsx`): filter row (All / Need 4-5 / Timing 1-3, minimum strength 1+..5, class select, `n of 12`). Cards: class chip, five-segment strength meter (accent for 4-5), verified check, claim, real `<blockquote cite>` with host and date footer, use case and proof point as labeled chips.
- **Messages** (`components/brief/messages-tab.tsx`): two-pane. Left: contacts ranked by rank score with status chip (Sent / Approved / Ready / Needs review / Skipped) and draft count. Right: variant tabs (Email A/B/C, Follow-up, LinkedIn, Internal forward; amber dot on failing drafts), To/From/Subject header block, Voiced vs Pre-voice segmented toggle, 65ch body, fact/signal/warm-path chips that open the evidence popover, failed checks first with `n passed` collapsed, sticky action bar (Good, Not good with note, Edit, Regenerate with note, Mark sent, Copy). On phones the list and reader swap with a back button.
- **Run console** (`components/run-console.tsx`): events grouped by stage with start/end clock, duration, cost and counts per stage; a progress rail of the canonical pipeline with per-stage durations and the current stage pulsing; a done banner summarising counts and cost with "Open the brief"; failed/aborted banner with errors. Compact tiles: elapsed, stages, credits, LLM spend, facts·contacts, signals·drafts. The 21st `timeline` was removed.
- **Touch map** (`components/brief/touch-map-tab.tsx`): moved to the DataTable with status quick-filter, search, 50-row pages, truncated reason with full text on hover; untouched contacts appear as Clear rows.
- **Warm paths / Conversations / Signal hierarchy / Positioning / Rep**: brought onto the type scale (11/12/13), `rounded-md`, no uppercase table headers, markdown prose capped at 80ch.
- **Global**: 13px base, 11px meta, 16px/18px for values and titles only. Sidebar 216px (52px rail) with a bordered Search row and `⌘ K` kbd, "Workspace" and "Reference" groups. Command palette lists pages with `G then A/S/P/R` sequence keys, theme toggle (`T`) and the API reference; those shortcuts work globally outside inputs. Chips are one system (neutral outline + colored dot). Confidence chips show a hover ring and `cursor: help` and are focusable. Visible focus ring everywhere. `framer-motion` dropped in favour of the already-present `motion`; unused shadcn files (card, badge, progress, scroll-area, skeleton, separator, dropdown-menu, table) removed.

## Components installed from 21st.dev

| Component | Author | Kept | Notes |
| --- | --- | --- | --- |
| `segmented-control` | ddoemonn | yes | stone palette replaced with theme tokens; used for run mode, signal filters, voice toggle |
| `kbd-combo` | ai2 | yes | `ComboKbd` and `SequenceKbd` in the sidebar and palette; added `--surface-2/3` tokens |
| `cnippet-empty` | cnippet-dev | yes | composable Empty under `components/empty-state.tsx` |
| `status-badge` | serafimcloud | removed | depended on Tremor utility classes and `@remixicon/react` |

Searched and rejected: org charts (only file trees and sankeys), inbox split views (only notification panels), stat tiles (chart-heavy), toolbars (filter token bars heavier than needed).

## Remaining issues

- Buying map on phones scrolls horizontally inside its card; the title column is hidden below `sm` and role chips sit off-screen until scrolled.
- Brief header on phones is still ~230px before the tabs (title, meta line, run row, run select).
- The run console lists stages the pipeline emits beyond the canonical nine (`finalize`, `run`); they appear at the bottom of the rail without a duration if no done event is emitted.
- `next_step` has no `done` event in the current pipeline, so its rail dot stays "running" until the run is terminal.
- Dark mode: solid `>= .80` confidence chips are the brightest element on the page by design; if that reads as loud, lower `--brand` lightness in `.dark`.
- The Next.js dev indicator ("N" bubble) appears in dev screenshots only.
- Regenerate still returns 501 from the API when `drafter.regenerate` is missing; the reader surfaces that message.
