/**
 * Screener ("Find companies") and tracker ("Tracking") client.
 *
 * Live endpoints (ara/api.py): GET /screener/signals, POST /screener/estimate, POST /screener/runs,
 * GET /screener/runs/{id}, GET /screener/runs?rep=, GET|POST /tracker/companies?rep=, DELETE /tracker/companies/{domain}?rep=,
 * GET /tracker/companies/{domain}/updates?rep=&window=, POST /tracker/companies/{domain}/check?rep=.
 *
 * Until those exist (404/405/5xx), and always in static mode, the same calls are answered in the browser from the
 * fixtures under /data/screener and /data/tracker (all marked "fixture": true), with tracked companies and past
 * searches kept in localStorage per rep. A search in that mode replays over the fixture pool with a short fake
 * progress bar, so the screen behaves the same way it will against the API.
 */
import { API_URL, ApiError, isStatic } from "./api";

/* ---------------------------------------------------------------- types */

export type ScreenWindow = "7d" | "30d" | "90d" | "180d" | "365d";
export type Universe = "fortune1000" | "tracked" | "researched";
export type MatchMode = "any" | "all";
export type SignalStrength = "Strong" | "Weak" | "Hypothesis";

export interface ScreenerSignal {
  key: string;
  label: string;
  plain: string;
  strength: SignalStrength | string;
  lift: number | null;
  customers_seen: number | null;
  customers_total: number | null;
  lookalikes_seen: number | null;
  lead_days: number | null;
  windows: ScreenWindow[];
  credits_per_company: number;
}

export interface EstimateCall {
  signal: string;
  what: string;
  credits: number;
}

export interface Estimate {
  companies: number;
  credits_estimate: number;
  cached_share: number;
  calls: EstimateCall[];
}

export interface RunParams {
  signals: string[];
  window: ScreenWindow;
  universe: Universe;
  match: MatchMode;
  max_credits?: number | null;
  rep?: string | null;
}

export interface HitPerson {
  name: string;
  title: string | null;
  linkedin: string | null;
  started_on: string | null;
  photo?: string | null;
}

export interface Hit {
  signal: string;
  text: string;
  date: string | null;
  url: string | null;
  quote: string | null;
  person: HitPerson | null;
}

export interface MatchedSignal {
  signal: string;
  label: string;
  count: number;
  latest_date: string | null;
  hits: Hit[];
}

export interface ScreenerResult {
  fortune_rank: number | null;
  name: string;
  domain: string;
  industry: string | null;
  score: number;
  matched: MatchedSignal[];
  researched: boolean;
  tracked: boolean;
}

export type RunStatus = "queued" | "running" | "done" | "failed" | "capped";

export interface ScreenerRun {
  fixture?: boolean;
  run_id: string;
  status: RunStatus;
  progress: { done: number; total: number };
  params: RunParams;
  credits_used: number | null;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  results?: ScreenerResult[];
  /** Present on list rows when the API sends it. */
  result_count?: number;
}

export interface TopUpdate {
  title: string;
  date: string | null;
  signal: string;
}

export interface TrackedCompany {
  domain: string;
  name: string;
  tracked_at: string | null;
  last_checked: string | null;
  new_updates: number;
  top_update: TopUpdate | null;
}

export interface UpdatePerson {
  name: string;
  title: string | null;
  linkedin: string | null;
  photo?: string | null;
  started_on?: string | null;
}

export interface TrackerUpdate {
  id: string;
  signal: string;
  label: string;
  title: string;
  detail: string | null;
  date: string | null;
  source: { kind: string; url: string | null; quote: string | null };
  people: UpdatePerson[];
  relevance: { score: number; reasons: string[] };
  new: boolean;
}

export interface SuppressedItem {
  title: string;
  reason: string;
  date?: string | null;
  url?: string | null;
}

export interface UpdatesFeed {
  fixture?: boolean;
  domain: string;
  name: string;
  window: string;
  checked_at: string | null;
  updates: TrackerUpdate[];
  suppressed: SuppressedItem[];
  rules_version: string | null;
}

/* ---------------------------------------------------------------- plain words */

