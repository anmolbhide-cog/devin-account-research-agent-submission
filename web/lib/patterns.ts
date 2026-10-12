/**
 * Deal patterns: combinations of signals (sometimes in a given order) that preceded Devin deals, learned offline by
 * ara/signals/patterns.py from the customer and control dossiers.
 *
 * Live endpoints (ara/signals/routes.py): GET /signals/patterns, POST /signals/patterns/screen, GET /signals/patterns/screen/{id},
 * GET /signals/patterns/screens?rep=, POST /signals/patterns/match.
 *
 * In static mode, or when the API does not have the routes (404/405/5xx), the document is read from /data/signals/patterns.json
 * and a screen is evaluated in the browser over the screener fixture pool (/data/screener/pool.json), with the same match rule.
 * The match rule itself (`matchPattern`) is a transcript of patterns.match_pattern so the Tracking feed can flag a company the
 * moment its updates complete a pattern, in both modes.
 */
import { API_URL, ApiError, isStatic } from "./api";

/* ---------------------------------------------------------------- types */

export type PatternLabel = "strong pattern" | "promising" | "hypothesis";

export interface PatternEvent {
  feature: string;
  label: string;
  date: string;
  title: string;
  url: string | null;
  source?: string;
  quote?: string | null;
}

export interface PatternExample {
  customer: string;
  slug: string;
  domain: string;
  conversion_date: string;
  firm_date: boolean;
  lead_days: number;
  events: PatternEvent[];
}

export interface DealPattern {
  id: string;
  rank?: number;
  name: string;
  plain: string;
  features: string[];
  ordered: boolean;
  window_days: number;
  gap_days: number | null;
  customers_with: number;
  controls_with: number;
  customers: number;
  controls: number;
  paired_customers_with?: number;
  paired_customers?: number;
  precision: number;
  recall: number;
  lift: number | null;
  fisher_p: number;
  median_lead_days: number | null;
  label: PatternLabel | string;
  firm_only?: { customers_with: number; customers: number; controls_with: number; controls: number; precision: number };
  customer_slugs: string[];
  examples: PatternExample[];
}

export interface PatternsDoc {
  generated_at: string | null;
  window_days?: number;
  gap_days?: number;
  universe: { customers: number; controls: number; customers_firm_date?: number };
  features?: Record<string, { label: string; plain: string }>;
  patterns: DealPattern[];
  singles?: DealPattern[];
  excluded?: { slug: string; is_customer: boolean; reason: string }[];
}

export type PatternUniverse = "watchlist" | "fortune1000" | "domains";

export interface ScreenParams {
  pattern_id: string;
  universe: PatternUniverse;
  limit: number;
  domains?: string[];
  max_credits?: number;
  rep?: string | null;
}

export interface PatternScreenRow {
  domain: string;
  name: string;
  fortune_rank: number | null;
  industry: string | null;
  pattern_id: string;
  matched_on: string;
  events: PatternEvent[];
  features_present: string[];
}

export type ScreenStatus = "queued" | "running" | "done" | "failed" | "capped";

export interface PatternScreen {
  fixture?: boolean;
  id: string;
  status: ScreenStatus;
  params: ScreenParams;
  pattern_name: string;
  pattern?: DealPattern;
  progress: { done: number; total: number };
  window_start: string | null;
  window_end: string | null;
  companies: number | null;
  credits_used: number | null;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  notes: string[];
  results: PatternScreenRow[];
  matched?: number;
}

/* ---------------------------------------------------------------- plain words */

export const LABEL_WORDS: Record<string, { label: string; help: string }> = {
  "strong pattern": { label: "Strong pattern", help: "Under a 5% chance of luck, at least 70% precision, at least 5 customers. Lead with it." },
  promising: { label: "Promising", help: "Under a 20% chance of luck and at least 60% precision, but few companies. Worth tracking." },
  hypothesis: { label: "Hypothesis", help: "Seen at a few customers; the gap could easily be chance. A story, not evidence." },
};

export const labelWords = (l: string) => LABEL_WORDS[l] ?? { label: l, help: "" };

