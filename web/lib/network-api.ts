/**
 * Client for the relationship-map routes (ara/network/routes.py), with a static mode so the demo works on Vercel
 * without the API:
 *   - a dropped Connections.csv is parsed in the browser (web/lib/network.ts), kept in localStorage and laid out
 *     client-side; the exported /data/reps/<rep>/network.json is the fallback when nothing was dropped;
 *   - "Ask your network" degrades to a keyword match over the roster lines;
 *   - warm paths come from /data/accounts/<domain>/warm-paths.json, or are computed client-side (first_degree,
 *     connection_alumni, connection_bridge) against the account's exported contacts when the map is a local upload.
 * Live first; a network error on a live call falls back to the static path for that call.
 */
import { API_URL, ApiError, isStatic, type Account, type Contact, type Evidence, type RelationshipEdge, type WarmPath } from "@/lib/api";
import {
  assignGroups, companyKey, connectedDate, currentCompany, currentTitle, linkedinSlug, parseConnectionsCsv, rosterLine, viewCounts,
  type Connection, type Layout, type NetworkMap, type View,
} from "@/lib/network";

export type NetWarmPath = WarmPath;
export const OWN_TYPES = new Set(["first_degree", "connection_alumni", "connection_bridge", "second_degree", "shared_background", "mutual_connection", "profile_similarity"]);

export interface NetworkStats {
  connections: number; second: number; companies: number; enriched: number; done: number; total: number; credits: number; enriched_at: string | null;
}
export interface NetworkPayload {
  rep_id: string; owner: string | null; uploaded_at: string | null; file: string | null; icp: string | null;
  stats: NetworkStats;
  enrich: NetworkMap["enrich"]; second: NetworkMap["second"];
  counts: Record<View, number>;
  views: Partial<Record<View, Layout>>;
  connections: Connection[];
  logos: NetworkMap["logos"];
  source?: "live" | "local" | "export";
}
export interface WarmPathsPayload {
  domain: string; rep: string | null; run_id: string | null; account: Account; contacts: Contact[];
  warm_paths: NetWarmPath[]; network_paths: NetWarmPath[]; edges: RelationshipEdge[];
  network: { connections: number; done: number; second: number } | null;
  source?: "live" | "local" | "export";
}
export interface AskResult { answer: string; ids: string[]; source?: "live" | "local" }
export interface EnrichResult { updated: string[]; credits: number; throttled: boolean; done: number; total: number; stats: NetworkStats; updated_rows: Connection[] }

const enc = encodeURIComponent;
const KEY = (rep: string) => `ara.network.${rep}`;

/* ---------------------------------------------------------------- transport */
async function live<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, cache: "no-store" });
  } catch (e) {
    throw new ApiError(0, `API unreachable at ${API_URL} (${(e as Error).message})`);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try { const b = (await res.json()) as { detail?: unknown }; if (typeof b.detail === "string") detail = b.detail; else if (b.detail) detail = JSON.stringify(b.detail); } catch { /* ignore */ }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}
async function staticGet<T>(file: string): Promise<T | null> {
  try {
    const res = await fetch(`/data/${file}`, { cache: "no-store" });
    if (res.status === 401) throw new ApiError(401, "Session expired: sign in again");
    if (!res.ok) return null;
    return (await res.json()) as T;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    return null;
  }
}
const offline = (e: unknown) => e instanceof ApiError && e.status === 0;

/* ---------------------------------------------------------------- local map */
export function loadLocal(rep: string): NetworkMap | null {
  try {
    const raw = window.localStorage.getItem(KEY(rep));
    if (!raw) return null;
    const m = JSON.parse(raw) as NetworkMap;
    return Array.isArray(m.connections) && m.connections.length ? m : null;
  } catch { return null; }
}
function saveLocal(m: NetworkMap): boolean {
  try { window.localStorage.setItem(KEY(m.rep_id), JSON.stringify(m)); return true; } catch { return false; }
}
export function clearLocal(rep: string): void {
  try { window.localStorage.removeItem(KEY(rep)); } catch { /* ignore */ }
}

/** The GET /reps/{rep}/network shape, computed in the browser (mirror of ara.network.routes.network_payload). */
export function buildPayload(m: NetworkMap, source: NetworkPayload["source"] = "local"): NetworkPayload {
  const first = m.connections.filter((c) => c.degree === 1);
  const done = first.filter((c) => c.enriched !== null && !(c.enriched.status === "error" && (c.enriched.tries ?? 1) < 6)).length;
  const companies = new Set(first.map((c) => companyKey(c.company)).filter(Boolean));
  /* no layouts here: the canvas lays out only the people it shows, and laying out every view of a 2,500-person
   * export froze the page */
  const views: Partial<Record<View, Layout>> = {};
  return {
    rep_id: m.rep_id, owner: m.owner, uploaded_at: m.uploaded_at, file: m.file, icp: m.icp ?? null,
    stats: { connections: first.length, second: m.connections.length - first.length, companies: companies.size,
      enriched: first.filter((c) => c.enriched?.status === "matched").length, done, total: first.length, credits: m.enrich.credits, enriched_at: m.enrich.at },
    enrich: { ...m.enrich, done, total: first.length }, second: m.second, counts: viewCounts(m.connections), views,
    connections: m.connections, logos: m.logos ?? {}, source,
  };
}