export const WINDOWS: { value: ScreenWindow; label: string; long: string; days: number }[] = [
  { value: "7d", label: "Week", long: "last week", days: 7 },
  { value: "30d", label: "Month", long: "last month", days: 30 },
  { value: "90d", label: "3 months", long: "last 3 months", days: 90 },
  { value: "180d", label: "6 months", long: "last 6 months", days: 180 },
  { value: "365d", label: "Year", long: "last year", days: 365 },
];
export const windowDays = (w: string) => WINDOWS.find((x) => x.value === w)?.days ?? (parseInt(w, 10) || 30);
export const windowWords = (w: string) => WINDOWS.find((x) => x.value === w)?.long ?? w;

export const UNIVERSES: { value: Universe; label: string; long: string }[] = [
  { value: "fortune1000", label: "Fortune 1000", long: "the Fortune 1000" },
  { value: "tracked", label: "I track", long: "companies you track" },
  { value: "researched", label: "I researched", long: "accounts you have researched" },
];

/** The relevance rules behind the Tracking feed, in plain words (mirrors the API's rules_version "relevance-v1"). */
export const RELEVANCE_RULES: string[] = [
  "A deal pattern comes first. When a company's updates complete a combination that preceded past deals (for example a new engineering leader, then an AI-first post within 90 days), the feed opens with 'Matches pattern X as of <date>' and that outranks any single update.",
  "It is one of the five signals that showed up before past deals: a new engineering leader, an AI-first mandate, a platform or developer experience team, an applied AI team, or efficiency pressure.",
  "It happened inside the window you picked, and we can put a date on it.",
  "We can link to where it came from: a job post, a LinkedIn post or profile, a filing or a news story.",
  "It is about engineering. New leaders must run engineering, platform or AI teams at Director level or above; security, legal and business leaders are left out.",
  "It is new to you. The same person under two signals is shown once, and we keep the three strongest updates per signal and merge the rest.",
];

/* ---------------------------------------------------------------- transport */

const enc = encodeURIComponent;
/** Statuses that mean "this API does not have the endpoint (yet)": answer locally instead. */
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
  if (res.status === 204) return undefined as T;
  const ct = res.headers.get("content-type") ?? "";
  return (ct.includes("application/json") ? await res.json() : undefined) as T;
}

async function fixture<T>(file: string): Promise<T | null> {
  const res = await fetch(`/data/${file}`, { cache: "no-store" }).catch(() => null);
  if (!res) return null;
  if (res.status === 401) throw new ApiError(401, "Session expired: sign in again");
  if (!res.ok) return null;
  return (await res.json()) as T;
}

/** The first of several exported files that exists (per-rep file, then the shared one), or null. */
async function firstFixture<T>(files: string[]): Promise<T | null> {
  for (const f of files) {
    const d = await fixture<T>(f);
    if (d !== null) return d;
  }
  return null;
}

/** `ara.export_static` writes the tracker per rep (tracker/companies/<rep>.json, tracker/updates/<rep>/<domain>.json);
 *  a rep without an export sees the shared sample (admin's), which the UI labels as sample data. */
const SAMPLE_REP = "admin";
const repsToTry = (rep: string | null | undefined) => [...new Set([rep, SAMPLE_REP].filter((r): r is string => !!r))];
const updatesFiles = (rep: string | null | undefined, domain: string) => [...repsToTry(rep).map((r) => `tracker/updates/${enc(r)}/${enc(domain)}.json`), `tracker/updates/${enc(domain)}.json`];

/** Live first; locally when static, or when the API does not have the route yet. */
async function either<T>(liveCall: () => Promise<T>, local: () => Promise<T>): Promise<T> {
  if (isStatic()) return local();
  try {
    return await liveCall();
  } catch (e) {
    if (e instanceof ApiError && NOT_THERE.has(e.status)) return local();
    throw e;
  }
}

const isLocalRun = (id: string) => id === "example" || id.startsWith("local-");

/** True when answers are coming from the fixtures (static mode, or the API has no screener yet). */
let usedFixtures = false;
export const screenerUsesFixtures = () => usedFixtures || isStatic();

