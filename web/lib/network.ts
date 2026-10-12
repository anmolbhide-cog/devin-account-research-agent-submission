/* Relationship map: types, LinkedIn "Connections.csv" parsing, grouping keys and the deterministic layout.
 * Faithful TS port of the GTM OS lib/network.ts, kept dependency-free so the static demo can parse a dropped file in
 * the browser and so tests/test_network.py can run it under node and compare with ara/network (Python). The field
 * names mirror ara/network/connections.py (NetworkMap.rep_id instead of the original slug). */

export type School = { school: string; degree: string | null; field: string | null; start: number | null; end: number | null; logo?: string | null };
export type Job = { company: string; title: string | null; domain: string | null; start: string | null; end: string | null; current: boolean };
export type Enriched = {
  status: "matched" | "not_found" | "redacted" | "error";
  pic: string | null; headline: string | null; title: string | null; location: string | null;
  company: string | null; domain: string | null; summary: string | null;
  schools: School[]; jobs: Job[]; skills: string[]; followers: number | null; at: string;
  logo?: string | null;
  live?: boolean | null;
  tries?: number | null;
};
export const MAX_TRIES = 6;
export type Connection = {
  id: string; name: string; first: string; last: string;
  url: string | null; email: string | null; company: string | null; position: string | null; connected_on: string | null;
  degree: 1 | 2;
  via: string[];
  enriched: Enriched | null;
};
export type NetworkMap = {
  rep_id: string; owner: string | null; uploaded_at: string | null; file: string | null;
  connections: Connection[];
  enrich: { done: number; total: number; credits: number; at: string | null };
  second: { at: string | null; question: string | null; count: number };
  logos?: Record<string, { name: string; logo: string | null; domain: string | null }>;
  icp?: string | null;
};
export const emptyMap = (rep_id: string): NetworkMap => ({ rep_id, owner: null, uploaded_at: null, file: null, connections: [], enrich: { done: 0, total: 0, credits: 0, at: null }, second: { at: null, question: null, count: 0 } });

