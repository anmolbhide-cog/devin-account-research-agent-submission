"use client";

import { memo, useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent as RKeyboardEvent, type PointerEvent as RPointerEvent } from "react";
import { ChevronDown, ChevronRight, ChevronsDownUp, ChevronsUpDown, Expand, ExternalLink, List, Mail, Maximize2, Minus, Network, Phone, Plus, Shrink, X } from "lucide-react";
import type { OrgChart as OrgChartData, OrgEdge, OrgNode, PlanItem } from "@/lib/api";
import { ROLE_LABEL, RoleBadge } from "@/components/badges";
import { Face, initialsOf } from "@/components/person-face";
import { cn } from "@/lib/utils";
import { FACE_R, GAP_Y, NODE_H, NODE_W, allWithReports, childrenOf, defaultCollapsed, layoutTree, type Placed, type TreeLayout } from "./layout";
import { EdgeEvidence, ROLE_RING, RelationshipEvidence, edgesOf, firstName, pillOf, strengthWord } from "./evidence";

/* The org chart: a classic top-down hierarchy. The most senior person at the top, reports below, a face in a circle
 * with a name + title card, dashed connectors for the INFERRED reporting lines (hover shows "inferred · 72%"), and a
 * second, solid line between any two drawn people who engage with each other's posts: the more interaction, and the
 * more it goes both ways, the darker and thicker the line. Anchors (the buying center) start expanded; everyone
 * else's reports sit behind a "+3 reports" pill. Pan by dragging, zoom with the wheel or pinch, fit with the button,
 * Tab through the people and press Enter to open one. Pure SVG with a handful of elements per person; panning
 * writes the transform straight to the DOM, so nothing re-renders per frame. On a phone the same tree is a list. */

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const KEY_ROLES = new Set(["economic_buyer", "champion", "technical_evaluator", "blocker", "adjacent"]);
const BADGE: Record<string, { bg: string; fg: string }> = {
  economic_buyer: { bg: "var(--tag-blue)", fg: "var(--tag-blue-fg)" },
  champion: { bg: "var(--tag-green)", fg: "var(--tag-green-fg)" },
  technical_evaluator: { bg: "var(--tag-gray)", fg: "var(--tag-gray-fg)" },
  blocker: { bg: "var(--tag-red)", fg: "var(--tag-red-fg)" },
  adjacent: { bg: "var(--tag-yellow)", fg: "var(--tag-yellow-fg)" },
};
const edgeKey = (e: OrgEdge) => `${e.src}|${e.dst}`;
const pct = (c: number) => `${Math.round(c * 100)}%`;

function trunc(s: string, n: number): string {
  return s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s;
}
/** Up to two lines of a title, breaking on spaces, with an ellipsis on the second. */
function wrap2(s: string | null, n: number): string[] {
  const t = (s ?? "").replace(/\s+/g, " ").trim();
  if (!t) return [];
  if (t.length <= n) return [t];
  const cut = t.lastIndexOf(" ", n);
  const first = cut > n * 0.4 ? t.slice(0, cut) : t.slice(0, n);
  return [first, trunc(t.slice(first.length).trim(), n)];
}

type Sel = { kind: "node" | "edge"; id: string } | null;