/** "7 of 9 companies with this bought (precision 78%)" */
export function precisionWords(p: Pick<DealPattern, "customers_with" | "controls_with" | "precision" | "paired_customers_with">): string {
  const c = p.paired_customers_with ?? p.customers_with;
  const n = c + p.controls_with;
  return `${c} of ${n} ${n === 1 ? "company" : "companies"} with this bought (precision ${Math.round(p.precision * 100)}%)`;
}

/** "seen at Itaú, Mercedes-Benz, GE Aerospace and 4 more" */
export function seenAtWords(p: DealPattern, max = 3): string {
  const names = p.examples.map((e) => e.customer);
  const extra = p.customers_with - Math.min(names.length, max);
  const shown = names.slice(0, max);
  if (!shown.length) return "";
  return `seen at ${shown.join(", ")}${extra > 0 ? ` and ${extra} more` : ""}`;
}

export function leadWords(days: number | null | undefined): string {
  if (!days && days !== 0) return "";
  const m = Math.round(days / 30);
  return m < 1 ? "completes in the weeks before they buy" : `completes about ${m} month${m === 1 ? "" : "s"} before they buy`;
}

/* ---------------------------------------------------------------- the match rule (transcript of patterns.match_pattern) */

export interface FeedEvent {
  feature?: string | null;
  signal?: string | null;
  date: string | null | undefined;
  title?: string | null;
  url?: string | null;
}

/** The tracker's five signals name the same things as pattern features; the backtest's name for a headcount fall differs. */
const FEATURE_ALIAS: Record<string, string> = { hiring_freeze_or_cut: "headcount_cut" };

const day = (iso: string) => new Date(`${iso.slice(0, 10)}T12:00:00Z`).getTime();
const daysBetween = (a: string, b: string) => Math.round((day(b) - day(a)) / 86400_000);

type Ev = { feature: string; date: string; title: string; url: string | null };

export function eventsByFeature(events: FeedEvent[], windowDays: number, end: string): Record<string, Ev[]> {
  const endMs = day(end);
  const startMs = endMs - windowDays * 86400_000;
  const by: Record<string, Ev[]> = {};
  for (const e of events) {
    const raw = e.feature ?? e.signal ?? "";
    const f = FEATURE_ALIAS[raw] ?? raw;
    if (!f || !e.date) continue;
    const t = day(e.date);
    if (Number.isNaN(t) || t < startMs || t > endMs) continue;
    (by[f] ??= []).push({ feature: f, date: e.date.slice(0, 10), title: e.title ?? "", url: e.url ?? null });
  }
  for (const rows of Object.values(by)) rows.sort((a, b) => a.date.localeCompare(b.date));
  return by;
}

/** Unordered: the first event of each feature. Ordered (two features): the earliest B that follows some A by 0..gap days. */
export function matchPattern(by: Record<string, Ev[]>, features: string[], ordered: boolean, gapDays: number): Ev[] | null {
  const rows = features.map((f) => by[f] ?? []);
  if (rows.some((r) => !r.length)) return null;
  if (!ordered) return rows.map((r) => r[0]);
  const [as, bs] = rows;
  let best: [Ev, Ev] | null = null;
  for (const b of bs) {
    for (const a of as) {
      const delta = daysBetween(a.date, b.date);
      if (delta >= 0 && delta <= gapDays && a !== b) {
        if (!best || b.date < best[1].date) best = [a, b];
        break;
      }
    }
  }
  return best;
}

export interface PatternMatch {
  pattern: DealPattern;
  matched_on: string;
  events: Ev[];
}

/** Every pattern in the document that a company's dated events satisfy, best precision first. */
export function matchPatterns(events: FeedEvent[], doc: PatternsDoc | null | undefined, end: string = new Date().toISOString(), windowDays?: number): PatternMatch[] {
  if (!doc?.patterns?.length) return [];
  const out: PatternMatch[] = [];
  for (const p of doc.patterns) {
    const by = eventsByFeature(events, windowDays ?? p.window_days ?? 180, end);
    const m = matchPattern(by, p.features, p.ordered, p.gap_days ?? 90);
    if (m) out.push({ pattern: p, matched_on: m.map((e) => e.date).sort().at(-1) ?? "", events: m });
  }
  return out.sort((a, b) => b.pattern.precision - a.pattern.precision || b.pattern.customers_with - a.pattern.customers_with);
}

/* ---------------------------------------------------------------- transport */