/* ── LinkedIn export ─────────────────────────────────────────────────────────
 * linkedin.com → Settings → Data privacy → Get a copy of your data → Connections. The CSV starts with a
 * "Notes:" paragraph, then a header: First Name, Last Name, URL, Email Address, Company, Position, Connected On. */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = []; let row: string[] = []; let cell = ""; let q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) { if (c === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else q = false; } else cell += c; }
    else if (c === '"') q = true;
    else if (c === ",") { row.push(cell); cell = ""; }
    else if (c === "\n" || c === "\r") { if (c === "\r" && text[i + 1] === "\n") i++; row.push(cell); rows.push(row); row = []; cell = ""; }
    else cell += c;
  }
  if (cell.length || row.length) { row.push(cell); rows.push(row); }
  return rows;
}
const clean = (s: string | undefined) => (s ?? "").replace(/\s+/g, " ").trim();
export const linkedinSlug = (url: string | null | undefined): string | null => {
  const m = (url ?? "").match(/linkedin\.com\/in\/([^/?#]+)/i);
  return m ? decodeURIComponent(m[1]).toLowerCase() : null;
};
export function parseConnectionsCsv(text: string): { connections: Connection[]; skipped: number } {
  const rows = parseCsv(text.replace(/^﻿/, ""));
  const hi = rows.findIndex((r) => { const l = r.map((x) => x.toLowerCase().trim()); return l.includes("first name") && l.includes("last name"); });
  if (hi < 0) throw new Error("Not a LinkedIn connections export (no 'First Name / Last Name' header).");
  const head = rows[hi].map((x) => x.toLowerCase().trim());
  const col = (name: string) => head.indexOf(name);
  const iF = col("first name"), iL = col("last name"), iU = col("url"), iE = col("email address"), iC = col("company"), iP = col("position"), iD = col("connected on");
  const out: Connection[] = []; const seen = new Set<string>(); let skipped = 0;
  rows.slice(hi + 1).forEach((r, n) => {
    const first = clean(r[iF]), last = clean(r[iL]);
    if (!first && !last) { skipped++; return; }
    const url = iU >= 0 && clean(r[iU]) ? clean(r[iU]) : null;
    const slug = linkedinSlug(url);
    const name = `${first} ${last}`.trim();
    const id = slug ? `in/${slug}` : `nm/${name.toLowerCase().replace(/[^a-z0-9]+/g, "-")}-${n}`;
    if (seen.has(id)) { skipped++; return; }
    seen.add(id);
    out.push({ id, name, first, last, url: slug ? `https://www.linkedin.com/in/${slug}/` : url, email: iE >= 0 && clean(r[iE]) ? clean(r[iE]) : null,
      company: iC >= 0 && clean(r[iC]) ? clean(r[iC]) : null, position: iP >= 0 && clean(r[iP]) ? clean(r[iP]) : null,
      connected_on: iD >= 0 && clean(r[iD]) ? clean(r[iD]) : null, degree: 1, via: [], enriched: null });
  });
  return { connections: out, skipped };
}
const MONTHS: Record<string, number> = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 };
/** LinkedIn writes Connected On as "15 Mar 2024"; ISO dates are accepted too. */
export function connectedDate(s: string | null | undefined): Date | null {
  if (!s) return null;
  const m = s.trim().match(/^(\d{1,2}) ([A-Za-z]{3})[a-z]* (\d{4})$/);
  if (m && MONTHS[m[2].toLowerCase()] !== undefined) return new Date(Date.UTC(+m[3], MONTHS[m[2].toLowerCase()], +m[1]));
  const iso = s.trim().match(/^(\d{4})-(\d{2})-(\d{2})/);
  return iso ? new Date(Date.UTC(+iso[1], +iso[2] - 1, +iso[3])) : null;
}

/* ── Keys for grouping ─────────────────────────────────────────────────────── */
export const norm = (s?: string | null) => (s ?? "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9 ]/g, " ").replace(/\s+/g, " ").trim();
const SUFFIX = /\b(inc|llc|ltd|limited|corp|corporation|co|company|gmbh|plc|the|pbc|holdings|group)\b/g;
export const companyKey = (name?: string | null): string => norm(name).replace(SUFFIX, " ").replace(/\s+/g, " ").trim();
export const schoolKey = (name?: string | null): string => norm(name).replace(/\b(university|college|school|of|the|at|institute|technology)\b/g, " ").replace(/\s+/g, " ").trim();
export const currentCompany = (c: Connection): string | null => c.company ?? c.enriched?.company ?? null;
export const currentTitle = (c: Connection): string | null => c.enriched?.title ?? c.position ?? null;

/* ── Layout ───────────────────────────────────────────────────────────────────
 * The orb sits at (0,0). People who share an employer form a cluster (phyllotaxis inside a disc, company label
 * underneath); clusters pack onto rings around the orb, biggest first; everyone with no shared employer fills
 * the rings after that. A 2nd-degree person orbits the 1st-degree person they came through. Deterministic, so
 * the same file always draws the same map and enrichment only adds faces, never moves anyone. */
export const NODE = 44;
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const PILL_H = 28, PILL_GAP = 6;
const pillW = (label: string) => Math.min(250, 58 + pillText(label).length * 6.7);
export const pillText = (label: string) => label.replace(/\s*\(.*?\)\s*/g, " ").trim();
export const ORB_R = 150;
export type Pos = { x: number; y: number };
export type Cluster = { key: string; label: string; x: number; y: number; r: number; ids: string[]; logo?: string | null };
export type Spoke = { via: string; x: number; y: number; n: number };
export type Layout = { pos: Record<string, Pos>; clusters: Cluster[]; spokes: Spoke[]; extent: number; bounds: { x0: number; y0: number; x1: number; y1: number } };
const GOLD = 2.399963229728653;
const PHY = 30;

/* ── Views ───────────────────────────────────────────────────────────────────
 * One question per view: who shares a current employer, a school, or a past employer with someone else in the
 * network. Each person joins the biggest group they qualify for, so nobody is drawn twice. */
export type View = "companies" | "schools" | "past" | "second" | "all";
export const VIEWS: { id: View; label: string }[] = [
  { id: "companies", label: "Companies" }, { id: "schools", label: "Schools" }, { id: "past", label: "Ex-colleagues" }, { id: "second", label: "2nd degree" }, { id: "all", label: "Everyone" },
];
type Cand = { key: string; label: string; logo: string | null };
function candidates(c: Connection, view: View): Cand[] {
  if (view === "schools") return (c.enriched?.schools ?? []).map((s) => ({ key: "s:" + schoolKey(s.school), label: s.school, logo: s.logo ?? null })).filter((x) => x.key !== "s:");
  if (view === "past") { const cur = companyKey(currentCompany(c)); return (c.enriched?.jobs ?? []).filter((j) => !j.current && companyKey(j.company) && companyKey(j.company) !== cur).map((j) => ({ key: companyKey(j.company), label: j.company, logo: null })); }
  const co = currentCompany(c); const k = companyKey(co);
  return k ? [{ key: k, label: co!, logo: c.enriched?.logo ?? null }] : [];
}
export function assignGroups(people: Connection[], view: View): Map<string, { label: string; logo: string | null; ids: string[] }> {
  const v: View = view === "all" || view === "second" ? "companies" : view;
  const count = new Map<string, number>();
  const cands = new Map<string, Cand[]>();
  for (const c of people) { const cs = [...new Map(candidates(c, v).map((x) => [x.key, x])).values()]; cands.set(c.id, cs); for (const x of cs) count.set(x.key, (count.get(x.key) ?? 0) + 1); }
  const groups = new Map<string, { label: string; logo: string | null; ids: string[] }>();
  for (const c of people) {
    const best = (cands.get(c.id) ?? []).filter((x) => (count.get(x.key) ?? 0) >= 2).sort((x, y) => (count.get(y.key)! - count.get(x.key)!) || (x.key < y.key ? -1 : x.key > y.key ? 1 : 0))[0];
    if (!best) continue;
    const g = groups.get(best.key) ?? { label: best.label, logo: null, ids: [] };
    g.ids.push(c.id); g.logo ??= best.logo; groups.set(best.key, g);
  }
  for (const [k, g] of groups) if (g.ids.length < 2) groups.delete(k);
  return groups;
}

export function layoutNetwork(all: Connection[], view: View = "companies"): Layout {
  const pos: Record<string, Pos> = {};
  const first = all.filter((c) => c.degree === 1);
  const groups = assignGroups(first, view);
  const clusters: Cluster[] = [...groups.entries()].map(([key, g]) => ({ key, label: g.label, ids: g.ids, logo: g.logo, x: 0, y: 0, r: PHY * Math.sqrt(g.ids.length) + NODE / 2 + 6 }))
    .sort((a, b) => b.ids.length - a.ids.length || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  const clustered = new Set(clusters.flatMap((c) => c.ids));
  const singles = first.filter((c) => !clustered.has(c.id));

  const PAD = 18;
  type Box = { x0: number; y0: number; x1: number; y1: number };
  const placedDiscs: { x: number; y: number; r: number }[] = [];
  const placedPills: Box[] = [];
  const pillOf = (x: number, y: number, r: number, w: number): Box => ({ x0: x - w / 2, y0: y + r + PILL_GAP, x1: x + w / 2, y1: y + r + PILL_GAP + PILL_H });
  const rectHitsCircle = (b: Box, cx: number, cy: number, cr: number) => { const dx = cx - clamp(cx, b.x0, b.x1), dy = cy - clamp(cy, b.y0, b.y1); return dx * dx + dy * dy < cr * cr; };
  const rectsHit = (p: Box, q: Box, m = 8) => p.x0 < q.x1 + m && q.x0 < p.x1 + m && p.y0 < q.y1 + m && q.y0 < p.y1 + m;
  let maxR = ORB_R;
  for (const cl of clusters) {
    const w = pillW(cl.label);
    const fits = (x: number, y: number) => {
      const pill = pillOf(x, y, cl.r, w);
      if (Math.hypot(x, y) < ORB_R + cl.r + 36 || rectHitsCircle(pill, 0, 0, ORB_R + 24)) return false;
      for (const d of placedDiscs) { if (Math.hypot(d.x - x, d.y - y) < d.r + cl.r + PAD) return false; if (rectHitsCircle(pill, d.x, d.y, d.r + 6)) return false; }
      for (const q of placedPills) { if (rectsHit(pill, q)) return false; if (rectHitsCircle(q, x, y, cl.r + 6)) return false; }
      return true;
    };
    let done = false;
    for (let R = ORB_R + cl.r + 40; !done; R += 16) {
      const steps = Math.max(12, Math.floor((2 * Math.PI * R) / 22));
      const start = 0.7 + R / 211;
      for (let i = 0; i < steps; i++) {
        const a = start + (i / steps) * Math.PI * 2, x = Math.cos(a) * R, y = Math.sin(a) * R;
        if (fits(x, y)) { cl.x = x; cl.y = y; done = true; break; }
      }
    }
    placedDiscs.push({ x: cl.x, y: cl.y, r: cl.r }); placedPills.push(pillOf(cl.x, cl.y, cl.r, w));
    maxR = Math.max(maxR, Math.hypot(cl.x, cl.y) + cl.r + PILL_GAP + PILL_H);
    cl.ids.forEach((id, k) => { const r = PHY * Math.sqrt(k), t = k * GOLD; pos[id] = { x: cl.x + Math.cos(t) * r, y: cl.y + Math.sin(t) * r }; });
  }
  /* rings of singles */
  let Rs = clusters.length ? maxR + NODE / 2 + 24 : ORB_R + NODE + 40;
  let i = 0;
  while (i < singles.length) {
    const slots = Math.max(8, Math.floor((2 * Math.PI * Rs) / (NODE + 14)));
    const offset = (Rs / 37) % (Math.PI * 2);
    for (let s = 0; s < slots && i < singles.length; s++, i++) { const a = offset + (s / slots) * Math.PI * 2; pos[singles[i].id] = { x: Math.cos(a) * Rs, y: Math.sin(a) * Rs }; }
    Rs += NODE + 18;
  }
  /* 2nd degree: each intro group packs into a small disc just past the outermost ring, on the bearing of the
   * person they come through, so the eye reads "these people sit behind that one". */
  const byVia = new Map<string, Connection[]>();
  for (const c of all) if (c.degree === 2) { const v = c.via.find((x) => pos[x]) ?? "?"; (byVia.get(v) ?? byVia.set(v, []).get(v)!).push(c); }
  const outer = Rs + 10;
  const sec = [...byVia.entries()].map(([via, list]) => { const p = pos[via] ?? { x: 0, y: outer }; const a = Math.atan2(p.y, p.x); return { via, list, a, r: PHY * Math.sqrt(list.length) + NODE / 2 + 6 }; }).sort((g, h) => g.a - h.a);
  const placed: { x: number; y: number; r: number }[] = [];
  const spokes: Spoke[] = [];
  for (const g of sec) {
    let d = outer + g.r + 8, a = g.a, tries = 0;
    for (;;) {
      const x = Math.cos(a) * d, y = Math.sin(a) * d;
      if (!placed.some((q) => Math.hypot(q.x - x, q.y - y) < q.r + g.r + 10) || tries > 60) { placed.push({ x, y, r: g.r }); if (pos[g.via]) spokes.push({ via: g.via, x, y, n: g.list.length }); g.list.forEach((c, k) => { const rr = PHY * Math.sqrt(k), t = k * GOLD; pos[c.id] = { x: x + Math.cos(rr ? t : 0) * rr, y: y + Math.sin(rr ? t : 0) * rr }; }); break; }
      tries++; a = g.a + (tries % 2 ? 1 : -1) * Math.ceil(tries / 2) * 0.12; if (tries % 10 === 0) d += g.r;
    }
  }
  let extent = ORB_R + 60;
  for (const p of Object.values(pos)) extent = Math.max(extent, Math.hypot(p.x, p.y) + NODE);
  const r2 = (v: number) => Math.round(v * 100) / 100;
  for (const p of Object.values(pos)) { p.x = r2(p.x); p.y = r2(p.y); }
  for (const c of clusters) { c.x = r2(c.x); c.y = r2(c.y); c.r = r2(c.r); }
  for (const sp of spokes) { sp.x = r2(sp.x); sp.y = r2(sp.y); }
  const bx = { x0: -ORB_R, y0: -ORB_R, x1: ORB_R, y1: ORB_R };
  for (const p of Object.values(pos)) { bx.x0 = Math.min(bx.x0, p.x - NODE); bx.x1 = Math.max(bx.x1, p.x + NODE); bx.y0 = Math.min(bx.y0, p.y - NODE); bx.y1 = Math.max(bx.y1, p.y + NODE); }
  for (const c of clusters) { const w = pillW(c.label) / 2; bx.x0 = Math.min(bx.x0, c.x - w); bx.x1 = Math.max(bx.x1, c.x + w); bx.y1 = Math.max(bx.y1, c.y + c.r + PILL_GAP + PILL_H); }
  return { pos, clusters, spokes, extent: r2(extent), bounds: { x0: r2(bx.x0), y0: r2(bx.y0), x1: r2(bx.x1), y1: r2(bx.y1) } };
}

/* ── Relations (why two people are connected) ───────────────────────────── */
export type Relation = "company" | "school" | "past";
export type RelationIndex = { company: Map<string, string[]>; school: Map<string, string[]>; past: Map<string, string[]> };
export function relationIndex(all: Connection[]): RelationIndex {
  const company = new Map<string, string[]>(), school = new Map<string, string[]>(), past = new Map<string, string[]>();
  const add = (m: Map<string, string[]>, k: string, id: string) => { if (k) (m.get(k) ?? m.set(k, []).get(k)!).push(id); };
  for (const c of all) {
    add(company, companyKey(currentCompany(c)), c.id);
    for (const s of c.enriched?.schools ?? []) add(school, schoolKey(s.school), c.id);
    for (const j of c.enriched?.jobs ?? []) if (!j.current) add(past, companyKey(j.company), c.id);
  }
  return { company, school, past };
}
export function relatedTo(c: Connection, idx: RelationIndex): { id: string; why: Relation; label: string }[] {
  const out: { id: string; why: Relation; label: string }[] = []; const seen = new Set<string>([c.id]);
  const take = (ids: string[] | undefined, why: Relation, label: string) => { for (const id of ids ?? []) if (!seen.has(id)) { seen.add(id); out.push({ id, why, label }); } };
  const co = currentCompany(c); if (co) take(idx.company.get(companyKey(co)), "company", co);
  for (const s of c.enriched?.schools ?? []) take(idx.school.get(schoolKey(s.school)), "school", s.school);
  for (const j of c.enriched?.jobs ?? []) if (!j.current) take(idx.past.get(companyKey(j.company)), "past", j.company);
  for (const v of c.via) if (!seen.has(v)) { seen.add(v); out.push({ id: v, why: "company", label: "via" }); }
  return out;
}

/* ── First view ────────────────────────────────────────────────────────────
 * A big export must not land as 1,500 nodes at once. Above AUTO_LIMIT the map opens on the 1st-degree people
 * who are most connected to the rest, and the chip says so; a question replaces that selection. */
export const AUTO_LIMIT = 300;
export function autoSelect(all: Connection[], limit = AUTO_LIMIT, view: View = "companies"): { ids: string[]; label: string } | null {
  if (view === "all") return null;
  const first = all.filter((c) => c.degree === 1);
  if (view === "second") {
    const second = all.filter((c) => c.degree === 2);
    const ids = [...new Set([...second.map((c) => c.id), ...second.flatMap((c) => c.via)])].slice(0, limit);
    return { ids, label: "2nd degree" };
  }
  const cap = Math.max(20, Math.floor(limit / 5));
  const groups = [...assignGroups(first, view).values()].sort((x, y) => y.ids.length - x.ids.length).map((g) => g.ids.slice(0, cap));
  const out: string[] = [];
  for (const ids of groups) {
    if (out.length >= limit) break;
    if (out.length + ids.length > limit) continue;
    out.push(...ids);
  }
  return { ids: out, label: VIEWS.find((v) => v.id === view)!.label };
}
/** How many people each view would show (before the limit). */
export function viewCounts(all: Connection[]): Record<View, number> {
  const first = all.filter((c) => c.degree === 1);
  const n = (v: View) => [...assignGroups(first, v).values()].reduce((t, g) => t + g.ids.length, 0);
  const second = all.filter((c) => c.degree === 2).length;
  return { companies: n("companies"), schools: n("schools"), past: n("past"), second, all: all.length };
}

/* One compact line per person, for the model (and for the static demo's keyword search). */
export function rosterLine(c: Connection): string {
  const e = c.enriched;
  const parts = [c.id, c.name, `${currentTitle(c) ?? "?"} @ ${currentCompany(c) ?? "?"}`];
  if (e?.location) parts.push(e.location);
  if (e?.schools?.length) parts.push("edu: " + e.schools.map((s) => s.school + (s.field ? ` (${s.field})` : "")).slice(0, 3).join("; "));
  const past = (e?.jobs ?? []).filter((j) => !j.current).slice(0, 4).map((j) => `${j.title ?? "?"} @ ${j.company}`);
  if (past.length) parts.push("past: " + past.join("; "));
  if (e?.headline && e.headline !== currentTitle(c)) parts.push(`"${e.headline.slice(0, 90)}"`);
  if (c.degree === 2) parts.push("2nd-degree");
  return parts.join(" | ");
}