/* ── one person ─────────────────────────────────────────────────────────── */
const TreeNode = memo(function TreeNode({ n, p, lit, dim, selected, failed, onHover, onSelect, onToggle, onPhotoError }: {
  n: OrgNode; p: Placed; lit: boolean; dim: boolean; selected: boolean; failed: boolean;
  onHover: (id: string | null) => void; onSelect: (id: string) => void; onToggle: (id: string) => void; onPhotoError: (id: string) => void;
}) {
  const ring = ROLE_RING[n.role] ?? "var(--border-strong)";
  const badge = KEY_ROLES.has(n.role) ? BADGE[n.role] : null;
  const label = badge ? (ROLE_LABEL[n.role] ?? n.role) : null;
  const lines = wrap2(n.title, 24);
  const faceY = -NODE_H / 2 + 6 + FACE_R;
  const photo = n.photo_url && !failed ? n.photo_url : null;
  const hasKids = p.kids.length > 0 || p.hidden > 0;
  const pill = p.hidden ? `+${p.hidden} report${p.hidden === 1 ? "" : "s"}` : `hide ${p.kids.length}`;
  return (
    <g transform={`translate(${p.x} ${p.y})`} data-node={n.id} opacity={dim ? 0.38 : 1} style={{ transition: "opacity .15s" }}>
      <g role="button" tabIndex={0} aria-label={`${n.name}${n.title ? `, ${n.title}` : ""}${n.is_anchor ? ", key person" : ""}`}
        className="cursor-pointer outline-none"
        onPointerEnter={() => onHover(n.id)} onPointerLeave={() => onHover(null)} onFocus={() => onHover(n.id)} onBlur={() => onHover(null)}
        onClick={(e) => { e.stopPropagation(); onSelect(n.id); }}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); onSelect(n.id); } }}>
        <rect x={-NODE_W / 2} y={-NODE_H / 2} width={NODE_W} height={NODE_H} rx={10} fill="var(--card)"
          stroke={selected ? ring : lit ? "var(--border-strong)" : "var(--line)"} strokeWidth={selected ? 2 : 1} />
        {n.is_anchor ? <rect x={-NODE_W / 2 + 0.5} y={-NODE_H / 2 + 0.5} width={NODE_W - 1} height={4} rx={2} fill={ring} opacity={0.9} /> : null}
        <clipPath id={`oc-${n.id}`}><circle cx={0} cy={faceY} r={FACE_R} /></clipPath>
        {photo ? (
          <image href={photo} x={-FACE_R} y={faceY - FACE_R} width={FACE_R * 2} height={FACE_R * 2} clipPath={`url(#oc-${n.id})`} preserveAspectRatio="xMidYMid slice" onError={() => onPhotoError(n.id)} />
        ) : (
          <>
            <circle cx={0} cy={faceY} r={FACE_R} fill={ring} />
            <text x={0} y={faceY + 5} textAnchor="middle" fontSize={15} fontWeight={600} fill="#fff">{initialsOf(n.name)}</text>
          </>
        )}
        <circle cx={0} cy={faceY} r={FACE_R + 1.5} fill="none" stroke={ring} strokeWidth={n.is_anchor ? 3 : 2} />
        <text x={0} y={faceY + FACE_R + 16} textAnchor="middle" fontSize={12.5} fontWeight={600} fill="var(--foreground)">{trunc(n.name, 21)}</text>
        {lines.map((l, i) => (
          <text key={i} x={0} y={faceY + FACE_R + 29 + i * 11} textAnchor="middle" fontSize={10.5} fill="var(--muted-foreground)">{l}</text>
        ))}
        {badge && label ? (
          <g transform={`translate(0 ${NODE_H / 2 - 15})`}>
            <rect x={-(label.length * 5.6 + 12) / 2} y={0} width={label.length * 5.6 + 12} height={15} rx={3} fill={badge.bg} />
            <text x={0} y={11} textAnchor="middle" fontSize={10.5} fontWeight={500} fill={badge.fg}>{label}</text>
          </g>
        ) : null}
        {n.manager_id && lit ? (
          <g transform={`translate(0 ${-NODE_H / 2 - 13})`} className="pointer-events-none">
            <rect x={-46} y={-9} width={92} height={18} rx={9} fill="var(--card)" stroke="var(--border-strong)" strokeDasharray="3 2" />
            <text x={0} y={4} textAnchor="middle" fontSize={10.5} fill="var(--muted-foreground)">inferred · {pct(n.manager_confidence)}</text>
          </g>
        ) : null}
      </g>
      {hasKids ? (
        <g role="button" tabIndex={0} aria-label={p.hidden ? `Show ${p.hidden} reports of ${n.name}` : `Hide the reports of ${n.name}`} aria-expanded={!p.hidden}
          transform={`translate(0 ${NODE_H / 2 + 12})`} className="cursor-pointer outline-none"
          onClick={(e) => { e.stopPropagation(); onToggle(n.id); }}
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); onToggle(n.id); } }}>
          <rect x={-38} y={-9} width={76} height={18} rx={9} fill={p.hidden ? "var(--muted)" : "var(--card)"} stroke="var(--border-strong)" />
          <text x={0} y={4} textAnchor="middle" fontSize={10.5} fontWeight={500} fill="var(--foreground)">{pill}</text>
        </g>
      ) : null}
    </g>
  );
});