/* ---------------------------------------------------------------- local storage */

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
    /* private window: keep going in memory */
  }
}
const repKey = (rep: string | null | undefined) => rep || "default";
const RUNS_KEY = (rep: string | null | undefined) => `cog.screener.runs.${repKey(rep)}`;
const TRACK_KEY = (rep: string | null | undefined) => `cog.tracker.${repKey(rep)}`;
const SEEN_KEY = (rep: string | null | undefined) => `cog.tracker.seen.${repKey(rep)}`;
/** Which export served the tracked list ("anmol", or the shared sample "admin"), so the feeds read the same one. */
const SRC_KEY = (rep: string | null | undefined) => `cog.tracker.src.${repKey(rep)}`;
/** Domains whose feed the export holds; a company tracked only in this browser has no feed to fetch. */
const SEEDED_KEY = (rep: string | null | undefined) => `cog.tracker.seeded.${repKey(rep)}`;

/* ---------------------------------------------------------------- fixture-backed screener */

interface PoolCompany {
  fortune_rank: number | null;
  name: string;
  domain: string;
  industry: string | null;
  researched: boolean;
  matched: { signal: string; label: string; hits: Hit[] }[];
}
interface Pool {
  as_of: string;
  companies: PoolCompany[];
}

let poolCache: Promise<Pool | null> | null = null;
const loadPool = () => (poolCache ??= fixture<Pool>("screener/pool.json"));
let signalsCache: Promise<ScreenerSignal[]> | null = null;

async function localSignals(): Promise<ScreenerSignal[]> {
  usedFixtures = true;
  signalsCache ??= fixture<ScreenerSignal[] | { signals: ScreenerSignal[] }>("screener/signals.json").then((d) => (Array.isArray(d) ? d : (d?.signals ?? [])));
  return signalsCache;
}

const CALL_WORDS: Record<string, string> = {
  new_leader_champion_role: "People search: VP, Director and C-level engineering leaders who started in the window",
  ai_native_mandate: "Post search: employees writing about going AI-first or using coding agents",
  devex_platform_org: "People search: platform, developer experience and productivity leaders",
  applied_ai_team: "People search: applied AI and AI engineering leaders",
  efficiency_pressure: "Headcount history and filings (mostly cached from the weekly refresh)",
};

async function universeSize(universe: Universe, rep: string | null | undefined): Promise<number> {
  if (universe === "tracked") return (await localTracked(rep)).length;
  if (universe === "researched") {
    const rows = await fixture<{ latest_run: unknown; run_count: number }[]>("accounts.json");
    return (rows ?? []).filter((r) => r.latest_run || r.run_count > 0).length;
  }
  return 1000;
}

async function localEstimate(p: RunParams): Promise<Estimate> {
  const sigs = await localSignals();
  const companies = await universeSize(p.universe, p.rep);
  const cached = p.universe === "fortune1000" ? 0.35 : 0.2;
  const calls = p.signals.map((k) => {
    const s = sigs.find((x) => x.key === k);
    return { signal: k, what: CALL_WORDS[k] ?? s?.label ?? k, credits: Math.round((s?.credits_per_company ?? 0.05) * companies * (1 - cached) * 10) / 10 };
  });
  return { companies, credits_estimate: Math.round(calls.reduce((n, c) => n + c.credits, 0)), cached_share: cached, calls };
}

interface LocalRunRecord {
  run_id: string;
  params: RunParams;
  started_at: string;
  total: number;
  estimate: number;
}

const RUN_MS = 4200;

function scoreOf(matched: MatchedSignal[], selected: string[], sigs: ScreenerSignal[]): number {
  const w = (k: string) => Math.min(1.5, sigs.find((s) => s.key === k)?.lift ?? 1);
  const total = selected.reduce((n, k) => n + w(k), 0);
  const got = matched.reduce((n, m) => n + w(m.signal) * Math.sqrt(Math.min(m.count, 3) / 3), 0);
  return total ? Math.round((100 * got) / total) : 0;
}

