"use client";

import { memo, useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type PointerEvent as RPointerEvent } from "react";
import { motion, useMotionValue, useSpring } from "motion/react";
import { ExternalLink, Maximize2, Minus, Plus, Upload } from "lucide-react";
import { NODE, ORB_R, VIEWS, pillText, currentCompany, currentTitle, layoutNetwork, relationIndex, relatedTo, type Connection, type Layout, type NetworkMap, type Pos, type Relation, type View } from "@/lib/network";
import { cn } from "@/lib/utils";
import { CompanyLogo } from "@/components/company-logo";
import { GradientOrb } from "@/components/network/orb";

/* The map itself: a dotted, pannable, zoomable canvas with the orb at the origin. People fly out of the orb when a
 * file lands, fold back into it when a question filters them out, and show who they are related to on hover.
 * Port of the GTM OS canvas (same orb shader, drawn with plain WebGL in orb.tsx); the palette is the app's tokens (brand / warning / success) at 13px type. `warm` marks the people who are warm paths into the account
 * being worked, so the headline result is visible on the map itself. */

const REL: Record<Relation, { color: string; label: string; dash?: string }> = {
  company: { color: "var(--brand)", label: "same company" },
  school: { color: "var(--warning)", label: "same school", dash: "5 5" },
  past: { color: "var(--success)", label: "ex-colleagues", dash: "2 4" },
};
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const STEP = 100;
export type Filter = { label: string; ids: Set<string>; auto?: boolean } | null;
export type Selection = { auto: boolean; showAll: boolean; limit: number; first: number; hidden: number; canMore: boolean; canLess: boolean };

const Node = memo(function Node({ c, x, y, i, hidden, dim, active, warm, stagger, onHover, onClick }: {
  c: Connection; x: number; y: number; i: number; hidden: boolean; dim: boolean; active: boolean; warm: boolean; stagger: boolean;
  onHover: (id: string | null) => void; onClick: (id: string) => void;
}) {
  const [err, setErr] = useState(false);
  const pic = err ? null : c.enriched?.pic ?? null;
  const ini = `${c.first?.[0] ?? ""}${c.last?.[0] ?? ""}`.toUpperCase() || (c.name[0] ?? "?");
  const delay = hidden ? (i % 9) * 0.03 : stagger ? Math.min(i * 0.004, 2.4) : (i % 11) * 0.02;
  return (
    <motion.div
      className="absolute left-0 top-0"
      style={{ width: NODE, height: NODE, marginLeft: -NODE / 2, marginTop: -NODE / 2, zIndex: active ? 5 : warm ? 2 : 1 }}
      initial={{ x: 0, y: 0, scale: 0, opacity: 0 }}
      animate={hidden ? { x: 0, y: 0, scale: 0, opacity: 0 } : { x, y, scale: 1, opacity: 1 }}
      transition={{ x: { type: "spring", stiffness: 80, damping: 16, mass: 0.9, delay }, y: { type: "spring", stiffness: 80, damping: 16, mass: 0.9, delay }, scale: { type: "spring", stiffness: 160, damping: 18, delay }, opacity: { duration: 0.3, delay } }}
      onPointerEnter={() => onHover(c.id)} onPointerLeave={() => onHover(null)} onClick={(e) => { e.stopPropagation(); onClick(c.id); }}
    >
      <div
        className={cn(
          "h-full w-full cursor-pointer overflow-hidden rounded-full bg-card ring-2 ring-offset-2 ring-offset-card transition-[transform,opacity,box-shadow] duration-200 hover:scale-110",
          warm ? "ring-success shadow-[0_0_0_5px_color-mix(in_oklch,var(--success)_18%,transparent)]"
            : c.degree === 2 ? "ring-brand/40 shadow-[0_0_0_4px_color-mix(in_oklch,var(--brand)_10%,transparent)]"
              : "ring-brand shadow-[0_0_0_5px_color-mix(in_oklch,var(--brand)_16%,transparent)]",
          active && "scale-110 shadow-[0_0_0_8px_color-mix(in_oklch,var(--brand)_22%,transparent)]",
          dim && "opacity-25",
        )}
        title={c.name}
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        {pic ? <img src={pic} alt="" width={NODE} height={NODE} loading="lazy" draggable={false} referrerPolicy="no-referrer" onError={() => setErr(true)} className="h-full w-full object-cover" />
          : <span className="flex h-full w-full items-center justify-center bg-brand-soft text-[13px] font-semibold text-brand">{ini}</span>}
      </div>
    </motion.div>
  );
});

