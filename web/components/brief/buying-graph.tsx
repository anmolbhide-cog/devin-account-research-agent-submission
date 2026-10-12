"use client";

import { memo, useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import { ArrowRight, ExternalLink, Maximize2, Minus, Plus, X } from "lucide-react";
import type { Contact, PlanItem, RelationshipEdge } from "@/lib/api";
import { KIND_EMOJI, KIND_VERB, ROLE_COLOR, actionOf, buildGraph, type Graph, type GraphNode, type TieLink } from "@/lib/buying-graph";
import {
  KEY_ROLES, curve, faceSize, firstName, insightsFor, isMajor, layoutMap, pillText, reportCurve, reportLines, selectAll, selectDefault, shortTitle,
  split, styleOf, tieSentence, type Insight, type TieStyle,
} from "@/lib/relationship-map";
import { Face } from "@/components/person-face";
import { ROLE_LABEL } from "@/components/badges";
import { fmtDate } from "@/lib/format";
import { cn } from "@/lib/utils";
import { usePerson } from "./person-sheet";

/* The connections map. Faces are the nodes (bigger = more important to the deal, ring = buying role); lines are the
 * relationship: 💬 comments solid, 👍 likes dashed, 🤝 two-way thick, reporting lines thin grey. Rows are seniority, so
 * the hierarchy reads top-down. Each line has a plain sentence on hover and its posts on click; the insights strip
 * above the map says which relationships matter for the deal. Click a face to focus on their connections and open
 * the person; Escape or a click on the background resets. */

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

const STROKE: Record<TieStyle, { color: string; dash?: string; base: number }> = {
  twoway: { color: "var(--tie)", base: 3 },
  comment: { color: "var(--tie)", base: 1.6 },
  like: { color: "color-mix(in oklch, var(--tie) 55%, var(--card))", dash: "6 5", base: 1.3 },
  profile: { color: "var(--muted-foreground)", dash: "1.5 4", base: 1 },
};
const widthOf = (t: TieLink, st: TieStyle) => (st === "profile" ? 1 : STROKE[st].base + t.strength * 5);

const Node = memo(function Node({ n, x, y, size, dim, on, compact, onHover, onClick }: {
  n: GraphNode; x: number; y: number; size: number; dim: boolean; on: boolean; compact: boolean;
  onHover: (id: string | null) => void; onClick: (id: string) => void;
}) {
  const color = ROLE_COLOR[n.role];
  const key = KEY_ROLES.has(n.role);
  return (
    <div className="absolute left-0 top-0 transition-opacity duration-200" data-face={n.id}
      style={{ transform: `translate(${x - size / 2}px, ${y - size / 2}px)`, width: size, height: size, zIndex: on ? 8 : key ? 4 : 3, opacity: dim ? 0.14 : 1 }}
      onPointerEnter={() => onHover(n.id)} onPointerLeave={() => onHover(null)}>
      <button type="button" onClick={(e) => { e.stopPropagation(); onClick(n.id); }} onPointerDown={(e) => e.stopPropagation()}
        aria-label={`${n.name}${n.contact?.title ? `, ${n.contact.title}` : n.kind === "colleague" ? ", colleague" : ""}`}
        className={cn("block size-full cursor-pointer rounded-full transition-transform duration-150 hover:scale-110 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-ring", on && "scale-110")}
        style={{ boxShadow: `0 0 0 2px var(--card), 0 0 0 ${n.anchor ? 5 : 4}px ${color}${on ? ", 0 0 0 9px color-mix(in oklch, var(--tie) 22%, transparent)" : ""}` }}>
        <Face name={n.name} src={n.photo} size={size} fill={color} className="pointer-events-none !ring-0" />
      </button>
      {compact && !key && !on ? null : (
        <div className="pointer-events-none absolute left-1/2 top-full mt-1.5 w-[100px] -translate-x-1/2 overflow-hidden text-center leading-[14px]">
          <span className="mx-auto block w-fit max-w-full truncate rounded bg-card/85 px-1 text-[11px] font-medium text-foreground">{n.name}</span>
          {key ? <span className="block truncate text-[10px] font-medium" style={{ color: n.role === "technical_evaluator" ? "var(--muted-foreground)" : color }}>{ROLE_LABEL[n.role as keyof typeof ROLE_LABEL]}</span> : null}
        </div>
      )}
    </div>
  );
});

function Evidence({ e }: { e: RelationshipEdge }) {
  return (
    <li className="space-y-1">
      <div className="text-[12px] leading-4">
        <span className="mr-1">{KIND_EMOJI[e.kind]}</span>
        <span className="font-medium">{firstName(e.src_name)}</span> <span className="text-muted-foreground">{actionOf(e)}</span> <span className="font-medium">{firstName(e.dst_name)}</span>
        {e.kind === "reaction" || e.kind === "comment" || e.kind === "repost" ? <span className="text-muted-foreground">&apos;s post</span> : e.kind === "reply" ? <span className="text-muted-foreground">&apos;s comment</span> : null}
        {e.at ? <span className="num text-muted-foreground"> · {fmtDate(e.at)}</span> : null}
      </div>
      {e.text ? (
        <blockquote className={cn("line-clamp-4 border-l-2 border-tie pl-2 text-[12px] leading-relaxed", e.kind === "reaction" ? "text-muted-foreground" : "text-foreground")}>
          {e.kind === "reaction" ? <span className="text-muted-foreground/80">Post: </span> : null}{e.text}
        </blockquote>
      ) : null}
      {e.post_url ? <a href={e.post_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[12px] text-brand hover:underline">Open post <ExternalLink className="size-3" /></a> : null}
    </li>
  );
}

/** What a line is made of: the sentence, then every like / comment / reply in each direction with date, words and link. */
function TiePanel({ t, g, onClose, onPerson }: { t: TieLink; g: Graph; onClose: () => void; onPerson: (id: string) => void }) {
  const { a, b, ab, ba, profile } = split(t, g);
  const dirs: [GraphNode, GraphNode, RelationshipEdge[]][] = [[a, b, ab], [b, a, ba]];
  return (
    <div className="flex max-h-full flex-col overflow-hidden rounded-lg border bg-card text-[13px] shadow-notion" onPointerDown={(e) => e.stopPropagation()} role="dialog" aria-label="How these two are connected">
      <div className="flex items-start gap-2 border-b px-3 py-2.5">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <button type="button" onClick={() => onPerson(a.id)} className="flex min-w-0 items-center gap-1.5 hover:underline"><Face src={a.photo} name={a.name} size={22} fill={ROLE_COLOR[a.role]} /><span className="truncate font-medium">{a.name}</span></button>
            <span className="shrink-0 text-muted-foreground" aria-hidden>{t.reciprocal ? "🤝" : "—"}</span>
            <button type="button" onClick={() => onPerson(b.id)} className="flex min-w-0 items-center gap-1.5 hover:underline"><Face src={b.photo} name={b.name} size={22} fill={ROLE_COLOR[b.role]} /><span className="truncate font-medium">{b.name}</span></button>
          </div>
          <p className="mt-1.5 text-[12.5px] leading-[18px]">{tieSentence(t, g)}</p>
        </div>
        <button type="button" onClick={onClose} className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="Close"><X className="size-3.5" /></button>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-3 py-2.5">
        {t.engaged ? (
          <div className="flex items-center gap-2 text-[12px]">
            <span className="text-muted-foreground">Strength</span>
            <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-border"><span className="block h-full rounded-full bg-tie" style={{ width: `${Math.max(4, Math.round(t.strength * 100))}%` }} /></span>
            <span className="text-muted-foreground">{t.strength >= 0.5 ? "strong" : t.strength >= 0.15 ? "medium" : "light"}</span>
          </div>
        ) : null}
        {dirs.map(([s, d, list]) => list.length ? (
          <section key={s.id}>
            <div className="mb-1.5 flex items-center gap-1 text-[12px] font-medium text-muted-foreground">{firstName(s.name)} <ArrowRight className="size-3" /> {firstName(d.name)} · {list.length}</div>
            <ol className="space-y-2.5">{list.map((e, k) => <Evidence key={k} e={e} />)}</ol>
          </section>
        ) : null)}
        {profile.length ? (
          <section>
            <div className="mb-1.5 text-[12px] font-medium text-muted-foreground">From both profiles</div>
            <ol className="space-y-1.5">{profile.map((e, k) => <li key={k} className="text-[12px]">{KIND_EMOJI[e.kind]} {KIND_VERB[e.kind]}: {e.text}</li>)}</ol>
          </section>
        ) : null}
      </div>
    </div>
  );
}

function ColleaguePanel({ n, g, ties, onClose, onTie }: { n: GraphNode; g: Graph; ties: TieLink[]; onClose: () => void; onTie: (id: string) => void }) {
  const mine = ties.filter((t) => t.a === n.id || t.b === n.id);
  return (
    <div className="flex max-h-full flex-col overflow-hidden rounded-lg border bg-card text-[13px] shadow-notion" onPointerDown={(e) => e.stopPropagation()} role="dialog" aria-label={n.name}>
      <div className="flex items-start gap-2.5 border-b px-3 py-2.5">
        <Face src={n.photo} name={n.name} size={40} fill={ROLE_COLOR.colleague} />
        <div className="min-w-0 flex-1">
          <div className="truncate font-semibold">{n.name}</div>
          <div className="text-[12px] text-muted-foreground">Works at the account but is not on the buying map. Seen engaging with people who are.</div>
        </div>
        <button type="button" onClick={onClose} className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="Close"><X className="size-3.5" /></button>
      </div>
      <ul className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 py-2">
        {mine.map((t) => { const o = g.byId.get(t.a === n.id ? t.b : t.a)!; return (
          <li key={t.id}><button type="button" onClick={() => onTie(t.id)} className="flex w-full items-center gap-2 rounded px-1 py-1 text-left hover:bg-muted">
            <Face src={o.photo} name={o.name} size={20} fill={ROLE_COLOR[o.role]} /><span className="min-w-0 flex-1 truncate">{o.name}</span><span className="shrink-0 text-[11px] text-muted-foreground">{pillText(t)}</span>
          </button></li>); })}
      </ul>
      {n.url ? <a href={n.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 border-t px-3 py-2 text-[12px] text-brand hover:underline">Open LinkedIn <ExternalLink className="size-3" /></a> : null}
    </div>
  );
}

function InsightCard({ i, g, t, active, onClick }: { i: Insight; g: Graph; t: TieLink; active: boolean; onClick: () => void }) {
  const a = g.byId.get(t.a)!, b = g.byId.get(t.b)!;
  return (
    <button type="button" onClick={onClick} aria-pressed={active} data-insight={i.tie}
      className={cn("flex w-[262px] flex-none snap-start flex-col gap-1.5 rounded-md border bg-card px-3 py-2.5 text-left transition-colors hover:bg-muted/60 lg:w-auto lg:min-w-0 lg:flex-1",
        active && "border-tie bg-muted/60")}>
      <span className="flex items-start gap-2">
        <span className="flex flex-none -space-x-1.5">
          <Face src={a.photo} name={a.name} size={20} fill={ROLE_COLOR[a.role]} className="ring-2 ring-card" />
          <Face src={b.photo} name={b.name} size={20} fill={ROLE_COLOR[b.role]} className="ring-2 ring-card" />
        </span>
        <span className="line-clamp-2 min-w-0 text-[12.5px] font-semibold leading-4"><span aria-hidden className="mr-1">{i.emoji}</span>{i.title}</span>
      </span>
      <span className="line-clamp-3 text-[12px] leading-[17px] text-muted-foreground">{i.text}</span>
    </button>
  );
}

function Swatch({ st }: { st: TieStyle | "report" }) {
  const s = st === "report" ? { color: "var(--muted-foreground)", dash: undefined, w: 1.2, o: 0.6 } : { color: STROKE[st].color, dash: STROKE[st].dash, w: st === "twoway" ? 4 : 2, o: 1 };
  return <svg width="22" height="8" aria-hidden className="flex-none"><path d="M1 4 L21 4" stroke={s.color} strokeWidth={s.w} strokeDasharray={s.dash} strokeOpacity={s.o} strokeLinecap="round" /></svg>;
}

export function BuyingGraph({ contacts, relationships, account, plan }: { contacts: Contact[]; relationships: RelationshipEdge[]; account: string; plan?: Record<string, PlanItem> }) {
  const g = useMemo(() => buildGraph(contacts, relationships, account), [contacts, relationships, account]);
  const person = usePerson();
  const [everyone, setEveryone] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 900, h: 640 });
  const phone = size.w < 640;

  const keySel = useMemo(() => selectDefault(g, plan), [g, plan]);
  const allSel = useMemo(() => selectAll(g), [g]);
  const sel = everyone ? allSel : keySel;
  const insights = useMemo(() => insightsFor(g, keySel, plan), [g, keySel, plan]);
  const sizes = useMemo(() => new Map(g.nodes.map((n) => [n.id, faceSize(n, plan)])), [g, plan]);
  const perRow = everyone ? (phone ? 6 : clamp(Math.ceil(Math.sqrt(sel.nodes.size * 1.4)), 10, 28)) : phone ? 4 : 9;
  const layout = useMemo(() => layoutMap(g, sel.nodes, sel.ties, { perRow, gapX: phone ? 92 : 118, plan }), [g, sel, perRow, phone, plan]);
  const reports = useMemo(() => reportLines(g, sel.nodes), [g, sel]);

  /* viewport: pan, wheel and pinch zoom */
  const [view, setView] = useState({ tx: 0, ty: 0, s: 1 });
  const viewRef = useRef(view);
  useEffect(() => { viewRef.current = view; }, [view]);
  const [smooth, setSmooth] = useState(false);
  useEffect(() => {
    const el = box.current; if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el); setSize({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);
  const fit = useCallback(() => {
    const el = box.current; const w = el?.clientWidth ?? size.w, h = el?.clientHeight ?? size.h;
    const top = 52, bottom = 48;
    const b = layout.bounds, bw = b.x1 - b.x0, bh = b.y1 - b.y0;
    // desktop: everything; phone: fit the width and start at the top, pan down through the rows
    const s = w >= 640 ? clamp(Math.min((w - 24) / bw, (h - top - bottom) / bh), 0.1, 1.15) : clamp((w - 16) / bw, 0.2, 1.1);
    setSmooth(true);
    setView({ s, tx: 8 + (w - 16 - bw * s) / 2 - b.x0 * s, ty: top + Math.max(0, (h - top - bottom - bh * s) / 2) - b.y0 * s });
  }, [layout.bounds, size.w, size.h]);
  const fitKey = `${everyone}:${phone}:${Math.round(size.w / 80)}:${Math.round(size.h / 80)}`;
  useEffect(() => { const t = requestAnimationFrame(fit); return () => cancelAnimationFrame(t); }, [fitKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const wheelAcc = useRef({ d: 0, mx: 0, my: 0, raf: 0 });
  useEffect(() => {
    const el = box.current; if (!el) return;
    const acc = wheelAcc.current;
    const apply = () => {
      acc.raf = 0; const d = acc.d; acc.d = 0; if (!d) return;
      const v = viewRef.current; const s2 = clamp(v.s * Math.exp(-d), 0.1, 3);
      if (s2 === v.s) return;
      const cx = (acc.mx - v.tx) / v.s, cy = (acc.my - v.ty) / v.s;
      setSmooth(false); setView({ s: s2, tx: acc.mx - cx * s2, ty: acc.my - cy * s2 });
    };
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      let d = e.deltaY; if (e.deltaMode === 1) d *= 16; else if (e.deltaMode === 2) d *= 400;
      d = clamp(d, -120, 120) * (e.ctrlKey || e.metaKey ? 0.012 : 0.0022);
      const r = el.getBoundingClientRect();
      acc.d += d; acc.mx = e.clientX - r.left; acc.my = e.clientY - r.top;
      if (!acc.raf) acc.raf = requestAnimationFrame(apply);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => { el.removeEventListener("wheel", onWheel); if (acc.raf) cancelAnimationFrame(acc.raf); };
  }, []);

  /* selection state: hover (face or line), focus (a clicked face), picked (a clicked line or insight) */
  const [hoverFace, setHoverFace] = useState<string | null>(null);
  const [hoverTie, setHoverTie] = useState<{ id: string; x: number; y: number } | null>(null);
  const [focus, setFocus] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [colleague, setColleague] = useState<string | null>(null);
  const reset = useCallback(() => { setFocus(null); setPicked(null); setColleague(null); }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") reset(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [reset]);
  useEffect(() => { reset(); }, [everyone, reset]);

  // a focused face shows all of their lines to people on the map, not only the strong ones
  const ties = useMemo(() => {
    if (!focus) return sel.ties;
    const have = new Set(sel.ties.map((t) => t.id));
    return [...sel.ties, ...g.ties.filter((t) => t.engaged && !have.has(t.id) && (t.a === focus || t.b === focus) && sel.nodes.has(t.a) && sel.nodes.has(t.b))];
  }, [sel, focus, g]);
  const tieById = useMemo(() => new Map(g.ties.map((t) => [t.id, t])), [g]);
  const pickedTie = picked ? tieById.get(picked) ?? null : null;

  const lit = useMemo(() => {
    if (pickedTie) return { nodes: new Set([pickedTie.a, pickedTie.b]), ties: new Set([pickedTie.id]), reports: new Set<string>() };
    const id = hoverFace ?? focus;
    if (id) {
      const nodes = new Set([id]); const ts = new Set<string>(); const rs = new Set<string>();
      for (const t of ties) if (t.a === id || t.b === id) { ts.add(t.id); nodes.add(t.a); nodes.add(t.b); }
      for (const r of reports) if (r.a === id || r.b === id) { rs.add(r.id); nodes.add(r.a); nodes.add(r.b); }
      return { nodes, ties: ts, reports: rs };
    }
    if (hoverTie) { const t = tieById.get(hoverTie.id); if (t) return { nodes: new Set([t.a, t.b]), ties: new Set([t.id]), reports: new Set<string>() }; }
    return null;
  }, [pickedTie, hoverFace, focus, hoverTie, ties, reports, tieById]);

  const curves = useMemo(() => {
    const m = new Map<string, ReturnType<typeof curve>>();
    ties.forEach((t, i) => { const p = layout.pos[t.a], q = layout.pos[t.b]; if (p && q) m.set(t.id, curve(p, q, i)); });
    return m;
  }, [ties, layout]);

  /* pills: the strongest lines carry "💬 4 · 👍 9"; the rest show theirs on hover. Skip a pill that would sit on another. */
  const pills = useMemo(() => {
    const out: { id: string; x: number; y: number }[] = [];
    const want = lit ? ties.filter((t) => lit.ties.has(t.id)) : [...ties].filter((t) => t.engaged).sort((x, y) => Number(y.reciprocal) - Number(x.reciprocal) || y.strength - x.strength).slice(0, phone ? 8 : 14);
    const faces = [...sel.nodes].map((id) => layout.pos[id]).filter(Boolean);
    for (const t of want) {
      const c = curves.get(t.id); if (!c) continue;
      for (const f of [0.5, 0.38, 0.62, 0.28, 0.72]) {
        const p = c.at(f);
        const clash = out.some((o) => Math.abs(o.x - p.x) < 70 && Math.abs(o.y - p.y) < 22) || faces.some((q) => Math.abs(q.x - p.x) < 58 && p.y - q.y > -36 && p.y - q.y < 66);
        if (!clash || lit) { out.push({ id: t.id, ...p }); break; }
      }
    }
    return out;
  }, [lit, ties, curves, layout, sel, phone]);

  const centerOn = (x: number, y: number) => {
    setSmooth(true);
    setView((v) => { const s = Math.max(v.s, phone ? 0.85 : 0.9); return { s, tx: (phone ? size.w / 2 : (size.w - 370) / 2) - x * s, ty: size.h / 2 - (phone ? 90 : 0) - y * s }; });
  };
  const pickTie = (id: string, center = false) => {
    const t = tieById.get(id); if (!t) return;
    setColleague(null); setFocus(null); setPicked(id);
    if (center) { const p = layout.pos[t.a], q = layout.pos[t.b]; if (p && q) centerOn((p.x + q.x) / 2, (p.y + q.y) / 2); }
  };
  const clickFace = (id: string) => {
    const n = g.byId.get(id); if (!n) return;
    setPicked(null); setFocus(id);
    if (n.contact) { setColleague(null); person.open(id, { clear: true }); } else setColleague(id);
    // keep the focused face clear of the sheet (480px on the right on desktop)
    const p = layout.pos[id], r = box.current?.getBoundingClientRect();
    if (p && r && !phone) {
      const sx = r.left + p.x * view.s + view.tx, limit = window.innerWidth - (n.contact ? 520 : 400);
      if (sx > limit) { setSmooth(true); setView((v) => ({ ...v, tx: v.tx - (sx - limit) - 40 })); }
    }
  };
  const clickInsight = (i: Insight) => {
    if (picked === i.tie) { setPicked(null); return; }
    const t = tieById.get(i.tie);
    if (t && !(sel.nodes.has(t.a) && sel.nodes.has(t.b))) setEveryone(true);
    requestAnimationFrame(() => pickTie(i.tie, true));
  };

  /* background: drag to pan, tap to reset; two fingers to pinch */
  const drag = useRef<{ x: number; y: number; tx: number; ty: number; moved: boolean } | null>(null);
  const pinch = useRef<{ d: number; s: number } | null>(null);
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const onDown = (e: RPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.current.size === 2) { const [p, q] = [...pointers.current.values()]; pinch.current = { d: Math.hypot(p.x - q.x, p.y - q.y), s: view.s }; drag.current = null; return; }
    drag.current = { x: e.clientX, y: e.clientY, tx: view.tx, ty: view.ty, moved: false }; setSmooth(false);
  };
  const onMove = (e: RPointerEvent<HTMLDivElement>) => {
    if (pointers.current.has(e.pointerId)) pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinch.current && pointers.current.size === 2) {
      const [p, q] = [...pointers.current.values()]; const s2 = clamp(pinch.current.s * (Math.hypot(p.x - q.x, p.y - q.y) / pinch.current.d), 0.1, 3);
      const r = box.current!.getBoundingClientRect(); const mx = (p.x + q.x) / 2 - r.left, my = (p.y + q.y) / 2 - r.top;
      setSmooth(false); setView((v) => ({ s: s2, tx: mx - ((mx - v.tx) / v.s) * s2, ty: my - ((my - v.ty) / v.s) * s2 })); return;
    }
    const d = drag.current; if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y; if (!d.moved && Math.hypot(dx, dy) < 4) return;
    d.moved = true; setView((v) => ({ ...v, tx: d.tx + dx, ty: d.ty + dy }));
  };
  const onUp = (e: RPointerEvent<HTMLDivElement>) => {
    pointers.current.delete(e.pointerId); if (pointers.current.size < 2) pinch.current = null;
    const d = drag.current; drag.current = null;
    if (d && !d.moved && e.type === "pointerup") reset();
  };
  const zoom = (f: number) => { setSmooth(true); setView((v) => { const s2 = clamp(v.s * f, 0.1, 3); const cx = size.w / 2, cy = size.h / 2; return { s: s2, tx: cx - ((cx - v.tx) / v.s) * s2, ty: cy - ((cy - v.ty) / v.s) * s2 }; }); };

  const b = layout.bounds;
  const pad = 240;
  const svgBox = { x: b.x0 - pad, y: b.y0 - pad, w: b.x1 - b.x0 + pad * 2, h: b.y1 - b.y0 + pad * 2 };
  const sw = 1 / Math.max(view.s, 0.4);
  const compact = view.s < 0.5;
  const hovered = hoverTie && !pickedTie ? tieById.get(hoverTie.id) ?? null : null;
  const hoverNode = hoverFace ? g.byId.get(hoverFace) ?? null : null;
  const focusNode = focus ? g.byId.get(focus) ?? null : null;
  const colleagueNode = colleague ? g.byId.get(colleague) ?? null : null;
  const drawn = useMemo(() => [...ties].sort((x, y) => Number(lit?.ties.has(x.id) ?? 0) - Number(lit?.ties.has(y.id) ?? 0) || x.strength - y.strength), [ties, lit]);
  const engagedShown = ties.filter((t) => t.engaged).length;
  const btn = "rounded-md border bg-card/95 p-1.5 text-foreground shadow-sm hover:bg-muted";

  return (
    <div className="space-y-3">
      {/* insights: the relationships that matter for this deal, in plain words */}
      <section aria-label="Insights">
        <div className="mb-1.5 flex items-baseline gap-2">
          <h3 className="text-[13px] font-semibold">Insights</h3>
          <span className="text-[12px] text-muted-foreground">Click one to see that relationship on the map.</span>
        </div>
        {insights.length ? (
          <div className="-mx-1 flex snap-x gap-2 overflow-x-auto px-1 pb-1 [scrollbar-width:thin]">
            {insights.map((i) => { const t = tieById.get(i.tie)!; return <InsightCard key={i.id} i={i} g={g} t={t} active={picked === i.tie} onClick={() => clickInsight(i)} />; })}
          </div>
        ) : (
          <p className="rounded-md border border-dashed px-3 py-2.5 text-[12px] text-muted-foreground">No likes, comments or replies between people at {account} on record yet. The map shows the inferred reporting lines.</p>
        )}
      </section>

      <div ref={box} className="relative h-[min(78vh,780px)] min-h-[520px] cursor-grab touch-none select-none overflow-hidden rounded-md border bg-card active:cursor-grabbing"
        onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerLeave={onUp} onPointerCancel={onUp}
        aria-label={`Connections and hierarchy map for ${account}`} data-map>
        {/* world */}
        <div className="absolute left-0 top-0" style={{ transform: `translate(${view.tx}px, ${view.ty}px) scale(${view.s})`, transformOrigin: "0 0", transition: smooth ? "transform .45s cubic-bezier(.2,.8,.2,1)" : "none" }}>
          {/* seniority rows */}
          {layout.rows.map((r, k) => (
            <div key={r.tier} className="pointer-events-none absolute" style={{ left: b.x0, top: r.y0, width: b.x1 - b.x0, height: r.y1 - r.y0 }}>
              {k > 0 ? <div className="absolute inset-x-0 -top-px border-t border-dashed" style={{ borderColor: "color-mix(in oklch, var(--border-strong) 80%, transparent)" }} /> : null}
              <div className="absolute left-1 top-1.5 origin-top-left whitespace-nowrap text-[11px] font-medium text-muted-foreground" style={{ transform: `scale(${clamp(0.85 / view.s, 1, 2.6)})`, opacity: lit ? 0.5 : 1 }}>{r.label}</div>
            </div>
          ))}
          <svg className="absolute overflow-visible" style={{ left: svgBox.x, top: svgBox.y }} width={svgBox.w} height={svgBox.h} viewBox={`${svgBox.x} ${svgBox.y} ${svgBox.w} ${svgBox.h}`} aria-hidden>
            {reports.map((r) => {
              const p = layout.pos[r.a], q = layout.pos[r.b]; if (!p || !q) return null;
              const on = lit?.reports.has(r.id);
              return <path key={r.id} d={reportCurve(p, q)} fill="none" stroke="var(--muted-foreground)" strokeWidth={(on ? 1.8 : 1.2) * sw} strokeDasharray={r.direct ? undefined : `${3 * sw} ${3 * sw}`} opacity={on ? 0.85 : lit ? 0.12 : 0.45} />;
            })}
            {drawn.map((t) => {
              const c = curves.get(t.id); if (!c) return null;
              const st = styleOf(t), S = STROKE[st];
              const on = lit?.ties.has(t.id);
              const minor = everyone && !isMajor(t);
              const w = minor ? 1 : widthOf(t, st);
              return (
                <g key={t.id} className="cursor-pointer" data-tie={t.id} onPointerDown={(e) => e.stopPropagation()}
                  onPointerEnter={(e) => { const r = box.current!.getBoundingClientRect(); setHoverTie({ id: t.id, x: e.clientX - r.left, y: e.clientY - r.top }); }}
                  onPointerMove={(e) => { const r = box.current!.getBoundingClientRect(); setHoverTie({ id: t.id, x: e.clientX - r.left, y: e.clientY - r.top }); }}
                  onPointerLeave={() => setHoverTie(null)} onClick={(e) => { e.stopPropagation(); pickTie(t.id); }}>
                  <path d={c.d} fill="none" stroke="transparent" strokeWidth={Math.max(16, w + 10) * sw} />
                  {picked === t.id ? <path d={c.d} fill="none" stroke="var(--tie)" strokeWidth={(w + 8) * sw} strokeLinecap="round" opacity={0.18} /> : null}
                  <path d={c.d} fill="none" stroke={S.color} strokeWidth={(on ? w + 0.8 : w) * sw} strokeLinecap="round"
                    strokeDasharray={S.dash ? S.dash.split(" ").map((x) => Number(x) * sw).join(" ") : undefined} opacity={on ? 1 : lit ? 0.07 : minor ? 0.22 : st === "profile" ? 0.45 : 0.85} />
                </g>
              );
            })}
          </svg>
          {/* the words on the lines */}
          {pills.map((p) => {
            const t = tieById.get(p.id)!;
            const on = lit?.ties.has(t.id);
            return (
              <button key={"p" + p.id} type="button" data-pill={p.id} onPointerDown={(e) => e.stopPropagation()} onClick={(e) => { e.stopPropagation(); pickTie(t.id); }}
                onPointerEnter={() => setHoverTie({ id: t.id, x: p.x * view.s + view.tx, y: p.y * view.s + view.ty })} onPointerLeave={() => setHoverTie(null)}
                className={cn("absolute left-0 top-0 w-max whitespace-nowrap rounded-full border bg-card px-1.5 py-px text-[11px] leading-4 shadow-sm hover:border-tie", on ? "z-[9] border-tie" : "z-[5]", t.reciprocal && "font-medium")}
                style={{ transform: `translate(${p.x}px, ${p.y}px) translate(-50%, -50%) scale(${clamp(0.9 / view.s, 1, 2)})` }}>
                {pillText(t)}
              </button>
            );
          })}
          {/* faces */}
          {g.nodes.map((n) => {
            if (!sel.nodes.has(n.id)) return null;
            const p = layout.pos[n.id]; if (!p) return null;
            return <Node key={n.id} n={n} x={p.x} y={p.y} size={sizes.get(n.id) ?? 40} dim={!!lit && !lit.nodes.has(n.id)} on={hoverFace === n.id || focus === n.id}
              compact={compact} onHover={setHoverFace} onClick={clickFace} />;
          })}
        </div>

        {/* face hover: name and short title */}
        {hoverNode && layout.pos[hoverNode.id] ? (() => {
          const p = layout.pos[hoverNode.id], r = (sizes.get(hoverNode.id) ?? 40) / 2;
          const x = p.x * view.s + view.tx, y = (p.y - r) * view.s + view.ty - 10;
          return (
            <div className="pointer-events-none absolute z-20 w-max max-w-[260px] -translate-x-1/2 -translate-y-full rounded-md border bg-card px-2.5 py-1.5 text-[12px] shadow-notion"
              style={{ left: clamp(x, 130, size.w - 130), top: Math.max(80, y) }}>
              <div className="font-medium">{hoverNode.name}</div>
              <div className="text-muted-foreground">{shortTitle(hoverNode.contact) || (hoverNode.kind === "colleague" ? `Works at ${account}, not on the buying map` : "")}</div>
              {hoverNode.contact && KEY_ROLES.has(hoverNode.role) ? <div className="text-[11px] text-muted-foreground">{ROLE_LABEL[hoverNode.role as keyof typeof ROLE_LABEL]}</div> : null}
            </div>
          );
        })() : null}

        {/* line hover: the plain sentence */}
        {hovered ? (
          <div className="pointer-events-none absolute z-20 w-[min(320px,calc(100%-24px))] rounded-md border bg-card px-3 py-2.5 text-[12.5px] leading-[18px] shadow-notion" role="tooltip"
            style={{ left: clamp(hoverTie!.x + 14, 12, size.w - 332), top: clamp(hoverTie!.y + 14, 56, size.h - 170) }}>
            <div className="mb-1 font-medium">{pillText(hovered)}</div>
            <p>{tieSentence(hovered, g)}</p>
            <div className="mt-1 text-[11px] text-muted-foreground">Click the line for the posts</div>
          </div>
        ) : null}

        {/* evidence: right rail on desktop, bottom sheet on a phone */}
        {pickedTie || colleagueNode ? (
          <div className="absolute inset-x-2 bottom-2 z-30 max-h-[62%] sm:inset-x-auto sm:bottom-auto sm:right-3 sm:top-14 sm:max-h-[calc(100%-7.5rem)] sm:w-[360px]">
            {pickedTie ? <TiePanel t={pickedTie} g={g} onClose={() => setPicked(null)} onPerson={clickFace} />
              : colleagueNode ? <ColleaguePanel n={colleagueNode} g={g} ties={g.ties.filter((t) => t.engaged)} onClose={reset} onTie={(id) => pickTie(id, true)} /> : null}
          </div>
        ) : null}

        {/* top: what is shown, focus state, the everyone toggle */}
        <div className="pointer-events-none absolute inset-x-3 top-3 z-10 flex items-start justify-between gap-2">
          <div className="pointer-events-auto flex min-w-0 flex-wrap items-center gap-1.5" onPointerDown={(e) => e.stopPropagation()}>
            {focusNode ? (
              <button type="button" onClick={reset} className="flex items-center gap-1.5 rounded-full border border-tie bg-card px-2.5 py-1 text-[12px] shadow-sm">
                <span className="max-w-[160px] truncate">{firstName(focusNode.name)}&apos;s connections</span><span className="text-muted-foreground">· Esc to reset</span><X className="size-3" />
              </button>
            ) : (
              <span className="rounded-full border bg-card/95 px-2.5 py-1 text-[12px] text-muted-foreground shadow-sm">
                <span className="num font-medium text-foreground">{sel.nodes.size}</span> people · <span className="num font-medium text-foreground">{engagedShown}</span> relationships
              </span>
            )}
          </div>
          <button type="button" onClick={() => setEveryone((v) => !v)} onPointerDown={(e) => e.stopPropagation()} aria-pressed={everyone}
            className="pointer-events-auto whitespace-nowrap rounded-full border bg-card/95 px-2.5 py-1 text-[12px] font-medium shadow-sm hover:bg-muted">
            {everyone ? `Key people only (${keySel.nodes.size})` : `Show everyone (${allSel.nodes.size})`}
          </button>
        </div>

        {/* bottom: legend and zoom */}
        <div className="pointer-events-none absolute inset-x-3 bottom-3 z-10 flex items-end gap-2">
          <div className="min-w-0 flex-1">
            <div className="pointer-events-auto flex max-w-full items-center gap-3 overflow-x-auto whitespace-nowrap rounded-full border bg-card/95 px-3 py-1 text-[11.5px] text-muted-foreground shadow-sm [scrollbar-width:none]" onPointerDown={(e) => e.stopPropagation()} aria-label="Legend">
              <span className="inline-flex flex-none items-center gap-1"><Swatch st="comment" />💬 comments</span>
              <span className="inline-flex flex-none items-center gap-1"><Swatch st="like" />👍 likes</span>
              <span className="inline-flex flex-none items-center gap-1"><Swatch st="twoway" />🤝 two-way</span>
              <span className="inline-flex flex-none items-center gap-1"><Swatch st="report" />reports to</span>
              <span className="flex-none">thicker = stronger · bigger face = more important</span>
              {(["economic_buyer", "champion", "blocker"] as const).map((r) => (
                <span key={r} className="inline-flex flex-none items-center gap-1"><span className="size-2.5 rounded-full border-2" style={{ borderColor: ROLE_COLOR[r] }} />{ROLE_LABEL[r]}</span>
              ))}
            </div>
          </div>
          <div className="pointer-events-auto flex flex-none items-center gap-1" onPointerDown={(e) => e.stopPropagation()}>
            <button type="button" onClick={() => zoom(1.25)} className={btn} aria-label="Zoom in"><Plus className="size-3.5" /></button>
            <button type="button" onClick={() => zoom(0.8)} className={btn} aria-label="Zoom out"><Minus className="size-3.5" /></button>
            <button type="button" onClick={fit} className={btn} aria-label="Fit to screen" title="Fit to screen"><Maximize2 className="size-3.5" /></button>
          </div>
        </div>
      </div>
    </div>
  );
}