async function poolResults(p: RunParams, rep: string | null | undefined): Promise<ScreenerResult[]> {
  const [pool, sigs, tracked] = await Promise.all([loadPool(), localSignals(), localTracked(rep)]);
  if (!pool) return [];
  const asOf = new Date(`${pool.as_of}T12:00:00Z`).getTime();
  const cutoff = asOf - windowDays(p.window) * 86400_000;
  const trackedSet = new Set(tracked.map((t) => t.domain));
  const out: ScreenerResult[] = [];
  for (const c of pool.companies) {
    if (p.universe === "tracked" && !trackedSet.has(c.domain)) continue;
    if (p.universe === "researched" && !c.researched) continue;
    const matched: MatchedSignal[] = [];
    for (const m of c.matched) {
      if (!p.signals.includes(m.signal)) continue;
      const hits = m.hits.filter((h) => h.date && new Date(`${h.date.slice(0, 10)}T12:00:00Z`).getTime() >= cutoff).sort((a, b) => (b.date ?? "").localeCompare(a.date ?? ""));
      if (hits.length) matched.push({ signal: m.signal, label: m.label, count: hits.length, latest_date: hits[0].date, hits: hits.slice(0, 5) });
    }
    if (!matched.length) continue;
    if (p.match === "all" && matched.length < p.signals.length) continue;
    out.push({ fortune_rank: c.fortune_rank, name: c.name, domain: c.domain, industry: c.industry, score: scoreOf(matched, p.signals, sigs), matched, researched: c.researched, tracked: trackedSet.has(c.domain) });
  }
  return out.sort((a, b) => b.score - a.score || (a.fortune_rank ?? 9999) - (b.fortune_rank ?? 9999));
}

/** The one finished search the export ships (screener/runs/example.json); reachable as "example" or by its own run_id. */
let exampleCache: Promise<ScreenerRun | null> | null = null;
const loadExample = () => (exampleCache ??= fixture<ScreenerRun>("screener/runs/example.json"));

async function localRun(id: string, rep: string | null | undefined): Promise<ScreenerRun> {
  usedFixtures = true;
  const ex = await loadExample();
  if (id === "example" || (ex && ex.run_id === id)) {
    if (!ex) throw new ApiError(404, "No example search in the export.");
    return ex;
  }
  const rec = readLocal<LocalRunRecord[]>(RUNS_KEY(rep), []).find((r) => r.run_id === id);
  if (!rec) throw new ApiError(404, "That search is no longer saved in this browser.");
  const frac = Math.min(1, (Date.now() - new Date(rec.started_at).getTime()) / RUN_MS);
  const done = frac >= 1;
  if (done && !(await loadPool())) {
    // the demo export carries the saved run but no company pool to search, so a new search cannot be replayed here
    return {
      fixture: true, run_id: rec.run_id, status: "failed", progress: { done: 0, total: rec.total }, params: rec.params,
      credits_used: 0, started_at: rec.started_at, finished_at: new Date().toISOString(), results: [],
      error: "A live search needs the screener service, which this demo does not run. Open the saved search in the list for a real result.",
    };
  }
  return {
    fixture: true,
    run_id: rec.run_id,
    status: done ? "done" : frac < 0.08 ? "queued" : "running",
    progress: { done: Math.round(rec.total * frac), total: rec.total },
    params: rec.params,
    credits_used: Math.round(rec.estimate * frac * 0.92 * 10) / 10,
    started_at: rec.started_at,
    finished_at: done ? new Date(new Date(rec.started_at).getTime() + RUN_MS).toISOString() : null,
    error: null,
    results: done ? await poolResults(rec.params, rep) : [],
  };
}

async function localStart(p: RunParams): Promise<{ run_id: string; status: RunStatus }> {
  usedFixtures = true;
  const est = await localEstimate(p);
  const rec: LocalRunRecord = { run_id: `local-${Date.now().toString(36)}`, params: p, started_at: new Date().toISOString(), total: est.companies, estimate: est.credits_estimate };
  writeLocal(RUNS_KEY(p.rep), [rec, ...readLocal<LocalRunRecord[]>(RUNS_KEY(p.rep), [])].slice(0, 12));
  return { run_id: rec.run_id, status: "queued" };
}