/* Cluster pill: logo + name + head count. Companies use the shared CompanyLogo (committed logo by domain, favicon
 * fallback, letter when unknown); schools keep their own crest when enrichment found one. */
function ClusterLabel({ x, y, name, logo, domain, n }: { x: number; y: number; name: string; logo: string | null; domain: string | null; n: number }) {
  const [err, setErr] = useState(false);
  return (
    <div data-cluster-pill className="absolute flex w-max -translate-x-1/2 items-center gap-1.5 whitespace-nowrap rounded-full border bg-card py-1 pl-1 pr-2.5 shadow-sm" style={{ left: x, top: y }}>
      {domain || !logo || err ? <CompanyLogo domain={domain} name={name} className="size-5 rounded-md bg-card text-[10px] [&>img]:size-4" />
        // eslint-disable-next-line @next/next/no-img-element
        : <img src={logo} alt="" width={20} height={20} referrerPolicy="no-referrer" onError={() => setErr(true)} className="h-5 w-5 rounded-md border bg-card object-contain" />}
      <span className="max-w-[170px] truncate text-[12px] font-medium text-foreground" title={name}>{pillText(name)}</span>
      <span className="num text-[11px] text-muted-foreground">{n}</span>
    </div>
  );
}

export function NetworkCanvas({ map, logos, owner, filter, view: mode, counts, onView, selection, reading, enriching, error, focus, warm, onFile, onClear, onMore, onLess, onHide, onRestore, onReset, onRetry, canRemove, domainOf }: {
  map: NetworkMap; logos: NonNullable<NetworkMap["logos"]>; owner: string; filter: Filter; selection: Selection; reading: string | null; enriching: boolean; error: string | null; focus: string | null;
  warm: Set<string>; view: View; counts: Record<View, number>; onView: (v: View) => void;
  onFile: (f: File) => void; onClear: () => void; onMore: () => void; onLess: () => void; onHide: (id: string) => void; onRestore: () => void; onReset: () => void; onRetry: () => void; canRemove: boolean; domainOf: (key: string, label: string, ids: string[]) => string | null;
}) {
  const conns = map.connections;
  const live = conns.length > 0;
  const idx = useMemo(() => relationIndex(conns), [conns]);
  const byId = useMemo(() => new Map(conns.map((c) => [c.id, c])), [conns]);

  /* Only what is on the map is mounted. Someone who just left it stays mounted for a moment so they can fold into
   * the orb, then unmounts; a 1,500-person export never becomes 1,500 live nodes. */
  const visible = useMemo(() => new Set(filter ? conns.filter((c) => filter.ids.has(c.id)).map((c) => c.id) : conns.map((c) => c.id)), [filter, conns]);
  const prevVisible = useRef<Set<string>>(new Set());
  const layoutRef = useRef<Layout | null>(null);
  const [ghosts, setGhosts] = useState<Map<string, Pos>>(() => new Map());
  useEffect(() => {
    const prev = layoutRef.current;
    const gone = [...prevVisible.current].filter((id) => !visible.has(id) && prev?.pos[id]); prevVisible.current = visible;
    if (!gone.length) return;
    const t1 = setTimeout(() => setGhosts(new Map(gone.map((id) => [id, prev!.pos[id]]))), 0); const t2 = setTimeout(() => setGhosts(new Map()), 1600);
    return () => { clearTimeout(t1); clearTimeout(t2); };
  }, [visible]);
  const mounted = useMemo(() => conns.filter((c) => visible.has(c.id) || ghosts.has(c.id)), [conns, visible, ghosts]);
  const layout = useMemo(() => { const l = layoutNetwork(conns.filter((c) => visible.has(c.id)), mode); for (const [id, p] of ghosts) if (!l.pos[id]) l.pos[id] = p; return l; }, [conns, visible, ghosts, mode]);
  useEffect(() => { layoutRef.current = layout; }, [layout]);

  /* viewport */
  const box = useRef<HTMLDivElement>(null);
  const topBar = useRef<HTMLDivElement>(null);
  const bottomBar = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 900, h: 600 });
  const [view, setView] = useState({ tx: 0, ty: 0, s: 1 });
  const viewRef = useRef(view);
  useEffect(() => { viewRef.current = view; }, [view]);
  const [smooth, setSmooth] = useState(false);
  const drag = useRef<{ x: number; y: number; tx: number; ty: number; moved: boolean } | null>(null);
  useEffect(() => {
    const el = box.current; if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el); setSize({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);
  const fit = useCallback(() => {
    const el = box.current; const w = el?.clientWidth ?? size.w, h = el?.clientHeight ?? size.h;
    if (!live) { setSmooth(true); setView({ tx: 0, ty: -60, s: 1 }); return; }
    const top = (topBar.current?.offsetHeight ?? 40) + 20, bottom = (bottomBar.current?.offsetHeight ?? 32) + 20;
    const b = layout.bounds, bw = b.x1 - b.x0, bh = b.y1 - b.y0;
    const s = clamp(Math.min((w - 48) / bw, (h - top - bottom) / bh), 0.08, 1.1);
    setSmooth(true); setView({ s, tx: -((b.x0 + b.x1) / 2) * s, ty: -((b.y0 + b.y1) / 2) * s + (top - bottom) / 2 });
  }, [layout.bounds, live, size.w, size.h]);
  const fitKey = `${live}:${visible.size}:${filter?.label ?? "-"}:${mode}`;
  useEffect(() => { const t = requestAnimationFrame(fit); return () => cancelAnimationFrame(t); }, [fitKey]); // eslint-disable-line react-hooks/exhaustive-deps
  /* Wheel = zoom about the cursor; deltas normalised per device and applied once per frame; the page never scrolls. */
  const wheelAcc = useRef({ d: 0, mx: 0, my: 0, raf: 0 });
  useEffect(() => {
    const el = box.current; if (!el) return;
    const apply = () => {
      const a = wheelAcc.current; a.raf = 0; const d = a.d; a.d = 0; if (!d) return;
      const v = viewRef.current; const s2 = clamp(v.s * Math.exp(-d), 0.08, 3);
      if (s2 === v.s) return;
      const cx = (a.mx - v.tx) / v.s, cy = (a.my - v.ty) / v.s;
      setSmooth(false); setView({ s: s2, tx: a.mx - cx * s2, ty: a.my - cy * s2 });
    };
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      let d = e.deltaY; if (e.deltaMode === 1) d *= 16; else if (e.deltaMode === 2) d *= 400;
      const pinch = e.ctrlKey || e.metaKey;
      d = clamp(d, -120, 120) * (pinch ? 0.012 : 0.0022);
      const r = el.getBoundingClientRect(); const a = wheelAcc.current;
      a.d += d; a.mx = e.clientX - r.left - r.width / 2; a.my = e.clientY - r.top - r.height / 2;
      if (!a.raf) a.raf = requestAnimationFrame(apply);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    const acc = wheelAcc.current;
    return () => { el.removeEventListener("wheel", onWheel); if (acc.raf) cancelAnimationFrame(acc.raf); };
  }, []);
  const onDown = (e: RPointerEvent<HTMLDivElement>) => { if (e.button !== 0) return; drag.current = { x: e.clientX, y: e.clientY, tx: view.tx, ty: view.ty, moved: false }; setSmooth(false); };
  const onMove = (e: RPointerEvent<HTMLDivElement>) => { const d = drag.current; if (!d) return; const dx = e.clientX - d.x, dy = e.clientY - d.y; if (!d.moved && Math.hypot(dx, dy) < 3) return; d.moved = true; setView((v) => ({ ...v, tx: d.tx + dx, ty: d.ty + dy })); };
  const onUp = () => { const d = drag.current; drag.current = null; if (d && !d.moved) setPinned(null); };
  const zoom = (f: number) => { setSmooth(true); setView((v) => { const s2 = clamp(v.s * f, 0.08, 3); return { s: s2, tx: (v.tx * s2) / v.s, ty: (v.ty * s2) / v.s }; }); };

  /* hover / pinned / focus */
  const [hover, setHover] = useState<string | null>(null);
  const [pinned, setPinned] = useState<string | null>(null);
  const active = pinned ?? hover;
  useEffect(() => { if (filter && pinned && !filter.ids.has(pinned)) { const t = requestAnimationFrame(() => setPinned(null)); return () => cancelAnimationFrame(t); } }, [filter, pinned]);
  const activeConn = active ? byId.get(active) ?? null : null;
  const related = useMemo(() => (activeConn ? relatedTo(activeConn, idx).filter((r) => layout.pos[r.id]).slice(0, 80) : []), [activeConn, idx, layout.pos]);
  const relSet = useMemo(() => new Set(related.map((r) => r.id)), [related]);
  useEffect(() => {
    if (!focus) return; const p = layout.pos[focus]; if (!p) return;
    const t = requestAnimationFrame(() => { setPinned(focus); setSmooth(true); setView((v) => { const s = Math.max(v.s, 0.7); return { s, tx: -p.x * s, ty: -p.y * s }; }); });
    return () => cancelAnimationFrame(t);
  }, [focus, layout.pos]);

  /* stagger only on the first reveal of a file */
  const [stagger, setStagger] = useState(true);
  useEffect(() => { if (!live) return; const t = setTimeout(() => setStagger(false), 3500); return () => { clearTimeout(t); setStagger(true); }; }, [live, map.uploaded_at]);

  /* orb: nudges toward the cursor */
  const ox = useSpring(useMotionValue(0), { stiffness: 140, damping: 14 });
  const oy = useSpring(useMotionValue(0), { stiffness: 140, damping: 14 });
  const orbMove = (e: RPointerEvent<HTMLDivElement>) => { const r = e.currentTarget.getBoundingClientRect(); ox.set(((e.clientX - (r.left + r.width / 2)) / (r.width / 2)) * 18); oy.set(((e.clientY - (r.top + r.height / 2)) / (r.height / 2)) * 18); };
  const orbLeave = () => { ox.set(0); oy.set(0); };

  /* files */
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const onDrop = (e: DragEvent) => { e.preventDefault(); setOver(false); const f = e.dataTransfer.files?.[0]; if (f) onFile(f); };

  const first = conns.filter((c) => c.degree === 1).length, second = conns.length - first;
  const shown = visible.size;
  const toScreen = (x: number, y: number) => ({ x: size.w / 2 + view.tx + x * view.s, y: size.h / 2 + view.ty + y * view.s });
  const card = activeConn && layout.pos[active!] ? toScreen(layout.pos[active!].x, layout.pos[active!].y) : null;
  const relSummary = useMemo(() => { const n: Record<Relation, number> = { company: 0, school: 0, past: 0 }; for (const r of related) n[r.why]++; return n; }, [related]);
  const chip = "whitespace-nowrap rounded-full border bg-card/90 px-2.5 py-1 text-[12px] backdrop-blur";
  const btn = "rounded-md border bg-card/90 p-1.5 text-foreground backdrop-blur hover:bg-muted";

  return (
    <div ref={box} className={cn("relative flex-1 cursor-grab select-none overflow-hidden rounded-xl border bg-card active:cursor-grabbing", over ? "border-brand" : "border-border")}
      style={{ backgroundImage: "radial-gradient(circle, color-mix(in oklch, var(--border-strong) 70%, transparent) 1.1px, transparent 1.1px)", backgroundSize: "22px 22px", backgroundPosition: `${size.w / 2 + view.tx}px ${size.h / 2 + view.ty}px` }}
      onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerLeave={onUp}
      onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={onDrop}>
      <input ref={input} type="file" accept=".csv,text/csv" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = ""; }} />

      {/* world */}
      <div className="absolute left-0 top-0" style={{ transform: `translate(${size.w / 2 + view.tx}px, ${size.h / 2 + view.ty}px) scale(${view.s})`, transformOrigin: "0 0", transition: smooth ? "transform .55s cubic-bezier(.2,.8,.2,1)" : "none" }}>
        {/* cluster halos */}
        {layout.clusters.map((cl) => {
          const on = filter ? cl.ids.some((id) => filter.ids.has(id)) : true;
          return (
            <motion.div key={cl.key} className="pointer-events-none absolute" initial={{ opacity: 0 }} animate={{ opacity: on ? 1 : 0.15 }} transition={{ duration: 0.6, delay: 0.5 }}>
              <div data-cluster-disc className="absolute rounded-full" style={{ left: cl.x - cl.r, top: cl.y - cl.r, width: cl.r * 2, height: cl.r * 2, background: "color-mix(in oklch, var(--brand) 5%, transparent)", border: "1px solid color-mix(in oklch, var(--brand) 14%, transparent)" }} />
              <ClusterLabel x={cl.x} y={cl.y + cl.r + 6} name={logos[cl.key]?.name ?? cl.label} logo={cl.logo ?? logos[cl.key]?.logo ?? null} domain={mode === "schools" ? null : domainOf(cl.key, logos[cl.key]?.name ?? cl.label, cl.ids)} n={cl.ids.length} />
            </motion.div>
          );
        })}
        {/* intro spokes: 2nd-degree group -> the person they come through */}
        {layout.spokes.length > 0 && (
          <svg className="pointer-events-none absolute left-0 top-0 overflow-visible" width={1} height={1}>
            {layout.spokes.map((sp) => { const a = layout.pos[sp.via]; const on = !filter || filter.ids.has(sp.via); return <line key={sp.via} x1={a.x} y1={a.y} x2={sp.x} y2={sp.y} stroke="var(--brand)" strokeWidth={1.2 / view.s} strokeDasharray="6 6" opacity={on ? 0.45 : 0.08} />; })}
          </svg>
        )}
        {/* relation lines */}
        {activeConn && layout.pos[active!] && (
          <svg className="pointer-events-none absolute left-0 top-0 overflow-visible" width={1} height={1}>
            {related.map((r) => { const a = layout.pos[active!], b = layout.pos[r.id]; return <line key={r.id} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={REL[r.why].color} strokeWidth={1.5 / view.s} strokeDasharray={REL[r.why].dash} opacity={0.65} />; })}
          </svg>
        )}
        {/* orb */}
        <motion.div className="absolute" style={{ x: ox, y: oy, left: -ORB_R, top: -ORB_R, width: ORB_R * 2, height: ORB_R * 2 }}
          animate={{ scale: reading || enriching ? [1, 1.05, 1] : 1 }} transition={{ duration: 1.8, repeat: reading || enriching ? Infinity : 0, ease: "easeInOut" }}
          onPointerMove={orbMove} onPointerLeave={orbLeave}>
          <div className="absolute inset-[14%] rounded-full bg-brand/25 blur-3xl" />
          <GradientOrb />
        </motion.div>
        {/* people */}
        {mounted.map((c, i) => { const p = layout.pos[c.id]; if (!p) return null; return (
          <Node key={c.id} c={c} x={p.x} y={p.y} i={i} hidden={!visible.has(c.id)} dim={!!active && active !== c.id && !relSet.has(c.id)} active={active === c.id} warm={warm.has(c.id)} stagger={stagger} onHover={setHover} onClick={(id) => setPinned((p) => (p === id ? null : id))} />
        ); })}
        {/* empty state: drop zone + how-to */}
        {!live && (
          <div className="absolute -translate-x-1/2" style={{ left: 0, top: ORB_R + 16, width: 400 }} onPointerDown={(e) => e.stopPropagation()}>
            <label className={cn("flex cursor-pointer flex-col items-center gap-1 rounded-xl border-2 border-dashed bg-card/85 px-6 py-6 text-center backdrop-blur", over ? "border-brand bg-brand-soft" : "border-border-strong hover:border-brand/60")}>
              <Upload className="mb-1 size-5 text-brand" />
              <div className="text-[13px] font-medium">{reading ? `Reading ${reading}...` : "Drop your LinkedIn connections"}</div>
              <div className="text-[12px] text-muted-foreground">Connections.csv, or click to choose</div>
              <input type="file" accept=".csv,text/csv" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = ""; }} />
            </label>
            <details className="mt-3 rounded-md border bg-card/90 px-4 py-2.5 text-[12px] backdrop-blur">
              <summary className="cursor-pointer text-[12px] font-medium text-brand">How to export your LinkedIn connections file</summary>
              <ol className="mt-2 list-decimal space-y-1 pl-5 text-[12px] text-muted-foreground">
                <li>LinkedIn: <span className="text-foreground">Me, Settings and Privacy, Data privacy</span></li>
                <li><span className="text-foreground">Get a copy of your data</span>, pick <span className="text-foreground">Connections</span>, Request archive</li>
                <li>LinkedIn emails a zip in about 10 minutes. Unzip it.</li>
                <li>Drop <span className="text-foreground">Connections.csv</span> here. Nothing else in the archive is read.</li>
              </ol>
            </details>
            {error && <div className="mt-2 rounded-md bg-danger-soft px-3 py-2 text-[12px] text-danger">{error}</div>}
          </div>
        )}
      </div>

      {/* hover / pinned card (screen space) */}
      {activeConn && card && (
        <div className={cn("absolute z-20 w-[260px] rounded-md border bg-card/95 p-3 text-[13px] shadow-lg backdrop-blur", !pinned && "pointer-events-none")}
          style={{ left: clamp(card.x + (NODE / 2) * view.s + 12, 8, size.w - 270), top: clamp(card.y - 24, 8, size.h - 170) }} onPointerDown={(e) => e.stopPropagation()}>
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="truncate font-semibold">{activeConn.name}</div>
              <div className="truncate text-[12px] text-muted-foreground">{currentTitle(activeConn) ?? "?"}{currentCompany(activeConn) ? ` at ${currentCompany(activeConn)}` : ""}</div>
            </div>
            {activeConn.degree === 2 ? <span className="flex-none rounded bg-brand-soft px-1.5 py-0.5 text-[10px] font-medium text-brand">2nd</span> : <span className="flex-none rounded bg-brand px-1.5 py-0.5 text-[10px] font-medium text-brand-foreground">1st</span>}
          </div>
          {warm.has(activeConn.id) && <div className="mt-1 text-[11px] font-medium text-success">Warm path into the account you are working</div>}
          {activeConn.enriched?.location && <div className="mt-1 text-[12px] text-muted-foreground">{activeConn.enriched.location}</div>}
          {activeConn.enriched?.schools?.[0] && <div className="mt-0.5 truncate text-[12px] text-muted-foreground">{activeConn.enriched.schools.map((s) => s.school).slice(0, 2).join(", ")}</div>}
          {activeConn.degree === 2 && activeConn.via[0] && byId.get(activeConn.via[0]) && <div className="mt-1 text-[12px]">Intro via <span className="font-medium text-brand">{byId.get(activeConn.via[0])!.name}</span></div>}
          {activeConn.connected_on && <div className="mt-0.5 text-[11px] text-muted-foreground">Connected {activeConn.connected_on}</div>}
          {related.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1 text-[11px]">
              {(Object.keys(relSummary) as Relation[]).filter((k) => relSummary[k] > 0).map((k) => <span key={k} className="rounded-full px-2 py-0.5" style={{ background: `color-mix(in oklch, ${REL[k].color} 10%, transparent)`, color: REL[k].color }}>{relSummary[k]} {REL[k].label}</span>)}
            </div>
          )}
          {pinned && (
            <div className="mt-2 flex items-center gap-3 text-[12px]">
              {activeConn.url && <a href={activeConn.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-brand hover:underline">Open LinkedIn <ExternalLink className="size-3" /></a>}
              <button type="button" onClick={() => { onHide(activeConn.id); setPinned(null); }} className="text-muted-foreground hover:text-foreground">Hide from map</button>
            </div>
          )}
          {!activeConn.enriched && <div className="mt-1 text-[11px] text-muted-foreground">Not enriched yet</div>}
        </div>
      )}

      {/* status (top-left) and view switcher (top-right) */}
      <div ref={topBar} data-top-bar className="pointer-events-none absolute inset-x-3 top-3 z-10 flex flex-wrap items-start justify-end gap-2">
        <div className="pointer-events-auto flex min-w-0 flex-[1_1_340px] flex-wrap items-center gap-2 text-[12px]">
          <div className={chip}>
            <span className="font-medium">{owner}&apos;s network</span>{live ? <> <span className="text-muted-foreground">{first.toLocaleString()} connections{second > 0 && <>, {second} 2nd-degree</>}</span></> : <span className="text-muted-foreground"> nothing yet</span>}
          </div>
          {/* Cog has no in-page enrichment loop, so an untouched file shows no progress bar (a 0 / 61 bar reads as stuck) */}
          {live && (enriching || (map.enrich.done > 0 && map.enrich.done < map.enrich.total)) && (
            <div className={cn(chip, "flex items-center gap-2")}>
              <span className={cn("size-1.5 rounded-full bg-brand", enriching && "animate-pulse")} /> Enriched {map.enrich.done.toLocaleString()} / {map.enrich.total.toLocaleString()}
              <span className="h-1 w-24 overflow-hidden rounded-full bg-border"><span className="block h-full bg-brand transition-[width]" style={{ width: `${map.enrich.total ? (100 * map.enrich.done) / map.enrich.total : 0}%` }} /></span>
            </div>
          )}
          {live && !enriching && map.enrich.done >= map.enrich.total && map.enrich.total > 0 && (
            <div className={cn(chip, "text-muted-foreground")}>Enriched, {map.enrich.credits.toLocaleString()} credits{conns.some((c) => c.enriched?.status === "error") && <>, <button type="button" onClick={onRetry} className="text-brand hover:underline">retry failed</button></>}</div>
          )}
          {filter && !filter.auto && (
            <div className="flex items-center gap-2 whitespace-nowrap rounded-full bg-brand px-2.5 py-1 text-brand-foreground">
              <span className="font-medium">{filter.label}</span> {shown} of {conns.length}
              <button type="button" onClick={onClear} className="rounded-full bg-white/20 px-1.5 leading-none hover:bg-white/30" aria-label="Clear filter">x</button>
            </div>
          )}
          {live && (!filter || filter.auto) && (selection.auto || selection.showAll || selection.hidden > 0) && (
            <div className="flex items-center gap-2 whitespace-nowrap rounded-full border border-brand/30 bg-brand-soft px-2.5 py-1 text-brand">
              <span className="font-medium">{VIEWS.find((v) => v.id === mode)?.label}</span> {shown} of {conns.length}
              {!selection.showAll && <span className="flex items-center gap-1"><button type="button" onClick={onLess} disabled={!selection.canLess} className="rounded-full px-1.5 hover:bg-card/70 disabled:opacity-30" title={`${STEP} fewer`}>-</button><button type="button" onClick={onMore} disabled={!selection.canMore} className="rounded-full px-1.5 hover:bg-card/70 disabled:opacity-30" title={`${STEP} more`}>+</button></span>}
              {selection.hidden > 0 && <span>{selection.hidden} hidden <button type="button" onClick={onRestore} className="hover:underline">restore</button></span>}
            </div>
          )}
          {error && live && <div className="rounded-full bg-danger-soft px-2.5 py-1 text-danger">{error}</div>}
        </div>
        {live && (
          <div className="pointer-events-auto flex max-w-full flex-nowrap items-center gap-0.5 overflow-x-auto rounded-[18px] border bg-card/95 p-0.5 text-[12px] shadow-sm backdrop-blur [scrollbar-width:none]" onPointerDown={(e) => e.stopPropagation()}>
            {VIEWS.filter((v) => v.id !== "second" || counts.second > 0).map((v) => {
              const on = mode === v.id && (!filter || filter.auto);
              return (
                <button key={v.id} type="button" onClick={() => onView(v.id)} disabled={v.id !== "all" && counts[v.id] === 0}
                  className={cn("flex-none whitespace-nowrap rounded-full px-2.5 py-1 transition-colors disabled:opacity-35", on ? "bg-brand text-brand-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground")}>
                  {v.label} <span className={cn("num", on ? "text-brand-foreground/75" : "text-muted-foreground/70")}>{counts[v.id].toLocaleString()}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* bottom bar: legend (left) and controls (right) */}
      <div ref={bottomBar} data-bottom-bar className="pointer-events-none absolute inset-x-3 bottom-3 z-10 flex items-end gap-2">
        <div className="min-w-0 flex-1">
          {live && (
            <div className="pointer-events-auto inline-flex max-w-full items-center gap-3 overflow-hidden whitespace-nowrap rounded-full border bg-card/90 px-2.5 py-1 text-[11px] text-muted-foreground backdrop-blur">
              <span className="inline-flex flex-none items-center gap-1"><span className="size-2.5 rounded-full ring-2 ring-brand" /> 1st</span>
              <span className="inline-flex flex-none items-center gap-1"><span className="size-2.5 rounded-full ring-2 ring-brand/40" /> 2nd</span>
              <span className="inline-flex flex-none items-center gap-1"><span className="size-2.5 rounded-full ring-2 ring-success" /> warm path</span>
              {(Object.keys(REL) as Relation[]).map((k) => <span key={k} className="inline-flex flex-none items-center gap-1"><span className="h-0.5 w-4" style={{ background: REL[k].color }} /> {REL[k].label}</span>)}
              <span className="text-muted-foreground/70">hover a face</span>
            </div>
          )}
        </div>
        <div className="pointer-events-auto flex flex-none items-center gap-1" onPointerDown={(e) => e.stopPropagation()}>
          {live && <button type="button" onClick={() => input.current?.click()} className="mr-1 whitespace-nowrap rounded-md border bg-card/90 px-2 py-1 text-[12px] backdrop-blur hover:bg-muted">Replace file</button>}
          {live && canRemove && <button type="button" onClick={onReset} className="mr-1 rounded-md border bg-card/90 px-2 py-1 text-[12px] text-muted-foreground backdrop-blur hover:bg-muted">Remove</button>}
          <button type="button" onClick={() => zoom(1.25)} className={btn} aria-label="Zoom in"><Plus className="size-3.5" /></button>
          <button type="button" onClick={() => zoom(0.8)} className={btn} aria-label="Zoom out"><Minus className="size-3.5" /></button>
          <button type="button" onClick={fit} className={btn} aria-label="Fit"><Maximize2 className="size-3.5" /></button>
        </div>
      </div>
    </div>
  );
}