/* ---------------------------------------------------------------- reads */
export async function fetchNetwork(rep: string): Promise<NetworkPayload> {
  const local = typeof window !== "undefined" ? loadLocal(rep) : null;
  if (!isStatic()) {
    try {
      const p = await live<NetworkPayload>(`/reps/${enc(rep)}/network`);
      if (p.connections.length || !local) return { ...p, source: "live" };
    } catch (e) {
      if (!offline(e)) throw e;
    }
  }
  if (local) return buildPayload(local, "local");
  const exported = await staticGet<NetworkPayload>(`reps/${enc(rep)}/network.json`);
  if (exported) return { ...exported, source: "export" };
  return buildPayload({ rep_id: rep, owner: null, uploaded_at: null, file: null, connections: [], enrich: { done: 0, total: 0, credits: 0, at: null }, second: { at: null, question: null, count: 0 } }, "local");
}

/* ---------------------------------------------------------------- import */
export async function importNetwork(rep: string, file: File, owner?: string | null): Promise<NetworkPayload> {
  const text = await file.text();
  const { connections } = parseConnectionsCsv(text); // validates the file before anything leaves the browser
  if (!connections.length) throw new ApiError(422, "No connections found in that file.");
  if (!isStatic()) {
    try {
      const fd = new FormData();
      fd.append("file", file, file.name);
      if (owner) fd.append("owner", owner);
      const p = await live<NetworkPayload>(`/reps/${enc(rep)}/network/import`, { method: "POST", body: fd });
      clearLocal(rep);
      return { ...p, source: "live" };
    } catch (e) {
      if (!offline(e)) throw e;
    }
  }
  const m: NetworkMap = { rep_id: rep, owner: owner ?? rep, uploaded_at: new Date().toISOString(), file: file.name, connections,
    enrich: { done: 0, total: connections.length, credits: 0, at: null }, second: { at: null, question: null, count: 0 } };
  saveLocal(m);
  return buildPayload(m, "local");
}