const enc = encodeURIComponent;
const NOT_THERE = new Set([0, 404, 405, 501, 502, 503]);

async function live<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) }, cache: "no-store" });
  } catch (e) {
    throw new ApiError(0, `API unreachable at ${API_URL} (${(e as Error).message})`);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const b = (await res.json()) as { detail?: unknown };
      if (typeof b.detail === "string") detail = b.detail;
      else if (b.detail) detail = JSON.stringify(b.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

async function fixture<T>(file: string): Promise<T | null> {
  const res = await fetch(`/data/${file}`, { cache: "no-store" }).catch(() => null);
  if (!res) return null;
  if (res.status === 401) throw new ApiError(401, "Session expired: sign in again");
  if (!res.ok) return null;
  return (await res.json()) as T;
}

async function either<T>(liveCall: () => Promise<T>, local: () => Promise<T>): Promise<T> {
  if (isStatic()) return local();
  try {
    return await liveCall();
  } catch (e) {
    if (e instanceof ApiError && NOT_THERE.has(e.status)) return local();
    throw e;
  }
}

let usedFixtures = false;
export const patternsUseFixtures = () => usedFixtures || isStatic();

/* ---------------------------------------------------------------- fixture-backed document and screen */

const EMPTY: PatternsDoc = { generated_at: null, universe: { customers: 0, controls: 0 }, patterns: [] };
let docCache: Promise<PatternsDoc> | null = null;

async function localDoc(): Promise<PatternsDoc> {
  usedFixtures = true;
  docCache ??= fixture<PatternsDoc>("signals/patterns.json").then((d) => d ?? EMPTY);
  return docCache;
}

interface PoolHit {
  signal: string;
  date: string | null;
  url: string | null;
  text: string;
}
interface PoolCompany {
  fortune_rank: number | null;
  name: string;
  domain: string;
  industry: string | null;
  matched: { signal: string; hits: PoolHit[] }[];
}
interface Pool {
  as_of: string;
  companies: PoolCompany[];
}

function readLocal<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}
function writeLocal(key: string, value: unknown): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* private window */
  }
}
const SCREENS_KEY = (rep: string | null | undefined) => `cog.patterns.screens.${rep || "default"}`;

interface LocalScreen {
  id: string;
  params: ScreenParams;
  started_at: string;
}

async function poolScreen(params: ScreenParams, doc: PatternsDoc): Promise<{ rows: PatternScreenRow[]; companies: number; end: string }> {
  const pattern = doc.patterns.find((p) => p.id === params.pattern_id);
  const pool = await fixture<Pool>("screener/pool.json");
  if (!pattern || !pool) return { rows: [], companies: 0, end: new Date().toISOString().slice(0, 10) };
  let companies = pool.companies;
  if (params.universe === "domains") {
    const want = new Set((params.domains ?? []).map((d) => d.toLowerCase()));
    companies = companies.filter((c) => want.has(c.domain));
  } else if (params.universe === "fortune1000") {
    companies = [...companies].sort((a, b) => (a.fortune_rank ?? 9999) - (b.fortune_rank ?? 9999));
  }
  companies = companies.slice(0, params.limit);
  const rows: PatternScreenRow[] = [];
  for (const c of companies) {
    const events: FeedEvent[] = c.matched.flatMap((m) => m.hits.map((h) => ({ signal: m.signal, date: h.date, title: h.text, url: h.url })));
    const by = eventsByFeature(events, pattern.window_days ?? 180, pool.as_of);
    const m = matchPattern(by, pattern.features, pattern.ordered, pattern.gap_days ?? 90);
    if (!m) continue;
    rows.push({
      domain: c.domain,
      name: c.name,
      fortune_rank: c.fortune_rank,
      industry: c.industry,
      pattern_id: pattern.id,
      matched_on: m.map((e) => e.date).sort().at(-1) ?? "",
      events: m.map((e) => ({ feature: e.feature, label: doc.features?.[e.feature]?.label ?? e.feature, date: e.date, title: e.title, url: e.url })),
      features_present: Object.keys(by).sort(),
    });
  }
  rows.sort((a, b) => b.matched_on.localeCompare(a.matched_on));
  return { rows, companies: companies.length, end: pool.as_of };
}

