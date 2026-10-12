import type { OrgChart, OrgNode } from "@/lib/api";

/* Top-down tidy tree for the org chart (Reingold-Tilford in spirit, written by hand: subtree widths bottom-up, then
 * children placed left to right and centred under their parent). Deterministic, no overlaps, cheap enough to run
 * on every expand / collapse for a few hundred people. Collapsed nodes keep their descendants hidden and remember
 * how many they hide, for the "+3 reports" pill. */

export const NODE_W = 148;
export const NODE_H = 112;
export const GAP_X = 16;
export const GAP_Y = 64;
export const ROOT_GAP = 64;
export const FACE_R = 23;
/** Three or more reports that have nothing drawn under them stack vertically under their manager, like a classic
 *  org chart, instead of spreading the tree sideways; the spine runs down their left. */
export const STACK_MIN = 3;
export const STACK_GAP = 28;
export const STACK_SHIFT = 26;

export type Placed = { id: string; x: number; y: number; depth: number; parent: string | null; kids: string[]; hidden: number; stacked: boolean };
export type Link = { parent: string; child: string; kind: "elbow" | "spine" };
export type TreeLayout = {
  pos: Map<string, Placed>;
  width: number;
  height: number;
  links: Link[];
  /** visible ids in draw order (parents before children) */
  order: string[];
};

export function nodeMap(chart: OrgChart): Map<string, OrgNode> {
  return new Map(chart.nodes.map((n) => [n.id, n]));
}

/** manager id -> report ids. Anchors first, then the payload's order (seniority, then rank). */
export function childrenOf(chart: OrgChart): Map<string, string[]> {
  const byId = nodeMap(chart);
  const kids = new Map<string, string[]>();
  for (const n of chart.nodes) {
    if (n.manager_id && n.manager_id !== n.id && byId.has(n.manager_id)) kids.set(n.manager_id, [...(kids.get(n.manager_id) ?? []), n.id]);
  }
  for (const [k, list] of kids) {
    list.sort((a, b) => Number(byId.get(b)!.is_anchor) - Number(byId.get(a)!.is_anchor));
    kids.set(k, list);
  }
  return kids;
}

/** Roots: the payload's roots plus anyone whose manager is not drawn, in the payload's order. */
export function rootsOf(chart: OrgChart): string[] {
  const byId = nodeMap(chart);
  const seen = new Set<string>();
  const out: string[] = [];
  for (const id of chart.roots) if (byId.has(id) && !seen.has(id)) { seen.add(id); out.push(id); }
  for (const n of chart.nodes) if (!(n.manager_id && byId.has(n.manager_id) && n.manager_id !== n.id) && !seen.has(n.id)) { seen.add(n.id); out.push(n.id); }
  return out;
}

export function descendantsOf(kids: Map<string, string[]>, id: string): number {
  let n = 0;
  const stack = [...(kids.get(id) ?? [])];
  const seen = new Set<string>();
  while (stack.length) {
    const x = stack.pop()!;
    if (seen.has(x)) continue;
    seen.add(x);
    n++;
    stack.push(...(kids.get(x) ?? []));
  }
  return n;
}

/** Everyone with reports starts collapsed except the anchors and the people above them, so the first view shows
 *  the buying center and its chain of command, with "+n reports" pills to open the wider net. */
export function defaultCollapsed(chart: OrgChart): Set<string> {
  const byId = nodeMap(chart);
  const kids = childrenOf(chart);
  const open = new Set<string>();
  for (const n of chart.nodes) {
    if (!n.is_anchor) continue;
    open.add(n.id);
    let cur = n.manager_id;
    let guard = 0;
    while (cur && byId.has(cur) && !open.has(cur) && guard++ < 20) { open.add(cur); cur = byId.get(cur)!.manager_id; }
  }
  const out = new Set<string>();
  for (const [id, list] of kids) if (list.length && !open.has(id)) out.add(id);
  return out;
}

export function allWithReports(chart: OrgChart): Set<string> {
  return new Set([...childrenOf(chart).entries()].filter(([, v]) => v.length).map(([k]) => k));
}

export function layoutTree(chart: OrgChart, collapsed: Set<string>): TreeLayout {
  const kids = childrenOf(chart);
  const roots = rootsOf(chart);
  const seen = new Set<string>();
  const visibleKids = (id: string) => (collapsed.has(id) ? [] : (kids.get(id) ?? []));
  const isLeaf = (id: string) => visibleKids(id).length === 0;
  const stacks = (id: string) => { const ch = visibleKids(id); return ch.length >= STACK_MIN && ch.every(isLeaf); };
  const widths = new Map<string, number>();
  const width = (id: string): number => {
    const w = widths.get(id);
    if (w !== undefined) return w;
    seen.add(id);
    const ch = visibleKids(id).filter((k) => !seen.has(k));
    const inner = stacks(id) ? NODE_W + STACK_SHIFT : ch.length ? ch.reduce((s, k) => s + width(k), 0) + GAP_X * (ch.length - 1) : 0;
    const out = Math.max(NODE_W, inner);
    widths.set(id, out);
    return out;
  };
  const pos = new Map<string, Placed>();
  const links: Link[] = [];
  const order: string[] = [];
  let maxY = 0;
  const rowY = (depth: number) => depth * (NODE_H + GAP_Y) + NODE_H / 2;
  const place = (id: string, x0: number, depth: number, parent: string | null, y = rowY(depth)) => {
    const w = width(id);
    const ch = visibleKids(id).filter((k) => !pos.has(k));
    pos.set(id, { id, x: x0 + w / 2, y, depth, parent, kids: ch, hidden: collapsed.has(id) ? descendantsOf(kids, id) : 0, stacked: false });
    order.push(id);
    maxY = Math.max(maxY, y + NODE_H / 2 + (collapsed.has(id) ? 24 : 0));
    if (!ch.length) return;
    if (stacks(id)) {
      const px = x0 + w / 2;
      let cy = y + NODE_H / 2 + GAP_Y / 2 + NODE_H / 2;
      for (const k of ch) {
        pos.set(k, { id: k, x: px + STACK_SHIFT, y: cy, depth: depth + 1, parent: id, kids: [], hidden: collapsed.has(k) ? descendantsOf(kids, k) : 0, stacked: true });
        order.push(k);
        links.push({ parent: id, child: k, kind: "spine" });
        maxY = Math.max(maxY, cy + NODE_H / 2 + (collapsed.has(k) ? 24 : 0));
        cy += NODE_H + STACK_GAP;
      }
      return;
    }
    const inner = ch.reduce((s, k) => s + width(k), 0) + GAP_X * (ch.length - 1);
    let x = x0 + (w - inner) / 2;
    for (const k of ch) {
      links.push({ parent: id, child: k, kind: "elbow" });
      place(k, x, depth + 1, id);
      x += width(k) + GAP_X;
    }
  };
  let cursor = 0;
  for (const r of roots) {
    if (pos.has(r)) continue;
    place(r, cursor, 0, null);
    cursor += width(r) + ROOT_GAP;
  }
  return { pos, width: Math.max(NODE_W, cursor - ROOT_GAP), height: maxY, links, order };
}