async function localRuns(rep: string | null | undefined): Promise<ScreenerRun[]> {
  usedFixtures = true;
  const recs = readLocal<LocalRunRecord[]>(RUNS_KEY(rep), []);
  const runs = await Promise.all(recs.map((r) => localRun(r.run_id, rep).catch(() => null)));
  const ex = await localRun("example", rep).catch(() => null);
  return [...runs, ex].filter((r): r is ScreenerRun => !!r).map((r) => ({ ...r, result_count: r.results?.length ?? 0 }));
}

/* ---------------------------------------------------------------- fixture-backed tracker */

interface TrackRecord {
  domain: string;
  name: string;
  tracked_at: string;
}

async function localTracked(rep: string | null | undefined): Promise<TrackRecord[]> {
  const have = readLocal<TrackRecord[] | null>(TRACK_KEY(rep), null);
  if (have) return have;
  let seed: TrackedCompany[] | { companies: TrackedCompany[] } | null = null;
  for (const r of repsToTry(rep)) {
    seed = await fixture<TrackedCompany[] | { companies: TrackedCompany[] }>(`tracker/companies/${enc(r)}.json`);
    if (seed) {
      writeLocal(SRC_KEY(rep), r); // the feeds read the same export, without probing for a per-rep file again
      break;
    }
  }
  seed ??= await fixture<TrackedCompany[] | { companies: TrackedCompany[] }>("tracker/companies.json");
  const rows = (Array.isArray(seed) ? seed : (seed?.companies ?? [])).map((c) => ({ domain: c.domain, name: c.name, tracked_at: c.tracked_at ?? new Date().toISOString() }));
  writeLocal(TRACK_KEY(rep), rows);
  writeLocal(SEEDED_KEY(rep), rows.map((r) => r.domain)); // only these have an exported feed; others are tracked in this browser alone
  return rows;
}

async function localFeed(rep: string | null | undefined, domain: string, name: string | null, window: ScreenWindow): Promise<UpdatesFeed> {
  const src = readLocal<string | null>(SRC_KEY(rep), null);
  const seeded = readLocal<string[] | null>(SEEDED_KEY(rep), null);
  const f = seeded && !seeded.includes(domain) ? null : await firstFixture<UpdatesFeed>(src ? [`tracker/updates/${enc(src)}/${enc(domain)}.json`] : updatesFiles(rep, domain));
  const seen = readLocal<Record<string, string>>(SEEN_KEY(rep), {});
  const base: UpdatesFeed = f ?? { fixture: true, domain, name: name ?? domain, window, checked_at: null, updates: [], suppressed: [], rules_version: "relevance-v1" };
  const asOf = new Date(base.checked_at ?? Date.now()).getTime();
  const inWindow = (d: string | null | undefined) => !d || new Date(`${d.slice(0, 10)}T12:00:00Z`).getTime() >= asOf - windowDays(window) * 86400_000;
  return {
    ...base,
    fixture: true,
    window,
    updates: base.updates.filter((u) => inWindow(u.date)).map((u) => ({ ...u, new: u.new && !seen[domain] })),
    suppressed: base.suppressed.filter((s) => inWindow(s.date)),
  };
}

async function localCompanies(rep: string | null | undefined): Promise<TrackedCompany[]> {
  usedFixtures = true;
  const rows = await localTracked(rep);
  return Promise.all(
    rows.map(async (r) => {
      const feed = await localFeed(rep, r.domain, r.name, "30d");
      const top = [...feed.updates].sort((a, b) => Number(b.new) - Number(a.new) || b.relevance.score - a.relevance.score)[0] ?? null;
      return {
        domain: r.domain,
        name: r.name,
        tracked_at: r.tracked_at,
        last_checked: feed.checked_at,
        new_updates: feed.updates.filter((u) => u.new).length,
        top_update: top ? { title: top.title, date: top.date, signal: top.signal } : null,
      };
    }),
  );
}

/* ---------------------------------------------------------------- the client */

