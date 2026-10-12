import type { BuyingRole, Contact, EdgeKind, RelationshipEdge } from "@/lib/api";
import { fmtMonthYear } from "@/lib/format";

/* The buying map as an org chart with a relationship overlay.
 *
 * Backbone: the inferred reporting lines (Contact.manager_id), laid out top-down like an org chart: one column per
 * department, one row per seniority band, reports under their manager.
 * Overlay: engagement ties between any two people at the account (reactions, comments, replies on each other's posts,
 * plus same school / worked together from both profiles), drawn as curves across branches and levels. Tie strength,
 * two-way and the ICP-manager boost come from ara.researchers.ties (RelationshipEdge.strength / reciprocal /
 * strength_reason); nothing here invents an edge. People who are not on the buying map but engage with someone who is
 * (colleagues at the account) sit in a band under the chart.
 *
 * Deterministic: the same brief always draws the same map. */

export type GraphNode = {
  id: string;
  name: string;
  photo: string | null;
  url: string | null;
  /** contact = on the buying map; colleague = works at the account, engages with someone on the map */
  kind: "contact" | "colleague";
  contact: Contact | null;
  anchor: boolean;
  role: BuyingRole | "colleague";
  headline: string | null;
};

export type TieKind = Exclude<EdgeKind, never>;
export type ReportLink = { id: string; kind: "reports"; a: string; b: string };
export type TieLink = {
  id: string;
  kind: "tie";
  a: string;
  b: string;
  edges: RelationshipEdge[];
  /** the headline kind used for the label (comment > reply > repost > mention > reaction > worked_together > same_school) */
  primary: EdgeKind;
  counts: Partial<Record<EdgeKind, number>>;
  aToB: number;
  bToA: number;
  latest: string | null;
  strength: number;
  reciprocal: boolean;
  reason: string;
  /** engagement seen (not only a shared school or employer) */
  engaged: boolean;
  strong: boolean;
  /** not along a reporting line (neither is above the other), or one side is off the map */
  cross: boolean;
};
export type GraphLink = ReportLink | TieLink;

export type Graph = {
  nodes: GraphNode[];
  byId: Map<string, GraphNode>;
  reports: ReportLink[];
  ties: TieLink[];
  /** id -> chain of inferred managers, nearest first */
  up: Map<string, string[]>;
  /** id -> everyone below, by the inferred lines */
  down: Map<string, string[]>;
};

