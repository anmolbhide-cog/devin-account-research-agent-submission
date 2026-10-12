/** Turns the backtest payload (/signals/hierarchy, or data/signals/hierarchy.json in static mode)
 *  into what a rep reads: plain signal names with one emoji each, counts out of N, and company pairs. */

import type { NotionColor } from "@/components/notion/notion-colors";

export interface BacktestRow {
  rank?: number;
  feature: string;
  class: string | null;
  p_customer?: number;
  p_control?: number;
  lift: number | null;
  support?: number;
  fisher_p?: number | null;
  median_lead_days?: number | null;
  label?: string;
  definition?: string;
}

export interface BacktestCompany {
  slug: string;
  is_customer: boolean;
  paired_with: string | null;
  conversion_date: string | null;
  name: string | null;
  domain: string | null;
  industry: string | null;
  country: string | null;
  headcount: number | null;
  linkedin_url: string | null;
  features_present: string[];
}

interface WeightEntry {
  feature?: string;
  lift?: number;
  median_lead_days?: number | null;
  ceiling_override?: number | null;
}

export interface BacktestPayload {
  markdown?: string | null;
  generated_at?: string | null;
  meta?: { customers?: number; controls?: number; window_days?: number } | null;
  ranked?: BacktestRow[] | null;
  not_predictive?: BacktestRow[] | null;
  companies?: BacktestCompany[] | null;
  weights?: { generated?: string; weights?: Record<string, WeightEntry> } | null;
}

export type Strength = "Strong" | "Weak" | "Hypothesis" | "Not predictive";
export const STRENGTH_ORDER: Strength[] = ["Strong", "Weak", "Hypothesis", "Not predictive"];
export const STRENGTH_COLOR: Record<Strength, NotionColor> = {
  Strong: "green",
  Weak: "blue",
  Hypothesis: "yellow",
  "Not predictive": "gray",
};
export const STRENGTH_HELP: Record<Strength, string> = {
  Strong: "Clearly more common at customers, with enough companies to trust it.",
  Weak: "More common at customers, but the gap could still be chance.",
  Hypothesis: "Seen at too few companies to rank on yet.",
  "Not predictive": "As common, or more common, at companies that did not buy.",
};

interface SignalInfo {
  emoji: string;
  title: string;
  /** One line a rep can read; {window} becomes "six months" etc. */
  line: string;
}

/** Keyed by backtest feature and by taxonomy class, so either lookup works. */
const SIGNALS: Record<string, SignalInfo> = {
  new_leader_champion_role: { emoji: "🧑‍💼", title: "New engineering leader", line: "A new VP, Director or C-level engineering leader started in the {window} before they bought." },
  ai_native_mandate: { emoji: "🤖", title: "AI-first mandate", line: "Employees posted about going AI-first or using coding agents in the {window} before." },
  devex_platform_org: { emoji: "🛠️", title: "Platform or developer experience team", line: "Someone leads developer experience, platform engineering or productivity." },
  applied_ai_team: { emoji: "🧠", title: "Applied AI team", line: "Someone leads an applied AI, AI engineering or AI center of excellence team." },
  hiring_freeze_or_cut: { emoji: "✂️", title: "Efficiency pressure", line: "Total headcount fell more than 3% in the {window} before they bought." },
  efficiency_pressure: { emoji: "✂️", title: "Efficiency pressure", line: "Total headcount fell more than 3% in the {window} before they bought." },
  headcount_acceleration: { emoji: "📈", title: "Fast headcount growth", line: "Total headcount grew more than 5% in the {window} before they bought." },
  modernization_program: { emoji: "🏗️", title: "Legacy modernization push", line: "Employees posted about COBOL, mainframe or modernization work in the {window} before." },
  funding_event: { emoji: "💰", title: "New funding", line: "They raised money in the {window} before they bought." },
  new_cto_cio: { emoji: "🧑‍💼", title: "New CTO or CIO", line: "A new CTO or CIO started in the {window} before they bought." },
  new_blocker_role: { emoji: "🛡️", title: "New security or risk leader", line: "A new CISO, risk or governance leader started in the {window} before they bought." },
  eng_headcount_acceleration: { emoji: "📈", title: "Fast engineering growth", line: "Engineering headcount grew quickly in the {window} before they bought." },
  eng_headcount_flat: { emoji: "➖", title: "Flat engineering headcount", line: "Engineering headcount stayed flat in the {window} before they bought." },
  headcount_flat: { emoji: "➖", title: "Flat headcount", line: "Total headcount stayed flat in the {window} before they bought." },
  oncall_toil: { emoji: "🚨", title: "On-call and maintenance load", line: "Job posts describe on-call, incident or maintenance toil." },
  data_platform_migration: { emoji: "🗄️", title: "Data platform migration", line: "Job posts describe moving to a new data platform." },
  repo_estate_multi_scm: { emoji: "🗂️", title: "Large, mixed code estate", line: "Job posts mention several source-control systems or a large code estate." },
  test_quality_push: { emoji: "🧪", title: "Testing and quality push", line: "Job posts stress test coverage and code quality." },
  earnings_tech_forward: { emoji: "📣", title: "Technology in public messaging", line: "Earnings calls, filings or news put technology up front." },
  ai_tooling_in_jobs: { emoji: "🧰", title: "AI coding tools in job posts", line: "Job posts ask for experience with AI coding tools." },
  outsourcing_spend: { emoji: "🤝", title: "Outsourced engineering spend", line: "They pay systems integrators or outsourcers for engineering work." },
  existing_devin_footprint: { emoji: "🧩", title: "Already using Devin somewhere", line: "Job posts or posts show Devin already in use." },
  devin_mention: { emoji: "💬", title: "Mentioned Devin", line: "Someone at the company mentioned Devin publicly." },
  customer_why_quote: { emoji: "🗣️", title: "Why they chose Devin", line: "" },
  stated_use_case: { emoji: "🎯", title: "What they used it for", line: "" },
};