/* ── the list view (phones, and a toggle on desktop) ────────────────────── */
function OrgList({ chart, byId, collapsed, onToggle, onSelect, selected }: {
  chart: OrgChartData; byId: Map<string, OrgNode>; collapsed: Set<string>; onToggle: (id: string) => void; onSelect: (id: string) => void; selected: string | null;
}) {
  const kids = useMemo(() => childrenOf(chart), [chart]);
  const roots = useMemo(() => chart.roots.filter((r) => byId.has(r)).concat(chart.nodes.filter((n) => !(n.manager_id && byId.has(n.manager_id)) && !chart.roots.includes(n.id)).map((n) => n.id)), [chart, byId]);
  const ties = useMemo(() => { const m = new Map<string, number>(); for (const e of chart.edges) if (e.kind === "engagement") { m.set(e.src, (m.get(e.src) ?? 0) + 1); m.set(e.dst, (m.get(e.dst) ?? 0) + 1); } return m; }, [chart]);
  const rows: { id: string; depth: number }[] = [];
  const seen = new Set<string>();
  const walk = (id: string, depth: number) => {
    if (seen.has(id)) return;
    seen.add(id);
    rows.push({ id, depth });
    if (!collapsed.has(id)) for (const k of kids.get(id) ?? []) walk(k, depth + 1);
  };
  roots.forEach((r) => walk(r, 0));
  return (
    <ol className="divide-y divide-line" aria-label="Who reports to whom">
      {rows.map(({ id, depth }) => {
        const n = byId.get(id)!;
        const ch = kids.get(id) ?? [];
        const open = !collapsed.has(id);
        return (
          <li key={id} className={cn("flex min-w-0 items-center gap-2 py-2 pr-2", selected === id && "bg-muted/60")} style={{ paddingLeft: 8 + depth * 18 }}>
            {ch.length ? (
              <button type="button" onClick={() => onToggle(id)} aria-expanded={open} aria-label={`${open ? "Hide" : "Show"} ${ch.length} report${ch.length === 1 ? "" : "s"} of ${n.name}`}
                className="flex size-5 shrink-0 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground">
                {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
              </button>
            ) : <span className="size-5 shrink-0" />}
            <button type="button" onClick={() => onSelect(id)} className="flex min-w-0 flex-1 items-center gap-2 text-left">
              <Face name={n.name} src={n.photo_url} size={30} fill={ROLE_RING[n.role]} ring={n.is_anchor ? ROLE_RING[n.role] : undefined} />
              <span className="min-w-0 flex-1">
                <span className={cn("block truncate text-[13px]", n.is_anchor ? "font-semibold" : "font-medium")}>{n.name}</span>
                <span className="block truncate text-[12px] text-muted-foreground">{n.title}</span>
                {n.manager_id && byId.has(n.manager_id) ? (
                  <span className="block truncate text-[11px] text-muted-foreground">↳ {firstName(byId.get(n.manager_id)!.name)} · <span className="rounded border border-dashed px-1">inferred {pct(n.manager_confidence)}</span></span>
                ) : null}
              </span>
            </button>
            <span className="flex shrink-0 flex-col items-end gap-1">
              {KEY_ROLES.has(n.role) ? <RoleBadge role={n.role} short /> : null}
              {ties.get(id) ? <span className="text-[11px] text-muted-foreground">🤝 {ties.get(id)}</span> : null}
              {!open && ch.length ? <span className="num text-[11px] text-muted-foreground">+{ch.length}</span> : null}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/* ── the detail panel ───────────────────────────────────────────────────── */
function NodePanel({ n, chart, byId, onClose, onSelect, onOpenPerson }: { n: OrgNode; chart: OrgChartData; byId: Map<string, OrgNode>; onClose: () => void; onSelect: (s: Sel) => void; onOpenPerson?: (id: string) => void }) {
  const [why, setWhy] = useState(false);
  const mgr = n.manager_id ? byId.get(n.manager_id) : null;
  const reports = n.reports.map((r) => byId.get(r)).filter((x): x is OrgNode => !!x);
  const ties = edgesOf(chart, n.id);
  return (
    <div className="flex max-h-full flex-col overflow-hidden rounded-lg border bg-card text-[13px] shadow-notion" onPointerDown={(e) => e.stopPropagation()} role="dialog" aria-label={n.name}>
      <div className="flex items-start gap-2.5 border-b px-3 py-2.5">
        <Face src={n.photo_url} name={n.name} size={40} fill={ROLE_RING[n.role]} />
        <div className="min-w-0 flex-1">
          <div className="truncate font-semibold">{n.name}</div>
          <div className="truncate text-[12px] text-muted-foreground">{n.title}</div>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
            {KEY_ROLES.has(n.role) ? <RoleBadge role={n.role} /> : null}
            {n.rank_label ? <span className="rounded-[3px] bg-notion-selected px-1.5 text-[11px] leading-5 text-foreground/80">{n.rank_label}</span> : null}
            {n.sub_department ?? n.department ? <span className="truncate rounded-[3px] bg-notion-selected px-1.5 text-[11px] leading-5 text-foreground/80" title={n.department ?? undefined}>{n.sub_department ?? n.department}</span> : null}
          </div>
        </div>
        <button type="button" onClick={onClose} className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="Close"><X className="size-3.5" /></button>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-3 py-2.5 scrollbar-thin">
        <div className="flex flex-wrap gap-1.5">
          {onOpenPerson ? <button type="button" onClick={() => onOpenPerson(n.id)} className="inline-flex h-7 items-center gap-1 rounded-md bg-primary px-2.5 text-[12px] font-medium text-primary-foreground hover:bg-primary/85">Open profile</button> : null}
          {n.linkedin_url ? <a href={n.linkedin_url} target="_blank" rel="noreferrer" className="inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[12px] hover:bg-muted">LinkedIn <ExternalLink className="size-3" /></a> : null}
          <span className={cn("inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[12px]", n.email_known ? "text-foreground" : "text-muted-foreground line-through")} title={n.email_known ? "Business email on file" : "No email on file"}><Mail className="size-3" />email</span>
          <span className={cn("inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[12px]", n.phone_known ? "text-foreground" : "text-muted-foreground line-through")} title={n.phone_known ? "Phone on file" : "No phone on file"}><Phone className="size-3" />phone</span>
        </div>
        <section>
          <div className="text-[12px] font-medium text-muted-foreground">Reports to</div>
          {mgr ? (
            <div className="mt-1">
              <button type="button" onClick={() => onSelect({ kind: "node", id: mgr.id })} className="font-medium text-brand hover:underline">{mgr.name}</button>
              <span className="text-muted-foreground"> · {mgr.title}</span>{" "}
              <span className="num rounded border border-dashed px-1 text-[10.5px] text-muted-foreground">inferred {pct(n.manager_confidence)}</span>
              {n.manager_rationale ? (
                <div className="mt-1">
                  <button type="button" onClick={() => setWhy((v) => !v)} className="text-[12px] text-brand hover:underline">{why ? "Hide why" : "Why Cog thinks so"}</button>
                  {why ? <p className="mt-1 text-[12px] leading-[17px] text-muted-foreground">{n.manager_rationale}</p> : null}
                </div>
              ) : null}
            </div>
          ) : <p className="mt-1 text-muted-foreground">Nobody above them on the chart{n.rank_label ? ` (${n.rank_label})` : ""}.</p>}
        </section>
        <section>
          <div className="text-[12px] font-medium text-muted-foreground">Direct reports · {reports.length}</div>
          {reports.length ? (
            <ul className="mt-1 space-y-1">
              {reports.map((r) => (
                <li key={r.id} className="flex min-w-0 items-center gap-2">
                  <Face src={r.photo_url} name={r.name} size={20} fill={ROLE_RING[r.role]} />
                  <button type="button" onClick={() => onSelect({ kind: "node", id: r.id })} className="min-w-0 truncate font-medium text-brand hover:underline">{r.name}</button>
                  <span className="min-w-0 truncate text-[12px] text-muted-foreground">{r.title}</span>
                  <span className="num ml-auto shrink-0 text-[10.5px] text-muted-foreground">{pct(r.manager_confidence)}</span>
                </li>
              ))}
            </ul>
          ) : <p className="mt-1 text-muted-foreground">None inferred among the people drawn.</p>}
        </section>
        <section>
          <div className="text-[12px] font-medium text-muted-foreground">Relationship evidence · {ties.length}</div>
          <p className="mb-2 text-[11.5px] text-muted-foreground">Posts, comments and reactions between {firstName(n.name)} and the people they are linked to, both ways.</p>
          <RelationshipEvidence chart={chart} id={n.id} onPerson={(id) => onSelect({ kind: "node", id })} />
        </section>
      </div>
    </div>
  );
}

function EdgePanel({ e, byId, onClose, onSelect }: { e: OrgEdge; byId: Map<string, OrgNode>; onClose: () => void; onSelect: (s: Sel) => void }) {
  const a = byId.get(e.src), b = byId.get(e.dst);
  if (!a || !b) return null;
  return (
    <div className="flex max-h-full flex-col overflow-hidden rounded-lg border bg-card text-[13px] shadow-notion" onPointerDown={(ev) => ev.stopPropagation()} role="dialog" aria-label="How these two are connected">
      <div className="flex items-start gap-2 border-b px-3 py-2.5">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <button type="button" onClick={() => onSelect({ kind: "node", id: a.id })} className="flex min-w-0 items-center gap-1.5 hover:underline"><Face src={a.photo_url} name={a.name} size={22} fill={ROLE_RING[a.role]} /><span className="truncate font-medium">{a.name}</span></button>
            <span className="shrink-0 text-muted-foreground" aria-hidden>{e.reciprocal ? "🤝" : "—"}</span>
            <button type="button" onClick={() => onSelect({ kind: "node", id: b.id })} className="flex min-w-0 items-center gap-1.5 hover:underline"><Face src={b.photo_url} name={b.name} size={22} fill={ROLE_RING[b.role]} /><span className="truncate font-medium">{b.name}</span></button>
          </div>
          <p className="mt-1.5 text-[12px] text-muted-foreground">{pillOf(e)} · {strengthWord(e.strength)}{e.last_at ? ` · latest ${e.last_at}` : ""}</p>
        </div>
        <button type="button" onClick={onClose} className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="Close"><X className="size-3.5" /></button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-3 py-2.5 scrollbar-thin"><EdgeEvidence e={e} byId={byId} /></div>
    </div>
  );
}

/* ── the chart ──────────────────────────────────────────────────────────── */
export function OrgChart({ chart, onOpenPerson, plan, height = "min(78vh, 760px)", className }: {
  chart: OrgChartData; onOpenPerson?: (id: string) => void; plan?: Record<string, PlanItem>; height?: string; className?: string;
}) {
  const byId = useMemo(() => new Map(chart.nodes.map((n) => [n.id, n])), [chart]);
  const [collapsed, setCollapsed] = useState<Set<string>>(() => defaultCollapsed(chart));
  /* Full screen: the same chart in a fixed layer over a blurred page (expand button, or double-click the chart).
   * Escape closes it once nothing is selected; the page behind stops scrolling while it is open. */
  const [full, setFull] = useState(false);
  useEffect(() => {
    if (!full) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, [full]);
  useEffect(() => { setCollapsed(defaultCollapsed(chart)); }, [chart]);
  const layout: TreeLayout = useMemo(() => layoutTree(chart, collapsed), [chart, collapsed]);
  const ties = useMemo(() => chart.edges.filter((e) => e.kind === "engagement" && layout.pos.has(e.src) && layout.pos.has(e.dst)).sort((x, y) => x.strength - y.strength), [chart, layout]);
  const tieById = useMemo(() => new Map(ties.map((e) => [edgeKey(e), e])), [ties]);
  const anchors = useMemo(() => {
    const list = chart.nodes.filter((n) => n.is_anchor);
    if (plan) list.sort((a, b) => (plan[a.id]?.rank ?? 1e6) - (plan[b.id]?.rank ?? 1e6));
    return list;
  }, [chart, plan]);

  const box = useRef<HTMLDivElement>(null);
  const world = useRef<SVGGElement>(null);
  const view = useRef({ tx: 0, ty: 0, s: 1 });
  const anim = useRef(0);
  const [phone, setPhone] = useState(false);
  const [mode, setMode] = useState<"chart" | "list">("chart");
  useEffect(() => {
    const m = window.matchMedia("(max-width: 639px)");
    const on = () => { setPhone(m.matches); setMode(m.matches ? "list" : "chart"); };
    on();
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);

  const applyView = useCallback(() => {
    const v = view.current;
    world.current?.setAttribute("transform", `translate(${v.tx} ${v.ty}) scale(${v.s})`);
  }, []);
  const animateTo = useCallback((t: { tx: number; ty: number; s: number }, ms = 320) => {
    cancelAnimationFrame(anim.current);
    const from = { ...view.current }, t0 = performance.now();
    const step = (now: number) => {
      const k = Math.min(1, (now - t0) / ms), e = 1 - Math.pow(1 - k, 3);
      view.current = { tx: from.tx + (t.tx - from.tx) * e, ty: from.ty + (t.ty - from.ty) * e, s: from.s + (t.s - from.s) * e };
      applyView();
      if (k < 1) anim.current = requestAnimationFrame(step);
    };
    anim.current = requestAnimationFrame(step);
  }, [applyView]);
  const fit = useCallback((animate = true, readable = false) => {
    const el = box.current; if (!el) return;
    const W = el.clientWidth, H = el.clientHeight, top = 48, bottom = 52, pad = 24;
    const fitS = Math.min((W - pad * 2) / layout.width, (H - top - bottom) / (layout.height + 24));
    const s = clamp(fitS, readable ? 0.5 : 0.18, 1);
    let t = { s, tx: (W - layout.width * s) / 2, ty: top + Math.max(0, (H - top - bottom - layout.height * s) / 2) };
    if (readable && fitS < 0.5) {
      // too wide to read in one go: keep the top row in view, centred on the first person to reach
      const focus = layout.pos.get(anchors[0]?.id ?? "") ?? layout.pos.get(layout.order[0] ?? "");
      t = { s, tx: clamp(W / 2 - (focus?.x ?? layout.width / 2) * s, W - pad - layout.width * s, pad), ty: top + 8 };
    }
    if (animate) animateTo(t); else { view.current = t; applyView(); }
  }, [layout, anchors, animateTo, applyView]);
  const centerOn = useCallback((id: string) => {
    const el = box.current, p = layout.pos.get(id); if (!el || !p) return;
    const s = Math.max(view.current.s, 0.85);
    animateTo({ s, tx: (phone ? el.clientWidth / 2 : (el.clientWidth - 340) / 2) - p.x * s, ty: el.clientHeight / 2 - p.y * s });
  }, [layout, animateTo, phone]);
  const zoom = useCallback((f: number) => {
    const el = box.current; if (!el) return;
    const v = view.current, s2 = clamp(v.s * f, 0.1, 2.5), cx = el.clientWidth / 2, cy = el.clientHeight / 2;
    animateTo({ s: s2, tx: cx - ((cx - v.tx) / v.s) * s2, ty: cy - ((cy - v.ty) / v.s) * s2 }, 200);
  }, [animateTo]);

  // first fit, and again when the box changes size (not on every expand: the user keeps their place)
  const fitted = useRef(false);
  useEffect(() => {
    const el = box.current; if (!el || mode !== "chart") return;
    const ro = new ResizeObserver(() => { if (el.clientWidth) fit(fitted.current, true); fitted.current = true; });
    ro.observe(el);
    return () => ro.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, chart]);
  useEffect(() => {
    const el = box.current; if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      cancelAnimationFrame(anim.current);
      let d = e.deltaY; if (e.deltaMode === 1) d *= 16; else if (e.deltaMode === 2) d *= 400;
      d = clamp(d, -120, 120) * (e.ctrlKey || e.metaKey ? 0.012 : 0.0022);
      const v = view.current, s2 = clamp(v.s * Math.exp(-d), 0.1, 2.5);
      const r = el.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      view.current = { s: s2, tx: mx - ((mx - v.tx) / v.s) * s2, ty: my - ((my - v.ty) / v.s) * s2 };
      applyView();
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [applyView, mode]);

  /* drag to pan, two fingers to pinch, a tap on the background clears the selection */
  const drag = useRef<{ x: number; y: number; tx: number; ty: number; moved: boolean } | null>(null);
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const pinch = useRef<{ d: number; s: number } | null>(null);
  const onDown = (e: RPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    cancelAnimationFrame(anim.current);
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.current.size === 2) { const [p, q] = [...pointers.current.values()]; pinch.current = { d: Math.hypot(p.x - q.x, p.y - q.y), s: view.current.s }; drag.current = null; return; }
    drag.current = { x: e.clientX, y: e.clientY, tx: view.current.tx, ty: view.current.ty, moved: false };
  };
  const onMove = (e: RPointerEvent<HTMLDivElement>) => {
    if (pointers.current.has(e.pointerId)) pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinch.current && pointers.current.size === 2) {
      const [p, q] = [...pointers.current.values()]; const s2 = clamp(pinch.current.s * (Math.hypot(p.x - q.x, p.y - q.y) / pinch.current.d), 0.1, 2.5);
      const r = box.current!.getBoundingClientRect(); const mx = (p.x + q.x) / 2 - r.left, my = (p.y + q.y) / 2 - r.top; const v = view.current;
      view.current = { s: s2, tx: mx - ((mx - v.tx) / v.s) * s2, ty: my - ((my - v.ty) / v.s) * s2 }; applyView(); return;
    }
    const d = drag.current; if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y; if (!d.moved && Math.hypot(dx, dy) < 4) return;
    d.moved = true; view.current = { ...view.current, tx: d.tx + dx, ty: d.ty + dy }; applyView();
  };
  const onUp = (e: RPointerEvent<HTMLDivElement>) => {
    pointers.current.delete(e.pointerId); if (pointers.current.size < 2) pinch.current = null;
    const d = drag.current; drag.current = null;
    if (d && !d.moved && e.type === "pointerup" && (e.target as Element).closest("[data-node]") === null) setSel(null);
  };

  /* hover, selection, photos that failed to load */
  const [hover, setHover] = useState<string | null>(null);
  const [hoverTie, setHoverTie] = useState<{ id: string; x: number; y: number } | null>(null);
  const [sel, setSel] = useState<Sel>(null);
  const [failed, setFailed] = useState<Set<string>>(() => new Set());
  const onPhotoError = useCallback((id: string) => setFailed((s) => new Set(s).add(id)), []);
  const toggle = useCallback((id: string) => setCollapsed((c) => { const n = new Set(c); if (n.has(id)) n.delete(id); else n.add(id); return n; }), []);
  const select = useCallback((id: string) => { if (drag.current?.moved) return; setSel({ kind: "node", id }); }, []);
  const selectAndCenter = useCallback((s: Sel) => {
    setSel(s);
    if (s?.kind === "node") {
      // open the chain above so the person is drawn, then centre on them
      setCollapsed((c) => { const n = new Set(c); let cur = byId.get(s.id)?.manager_id; let guard = 0; while (cur && byId.has(cur) && guard++ < 20) { n.delete(cur); cur = byId.get(cur)!.manager_id; } return n; });
      requestAnimationFrame(() => centerOn(s.id));
    }
  }, [byId, centerOn]);
  useEffect(() => { requestAnimationFrame(() => { if (sel?.kind === "node" && !layout.pos.has(sel.id)) centerOn(sel.id); }); }, [layout, sel, centerOn]);
  const onKey = (e: RKeyboardEvent<HTMLDivElement>) => { if (e.key === "Escape") { setSel(null); setHover(null); } };
  // A panel opened by clicking a line (not focusable) or from the side list leaves focus outside the box: Escape
  // must still close it, so listen on the window while something is selected.
  useEffect(() => {
    if (!sel && !full) return;
    const onDocKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (sel) { setSel(null); setHover(null); } else if (full) { setFull(false); }
    };
    window.addEventListener("keydown", onDocKey);
    return () => window.removeEventListener("keydown", onDocKey);
  }, [sel, full]);
  // refit once the box has its full-screen (or normal) size again
  useEffect(() => { const t = setTimeout(() => fit(), 60); return () => clearTimeout(t); }, [full]); // eslint-disable-line react-hooks/exhaustive-deps

  const focusId = hover ?? (sel?.kind === "node" ? sel.id : null);
  const litTie = useMemo(() => {
    const s = new Set<string>();
    if (sel?.kind === "edge") s.add(sel.id);
    else if (hoverTie) s.add(hoverTie.id);
    else if (focusId) for (const e of ties) if (e.src === focusId || e.dst === focusId) s.add(edgeKey(e));
    return s;
  }, [sel, hoverTie, focusId, ties]);
  const litNodes = useMemo(() => {
    const s = new Set<string>();
    if (sel?.kind === "edge") { const e = tieById.get(sel.id); if (e) { s.add(e.src); s.add(e.dst); } return s; }
    if (hoverTie) { const e = tieById.get(hoverTie.id); if (e) { s.add(e.src); s.add(e.dst); } return s; }
    if (!focusId) return s;
    s.add(focusId);
    const p = layout.pos.get(focusId);
    if (p?.parent) s.add(p.parent);
    for (const k of p?.kids ?? []) s.add(k);
    for (const e of ties) if (e.src === focusId) s.add(e.dst); else if (e.dst === focusId) s.add(e.src);
    return s;
  }, [sel, hoverTie, focusId, ties, tieById, layout]);
  const dimming = litNodes.size > 0;

  const selEdge = sel?.kind === "edge" ? tieById.get(sel.id) ?? null : null;
  const selNode = sel?.kind === "node" ? byId.get(sel.id) ?? null : null;
  const hoveredTie = hoverTie && sel?.kind !== "edge" ? tieById.get(hoverTie.id) ?? null : null;
  const withReports = useMemo(() => allWithReports(chart), [chart]);
  const allOpen = collapsed.size === 0;
  const btn = "rounded-md border bg-card/95 p-1.5 text-foreground shadow-sm hover:bg-muted";
  const strong = ties.filter((e) => e.reciprocal || e.strength >= 0.15).length;

  return (
    <div className={cn(full ? "fixed inset-0 z-[70] flex flex-col bg-background/75 p-3 backdrop-blur-md sm:p-5" : "contents")} role={full ? "dialog" : undefined} aria-modal={full ? true : undefined} aria-label={full ? "Org chart, full screen" : undefined}>
    {full ? (
      <div className="mb-2 flex items-center justify-between">
        <span className="text-[13px] font-medium text-muted-foreground">Who reports to whom · {chart.domain}</span>
        <button type="button" onClick={() => setFull(false)} className="inline-flex h-8 items-center gap-1.5 rounded-md border bg-card px-2.5 text-[12.5px] font-medium shadow-sm hover:bg-muted" aria-label="Exit full screen">
          <Shrink className="size-3.5" /> Close
        </button>
      </div>
    ) : null}
    <div className={cn("flex gap-3", full && "min-h-0 flex-1", className)}>
      {/* who to reach: the anchors in approach order; hovering one lights it on the chart */}
      {!phone && mode === "chart" && anchors.length ? (
        <aside className="hidden w-[212px] shrink-0 md:block" aria-label="Who to reach">
          <div className="mb-1.5 flex items-baseline justify-between"><span className="text-[12px] font-medium text-muted-foreground">Who to reach</span><span className="text-[11px] text-muted-foreground">in order</span></div>
          <ol className="space-y-0.5">
            {anchors.map((n, i) => (
              <li key={n.id}>
                <button type="button" onPointerEnter={() => setHover(n.id)} onPointerLeave={() => setHover(null)} onFocus={() => setHover(n.id)} onBlur={() => setHover(null)}
                  onClick={() => selectAndCenter({ kind: "node", id: n.id })}
                  className={cn("flex w-full items-center gap-2 rounded-md px-1.5 py-1 text-left hover:bg-hover", sel?.kind === "node" && sel.id === n.id && "bg-muted")}>
                  <span className="num w-4 shrink-0 text-[11px] text-muted-foreground">{i + 1}</span>
                  <Face name={n.name} src={n.photo_url} size={26} fill={ROLE_RING[n.role]} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[12.5px] font-medium">{n.name}</span>
                    <span className="block truncate text-[11px] text-muted-foreground">{KEY_ROLES.has(n.role) ? ROLE_LABEL[n.role] : n.title}</span>
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </aside>
      ) : null}

      <div ref={box} tabIndex={-1} onKeyDown={onKey}
        className={cn("relative min-w-0 flex-1 select-none overflow-hidden rounded-md border bg-card", mode === "chart" ? "cursor-grab touch-none active:cursor-grabbing" : "overflow-y-auto")}
        style={{ height: mode === "chart" ? (full ? "100%" : height) : undefined, maxHeight: mode === "list" ? (full ? "100%" : height) : undefined }}
        onDoubleClick={mode === "chart" && !full ? (e) => { if ((e.target as HTMLElement).closest("button, a, [data-node]")) return; setFull(true); } : undefined}
        onPointerDown={mode === "chart" ? onDown : undefined} onPointerMove={mode === "chart" ? onMove : undefined} onPointerUp={mode === "chart" ? onUp : undefined} onPointerLeave={mode === "chart" ? onUp : undefined} onPointerCancel={mode === "chart" ? onUp : undefined}
        aria-label={`Org chart for ${chart.domain}: ${chart.stats.nodes} people, ${chart.stats.inferred_lines} inferred reporting lines`} data-orgchart>
        {mode === "list" ? (
          <div className="pt-10">
            <OrgList chart={chart} byId={byId} collapsed={collapsed} onToggle={toggle} onSelect={(id) => setSel({ kind: "node", id })} selected={sel?.kind === "node" ? sel.id : null} />
          </div>
        ) : (
          <svg className="absolute inset-0 size-full" aria-hidden>
            <g ref={world}>
              {/* reporting lines: dashed elbows, inferred */}
              {layout.links.map(({ parent, child, kind }) => {
                const p = layout.pos.get(parent)!, c = layout.pos.get(child)!;
                const pb = p.y + NODE_H / 2, ct = c.y - NODE_H / 2, mid = pb + GAP_Y / 2 + 2;
                const d = kind === "spine"
                  ? `M ${p.x - NODE_W / 2 + 12} ${pb} V ${c.y} H ${c.x - NODE_W / 2}`
                  : `M ${p.x} ${pb} V ${mid} H ${c.x} V ${ct}`;
                const on = focusId === parent || focusId === child;
                return (
                  <g key={`${parent}>${child}`}>
                    <path d={d} fill="none" stroke="transparent" strokeWidth={12} className="cursor-help" onPointerEnter={() => setHover(child)} onPointerLeave={() => setHover(null)} />
                    <path d={d} fill="none" stroke={on ? "var(--muted-foreground)" : "var(--border-strong)"} strokeWidth={on ? 2 : 1.5} strokeDasharray="5 4" strokeLinejoin="round" opacity={dimming && !on ? 0.35 : 1} />
                  </g>
                );
              })}
              {/* engagement lines: solid, darker and thicker with more interaction, darkest when it goes both ways */}
              {ties.map((e) => {
                const a = layout.pos.get(e.src)!, b = layout.pos.get(e.dst)!;
                const ay = a.y - NODE_H / 2 + 6 + FACE_R, by = b.y - NODE_H / 2 + 6 + FACE_R;
                const same = a.depth === b.depth;
                const lift = same ? Math.min(140, 50 + Math.abs(a.x - b.x) * 0.14) : 0;
                const d = same
                  ? `M ${a.x} ${ay - FACE_R} C ${a.x} ${ay - lift} ${b.x} ${by - lift} ${b.x} ${by - FACE_R}`
                  : `M ${a.x} ${ay} C ${a.x} ${(ay + by) / 2} ${b.x} ${(ay + by) / 2} ${b.x} ${by}`;
                const k = edgeKey(e);
                const on = litTie.has(k);
                const w = (e.reciprocal ? 1.8 : 1) + e.strength * 3.6;
                const base = e.reciprocal ? 0.95 : 0.28 + e.strength * 0.6;
                return (
                  <g key={k} className="cursor-pointer" data-tie={k}
                    onPointerEnter={(ev) => { const r = box.current!.getBoundingClientRect(); setHoverTie({ id: k, x: ev.clientX - r.left, y: ev.clientY - r.top }); }}
                    onPointerMove={(ev) => { const r = box.current!.getBoundingClientRect(); setHoverTie({ id: k, x: ev.clientX - r.left, y: ev.clientY - r.top }); }}
                    onPointerLeave={() => setHoverTie(null)} onClick={(ev) => { ev.stopPropagation(); if (!drag.current?.moved) setSel({ kind: "edge", id: k }); }}>
                    <path d={d} fill="none" stroke="transparent" strokeWidth={Math.max(14, w + 10)} />
                    {sel?.kind === "edge" && sel.id === k ? <path d={d} fill="none" stroke="var(--tie)" strokeWidth={w + 8} strokeLinecap="round" opacity={0.18} /> : null}
                    <path d={d} fill="none" stroke="var(--tie)" strokeWidth={on ? w + 0.8 : w} strokeLinecap="round" opacity={on ? 1 : dimming ? 0.08 : base} style={{ transition: "opacity .15s" }} />
                  </g>
                );
              })}
              {layout.order.map((id) => {
                const n = byId.get(id)!, p = layout.pos.get(id)!;
                return <TreeNode key={id} n={n} p={p} lit={litNodes.has(id)} dim={dimming && !litNodes.has(id)} selected={sel?.kind === "node" && sel.id === id}
                  failed={failed.has(id)} onHover={setHover} onSelect={select} onToggle={toggle} onPhotoError={onPhotoError} />;
              })}
            </g>
          </svg>
        )}

        {/* line hover: what the line is made of */}
        {hoveredTie ? (() => { const a = byId.get(hoveredTie.src), b = byId.get(hoveredTie.dst); return a && b ? (
          <div className="pointer-events-none absolute z-20 w-[min(300px,calc(100%-24px))] rounded-md border bg-card px-3 py-2 text-[12.5px] leading-[18px] shadow-notion" role="tooltip"
            style={{ left: clamp(hoverTie!.x + 14, 12, (box.current?.clientWidth ?? 600) - 312), top: clamp(hoverTie!.y + 14, 52, (box.current?.clientHeight ?? 400) - 120) }}>
            <div className="font-medium">{firstName(a.name)} and {firstName(b.name)} · {pillOf(hoveredTie)}</div>
            <p className="text-muted-foreground">{hoveredTie.reciprocal ? "They engage with each other's posts." : "One of them engages with the other's posts."} {strengthWord(hoveredTie.strength)} tie{hoveredTie.last_at ? `, latest ${hoveredTie.last_at}` : ""}.</p>
            <div className="mt-0.5 text-[11px] text-muted-foreground">Click the line for the posts</div>
          </div>) : null; })() : null}

        {/* the panel: right rail on desktop, bottom sheet on a phone */}
        {selNode || selEdge ? (
          <div className="absolute inset-x-2 bottom-2 z-30 max-h-[70%] sm:inset-x-auto sm:bottom-auto sm:right-3 sm:top-3 sm:max-h-[calc(100%-1.5rem)] sm:w-[340px]">
            {selEdge ? <EdgePanel e={selEdge} byId={byId} onClose={() => setSel(null)} onSelect={selectAndCenter} />
              : selNode ? <NodePanel n={selNode} chart={chart} byId={byId} onClose={() => setSel(null)} onSelect={selectAndCenter} onOpenPerson={onOpenPerson} /> : null}
          </div>
        ) : null}

        {/* top: counts, expand / collapse, list / chart */}
        <div className="pointer-events-none absolute inset-x-2 top-2 z-10 flex items-start justify-between gap-2">
          <span className="pointer-events-auto whitespace-nowrap rounded-full border bg-card/95 px-2.5 py-1 text-[12px] text-muted-foreground shadow-sm" onPointerDown={(e) => e.stopPropagation()}>
            <span className="num font-medium text-foreground">{chart.stats.nodes}</span> of {chart.stats.people_in_account.toLocaleString("en-US")} people
            <span className="hidden sm:inline"> · <span className="num font-medium text-foreground">{chart.stats.inferred_lines}</span> inferred lines · <span className="num font-medium text-foreground">{strong}</span> strong ties</span>
          </span>
          <span className="pointer-events-auto flex items-center gap-1" onPointerDown={(e) => e.stopPropagation()}>
            {withReports.size ? (
              <button type="button" onClick={() => setCollapsed(allOpen ? new Set(withReports) : new Set())} title={allOpen ? "Collapse" : "Expand all"} className="inline-flex h-7 items-center gap-1 rounded-full border bg-card/95 px-2.5 text-[12px] font-medium shadow-sm hover:bg-muted">
                {allOpen ? <ChevronsDownUp className="size-3.5" /> : <ChevronsUpDown className="size-3.5" />}<span className="hidden sm:inline">{allOpen ? "Collapse" : "Expand all"}</span>
              </button>
            ) : null}
            <button type="button" onClick={() => setMode((m) => (m === "chart" ? "list" : "chart"))} aria-pressed={mode === "list"} className="inline-flex h-7 items-center gap-1 rounded-full border bg-card/95 px-2.5 text-[12px] font-medium shadow-sm hover:bg-muted">
              {mode === "chart" ? <List className="size-3.5" /> : <Network className="size-3.5" />}{mode === "chart" ? "List" : "Chart"}
            </button>
          </span>
        </div>

        {/* bottom: legend and zoom */}
        {mode === "chart" ? (
          <div className="pointer-events-none absolute inset-x-2 bottom-2 z-10 flex items-end gap-2">
            <div className="min-w-0 flex-1">
              <div className="pointer-events-auto flex max-w-full items-center gap-3 overflow-x-auto whitespace-nowrap rounded-full border bg-card/95 px-3 py-1 text-[11.5px] text-muted-foreground shadow-sm [scrollbar-width:none]" onPointerDown={(e) => e.stopPropagation()} aria-label="Legend">
                <span className="inline-flex flex-none items-center gap-1"><svg width="24" height="8" aria-hidden><path d="M1 4 H23" stroke="var(--border-strong)" strokeWidth="1.5" strokeDasharray="4 3" /></svg>reports to (inferred, hover for %)</span>
                <span className="inline-flex flex-none items-center gap-1"><svg width="24" height="8" aria-hidden><path d="M1 4 H23" stroke="var(--tie)" strokeWidth="1.5" opacity="0.4" /></svg>some post interaction</span>
                <span className="inline-flex flex-none items-center gap-1"><svg width="24" height="8" aria-hidden><path d="M1 4 H23" stroke="var(--tie)" strokeWidth="4" strokeLinecap="round" /></svg>darker line = more post interaction both ways</span>
                {(["champion", "economic_buyer", "technical_evaluator", "blocker"] as const).map((r) => (
                  <span key={r} className="inline-flex flex-none items-center gap-1"><span className="size-2.5 rounded-full border-2" style={{ borderColor: ROLE_RING[r] }} />{ROLE_LABEL[r]}</span>
                ))}
              </div>
            </div>
            <div className="pointer-events-auto flex flex-none items-center gap-1" onPointerDown={(e) => e.stopPropagation()}>
              <button type="button" onClick={() => zoom(1.25)} className={btn} aria-label="Zoom in"><Plus className="size-3.5" /></button>
              <button type="button" onClick={() => zoom(0.8)} className={btn} aria-label="Zoom out"><Minus className="size-3.5" /></button>
              <button type="button" onClick={() => fit()} className={btn} aria-label="Fit to screen" title="Fit to screen"><Maximize2 className="size-3.5" /></button>
              <button type="button" onClick={() => setFull((f) => !f)} className={btn} aria-label={full ? "Exit full screen" : "Full screen"} title={full ? "Exit full screen (Esc)" : "Full screen (or double-click the chart)"}>
                {full ? <Shrink className="size-3.5" /> : <Expand className="size-3.5" />}
              </button>
            </div>
          </div>
        ) : null}
      </div>
    </div>
    </div>
  );
}