const repQ = (rep: string | null | undefined) => (rep ? `?rep=${enc(rep)}` : "");

export const screener = {
  signals: () =>
    either(
      () => live<ScreenerSignal[] | { signals: ScreenerSignal[] }>("/screener/signals").then((d) => (Array.isArray(d) ? d : d.signals)),
      localSignals,
    ),
  estimate: (p: RunParams) => either(() => live<Estimate>("/screener/estimate", { method: "POST", body: JSON.stringify(p) }), () => localEstimate(p)),
  start: (p: RunParams) =>
    either(() => live<{ run_id: string; status: RunStatus }>("/screener/runs", { method: "POST", body: JSON.stringify(p) }), () => localStart(p)),
  run: (id: string, rep?: string | null) => (isLocalRun(id) ? localRun(id, rep) : either(() => live<ScreenerRun>(`/screener/runs/${enc(id)}`), () => localRun(id, rep))),
  runs: async (rep?: string | null) => {
    const liveRuns = isStatic()
      ? null
      : await live<ScreenerRun[] | { runs: ScreenerRun[] }>(`/screener/runs${repQ(rep)}`)
          .then((d) => (Array.isArray(d) ? d : d.runs))
          .catch((e: unknown) => {
            if (e instanceof ApiError && NOT_THERE.has(e.status)) return null;
            throw e;
          });
    if (!liveRuns) return localRuns(rep);
    // Searches run against the fixtures in this browser (before the API had a screener) stay listed after the API's.
    const local = readLocal<LocalRunRecord[]>(RUNS_KEY(rep), []).length ? await localRuns(rep) : [];
    const exampleId = (await loadExample())?.run_id ?? "example";
    return [...liveRuns, ...local.filter((r) => r.run_id !== exampleId && r.run_id !== "example")];
  },
};

export const tracker = {
  companies: (rep: string | null | undefined) => either(() => live<TrackedCompany[] | { companies: TrackedCompany[] }>(`/tracker/companies${repQ(rep)}`).then((d) => (Array.isArray(d) ? d : d.companies)), () => localCompanies(rep)),
  track: (rep: string | null | undefined, domain: string, name?: string | null) =>
    either(
      () => live<unknown>(`/tracker/companies${repQ(rep)}`, { method: "POST", body: JSON.stringify({ domain, name: name ?? undefined }) }).then(() => undefined),
      async () => {
        const rows = await localTracked(rep);
        if (!rows.some((r) => r.domain === domain)) writeLocal(TRACK_KEY(rep), [{ domain, name: name ?? domain, tracked_at: new Date().toISOString() }, ...rows]);
      },
    ),
  untrack: (rep: string | null | undefined, domain: string) =>
    either(
      () => live<unknown>(`/tracker/companies/${enc(domain)}${repQ(rep)}`, { method: "DELETE" }).then(() => undefined),
      async () => {
        writeLocal(TRACK_KEY(rep), (await localTracked(rep)).filter((r) => r.domain !== domain));
      },
    ),
  updates: (rep: string | null | undefined, domain: string, window: ScreenWindow, name?: string | null) =>
    either(
      () => live<UpdatesFeed>(`/tracker/companies/${enc(domain)}/updates?${rep ? `rep=${enc(rep)}&` : ""}window=${enc(window)}`),
      () => localFeed(rep, domain, name ?? null, window),
    ),
  /** Fixture mode: "seen" is remembered in this browser so the New badges clear once the rep has looked. */
  markSeen: (rep: string | null | undefined, domain: string) => {
    const seen = readLocal<Record<string, string>>(SEEN_KEY(rep), {});
    if (seen[domain]) return;
    writeLocal(SEEN_KEY(rep), { ...seen, [domain]: new Date().toISOString() });
  },
  /** Returns null when there is no live API to check with (fixture mode). */
  check: (rep: string | null | undefined, domain: string) =>
    either(
      () => live<UpdatesFeed | unknown>(`/tracker/companies/${enc(domain)}/check${repQ(rep)}`, { method: "POST" }).then(() => true as boolean | null),
      async () => null as boolean | null,
    ),
};
