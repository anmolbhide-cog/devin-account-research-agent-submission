import type { BuyingRole, Contact, EdgeKind, PlanItem, RelationshipEdge } from "@/lib/api";
import type { Graph, GraphNode, TieLink } from "@/lib/buying-graph";

/* The relationship map, made simple: faces are the nodes, lines are the relationship.
 *
 * - Who is shown by default: the buying center (anchors, then the strongest-ranked buyer roles) plus anyone with a
 *   strong or two-way tie to them, capped so the map stays readable (about 15 to 40 faces). Everyone else sits behind
 *   "Show everyone".
 * - Layout: one row per seniority band (C-suite at the top), so the hierarchy reads without drawing a dense tree;
 *   inside a row, people are ordered next to the people they are tied to (barycentre passes) to keep lines short.
 * - Words: every line has a plain sentence ("Sam commented on 4 of Jordan's posts and liked 9 since March...") and the
 *   map leads with 3 to 5 insights written the same way.
 *
 * Built on buildGraph (lib/buying-graph.ts): ties, strengths and the two-way flag come from the brief, nothing here
 * invents an edge. Deterministic: the same brief always draws the same map. */

/* ── importance and size ─────────────────────────────────────────────────── */
const ROLE_WEIGHT: Record<BuyingRole | "colleague", number> = {
  economic_buyer: 4, champion: 3.5, technical_evaluator: 2.5, blocker: 2.5, adjacent: 1, wider_net: 0.6, unknown: 0.5, colleague: 0,
};
export const KEY_ROLES: ReadonlySet<string> = new Set(["economic_buyer", "champion", "technical_evaluator", "blocker"]);

export function importance(n: GraphNode, plan?: Record<string, PlanItem>): number {
  const c = n.contact;
  if (!c) return 0;
  const p = plan?.[c.id]?.priority;
  return ROLE_WEIGHT[n.role] + (n.anchor ? 3 : 0) + Math.min(1.5, c.rank_score ?? 0) * 2 + (p === 1 ? 2 : p === 2 ? 1 : 0);
}

/** Face diameter in px: bigger = matters more to the deal. */
export function faceSize(n: GraphNode, plan?: Record<string, PlanItem>): number {
  if (n.kind === "colleague") return 34;
  const base = n.role === "economic_buyer" ? 54 : n.role === "champion" ? 50 : KEY_ROLES.has(n.role) ? 46 : 40;
  const p = n.contact ? plan?.[n.contact.id]?.priority : undefined;
  return base + (n.anchor ? 10 : 0) + (p === 1 ? 4 : 0);
}

/* ── which kind of line ──────────────────────────────────────────────────── */
export type TieStyle = "twoway" | "comment" | "like" | "profile";
const TALK = new Set<EdgeKind>(["comment", "reply", "repost", "mention", "coauthor"]);
export function styleOf(t: TieLink): TieStyle {
  if (t.reciprocal) return "twoway";
  if (t.edges.some((e) => TALK.has(e.kind))) return "comment";
  if (t.counts.reaction) return "like";
  return "profile";
}
export const talkCount = (t: TieLink) => t.edges.filter((e) => TALK.has(e.kind)).length;
export const likeCount = (t: TieLink) => t.counts.reaction ?? 0;

/** The words on the line's pill: "🤝 💬 4 · 👍 9". */
export function pillText(t: TieLink): string {
  const c = talkCount(t), l = likeCount(t);
  const parts = [c ? `💬 ${c}` : "", l ? `👍 ${l}` : ""].filter(Boolean);
  if (!parts.length) return t.counts.worked_together ? "🏢 worked together" : "🎓 same school";
  return (t.reciprocal ? "🤝 " : "") + parts.join(" · ");
}