const slug = (url: string | null | undefined): string => {
  const u = (url ?? "").trim().toLowerCase().replace(/[?#].*$/, "").replace(/\/+$/, "");
  return u.includes("/in/") ? u.slice(u.lastIndexOf("/") + 1) : "";
};
const nameKey = (s: string) =>
  s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/\(.*?\)|,.*$/g, " ").replace(/[^a-z0-9 ]/g, " ").replace(/\s+/g, " ").trim();

const KIND_RANK: Record<EdgeKind, number> = { comment: 8, reply: 7, repost: 6, mention: 5, coauthor: 5, reaction: 4, worked_together: 2, same_school: 1 };
const ENGAGEMENT = new Set<EdgeKind>(["reaction", "comment", "reply", "repost", "mention", "coauthor"]);
const DAY = 864e5;

/* mirrors ara/researchers/ties.py is_strong_tie and decay */
export const STRONG_STRENGTH = 0.15;
export const STRONG_COMMENTS = 3;
export const STRONG_TOTAL = 5;
const decay = (at: string | null, now: number) => {
  const t = at ? Date.parse(at.slice(0, 10)) : NaN;
  const days = Number.isNaN(t) ? 365 : Math.max(0, (now - t) / DAY);
  return Math.pow(0.5, days / 180);
};

function sameCompany(a: string | null | undefined, account: string): boolean {
  const n = (a ?? "").toLowerCase().trim();
  const k = account.toLowerCase().trim();
  return !!n && (n === k || n.startsWith(k + " ") || k.startsWith(n + " "));
}

export function buildGraph(contacts: Contact[], edges: RelationshipEdge[], account: string, now = Date.now()): Graph {
  const nodes: GraphNode[] = contacts.map((c) => ({
    id: c.id, name: c.name, photo: c.photo_url ?? c.background?.photo_url ?? null, url: c.linkedin_url, kind: "contact", contact: c,
    anchor: c.is_anchor, role: c.buying_role, headline: c.headline ?? c.title,
  }));
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const bySlug = new Map<string, string>();
  const byName = new Map<string, string>();
  for (const c of contacts) {
    const s = slug(c.linkedin_url);
    if (s) bySlug.set(s, c.id);
    if (!byName.has(nameKey(c.name))) byName.set(nameKey(c.name), c.id);
  }
  const find = (name: string, url: string | null) => bySlug.get(slug(url)) ?? byName.get(nameKey(name)) ?? null;

  /* reporting lines */
  const reports: ReportLink[] = [];
  for (const c of contacts) if (c.manager_id && c.manager_id !== c.id && byId.has(c.manager_id)) reports.push({ id: `r:${c.manager_id}>${c.id}`, kind: "reports", a: c.manager_id, b: c.id });
  const up = new Map<string, string[]>();
  const kids = new Map<string, string[]>();
  for (const r of reports) kids.set(r.a, [...(kids.get(r.a) ?? []), r.b]);
  const mgr = new Map(reports.map((r) => [r.b, r.a]));
  for (const c of contacts) {
    const chain: string[] = [];
    let cur = mgr.get(c.id);
    while (cur && !chain.includes(cur) && cur !== c.id && chain.length < 8) { chain.push(cur); cur = mgr.get(cur); }
    up.set(c.id, chain);
  }
  const down = new Map<string, string[]>();
  for (const c of contacts) {
    const out: string[] = []; const stack = [...(kids.get(c.id) ?? [])];
    while (stack.length) { const x = stack.pop()!; if (out.includes(x) || x === c.id) continue; out.push(x); stack.push(...(kids.get(x) ?? [])); }
    down.set(c.id, out);
  }

  /* ties: only people at the account (both ends), one per pair */
  const colleague = (name: string, url: string | null, photo: string | null): string => {
    const id = "c:" + (slug(url) && !slug(url).startsWith("acoa") ? slug(url) : nameKey(name));
    const n = byId.get(id);
    if (n) { n.photo ??= photo; return id; }
    const node: GraphNode = { id, name, photo, url, kind: "colleague", contact: null, anchor: false, role: "colleague", headline: null };
    nodes.push(node);
    byId.set(id, node);
    return id;
  };
  const acc = new Map<string, TieLink>();
  for (const e of edges) {
    const s0 = find(e.src_name, e.src_url), d0 = find(e.dst_name, e.dst_url);
    if (!s0 && !d0) continue; // the map draws ties that touch someone on it
    if (!s0 && !sameCompany(e.src_company, account)) continue;
    if (!d0 && !sameCompany(e.dst_company, account)) continue;
    const s = s0 ?? colleague(e.src_name, e.src_url, e.src_photo_url ?? null);
    const d = d0 ?? colleague(e.dst_name, e.dst_url, e.dst_photo_url ?? null);
    if (s === d) continue;
    const [a, b] = [s, d].sort();
    const id = `t:${a}|${b}`;
    const l = acc.get(id) ?? { id, kind: "tie", a, b, edges: [], primary: e.kind, counts: {}, aToB: 0, bToA: 0, latest: null, strength: 0, reciprocal: false, reason: "", engaged: false, strong: false, cross: true } as TieLink;
    l.edges.push(e);
    l.counts[e.kind] = (l.counts[e.kind] ?? 0) + 1;
    if (KIND_RANK[e.kind] > KIND_RANK[l.primary]) l.primary = e.kind;
    if (ENGAGEMENT.has(e.kind)) { l.engaged = true; if (s === a) l.aToB++; else l.bToA++; }
    if (e.at && (!l.latest || e.at.slice(0, 10) > l.latest)) l.latest = e.at.slice(0, 10);
    l.strength = Math.max(l.strength, e.strength ?? 0);
    l.reciprocal ||= !!e.reciprocal;
    if (e.strength_reason && !l.reason) l.reason = e.strength_reason;
    acc.set(id, l);
  }
  const ties = [...acc.values()];
  for (const l of ties) {
    l.edges.sort((x, y) => (y.at ?? "").localeCompare(x.at ?? ""));
    if (!l.strength && l.engaged) {
      // older briefs without tie fields: same weights as ties.py, no boosts
      const raw = l.edges.reduce((s, e) => s + (e.kind === "reaction" ? 1 : ENGAGEMENT.has(e.kind) ? 2 : 0) * decay(e.at, now), 0);
      l.strength = Math.min(1, raw / 10);
      l.reciprocal = l.aToB > 0 && l.bToA > 0;
    }
    const recent = l.edges.filter((e) => ENGAGEMENT.has(e.kind) && decay(e.at, now) >= 0.5);
    const rc = recent.filter((e) => e.kind === "comment" || e.kind === "reply").length;
    l.strong = l.engaged && (l.reciprocal || l.strength >= STRONG_STRENGTH || rc >= STRONG_COMMENTS || recent.length >= STRONG_TOTAL);
    const ua = up.get(l.a) ?? [], ub = up.get(l.b) ?? [];
    l.cross = !(ua.includes(l.b) || ub.includes(l.a));
  }
  ties.sort((x, y) => Number(y.reciprocal) - Number(x.reciprocal) || y.strength - x.strength || x.id.localeCompare(y.id));
  return { nodes, byId, reports, ties, up, down };
}

/* ── labels ─────────────────────────────────────────────────────────────── */
export const KIND_EMOJI: Record<EdgeKind | "reports", string> = {
  reaction: "👍", comment: "💬", reply: "↩️", repost: "🔁", mention: "🏷️", coauthor: "✍️", same_school: "🎓", worked_together: "🏢", reports: "🧭",
};
export const KIND_VERB: Record<EdgeKind | "reports", string> = {
  reaction: "liked a post", comment: "commented", reply: "replied", repost: "reposted", mention: "mentioned", coauthor: "co-authored",
  same_school: "same school", worked_together: "worked together", reports: "reports to",
};
export const REACTION_LABEL: Record<string, string> = {
  LIKE: "liked", PRAISE: "celebrated", EMPATHY: "loved", INTEREST: "found insightful", APPRECIATION: "supported", ENTERTAINMENT: "found funny",
};

/** The words on the line: "🤝 two-way · 💬 commented ×3". */
export function tieLabel(l: TieLink): string {
  const n = l.counts[l.primary] ?? 0;
  const head = `${KIND_EMOJI[l.primary]} ${KIND_VERB[l.primary]}${n > 1 && ENGAGEMENT.has(l.primary) ? ` ×${n}` : ""}`;
  return l.reciprocal ? `🤝 two-way · ${head}` : head;
}

const MONTH = (iso: string | null) => (iso ? fmtMonthYear(iso) : "date unknown");
/** "💬 commented 6 times, latest Sep 2026" per kind, most telling first. */
export function tieCounts(l: TieLink): string[] {
  const kinds = (Object.keys(l.counts) as EdgeKind[]).sort((x, y) => KIND_RANK[y] - KIND_RANK[x]);
  return kinds.map((k) => {
    const n = l.counts[k] ?? 0;
    const latest = l.edges.filter((e) => e.kind === k).map((e) => e.at ?? "").sort().pop() || null;
    if (!ENGAGEMENT.has(k)) return `${KIND_EMOJI[k]} ${KIND_VERB[k]}`;
    const verb = k === "reaction" ? "reacted" : KIND_VERB[k];
    return `${KIND_EMOJI[k]} ${verb} ${n === 1 ? "once" : `${n} times`}, latest ${MONTH(latest)}`;
  });
}

export function actionOf(e: RelationshipEdge): string {
  if (e.kind === "reaction") return REACTION_LABEL[e.reaction_type ?? ""] ?? "reacted to";
  if (e.kind === "comment") return "commented on";
  if (e.kind === "reply") return "replied to";
  if (e.kind === "repost") return "reposted";
  if (e.kind === "mention") return "mentioned";
  if (e.kind === "same_school") return "studied at the same school as";
  if (e.kind === "worked_together") return "worked at the same company as";
  return "co-authored with";
}

/* ── colours ─────────────────────────────────────────────────────────────── */
export const ROLE_COLOR: Record<BuyingRole | "colleague", string> = {
  economic_buyer: "var(--brand)",
  champion: "var(--success)",
  technical_evaluator: "color-mix(in oklch, var(--foreground) 70%, transparent)",
  blocker: "var(--danger)",
  adjacent: "var(--border-strong)",
  wider_net: "var(--border-strong)",
  unknown: "var(--border-strong)",
  colleague: "color-mix(in oklch, var(--tie) 45%, var(--border-strong))",
};

/* ── layout: departments as columns, seniority as rows ───────────────────── */
export const NODE = 40;
export const ANCHOR_NODE = 52;
export const COLLEAGUE_NODE = 32;
export const sizeOf = (n: GraphNode) => (n.anchor ? ANCHOR_NODE : n.kind === "colleague" ? COLLEAGUE_NODE : NODE);

const SENIORITY_ROW: Record<string, number> = {
  CXO: 0, "Owner / Partner": 0, "Vice President": 1, Director: 2, "Experienced Manager": 3, "Entry Level Manager": 3, Strategic: 3,
  Senior: 4, "Entry Level": 5, "In Training": 5,
};
const rowOf = (c: Contact) => SENIORITY_ROW[c.seniority ?? ""] ?? (/\b(chief|cto|cio|ceo|evp|svp)\b/i.test(c.title ?? "") ? 0 : /\bvp|vice president\b/i.test(c.title ?? "") ? 1 : /\bdirector|head of\b/i.test(c.title ?? "") ? 2 : /\bmanager|lead\b/i.test(c.title ?? "") ? 3 : 4);

export type Pos = { x: number; y: number };
export type Lane = { key: string; label: string; x0: number; x1: number; y0: number; y1: number; count: number };
export type GraphLayout = { pos: Record<string, Pos>; lanes: Lane[]; band: { y0: number; y1: number; count: number } | null; bounds: { x0: number; y0: number; x1: number; y1: number } };

const GAP_X = 74;
const ROW_H = 92;
const SUBROW_H = 70;
const LANE_PAD = 30;
const LANE_GAP = 36;
const LANE_HEAD = 44;
const MAX_PER_ROW = 16;
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** Team of a person for the column (sub-department, else department); small teams fold into "Other teams". */
function laneKey(c: Contact): string {
  return c.sub_department || c.department || "Other teams";
}

export function layoutGraph(g: Graph, visible: Set<string>, opts: { wide: boolean }): GraphLayout {
  const pos: Record<string, Pos> = {};
  const contacts = g.nodes.filter((n) => n.kind === "contact" && visible.has(n.id)).map((n) => n.contact!);
  const byId = new Map(contacts.map((c) => [c.id, c]));
  // a report sits in its manager's column, so a tree never splits across departments
  const rootOf = (c: Contact) => { const ch = g.up.get(c.id) ?? []; const top = [...ch].reverse().find((id) => byId.has(id)); return top ? byId.get(top)! : c; };
  const groups = new Map<string, Contact[]>();
  for (const c of contacts) { const k = laneKey(rootOf(c)); groups.set(k, [...(groups.get(k) ?? []), c]); }
  let lanes = [...groups.entries()].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
  if (lanes.length > 7) {
    const keep = lanes.slice(0, 6), rest = lanes.slice(6).flatMap(([, v]) => v);
    const other = keep.find(([k]) => k === "Other teams");
    if (other) other[1].push(...rest); else keep.push(["Other teams", rest]);
    lanes = keep;
  }

  /* each lane: rows by seniority band; inside a band, reports follow their manager's order */
  type Placed = { key: string; label: string; w: number; h: number; items: { id: string; dx: number; dy: number }[] };
  const placed: Placed[] = [];
  for (const [key, list] of lanes) {
    // big departments get wider rows so the chart reads as a landscape org chart, not a tall column
    const perRow = opts.wide ? clamp(Math.ceil(Math.sqrt(list.length * 2.2)), 4, MAX_PER_ROW) : 4;
    const rows = new Map<number, Contact[]>();
    for (const c of list) rows.set(rowOf(c), [...(rows.get(rowOf(c)) ?? []), c]);
    const order = new Map<string, number>();
    const items: { id: string; dx: number; dy: number }[] = [];
    let y = 0, w = 0;
    for (const r of [...rows.keys()].sort((a, b) => a - b)) {
      const row = rows.get(r)!;
      row.sort((a, b) => {
        const pa = a.manager_id ? order.get(a.manager_id) : undefined, pb = b.manager_id ? order.get(b.manager_id) : undefined;
        if (pa !== undefined || pb !== undefined) return (pa ?? 1e9) - (pb ?? 1e9) || b.rank_score - a.rank_score;
        return Number(b.is_anchor) - Number(a.is_anchor) || b.rank_score - a.rank_score || a.name.localeCompare(b.name);
      });
      row.forEach((c, i) => order.set(c.id, i + r * 1000));
      for (let i = 0; i < row.length; i += perRow) {
        const chunk = row.slice(i, i + perRow);
        chunk.forEach((c, j) => items.push({ id: c.id, dx: (j - (chunk.length - 1) / 2) * GAP_X, dy: y }));
        w = Math.max(w, chunk.length * GAP_X);
        y += i + perRow < row.length ? SUBROW_H : ROW_H;
      }
    }
    placed.push({ key, label: key, w: Math.max(w, 150) + LANE_PAD * 2, h: y - ROW_H + NODE + LANE_PAD * 2 + LANE_HEAD, items });
  }
  /* lanes left to right, wrapping into lane rows near a 16:10 frame (a phone gets a narrow column) */
  const total = placed.reduce((s, p) => s + p.w + LANE_GAP, 0);
  const area = placed.reduce((s, p) => s + p.w * p.h, 0);
  const target = opts.wide ? Math.max(...placed.map((p) => p.w), Math.min(total, Math.sqrt(area * 1.7) * 1.15)) : 380;
  const out: Lane[] = [];
  let x = 0, y = 0, lineH = 0;
  for (const p of placed) {
    if (x > 0 && x + p.w > target) { x = 0; y += lineH + LANE_GAP; lineH = 0; }
    const cx = x + p.w / 2, top = y + LANE_PAD + LANE_HEAD + NODE / 2;
    for (const it of p.items) pos[it.id] = { x: cx + it.dx, y: top + it.dy };
    out.push({ key: p.key, label: p.label, x0: x, x1: x + p.w, y0: y, y1: y + p.h, count: p.items.length });
    x += p.w + LANE_GAP; lineH = Math.max(lineH, p.h);
  }
  let x1 = Math.max(0, ...out.map((l) => l.x1));
  /* centre each lane row */
  const rowsY = [...new Set(out.map((l) => l.y0))];
  for (const ry of rowsY) {
    const ls = out.filter((l) => l.y0 === ry); const rw = ls[ls.length - 1].x1 - ls[0].x0; const shift = (x1 - rw) / 2 - ls[0].x0;
    if (shift <= 0) continue;
    for (const l of ls) {
      l.x0 += shift; l.x1 += shift;
      for (const it of placed.find((p) => p.key === l.key)!.items) pos[it.id].x += shift;
    }
  }
  const chartBottom = Math.max(0, ...out.map((l) => l.y1));

  /* colleagues off the map: a band under the chart, each under the mapped person they are most tied to */
  const col = g.nodes.filter((n) => n.kind === "colleague" && visible.has(n.id));
  let band: GraphLayout["band"] = null;
  if (col.length) {
    const anchorX = (id: string) => {
      let best: { x: number; s: number } | null = null;
      for (const t of g.ties) {
        if (t.a !== id && t.b !== id) continue;
        const o = t.a === id ? t.b : t.a; const p = pos[o];
        if (p && (!best || t.strength > best.s)) best = { x: p.x, s: t.strength };
      }
      return best?.x ?? x1 / 2;
    };
    const sorted = col.map((n) => ({ id: n.id, x: anchorX(n.id) })).sort((a, b) => a.x - b.x || a.id.localeCompare(b.id));
    const per = Math.max(4, Math.floor(Math.max(x1, 320) / 52));
    const y0 = chartBottom + 70;
    sorted.forEach((s, i) => {
      const r = Math.floor(i / per), k = i % per, n = Math.min(per, sorted.length - r * per);
      const span = Math.max(x1, 320);
      pos[s.id] = { x: (span - (n - 1) * 52) / 2 + k * 52 + (x1 < 320 ? (x1 - 320) / 2 : 0), y: y0 + 34 + r * 54 };
    });
    band = { y0, y1: y0 + 34 + Math.ceil(sorted.length / per) * 54, count: col.length };
  }
  x1 = Math.max(x1, ...Object.values(pos).map((p) => p.x + NODE));
  const x0 = Math.min(0, ...Object.values(pos).map((p) => p.x - NODE));
  const y1 = Math.max(band?.y1 ?? chartBottom, chartBottom) + 20;
  return { pos, lanes: out, band, bounds: { x0, y0: -10, x1, y1 } };
}

/** Quadratic curve for a tie, bowed sideways so it never lies on a reporting line; returns the path and the label point. */
export function tieCurve(p: Pos, q: Pos, i: number): { d: string; mx: number; my: number } {
  const dx = q.x - p.x, dy = q.y - p.y, len = Math.hypot(dx, dy) || 1;
  const bow = Math.min(140, 26 + len * 0.22) * (i % 2 ? -1 : 1);
  const cx = (p.x + q.x) / 2 - (dy / len) * bow, cy = (p.y + q.y) / 2 + (dx / len) * bow;
  return { d: `M${p.x},${p.y} Q${cx},${cy} ${q.x},${q.y}`, mx: 0.25 * p.x + 0.5 * cx + 0.25 * q.x, my: 0.25 * p.y + 0.5 * cy + 0.25 * q.y };
}

/** Elbow from a manager down to a report, org-chart style. */
export function reportPath(p: Pos, q: Pos): string {
  if (Math.abs(q.y - p.y) < 8) return `M${p.x},${p.y} L${q.x},${q.y}`;
  const my = p.y + (q.y - p.y) / 2;
  return `M${p.x},${p.y} L${p.x},${my} L${q.x},${my} L${q.x},${q.y}`;
}