/* ---------------------------------------------------------------- enrich (live only) */
export async function enrichNetwork(rep: string, body: { limit?: number; for_account?: string | null; second_degree?: boolean }): Promise<EnrichResult> {
  if (isStatic()) throw new ApiError(0, "Enrichment spends Crustdata credits and needs the API (static demo).");
  return live<EnrichResult>(`/reps/${enc(rep)}/network/enrich`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

/* ---------------------------------------------------------------- ask */
const STOP = new Set(["who", "what", "which", "the", "and", "are", "for", "with", "that", "this", "from", "have", "has", "people", "everyone", "anyone", "all", "my", "our", "in", "at", "of", "to", "a", "an", "is", "me", "show", "find", "list", "works", "work", "working", "someone"]);
export function keywordAsk(connections: Connection[], question: string): AskResult {
  const toks = question.toLowerCase().split(/[^a-z0-9+#]+/).filter((t) => t.length >= 2 && !STOP.has(t));
  const scored = connections.map((c) => { const line = rosterLine(c).toLowerCase(); return { c, n: toks.filter((t) => line.includes(t)).length }; });
  const best = Math.max(0, ...scored.map((s) => s.n));
  const ids = best ? scored.filter((s) => s.n === best).map((s) => s.c.id) : [];
  const names = ids.slice(0, 4).map((id) => { const c = connections.find((x) => x.id === id)!; return `${c.first || c.name}${currentCompany(c) ? ` (${currentCompany(c)})` : ""}`; });
  const answer = ids.length
    ? `${ids.length} of ${connections.length} people match "${toks.join(" ")}" by keyword: ${names.join(", ")}${ids.length > 4 ? " and others" : ""}. Connect the API for the model's read.`
    : `Nobody in these ${connections.length} people matches "${toks.join(" ")}" by keyword. Connect the API for the model's read.`;
  return { answer, ids, source: "local" };
}
export async function askNetwork(rep: string, question: string, connections: Connection[], local: boolean): Promise<AskResult> {
  if (!isStatic() && !local) {
    try {
      const r = await live<AskResult>(`/reps/${enc(rep)}/network/ask`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) });
      return { ...r, source: "live" };
    } catch (e) {
      if (!offline(e)) throw e;
    }
  }
  return keywordAsk(connections, question);
}

/* ---------------------------------------------------------------- warm paths */
export interface AccountBrief { account: Account; contacts: Contact[]; warm_paths: WarmPath[] }

export async function fetchWarmPaths(domain: string, rep: string, localMap: NetworkMap | null): Promise<WarmPathsPayload> {
  if (!isStatic() && !localMap) {
    try {
      const p = await live<WarmPathsPayload>(`/accounts/${enc(domain)}/warm-paths?rep=${enc(rep)}`);
      return { ...p, source: "live" };
    } catch (e) {
      if (!offline(e)) throw e;
    }
  }
  if (!localMap) {
    const exported = await staticGet<WarmPathsPayload>(`accounts/${enc(domain)}/warm-paths.json`);
    if (exported) return { ...exported, source: "export" };
  }
  const brief = await staticGet<AccountBrief>(`accounts/${enc(domain)}/brief.json`);
  if (!brief) throw new ApiError(404, `no exported data for ${domain}`);
  let map = localMap;
  if (!map) {
    const net = await staticGet<NetworkPayload>(`reps/${enc(rep)}/network.json`);
    map = net ? { rep_id: rep, owner: net.owner, uploaded_at: net.uploaded_at, file: net.file, connections: net.connections, enrich: net.enrich, second: net.second } : null;
  }
  const conns = map?.connections ?? [];
  const cust = await staticGet<{ customers: { name: string; domain: string }[] }>("customers.json");
  const { paths, edges } = computeClientPaths(conns, brief.account, brief.contacts, brief.warm_paths, rep, cust ? customerIndex(cust.customers) : undefined);
  const merged = mergePaths([...(brief.warm_paths as NetWarmPath[]), ...paths]);
  const first = conns.filter((c) => c.degree === 1);
  return { domain, rep, run_id: null, account: brief.account, contacts: brief.contacts, warm_paths: merged, network_paths: paths, edges,
    network: conns.length ? { connections: first.length, done: first.filter((c) => c.enriched).length, second: conns.length - first.length } : null, source: "local" };
}

/* Client-side port of ara/network/paths.py (static demo only; the Python module is the reference). Connection scores use
 * the same persona model as ara.researchers.org.score_persona, embedded below from context/personas.yaml. */
type PersonaModel = {
  role_order: string[]; roles: Record<string, { kw: [string, number][]; preferred: string[]; acceptable: string[] }>;
  exclusions: [string, number][]; seniority_weight: Record<string, number>; no_title_match_cap: number; seniority_rx: [string, string][];
};
/* PERSONAS:BEGIN (generated by python -m ara.network.persona_model --write) */
const PERSONAS: PersonaModel = {"role_order":["economic_buyer","champion","technical_evaluator","blocker","adjacent"],"roles":{"economic_buyer":{"kw":[["chief technology officer|\\bcto\\b",1.0],["chief information officer|\\bcio\\b",1.0],["chief digital (and|&)? ?(information )?officer|chief digital|\\bcdio\\b|\\bcdo\\b",1.0],["chief (software |enterprise |technology )?architect",0.9],["chief (software|engineering|technology|information|product and technology) officer",1.0],["(svp|evp|senior vice president|executive vice president)[, ]+(of )?(global )?(software )?(engineering|technology|information technology|\\bit\\b)",1.0],["(svp|evp|senior vice president|executive vice president)[, ]+(of )?(global )?(digital|software)",0.9],["\\b(chief (ai|artificial intelligence) (and|&) (data|technology) officer)\\b",0.8],["\\bpresident[, ]+(of )?(technology|engineering|digital)",0.8],["chief enterprise technology officer|chief enterprise technology",1.0]],"preferred":["CXO"],"acceptable":["Vice President"]},"champion":{"kw":[["developer experience|\\bdevex\\b|\\bdx\\b",1.0],["developer productivity|engineering productivity|developer (tools|tooling|platform)",1.0],["platform engineering|engineering platform|platforms? (and|&) (infrastructure|tools)|technology platforms",1.0],["engineering effectiveness|engineering excellence|engineering enablement|engineering operations|engineering systems",1.0],["cloud transformation|cloud (platform|engineering|infrastructure)|cloud (and|&) (devops|platform)",0.9],["site reliability|\\bsre\\b|\\bdevops\\b|reliability engineering",0.9],["applied ai|ai engineering|\\bai (platform|enablement|transformation|acceleration)\\b|generative ai|\\bgenai\\b|enterprise ai",0.95],["head of (software )?engineering|vp[, ]+(of )?(software )?engineering|vice president[, ]+(of )?(software )?engineering|director[, ]+(of )?(software )?engineering",0.85],["quality engineering|\\bqe\\b|test automation|software quality",0.8],["(technical|technology) chief of staff|chief of staff.*(technology|engineering|cto|cio)",0.8],["software (development|engineering)|digital engineering|product engineering",0.6],["(modernization|modernisation)|legacy (systems|platforms?)|mainframe",0.75]],"preferred":["Vice President","Director"],"acceptable":["CXO","Experienced Manager"]},"technical_evaluator":{"kw":[["chief software architect|chief architect|enterprise architect|solutions? architect|software architect|principal architect|technical architect",0.95],["(principal|staff|distinguished|senior principal|technical fellow|fellow)[, ]+(software |cloud |platform |data |ml |ai )?(engineer|developer|technologist)|technical fellow",0.9],["head of (ai|ml|machine learning|applied ai) engineering|director[, ]+(of )?(ai|ml|machine learning) engineering",0.9],["engineering manager|software engineering manager|development manager|manager[, ]+(of )?(software )?engineering",0.8],["technical (lead|leader)|tech lead|lead (software )?engineer",0.7],["\\barchitect(ure)?\\b",0.6]],"preferred":["Director","Senior","Strategic"],"acceptable":["Experienced Manager","Vice President","CXO"]},"blocker":{"kw":[["chief information security officer|\\bciso\\b|chief security officer|\\bcso\\b",1.0],["(vp|vice president|director|head)[, ]+(of )?(information |cyber|product |application |cloud )?security",1.0],["application security|\\bappsec\\b|product security|security architect|security engineering|cybersecurity|cyber security",0.9],["procurement|sourcing (manager|director|lead)|strategic sourcing|purchasing",0.9],["vendor management|supplier management|third[- ]party risk|vendor risk",0.9],["commercial counsel|(legal|general) counsel|contracts? (manager|director|counsel)|technology transactions",0.85],["ai governance|responsible ai|ai (risk|ethics|policy|compliance|assurance|safety)|model risk|trustworthy ai",1.0],["data (privacy|protection)|privacy (officer|counsel|engineering)|\\bgrc\\b|risk (and|&) compliance",0.8]],"preferred":["CXO","Vice President","Director"],"acceptable":["Experienced Manager","Senior"]},"adjacent":{"kw":[["(vp|vice president|director|head)[, ]+(of )?(data engineering|data platform|data (and|&) analytics|data science|analytics)",0.9],["head of (qa|quality assurance|testing)|(vp|director)[, ]+(of )?(qa|quality assurance|testing)",0.85],["head of it applications|(vp|director)[, ]+(of )?(it|enterprise) applications|enterprise (systems|applications)|business (systems|applications)",0.8],["offshore|global delivery|managed services|vendor (delivery|operations)",0.75],["chief ai officer|chief (artificial intelligence|data) officer|\\bcaio\\b",0.9],["head of innovation|(vp|director)[, ]+(of )?innovation|innovation (lab|office|program)",0.8],["transformation office|(digital|business|enterprise) transformation|transformation (lead|leader|program)",0.8],["chief data (and|&) analytics officer|data (and|&) ai",0.8],["product management|product owner",0.4]],"preferred":["Vice President","Director","CXO"],"acceptable":["Experienced Manager"]}},"exclusions":[["executive assistant|assistant to|administrative|\\bea\\b to|office manager",0.1],["vehicle|powertrain|chassis|battery|energy storage|propulsion|electrical architecture|wiring|\\badas\\b|\\bav\\b|offboard|on-?board|in-?vehicle|autonomous driving|driver assist",0.5],["embedded|firmware|hardware|electronics|silicon|\\becu\\b|\\bbms\\b|mechatronic|calibration",0.5],["manufacturing|plant|industrial|supply chain|logistics|quality (control|systems)|warranty|stamping|assembly|body (shop|engineering)|paint",0.4],["system safety|functional safety|\\biso ?26262\\b|homologation|regulatory",0.5],["marketing|sales|dealer|retail|finance(?! systems)|accounting|treasury|human resources|\\bhr\\b|communications|public affairs",0.3]],"seniority_weight":{"CXO":1.0,"Vice President":0.95,"Director":0.85,"Owner / Partner":0.7,"Experienced Manager":0.6,"Entry Level Manager":0.45,"Senior":0.45,"Strategic":0.4,"Entry Level":0.25,"In Training":0.1,"unknown":0.4},"no_title_match_cap":0.45,"seniority_rx":[["\\b(chief|cto|cio|ciso|cdo|ceo|coo|cfo|c-level|president)\\b","CXO"],["\\b(svp|evp|avp|vp|vice president)\\b","Vice President"],["\\b(director|head of|global head|executive director)\\b","Director"],["\\b(senior manager|sr\\.? manager|group manager|engineering manager|manager)\\b","Experienced Manager"],["\\b(principal|staff|senior|sr\\.?|lead|architect)\\b","Senior"],["\\b(founder|owner|partner)\\b","Owner / Partner"],["\\b(intern|trainee|junior|jr\\.?|associate|analyst|student)\\b","Entry Level"]]};
/* PERSONAS:END */
const rx = (p: string) => new RegExp(p, "i");
let compiled: { roles: { name: string; kw: [RegExp, number][]; preferred: string[]; acceptable: string[] }[]; excl: [RegExp, number][]; sen: [RegExp, string][] } | null = null;
const model = () => compiled ??= {
  roles: PERSONAS.role_order.map((name) => ({ name, kw: PERSONAS.roles[name].kw.map(([p, w]) => [rx(p), w] as [RegExp, number]), preferred: PERSONAS.roles[name].preferred, acceptable: PERSONAS.roles[name].acceptable })),
  excl: PERSONAS.exclusions.map(([p, m]) => [rx(p), m] as [RegExp, number]),
  sen: PERSONAS.seniority_rx.map(([p, l]) => [rx(p), l] as [RegExp, string]),
};
const round3 = (x: number) => Math.round(x * 1000) / 1000;
const CUSTOMERS: Record<string, string> = { nubank: "Nubank", itau: "Itau Unibanco", ramp: "Ramp", bilt: "Bilt", angellist: "AngelList", ebanx: "EBANX", ripple: "Ripple", comarch: "Comarch", litera: "Litera", wpp: "WPP", ahead: "AHEAD", endava: "Endava", modal: "Modal", airbyte: "Airbyte", gumroad: "Gumroad", rohlik: "Rohlik", palantir: "Palantir", "mercedes benz": "Mercedes-Benz", rivian: "Rivian", "rv tech": "Rivian", "goldman sachs": "Goldman Sachs", citi: "Citi", santander: "Santander", "fe fundinfo": "FE fundinfo" };
const PARTNERS = ["cognizant", "infosys", "endava", "wpp", "ahead", "ltm", "ltimindtree", "aws", "amazon web services"];
const TITLE_STOP = new Set(["of", "and", "the", "for", "to", "in", "at", "a", "an", "sr", "senior", "jr", "junior", "global", "head", "vp", "svp", "evp", "avp", "vice", "president", "director", "manager", "management", "lead", "leader", "chief", "officer", "executive", "associate", "principal", "staff", "ii", "iii", "iv", "i", "group", "team", "dir", "mgr", "general", "gm", "assistant", "deputy", "regional", "north", "america", "americas", "us", "emea", "apac", "europe"]);
const words = (t: string | null | undefined) => new Set((t ?? "").toLowerCase().match(/[a-z0-9][a-z0-9+/#]*/g)?.filter((w) => !TITLE_STOP.has(w) && w.length > 1) ?? []);
export function titleOverlap(a: string | null | undefined, b: string | null | undefined): number {
  const wa = words(a), wb = words(b); if (!wa.size || !wb.size) return 0;
  let inter = 0; for (const w of wa) if (wb.has(w)) inter++;
  return inter / (wa.size + wb.size - inter);
}
export function seniorityFromTitle(title: string | null | undefined): string | null {
  if (!title) return null;
  for (const [r, level] of model().sen) if (r.test(title)) return level;
  return null;
}
/** ara.researchers.org.score_persona with no department data (CSV rows have none): best persona fit over the roles. */
export function personaFit(title: string | null | undefined, seniority: string | null): number {
  const t = (title ?? "").trim(); const M = model();
  let mult = 1; for (const [r, m] of M.excl) if (t && r.test(t)) mult = Math.min(mult, m);
  let best = 0;
  for (const role of M.roles) {
    let w = 0; for (const [r, k] of role.kw) if (t && r.test(t) && k > w) w = k;
    const sen = seniority && role.preferred.includes(seniority) ? 1 : seniority && role.acceptable.includes(seniority) ? 0.6 : 0.3;
    let fit = 0.6 * w + 0.25 * sen + 0.15 * 0.4;
    if (w === 0) fit = Math.min(fit, PERSONAS.no_title_match_cap);
    fit = round3(Math.min(1, fit) * mult);
    if (fit > best + 1e-9) best = fit;
  }
  return best;
}
export function seniorityWeight(title: string | null | undefined): number {
  const sen = seniorityFromTitle(title);
  return PERSONAS.seniority_weight[sen ?? "unknown"] ?? PERSONAS.seniority_weight.unknown;
}
export function recency(d: Date | null, halfLifeDays = 730): number {
  if (!d) return 0.5;
  /* whole days from today's local date, rounded to 4 places, like ara.network.paths._recency */
  const now = new Date(); const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  const days = Math.max(0, Math.round((today - Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate())) / 86400000));
  return Math.round(Math.pow(0.5, days / halfLifeDays) * 10000) / 10000;
}
export function connectionScore(c: Connection): number {
  const title = currentTitle(c);
  return round3(Math.min(1, Math.max(0.2, personaFit(title, seniorityFromTitle(title))) * seniorityWeight(title) * (0.5 + 0.5 * recency(connectedDate(c.connected_on)))));
}
const monthYear = (c: Connection) => { const d = connectedDate(c.connected_on); return d ? d.toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" }) : "date unknown"; };
/* Close a sentence that ends on a name without doubling an initial's period ("Pushpinder D."); same as Python _end. */
const endSentence = (name: string) => (name.endsWith(".") ? name : `${name}.`);
const namesMatch = (a: string, b: string) => a.toLowerCase().replace(/[^a-z]/g, "") === b.toLowerCase().replace(/[^a-z]/g, "");
export function matchesAccount(c: Connection, account: Account): boolean {
  const keys = [companyKey(account.name), companyKey(account.domain.split(".")[0]), ...account.aliases.map((a) => companyKey(a))].filter(Boolean);
  const k = companyKey(currentCompany(c));
  if (k && keys.some((x) => k === x || k.startsWith(x + " ") || x.startsWith(k + " "))) return true;
  return !!c.enriched?.domain && c.enriched.domain.toLowerCase().replace(/^www\./, "") === account.domain.toLowerCase();
}
function closestAnchor(title: string | null, contacts: Contact[]): Contact | null {
  const pool = contacts.filter((c) => c.is_anchor).length ? contacts.filter((c) => c.is_anchor) : [...contacts].sort((a, b) => b.rank_score - a.rank_score).slice(0, 10);
  if (!pool.length) return null;
  return [...pool].sort((a, b) => titleOverlap(title, b.title) - titleOverlap(title, a.title) || b.rank_score - a.rank_score)[0];
}
const ev = (c: Connection, rep: string, kind: string, quote?: string): Evidence => {
  const d = connectedDate(c.connected_on);
  return { source: `rep_network:${rep}`, tier: 2, url: c.url, quote: quote ?? `${c.name}, ${currentTitle(c) ?? "?"} at ${currentCompany(c) ?? "?"}, connected ${c.connected_on ?? "unknown"}`,
    observed_at: d ? d.toISOString().slice(0, 10) : null, retrieved_at: new Date().toISOString(), extractor: `web/lib/network-api:${kind}` };
};
/** ara.schemas.stable_id: first 16 hex of SHA-1 over the "|"-joined parts (synchronous, so paths keep their ids). */
export function stableId(...parts: string[]): string {
  const bytes = new TextEncoder().encode(parts.join("|"));
  const ml = bytes.length * 8; const n = (((bytes.length + 8) >> 6) + 1) * 16; const w = new Uint32Array(n);
  for (let i = 0; i < bytes.length; i++) w[i >> 2] |= bytes[i] << (24 - (i % 4) * 8);
  w[bytes.length >> 2] |= 0x80 << (24 - (bytes.length % 4) * 8);
  w[n - 1] = ml >>> 0; w[n - 2] = Math.floor(ml / 0x100000000);
  let h0 = 0x67452301, h1 = 0xefcdab89, h2 = 0x98badcfe, h3 = 0x10325476, h4 = 0xc3d2e1f0; const W = new Uint32Array(80);
  const rol = (x: number, k: number) => (x << k) | (x >>> (32 - k));
  for (let o = 0; o < n; o += 16) {
    for (let t = 0; t < 80; t++) W[t] = t < 16 ? w[o + t] : rol(W[t - 3] ^ W[t - 8] ^ W[t - 14] ^ W[t - 16], 1);
    let a = h0, b = h1, c = h2, d = h3, e = h4;
    for (let t = 0; t < 80; t++) {
      const f = t < 20 ? (b & c) | (~b & d) : t < 40 ? b ^ c ^ d : t < 60 ? (b & c) | (b & d) | (c & d) : b ^ c ^ d;
      const k = t < 20 ? 0x5a827999 : t < 40 ? 0x6ed9eba1 : t < 60 ? 0x8f1bbcdc : 0xca62c1d6;
      const tmp = (rol(a, 5) + f + e + k + W[t]) >>> 0; e = d; d = c; c = rol(b, 30) >>> 0; b = a; a = tmp;
    }
    h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0; h4 = (h4 + e) >>> 0;
  }
  return [h0, h1, h2, h3, h4].map((x) => x.toString(16).padStart(8, "0")).join("").slice(0, 16);
}

/** Same keys as ara.network.paths._customers: company key of the name, key of the domain stem, and "@domain". */
export function customerIndex(rows: { name: string; domain: string }[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const r of rows) {
    const dom = r.domain.toLowerCase(); const name = r.name || dom.split(".")[0];
    out[companyKey(name)] = name; out[companyKey(dom.split(".")[0])] = name; out["@" + dom] = name;
  }
  delete out[""];
  return out;
}

export function computeClientPaths(conns: Connection[], account: Account, contacts: Contact[], existing: WarmPath[], rep: string, customers?: Record<string, string>): { paths: NetWarmPath[]; edges: RelationshipEdge[] } {
  const acct = account.name ?? account.domain;
  const vendors = new Map<string, { via: string; score: number }>();
  for (const w of existing) if (w.type === "vendor_cluster" && w.via) { const k = companyKey(w.via); if (k && (!vendors.has(k) || w.score > vendors.get(k)!.score)) vendors.set(k, { via: w.via, score: w.score }); }
  const acctKeys = [companyKey(account.name), companyKey(account.domain.split(".")[0]), ...account.aliases.map((a) => companyKey(a))].filter(Boolean);
  const byId = new Map(conns.map((c) => [c.id, c]));
  const paths: NetWarmPath[] = []; const edges: RelationshipEdge[] = []; const scores = new Map<string, number>();
  const edge = (c: Connection): RelationshipEdge => ({ src_name: rep, src_url: null, src_company: "Cognition", src_role_class: "seller", dst_name: c.name, dst_url: c.url, dst_company: currentCompany(c), kind: "comment", post_url: null, at: ev(c, rep, "x").observed_at });
  const base = (type: NetWarmPath["type"], c: Connection, target: Contact | null, via: string, route: string, ask: string, score: number, evidence: Evidence[], reciprocity = false): NetWarmPath =>
    ({ id: stableId(account.domain, type, rep, c.id), account_domain: account.domain, type, target_contact_id: target?.id ?? null, via: via.slice(0, 160), via_url: c.url, route, suggested_ask: ask, score: Math.round(score * 1000) / 1000, reciprocity, evidence });
  for (const c of conns) {
    if (c.degree !== 1) continue;
    const sc = connectionScore(c); scores.set(c.id, sc);
    const title = currentTitle(c); const firstName = c.first || c.name;
    if (matchesAccount(c, account)) {
      const me = contacts.find((k) => { const a = linkedinSlug(c.url), b = linkedinSlug(k.linkedin_url); return a && b ? a === b : namesMatch(c.name, k.name); }) ?? null;
      const anchor = me ?? closestAnchor(title, contacts);
      const who = anchor?.name ?? "the platform engineering lead";
      paths.push(me
        ? base("first_degree", c, me, `${c.name} (${title ?? "?"}, ${acct})`, `You are connected to ${c.name} (${title ?? "title unknown"}, connected ${monthYear(c)}); message them directly, no intro needed.`,
          `Hi ${firstName}, we connected a while back and I have been following ${acct}'s engineering work. Would you have 20 minutes to compare notes on autonomous coding agents for backlog and migrations?`, 1, [ev(c, rep, "first_degree")], true)
        : base("first_degree", c, anchor, `${c.name} (${title ?? "?"}, ${acct})`, `Ask ${firstName} (${title ?? "title unknown"}, connected ${monthYear(c)}) for an intro to ${endSentence(who)}`,
          `Hi ${firstName}, I am working with engineering leaders at ${acct} on autonomous coding agents for backlog, migrations and test coverage. Would you be open to a short intro to ${anchor ? `${anchor.name}${anchor.title ? ` (${anchor.title})` : ""}` : `whoever owns developer productivity at ${acct}`}, or point me to the right person there?`, sc, [ev(c, rep, "first_degree")]));
      edges.push(edge(c)); continue;
    }
    const past = (c.enriched?.jobs ?? []).filter((j) => !j.current && (acctKeys.some((x) => companyKey(j.company) === x || companyKey(j.company).startsWith(x + " ")) || (j.domain ?? "").toLowerCase() === account.domain.toLowerCase()));
    if (past.length) {
      const j = [...past].sort((a, b) => (b.end ?? "").localeCompare(a.end ?? ""))[0];
      const anchor = closestAnchor(j.title ?? title, contacts);
      const endD = j.end ? new Date(j.end.slice(0, 10)) : null;
      paths.push(base("connection_alumni", c, anchor, `${c.name} (${title ?? "?"}, ex-${acct})`,
        `Ask ${firstName} (${title ?? "?"}, formerly ${j.title ?? "at"} ${acct} until ${(j.end ?? "unknown").slice(0, 7)}, connected ${monthYear(c)}) who they still know there and for an intro to ${endSentence(anchor?.name ?? "the platform team")}`,
        `Hi ${firstName}, you were at ${acct} until ${(j.end ?? "recently").slice(0, 4)}; I am talking to their engineering leaders about autonomous coding agents. Who on the platform or developer-experience side would you still introduce me to?`,
        j.end ? 0.8 * recency(endD) : 0.5, [ev(c, rep, "connection_alumni", `${c.name}: ${j.title ?? "?"} at ${j.company} until ${(j.end ?? "unknown").slice(0, 10)}; connected ${c.connected_on ?? "unknown"}`)]));
      edges.push(edge(c)); continue;
    }
    const k = companyKey(currentCompany(c));
    let kind: "customer" | "partner" | "vendor" | null = null; let display = currentCompany(c) ?? ""; let b = 0;
    const dom = (c.enriched?.domain ?? "").toLowerCase();
    const custKey = customers
      ? (k && k in customers ? k : dom && ("@" + dom) in customers ? "@" + dom : Object.keys(customers).find((ck) => !ck.startsWith("@") && ck.length > 3 && k.startsWith(ck + " ")))
      : Object.keys(CUSTOMERS).find((ck) => k === ck || k.startsWith(ck + " "));
    if (custKey) { kind = "customer"; display = (customers ?? CUSTOMERS)[custKey]; b = 0.35; }
    else if (PARTNERS.some((p) => k === p || k.startsWith(p + " "))) { kind = "partner"; b = 0.3; }
    else if (vendors.has(k)) { kind = "vendor"; display = vendors.get(k)!.via; b = 0.5 * vendors.get(k)!.score; }
    if (!kind) continue;
    const anchor = closestAnchor(title, contacts);
    const tier = kind === "customer" ? "a Devin customer" : kind === "partner" ? "a Cognition partner" : "a vendor whose people already engage with the anchors";
    const score = kind === "vendor" ? b : b * (0.6 + 0.4 * recency(connectedDate(c.connected_on)));
    paths.push(base("connection_bridge", c, anchor, `${c.name} (${title ?? "?"}, ${display})`,
      `Ask ${firstName} (${title ?? "?"} at ${display}, ${tier}; connected ${monthYear(c)}) whether they know anyone at ${acct}, or for an intro to ${anchor?.name ?? "their counterpart there"}.`,
      `Hi ${firstName}, does ${display} work with anyone on the engineering side at ${acct}? If so I would value an intro, or your read on who there owns developer productivity.`, score, [ev(c, rep, `connection_bridge:${kind}`)]));
    edges.push(edge(c));
  }
  for (const c of conns) {
    if (c.degree !== 2 || !matchesAccount(c, account)) continue;
    const via = c.via.map((v) => byId.get(v)).filter((v): v is Connection => !!v).sort((a, b) => (scores.get(b.id) ?? 0) - (scores.get(a.id) ?? 0))[0];
    if (!via) continue;
    const title = currentTitle(c);
    const me = contacts.find((k) => { const a = linkedinSlug(c.url), b = linkedinSlug(k.linkedin_url); return a && b ? a === b : namesMatch(c.name, k.name); }) ?? null;
    paths.push(base("second_degree", c, me, `${via.name} (${currentTitle(via) ?? "?"}, ${acct})`,
      `Ask ${via.first || via.name} (${currentTitle(via) ?? "?"}, connected ${monthYear(via)}) for an intro to ${c.name} (${title ?? "?"}), who is at ${acct} with them.`,
      `Hi ${via.first || via.name}, do you know ${c.name} (${title ?? "at " + acct})? I am talking to ${acct} engineering leaders about autonomous coding agents and would value a short intro.`,
      0.35 * (scores.get(via.id) ?? connectionScore(via)), [ev(c, rep, "second_degree", `${c.name}: ${title ?? "?"} at ${currentCompany(c) ?? acct}, via ${via.name}`)]));
    edges.push({ src_name: via.name, src_url: via.url, src_company: currentCompany(via), src_role_class: "other", dst_name: c.name, dst_url: c.url, dst_company: currentCompany(c), kind: "mention", post_url: null, at: null });
  }
  paths.sort((a, b) => b.score - a.score);
  return { paths, edges };
}

/** Same rule as ara.researchers.warm_paths._merge_paths: dedupe by id and (type, via, target); own routes win ties. */
export function mergePaths(paths: NetWarmPath[]): NetWarmPath[] {
  const byId = new Map<string, NetWarmPath>();
  for (const w of paths) if (!byId.has(w.id) || w.score > byId.get(w.id)!.score) byId.set(w.id, w);
  const byKey = new Map<string, NetWarmPath>();
  for (const w of byId.values()) { const k = `${w.type}|${(w.via_url ?? w.via).toLowerCase()}|${w.target_contact_id ?? ""}`; if (!byKey.has(k) || w.score > byKey.get(k)!.score) byKey.set(k, w); }
  // A likely-mutual route through a connection supersedes that connection's plain first_degree route to the same person.
  const mutual = new Set([...byKey.values()].filter((w) => w.type === "mutual_connection" && w.via_url).map((w) => `${w.via_url!.toLowerCase()}|${w.target_contact_id ?? ""}`));
  const kept = [...byKey.values()].filter((w) => !(w.type === "first_degree" && mutual.has(`${(w.via_url ?? "").toLowerCase()}|${w.target_contact_id ?? ""}`)));
  return kept.sort((a, b) => b.score - a.score || (OWN_TYPES.has(b.type) ? 1 : 0) - (OWN_TYPES.has(a.type) ? 1 : 0));
}

/** The companies on the map that the warm-path panel can suggest as "accounts you already know someone at". */
export function biggestEmployers(conns: Connection[], n = 8): { label: string; n: number }[] {
  return [...assignGroups(conns.filter((c) => c.degree === 1), "companies").values()].sort((a, b) => b.ids.length - a.ids.length).slice(0, n).map((g) => ({ label: g.label, n: g.ids.length }));
}