/** Pattern searches the API ran before the export (context/signals/pattern_screens), shipped as fixtures. */
let savedCache: Promise<PatternScreen[]> | null = null;
async function savedScreens(): Promise<PatternScreen[]> {
  savedCache ??= fixture<PatternScreen[]>("signals/pattern_screens.json").then((d) => d ?? []);
  return savedCache;
}
async function savedScreen(id: string): Promise<PatternScreen> {
  const doc = await fixture<PatternScreen>(`signals/pattern_screens/${enc(id)}.json`);
  if (!doc) throw new ApiError(404, "That search is not in the export.");
  return { ...doc, fixture: true };
}

async function localScreen(id: string, rep: string | null | undefined): Promise<PatternScreen> {
  usedFixtures = true;
  const rec = readLocal<LocalScreen[]>(SCREENS_KEY(rep), []).find((r) => r.id === id);
  if (!rec) throw new ApiError(404, "That search is no longer saved in this browser.");
  const doc = await localDoc();
  const pattern = doc.patterns.find((p) => p.id === rec.params.pattern_id);
  if (!(await fixture<Pool>("screener/pool.json"))) {
    // nothing to search over without the API: say so instead of reporting zero matches
    return {
      fixture: true, id, status: "failed", params: rec.params, pattern_name: pattern?.name ?? rec.params.pattern_id, pattern,
      progress: { done: 0, total: 0 }, window_start: null, window_end: null, companies: 0, credits_used: 0,
      started_at: rec.started_at, finished_at: rec.started_at, notes: [], results: [],
      error: "A new search needs the API, which this demo does not run. The searches listed under Recent pattern searches ran for real; open one of those.",
    };
  }
  const { rows, companies, end } = await poolScreen(rec.params, doc);
  return {
    fixture: true,
    id,
    status: "done",
    params: rec.params,
    pattern_name: pattern?.name ?? rec.params.pattern_id,
    pattern,
    progress: { done: companies, total: companies },
    window_start: null,
    window_end: end,
    companies,
    credits_used: 0,
    started_at: rec.started_at,
    finished_at: rec.started_at,
    error: null,
    notes: ["Sample results from saved research. A live search replaces them once the API is running."],
    results: rows,
  };
}

async function localStart(params: ScreenParams): Promise<{ id: string; status: ScreenStatus }> {
  usedFixtures = true;
  const rec: LocalScreen = { id: `local-pat-${Date.now().toString(36)}`, params, started_at: new Date().toISOString() };
  writeLocal(SCREENS_KEY(params.rep), [rec, ...readLocal<LocalScreen[]>(SCREENS_KEY(params.rep), [])].slice(0, 12));
  return { id: rec.id, status: "queued" };
}

async function localList(rep: string | null | undefined): Promise<PatternScreen[]> {
  const recs = readLocal<LocalScreen[]>(SCREENS_KEY(rep), []);
  const out = await Promise.all(recs.map((r) => localScreen(r.id, rep).catch(() => null)));
  return out.filter((s): s is PatternScreen => !!s).map((s) => ({ ...s, matched: s.results.length }));
}

const isLocal = (id: string) => id.startsWith("local-pat-");
const repQ = (rep: string | null | undefined) => (rep ? `?rep=${enc(rep)}` : "");

/* ---------------------------------------------------------------- the client */

export const patterns = {
  doc: () => either(() => live<PatternsDoc>("/signals/patterns"), localDoc),
  start: (p: ScreenParams) => either(() => live<{ id: string; status: ScreenStatus }>("/signals/patterns/screen", { method: "POST", body: JSON.stringify(p) }), () => localStart(p)),
  screen: (id: string, rep?: string | null) => (isLocal(id) ? localScreen(id, rep) : either(() => live<PatternScreen>(`/signals/patterns/screen/${enc(id)}`), () => savedScreen(id))),
  screens: async (rep?: string | null): Promise<PatternScreen[]> => {
    const liveRows = isStatic()
      ? await savedScreens()
      : await live<PatternScreen[]>(`/signals/patterns/screens${repQ(rep)}`).catch((e: unknown) => {
          if (e instanceof ApiError && NOT_THERE.has(e.status)) return null;
          throw e;
        });
    const local = await localList(rep);
    return [...(liveRows ?? []), ...local];
  },
};