function humanize(key: string): string {
  const s = key.replace(/[_:-]+/g, " ").trim();
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : "Signal";
}

export function windowWords(days: number | undefined): string {
  if (!days) return "months";
  if (days % 30 === 0 || Math.abs(days / 30 - Math.round(days / 30)) < 0.1) {
    const m = Math.round(days / 30);
    const words = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
    return `${words[m] ?? m} month${m === 1 ? "" : "s"}`;
  }
  return `${days} days`;
}

export function signalInfo(key: string, cls?: string | null): SignalInfo {
  return SIGNALS[key] ?? (cls ? SIGNALS[cls] : undefined) ?? { emoji: "📌", title: humanize(cls ?? key), line: "" };
}

export interface SignalView {
  key: string;
  emoji: string;
  title: string;
  line: string;
  lift: number | null;
  strength: Strength;
  customersSeen: number | null;
  controlsSeen: number | null;
  leadDays: number | null;
  support: number | null;
  pValue: number | null;
  predictive: boolean;
}

function strengthOf(label: string | undefined, lift: number | null, predictive: boolean): Strength {
  if (!predictive && (lift === null || lift <= 1)) return "Not predictive";
  const l = (label ?? "").toLowerCase();
  if (l.includes("not")) return "Not predictive";
  if (l.includes("strong")) return "Strong";
  if (l.includes("hypo")) return "Hypothesis";
  if (l.includes("weak")) return "Weak";
  return lift !== null && lift > 1 ? "Weak" : "Not predictive";
}

export function buildSignals(p: BacktestPayload): SignalView[] {
  const days = p.meta?.window_days;
  const companies = p.companies ?? [];
  const count = (feature: string, customer: boolean) =>
    companies.length ? companies.filter((c) => c.is_customer === customer && c.features_present.includes(feature)).length : null;
  const nC = p.meta?.customers ?? 0;
  const nK = p.meta?.controls ?? 0;
  const rows: [BacktestRow, boolean][] = [...(p.ranked ?? []).map((r) => [r, true] as [BacktestRow, boolean]), ...(p.not_predictive ?? []).map((r) => [r, false] as [BacktestRow, boolean])];
  return rows.map(([r, predictive]) => {
    const info = signalInfo(r.feature, r.class);
    const c = count(r.feature, true) ?? (typeof r.p_customer === "number" ? Math.round(r.p_customer * nC) : null);
    const k = count(r.feature, false) ?? (typeof r.p_control === "number" ? Math.round(r.p_control * nK) : null);
    return {
      key: r.feature,
      emoji: info.emoji,
      title: info.title,
      line: info.line.replace("{window}", windowWords(days)),
      lift: r.lift,
      strength: strengthOf(r.label, r.lift, predictive),
      customersSeen: c,
      controlsSeen: k,
      leadDays: r.median_lead_days ?? null,
      support: r.support ?? null,
      pValue: r.fisher_p ?? null,
      predictive,
    };
  });
}

export interface WeightView {
  key: string;
  emoji: string;
  title: string;
  lift: number;
  leadDays: number | null;
  cap: number | null;
}

export function buildWeights(p: BacktestPayload): WeightView[] {
  const w = p.weights?.weights ?? {};
  return Object.entries(w)
    .filter(([, v]) => typeof v?.lift === "number")
    .map(([k, v]) => {
      const info = signalInfo(v.feature ?? k, k);
      return { key: k, emoji: info.emoji, title: info.title, lift: v.lift as number, leadDays: v.median_lead_days ?? null, cap: v.ceiling_override ?? null };
    })
    .sort((a, b) => b.lift - a.lift);
}

export interface CompanyView {
  slug: string;
  name: string;
  domain: string | null;
  details: string;
  linkedin: string | null;
  signals: { key: string; emoji: string; title: string }[];
}

export interface PairView {
  id: string;
  date: string | null;
  customer: CompanyView;
  lookalike: CompanyView | null;
  industry: string;
}