/* ── plain sentences ─────────────────────────────────────────────────────── */
const lc = (s: string | null | undefined) => (s ?? "").toLowerCase().replace(/[^a-z0-9]/g, "");
const slugOf = (u: string | null | undefined) => {
  const s = (u ?? "").toLowerCase().replace(/[?#].*$/, "").replace(/\/+$/, "");
  return s.includes("/in/") ? s.slice(s.lastIndexOf("/") + 1) : "";
};
const isNode = (name: string, url: string | null, n: GraphNode) => (!!slugOf(url) && slugOf(url) === slugOf(n.url)) || lc(name) === lc(n.name) || (n.id.startsWith("c:") && n.id.slice(2) === slugOf(url));
import { firstName } from "./format";
export { firstName };

/** Edges from a to b and from b to a (engagement only). */
export function split(t: TieLink, g: Graph): { a: GraphNode; b: GraphNode; ab: RelationshipEdge[]; ba: RelationshipEdge[]; profile: RelationshipEdge[] } {
  const a = g.byId.get(t.a)!, b = g.byId.get(t.b)!;
  const ab: RelationshipEdge[] = [], ba: RelationshipEdge[] = [], profile: RelationshipEdge[] = [];
  for (const e of t.edges) {
    if (e.kind === "same_school" || e.kind === "worked_together") { profile.push(e); continue; }
    if (isNode(e.src_name, e.src_url, a) || isNode(e.dst_name, e.dst_url, b)) ab.push(e); else ba.push(e);
  }
  return { a, b, ab, ba, profile };
}

const count = (n: number) => (n === 1 ? "one" : n === 2 ? "two" : n === 3 ? "three" : String(n));
const times = (n: number) => (n === 1 ? "once" : n === 2 ? "twice" : `${n} times`);
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
function since(iso: string | null, last: string | null, now: Date): string {
  if (!iso) return "";
  const d = new Date(iso.slice(0, 10) + "T00:00:00Z");
  if (Number.isNaN(d.getTime())) return "";
  const month = `${MONTHS[d.getUTCMonth()]}${d.getUTCFullYear() === now.getUTCFullYear() ? "" : ` ${d.getUTCFullYear()}`}`;
  return iso.slice(0, 7) === (last ?? "").slice(0, 7) ? ` in ${month}` : ` since ${month}`;
}
function list(items: string[]): string {
  return items.length <= 1 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

/** "commented on 4 of Jordan's posts and liked 9" for one direction; empty when nothing went that way. */
function did(es: RelationshipEdge[], other: string): string {
  const key = (e: RelationshipEdge, i: number) => e.post_url ?? `${e.at}:${i}`;
  const posts = new Set(es.filter((e) => e.kind === "comment").map(key));
  const likes = new Set(es.filter((e) => e.kind === "reaction").map(key)).size;
  const replies = es.filter((e) => e.kind === "reply").length;
  const reposts = es.filter((e) => e.kind === "repost").length;
  const mentions = es.filter((e) => e.kind === "mention" || e.kind === "coauthor").length;
  const out: string[] = [];
  if (posts.size) out.push(`commented on ${count(posts.size)} of ${other}'s posts`);
  if (likes) out.push(out.length ? `liked ${count(likes)}` : `liked ${count(likes)} of ${other}'s posts`);
  if (replies) out.push(out.length ? `replied ${times(replies)}` : `replied to ${other} ${times(replies)}`);
  if (reposts) out.push(`reposted ${other} ${times(reposts)}`);
  if (mentions) out.push(`mentioned ${other} ${times(mentions)}`);
  return list(out);
}

/** One plain paragraph saying what the line is made of. */
export function tieSentence(t: TieLink, g: Graph, now = new Date()): string {
  const { a, b, ab, ba, profile } = split(t, g);
  const [s, d, sd, ds] = ab.length >= ba.length ? [a, b, ab, ba] : [b, a, ba, ab];
  const S = firstName(s.name), D = firstName(d.name);
  const dates = [...sd, ...ds].map((e) => e.at ?? "").filter(Boolean).sort();
  const first = dates[0] ?? null, last = dates[dates.length - 1] ?? null;
  const out: string[] = [];
  if (sd.length) {
    const back = did(ds, S);
    let line = `${S} ${did(sd, D)}${since(first, last, now)}.`;
    if (back) line += ` ${D} ${back}${t.reciprocal ? ", so this is a two-way relationship." : "."}`;
    else if (t.reciprocal) line += " Both engage with each other's posts, so this is a two-way relationship.";
    else line += ` ${D} has not engaged back yet.`;
    out.push(line);
  }
  if (profile.length) {
    const what = profile.map((e) => e.text).filter(Boolean).slice(0, 2).join("; ");
    out.push(`${sd.length ? "They also" : `${S} and ${D}`} share a background${what ? ` (${what})` : ""}${sd.length ? "." : ", which is context rather than proof they know each other."}`);
  }
  const ua = g.up.get(a.id) ?? [], ub = g.up.get(b.id) ?? [];
  if (ua[0] === b.id) out.push(`${firstName(a.name)} reports to ${firstName(b.name)} (inferred).`);
  else if (ub[0] === a.id) out.push(`${firstName(b.name)} reports to ${firstName(a.name)} (inferred).`);
  if (/ICP-fit and above/.test(t.reason)) {
    const m = ua.includes(b.id) ? b : a;
    out.push(`${firstName(m.name)} is a senior ICP fit above the other, which makes this tie count more.`);
  }
  return out.join(" ");
}

/** Shorter version for the insight cards: just the engagement. */
export function shortSentence(t: TieLink, g: Graph, now = new Date()): string {
  return tieSentence(t, g, now).split(/(?<=\.)\s+(?=[A-Z])/).filter((x) => !/reports to|ICP fit/.test(x)).slice(0, 2).join(" ");
}

/* ── who is on the map ───────────────────────────────────────────────────── */
export type MapSelection = { nodes: Set<string>; ties: TieLink[]; core: Set<string> };

export function selectDefault(g: Graph, plan?: Record<string, PlanItem>, opts: { max?: number; min?: number } = {}): MapSelection {
  const max = opts.max ?? 40, min = opts.min ?? 15;
  const contacts = g.nodes.filter((n) => n.kind === "contact");
  const imp = new Map(g.nodes.map((n) => [n.id, importance(n, plan)]));
  const byImp = (x: GraphNode, y: GraphNode) => (imp.get(y.id)! - imp.get(x.id)!) || x.name.localeCompare(y.name);
  const core = new Set(contacts.filter((n) => n.anchor).map((n) => n.id));
  for (const n of contacts.filter((n) => KEY_ROLES.has(n.role) && !core.has(n.id)).sort(byImp)) {
    if (core.size >= 8) break;
    core.add(n.id);
  }
  const nodes = new Set(core);
  // the backbone: each key person's inferred manager, when that manager is on the buying map
  for (const id of [...core]) { const m = g.up.get(id)?.[0]; if (m && g.byId.get(m)?.contact) nodes.add(m); }
  // and their direct reports (best first), so the map shows who sits under whom
  const reportsOf = g.reports.filter((r) => core.has(r.a) && !nodes.has(r.b)).map((r) => g.byId.get(r.b)!).sort(byImp);
  for (const n of reportsOf.slice(0, 8)) nodes.add(n.id);
  const engaged = g.ties.filter((t) => t.engaged);
  const rankTie = (x: TieLink, y: TieLink) => Number(y.reciprocal) - Number(x.reciprocal) || y.strength - x.strength || x.id.localeCompare(y.id);
  // strong or two-way ties into the buying center
  for (const t of engaged.filter((t) => (t.strong || t.reciprocal) && (core.has(t.a) || core.has(t.b))).sort(rankTie)) {
    if (nodes.size >= max) break;
    nodes.add(t.a); nodes.add(t.b);
  }
  // too few faces: weaker ties into the buying center, then the next most important people with any tie
  if (nodes.size < min) for (const t of engaged.filter((t) => core.has(t.a) || core.has(t.b)).sort(rankTie)) {
    if (nodes.size >= min) break;
    nodes.add(t.a); nodes.add(t.b);
  }
  if (nodes.size < min) {
    const tied = new Set(engaged.flatMap((t) => [t.a, t.b]));
    for (const n of contacts.filter((n) => !nodes.has(n.id)).sort((x, y) => Number(tied.has(y.id)) - Number(tied.has(x.id)) || byImp(x, y))) {
      if (nodes.size >= min) break;
      nodes.add(n.id);
    }
  }
  const ties = engaged.filter((t) => nodes.has(t.a) && nodes.has(t.b) && (t.strong || t.reciprocal || (core.has(t.a) && core.has(t.b))));
  return { nodes, ties, core };
}

/** Everyone on the buying map, plus colleagues off it who comment, reply or hold a strong tie (a single like from a
 *  stranger is noise at this zoom; it still shows in a person's own sheet). */
export function selectAll(g: Graph): MapSelection {
  const worth = (t: TieLink) => t.engaged && (t.strong || t.reciprocal || t.edges.some((e) => TALK.has(e.kind)));
  const nodes = new Set(g.nodes.filter((n) => n.kind === "contact").map((n) => n.id));
  for (const t of g.ties) if (worth(t)) { nodes.add(t.a); nodes.add(t.b); }
  const ties = g.ties.filter((t) => nodes.has(t.a) && nodes.has(t.b) && (t.engaged || t.edges.length));
  return { nodes, ties, core: new Set(g.nodes.filter((n) => n.anchor).map((n) => n.id)) };
}

/** A tie worth a full-strength line; the rest (one-off likes, shared background) draw faint in "everyone". */
export const isMajor = (t: TieLink) => t.engaged && (t.strong || t.reciprocal || t.edges.some((e) => TALK.has(e.kind)));

/* ── insights ────────────────────────────────────────────────────────────── */
export type Insight = { id: string; tie: string; emoji: string; title: string; text: string };

export function insightsFor(g: Graph, sel: MapSelection, plan?: Record<string, PlanItem>, now = new Date()): Insight[] {
  const ties = sel.ties.filter((t) => t.engaged);
  const imp = (id: string) => importance(g.byId.get(id)!, plan);
  const rank = (x: TieLink, y: TieLink) => Number(y.reciprocal) - Number(x.reciprocal) || y.strength - x.strength || x.id.localeCompare(y.id);
  const used = new Set<string>();
  const seen = new Map<string, number>();
  const out: Insight[] = [];
  // prefer a tie whose people have not already appeared twice, so the strip is not five cards about one person
  const pick = (ts: TieLink[]) => ts.find((t) => !used.has(t.id) && (seen.get(t.a) ?? 0) < 2 && (seen.get(t.b) ?? 0) < 2) ?? ts.find((t) => !used.has(t.id));
  const add = (t: TieLink | undefined, emoji: string, title: string) => {
    if (!t || used.has(t.id) || out.length >= 5) return;
    used.add(t.id);
    for (const id of [t.a, t.b]) seen.set(id, (seen.get(id) ?? 0) + 1);
    out.push({ id: `i${out.length}`, tie: t.id, emoji, title, text: shortSentence(t, g, now) });
  };
  const roleOf = (id: string) => g.byId.get(id)?.role;
  const touching = (role: string) => ties.filter((t) => roleOf(t.a) === role || roleOf(t.b) === role)
    .sort((x, y) => rank(x, y) || Math.max(imp(y.a), imp(y.b)) - Math.max(imp(x.a), imp(x.b)));
  const team = (id: string) => { const c = g.byId.get(id)?.contact; return c ? c.sub_department || c.department || "" : "colleague"; };
  const crossTeam = (t: TieLink) => t.cross && team(t.a) !== team(t.b);
  const nameIn = (t: TieLink, role: string) => { const n = g.byId.get(roleOf(t.a) === role ? t.a : t.b)!; return firstName(n.name); };

  const champ = touching("champion");
  const champTwo = pick(champ.filter((t) => t.reciprocal));
  add(champTwo ?? pick(champ), champTwo ? "🤝" : "💬", champTwo ? `Two-way tie into champion ${champTwo ? nameIn(champTwo, "champion") : ""}` : `Closest tie to champion ${champ[0] ? nameIn(champ[0], "champion") : ""}`);
  const eb = touching("economic_buyer").filter((t) => !used.has(t.id));
  const ebCross = pick(eb.filter(crossTeam));
  const ebAny = ebCross ?? pick(eb);
  if (ebAny) add(ebAny, "🧭", ebCross ? `Cross-team route to ${nameIn(ebAny, "economic_buyer")}, who signs` : `Closest tie to ${nameIn(ebAny, "economic_buyer")}, who signs`);
  // the best-connected face: most lines on this map
  const deg = new Map<string, TieLink[]>();
  for (const t of ties) for (const id of [t.a, t.b]) deg.set(id, [...(deg.get(id) ?? []), t]);
  const hub = [...deg.entries()].sort((x, y) => y[1].length - x[1].length || imp(y[0]) - imp(x[0]))[0];
  if (hub && hub[1].length >= 3) {
    const n = g.byId.get(hub[0])!;
    const best = pick(hub[1].sort(rank));
    if (best && out.length < 5) {
      used.add(best.id);
      for (const id of [best.a, best.b]) seen.set(id, (seen.get(id) ?? 0) + 1);
      out.push({ id: `i${out.length}`, tie: best.id, emoji: "⭐", title: `${firstName(n.name)} is the most connected`, text: `${n.name} engages with ${hub[1].length} people on this map. Strongest: ${shortSentence(best, g, now)}` });
    }
  }
  add(pick(ties.filter(crossTeam).sort(rank)), "↔️", "Strongest tie across teams");
  const blk = pick(touching("blocker"));
  if (blk) add(blk, "⚠️", `Who has the ear of ${nameIn(blk, "blocker")}, who can block`);
  const tech = pick(touching("technical_evaluator"));
  if (tech) add(tech, "🛠️", `Tie into ${nameIn(tech, "technical_evaluator")}, who evaluates`);
  for (const t of [...ties].sort(rank)) { if (out.length >= 3) break; add(t, t.reciprocal ? "🤝" : "💬", t.reciprocal ? "Strong two-way tie" : "Strong tie"); }
  return out;
}

/* ── layout: one row per seniority band ──────────────────────────────────── */
export const TIERS = ["C-suite", "VPs", "Directors", "Managers", "Individual contributors", "Colleagues not on the buying map"] as const;
const SENIORITY_TIER: Record<string, number> = {
  CXO: 0, "Owner / Partner": 0, "Vice President": 1, Director: 2, "Experienced Manager": 3, "Entry Level Manager": 3, Strategic: 3,
  Senior: 4, "Entry Level": 4, "In Training": 4,
};
export function tierOf(n: GraphNode): number {
  const c = n.contact;
  if (!c) return 5;
  const t = c.title ?? "";
  return SENIORITY_TIER[c.seniority ?? ""] ?? (/\b(chief|cto|cio|ceo|evp|svp)\b/i.test(t) ? 0 : /\bvp\b|vice president/i.test(t) ? 1 : /\bdirector\b|head of/i.test(t) ? 2 : /\bmanager\b|\blead\b/i.test(t) ? 3 : 4);
}

export type Pos = { x: number; y: number };
export type MapLayout = { pos: Record<string, Pos>; rows: { tier: number; label: string; y0: number; y1: number }[]; bounds: { x0: number; y0: number; x1: number; y1: number } };

/** Nearest visible manager for each visible contact (skips hidden people in between); `direct` when it is the actual manager. */
export function reportLines(g: Graph, visible: Set<string>): { a: string; b: string; direct: boolean; id: string }[] {
  const out: { a: string; b: string; direct: boolean; id: string }[] = [];
  for (const id of visible) {
    const chain = g.up.get(id) ?? [];
    const k = chain.findIndex((m) => visible.has(m));
    if (k >= 0) out.push({ a: chain[k], b: id, direct: k === 0, id: `r:${chain[k]}>${id}` });
  }
  return out;
}

export function layoutMap(g: Graph, visible: Set<string>, ties: TieLink[], opts: { perRow: number; gapX: number; plan?: Record<string, PlanItem> }): MapLayout {
  const { perRow, gapX } = opts;
  const ROW_H = 150, SUB_H = 118;
  const nodes = g.nodes.filter((n) => visible.has(n.id));
  const tiers = new Map<number, GraphNode[]>();
  for (const n of nodes) tiers.set(tierOf(n), [...(tiers.get(tierOf(n)) ?? []), n]);
  const imp = new Map(nodes.map((n) => [n.id, importance(n, opts.plan)]));
  const team = (n: GraphNode) => n.contact?.sub_department || n.contact?.department || "~";
  // neighbours for ordering: reporting lines weigh more than ties
  const nb = new Map<string, { id: string; w: number }[]>();
  const link = (a: string, b: string, w: number) => { nb.set(a, [...(nb.get(a) ?? []), { id: b, w }]); nb.set(b, [...(nb.get(b) ?? []), { id: a, w }]); };
  for (const r of reportLines(g, visible)) link(r.a, r.b, 3);
  for (const t of ties) link(t.a, t.b, 1 + t.strength * 2);

  const order = [...tiers.keys()].sort((a, b) => a - b);
  const rowsOf = new Map<number, GraphNode[]>();
  for (const k of order) {
    // start: by team, most important in the middle of their team
    rowsOf.set(k, [...tiers.get(k)!].sort((x, y) => team(x).localeCompare(team(y)) || imp.get(y.id)! - imp.get(x.id)! || x.id.localeCompare(y.id)));
  }
  const pos: Record<string, Pos> = {};
  const place = () => {
    let y = 0;
    for (const k of order) {
      const row = rowsOf.get(k)!;
      for (let i = 0; i < row.length; i += perRow) {
        const chunk = row.slice(i, i + perRow);
        chunk.forEach((n, j) => { pos[n.id] = { x: (j - (chunk.length - 1) / 2) * gapX + (Math.floor(i / perRow) % 2 ? gapX / 2 : 0) * (chunk.length === perRow ? 1 : 0), y }; });
        y += i + perRow < row.length ? SUB_H : ROW_H;
      }
    }
  };
  place();
  // barycentre passes: pull people toward who they are tied to, so lines stay short and the picture untangles
  for (let pass = 0; pass < 6; pass++) {
    for (const k of order) {
      const row = rowsOf.get(k)!;
      const bc = new Map(row.map((n, i) => {
        const ns = (nb.get(n.id) ?? []).filter((m) => pos[m.id]);
        const w = ns.reduce((s, m) => s + m.w, 0);
        const x = w ? ns.reduce((s, m) => s + pos[m.id].x * m.w, 0) / w : pos[n.id].x;
        return [n.id, x * 0.85 + pos[n.id].x * 0.15 + i * 1e-3] as const;
      }));
      row.sort((x, y) => bc.get(x.id)! - bc.get(y.id)!);
    }
    place();
  }
  const rows: MapLayout["rows"] = [];
  let y = 0;
  for (const k of order) {
    const n = rowsOf.get(k)!.length, lines = Math.ceil(n / perRow);
    const h = (lines - 1) * SUB_H;
    rows.push({ tier: k, label: TIERS[k], y0: y - 56, y1: y + h + 64 });
    y += h + ROW_H;
  }
  const xs = Object.values(pos).map((p) => p.x), ys = Object.values(pos).map((p) => p.y);
  const half = gapX / 2 + 10;
  return { pos, rows, bounds: { x0: Math.min(0, ...xs) - half - 90, y0: Math.min(0, ...ys) - 60, x1: Math.max(0, ...xs) + half, y1: Math.max(0, ...ys) + 70 } };
}

/** A gentle curve between two faces; bowed more when they sit in the same row so the line clears the faces between. */
export function curve(p: Pos, q: Pos, i: number): { d: string; at: (t: number) => Pos } {
  const dx = q.x - p.x, dy = q.y - p.y, len = Math.hypot(dx, dy) || 1;
  const same = Math.abs(dy) < 30;
  const bow = (same ? Math.min(90, 24 + len * 0.18) : Math.min(60, 10 + len * 0.1)) * (i % 2 ? -1 : 1);
  const cx = (p.x + q.x) / 2 - (dy / len) * bow, cy = (p.y + q.y) / 2 + (dx / len) * bow;
  return {
    d: `M${p.x},${p.y} Q${cx},${cy} ${q.x},${q.y}`,
    at: (t) => ({ x: (1 - t) * (1 - t) * p.x + 2 * (1 - t) * t * cx + t * t * q.x, y: (1 - t) * (1 - t) * p.y + 2 * (1 - t) * t * cy + t * t * q.y }),
  };
}

/** Manager down to report: a soft S-curve. */
export function reportCurve(p: Pos, q: Pos): string {
  if (Math.abs(q.y - p.y) < 20) return `M${p.x},${p.y} L${q.x},${q.y}`;
  const my = (p.y + q.y) / 2;
  return `M${p.x},${p.y} C${p.x},${my} ${q.x},${my} ${q.x},${q.y}`;
}

/** "Director, Platform Engineering" from a long title. */
export function shortTitle(c: Contact | null): string {
  const t = (c?.title ?? "").replace(/\s+/g, " ").trim();
  if (!t) return "";
  const cut = t.split(/\s[|•·]\s|\s@\s/)[0];
  return cut.length > 56 ? cut.slice(0, 54).trimEnd() + "…" : cut;
}