function compact(n: number | null): string {
  if (n === null || n === undefined) return "";
  if (n >= 1000) return `${n >= 10000 ? Math.round(n / 1000) : (n / 1000).toFixed(1).replace(/\.0$/, "")}k people`;
  return `${n} people`;
}

function companyView(c: BacktestCompany): CompanyView {
  const name = c.name || (c.domain ?? "") || "Unnamed company";
  return {
    slug: c.slug,
    name,
    domain: c.domain,
    details: [c.industry, c.country, compact(c.headcount)].filter(Boolean).join(" · "),
    linkedin: c.linkedin_url,
    signals: c.features_present.map((f) => {
      const i = signalInfo(f);
      return { key: f, emoji: i.emoji, title: i.title };
    }),
  };
}

export function buildPairs(p: BacktestPayload): PairView[] {
  const companies = p.companies ?? [];
  return companies
    .filter((c) => c.is_customer)
    .map((c) => {
      const twin = companies.find((x) => !x.is_customer && x.paired_with === c.slug) ?? null;
      return { id: c.slug, date: c.conversion_date, customer: companyView(c), lookalike: twin ? companyView(twin) : null, industry: c.industry ?? "Other" };
    })
    .sort((a, b) => (b.date ?? "").localeCompare(a.date ?? ""));
}

const HEADER_WORDS: Record<string, string> = {
  rank: "Rank",
  feature: "Signal",
  p_customer: "Share of customers",
  p_control: "Share of lookalikes",
  lift: "Times as often",
  support: "Companies seen",
  "fisher p": "Chance it is luck",
  "median lead (days)": "Median lead (days)",
  label: "Strength",
  slug: "Company",
  customer: "Bought Devin",
  "conversion proxy": "Bought around",
  "features present": "Signals seen",
};
const DROP_HEADERS = new Set(["class", "id", "error"]);

/** The backtest's own write-up with company names and signal titles in place of slugs, keys and ids. */
export function readableMarkdown(md: string, p: BacktestPayload): string {
  const names = new Map<string, string>();
  for (const c of p.companies ?? []) names.set(c.slug, c.name || c.domain || "Unnamed company");
  const word = (s: string): string => {
    const t = s.trim().replace(/^`|`$/g, "");
    if (names.has(t)) return names.get(t)!;
    if (SIGNALS[t]) return SIGNALS[t].title;
    if (t === "yes") return "Yes";
    if (t === "control") return "No (lookalike)";
    if (t === "-") return "None";
    if (/^(weak|strong|hypothesis|not predictive)$/.test(t)) return t.charAt(0).toUpperCase() + t.slice(1);
    if (t.includes(",")) return t.split(",").map(word).join(", ");
    return t;
  };
  const out: string[] = [];
  let keep: boolean[] | null = null;
  for (const line of md.split("\n")) {
    if (/^\s*\|/.test(line)) {
      const cells = line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      if (keep === null) {
        keep = cells.map((h) => !DROP_HEADERS.has(h.toLowerCase()));
        out.push(`| ${cells.filter((_, i) => keep![i]).map((h) => HEADER_WORDS[h.toLowerCase()] ?? h).join(" | ")} |`);
      } else if (/^[\s|:-]+$/.test(line)) {
        out.push(`|${cells.filter((_, i) => keep![i]).map(() => "---").join("|")}|`);
      } else {
        out.push(`| ${cells.filter((_, i) => keep![i]).map(word).join(" | ")} |`);
      }
      continue;
    }
    keep = null;
    let l = line
      .replace(/\s*\|\s*Crustdata credits this run:[^|\n]*/i, "")
      .replace(/^# Signal hierarchy \(backtest\)/, "# How the comparison was made")
      .replace(/^Generated (\S+)/, (_, d: string) => `Generated ${d.slice(0, 10)}`)
      .replace(/^## Ranked \(lift > 1\)/, "## More common at customers")
      .replace(/^## Not predictive \(lift <= 1 or no data\)/, "## Not predictive")
      .replace(/^## Feature definitions/, "## How each signal is detected")
      .replace(/^## Companies/, "## Companies compared")
      .replace(/^Lift = .*$/, "Times as often: how much more common a signal was at customers than at their lookalikes. Signals seen at fewer than 6 companies are labelled Hypothesis.")
      .replace(/controls (\d+)/, "lookalikes $1")
      .replace(/conversion proxy/g, "they bought")
      .replace(/ \| /g, " · ");
    // "- `key` (class `cls`): definition" -> "- Title: definition"
    l = l.replace(/^- `([^`]+)`(?: \(class `[^`]+`\))?:/, (_, k: string) => `- **${SIGNALS[k]?.title ?? humanize(k)}**:`);
    l = l.replace(/`([a-z_]+)`/g, (m, k: string) => (SIGNALS[k] ? SIGNALS[k].title : m));
    out.push(l);
  }
  return out.join("\n");
}
