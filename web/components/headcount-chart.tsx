"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";
import type { HeadcountPoint } from "@/lib/api";
import { fmtNum } from "@/lib/format";
import { cn } from "@/lib/utils";

/**
 * Employee count over time: one line for total headcount and, when Crustdata has it, a second for the Engineering
 * function. Plain SVG, no chart library. Follows the dataviz rules: one y-axis from zero, 2px lines, >= 8px end
 * markers with a surface ring, hairline solid gridlines, a legend only when there are two series, a selective end
 * label per line, a crosshair tooltip that lists every series at the hovered month (keyboard arrows do the same),
 * and a table view so no value is only reachable by hovering. Colours are the console's chart tokens, validated for
 * light (#ffffff) and dark (#191919) surfaces: blue for total, orange for engineering.
 */

const SERIES = {
  total: { label: "Total headcount", color: "var(--chart-1)" },
  engineering: { label: "Engineering", color: "var(--chart-4)" },
} as const;

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function monthIndex(date: string): number {
  return Number(date.slice(0, 4)) * 12 + (Number(date.slice(5, 7)) - 1);
}

export function monthLabel(date: string, withYear = true): string {
  const m = MONTHS[Number(date.slice(5, 7)) - 1] ?? date.slice(5, 7);
  return withYear ? `${m} ${date.slice(0, 4)}` : m;
}

function shortLabel(date: string): string {
  return `${MONTHS[Number(date.slice(5, 7)) - 1] ?? ""} ’${date.slice(2, 4)}`;
}

/** 187,181 -> "187K"; 1,234,567 -> "1.2M"; 950 -> "950". */
export function compact(n: number): string {
  const a = Math.abs(n);
  if (a >= 1e6) return `${(n / 1e6).toFixed(1).replace(/\.0$/, "")}M`;
  if (a >= 1e3) return `${Math.round(n / 1e3)}K`;
  return fmtNum(n);
}

/** Clean axis step for a range: 1, 2, 2.5 or 5 times a power of ten so about four gridlines fit. */
function niceStep(max: number, lines = 4): number {
  const raw = max / lines;
  const pow = Math.pow(10, Math.floor(Math.log10(Math.max(raw, 1))));
  const m = raw / pow;
  const step = m <= 1 ? 1 : m <= 2 ? 2 : m <= 2.5 ? 2.5 : m <= 5 ? 5 : 10;
  return step * pow;
}

export function HeadcountChart({ points, name, className }: { points: HeadcountPoint[]; name?: string | null; className?: string }) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [hover, setHover] = useState<number | null>(null);
  const [focused, setFocused] = useState(false);
  const [table, setTable] = useState(false);
  const id = useId();

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      for (const e of entries) setWidth(Math.floor(e.contentRect.width));
    });
    ro.observe(el);
    setWidth(Math.floor(el.getBoundingClientRect().width));
    return () => ro.disconnect();
  }, []);

  const pts = useMemo(() => points.filter((p) => p && typeof p.total === "number" && p.date).slice().sort((a, b) => (a.date < b.date ? -1 : 1)), [points]);
  const hasEng = pts.some((p) => typeof p.engineering === "number");
  const narrow = width > 0 && width < 480;

  const geom = useMemo(() => {
    if (!pts.length || width <= 0) return null;
    const margin = { top: 14, right: narrow ? 44 : 60, bottom: 26, left: narrow ? 36 : 44 };
    const plotH = narrow ? 160 : 200;
    const h = margin.top + plotH + margin.bottom;
    const plotW = Math.max(40, width - margin.left - margin.right);
    const mi0 = monthIndex(pts[0].date);
    const miN = monthIndex(pts[pts.length - 1].date);
    const span = Math.max(1, miN - mi0);
    const maxV = Math.max(...pts.map((p) => Math.max(p.total, p.engineering ?? 0)));
    const step = niceStep(maxV * 1.05);
    const yMax = Math.max(step, Math.ceil((maxV * 1.05) / step) * step);
    const x = (d: string) => margin.left + ((monthIndex(d) - mi0) / span) * plotW;
    const y = (v: number) => margin.top + plotH - (v / yMax) * plotH;
    const ticks: number[] = [];
    for (let v = 0; v <= yMax + 1e-9; v += step) ticks.push(v);
    // x labels far enough apart to read (about 56px at narrow widths, 72px otherwise)
    const minGap = narrow ? 56 : 72;
    const per = plotW / span;
    const every = Math.max(1, Math.ceil(minGap / Math.max(per, 1)));
    const labelIdx = new Set<number>();
    for (let i = pts.length - 1; i >= 0; i -= every) labelIdx.add(i);
    const line = (key: "total" | "engineering") =>
      pts
        .filter((p) => typeof p[key] === "number")
        .map((p, i) => `${i === 0 ? "M" : "L"}${x(p.date).toFixed(1)},${y(p[key] as number).toFixed(1)}`)
        .join(" ");
    const lastEng = [...pts].reverse().find((p) => typeof p.engineering === "number") ?? null;
    return { margin, plotH, h, plotW, x, y, ticks, yMax, labelIdx, totalPath: line("total"), engPath: hasEng ? line("engineering") : "", lastEng };
  }, [pts, width, narrow, hasEng]);

  if (!pts.length) return null;
  const first = pts[0];
  const last = pts[pts.length - 1];
  const active = hover ?? (focused ? pts.length - 1 : null);
  const activePt = active !== null ? pts[active] : null;

  const pick = (clientX: number) => {
    const el = wrap.current;
    if (!el || !geom) return;
    const px = clientX - el.getBoundingClientRect().left;
    let best = 0;
    let bestD = Infinity;
    pts.forEach((p, i) => {
      const d = Math.abs(geom.x(p.date) - px);
      if (d < bestD) {
        bestD = d;
        best = i;
      }
    });
    setHover(best);
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight" && e.key !== "Home" && e.key !== "End") return;
    e.preventDefault();
    const cur = active ?? pts.length - 1;
    const next = e.key === "ArrowLeft" ? Math.max(0, cur - 1) : e.key === "ArrowRight" ? Math.min(pts.length - 1, cur + 1) : e.key === "Home" ? 0 : pts.length - 1;
    setHover(next);
  };

  const summary = `Employee count by month from ${monthLabel(first.date)} to ${monthLabel(last.date)}: total ${fmtNum(first.total)} to ${fmtNum(last.total)}` +
    (hasEng && geom?.lastEng ? `; engineering ${fmtNum(geom.lastEng.engineering as number)} in ${monthLabel(geom.lastEng.date)}` : "") + ".";

  return (
    <div className={cn("space-y-2", className)}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <div className="min-w-0">
          <h3 className="text-[13px] font-medium text-foreground">Employee count, last {Math.min(pts.length, 24)} months</h3>
          <p className="text-[12px] text-muted-foreground">
            LinkedIn profiles via Crustdata, one point per month{hasEng ? "; engineering is Crustdata’s Engineering function, published with a lag" : ""}.
          </p>
        </div>
        <div className="flex items-center gap-3">
          {hasEng ? (
            <ul className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-muted-foreground" aria-label="Series">
              {(["total", "engineering"] as const).map((k) => (
                <li key={k} className="inline-flex items-center gap-1.5">
                  <span aria-hidden className="inline-block h-0.5 w-3 rounded-full" style={{ background: SERIES[k].color }} />
                  {SERIES[k].label}
                </li>
              ))}
            </ul>
          ) : null}
          <button
            type="button"
            onClick={() => setTable((t) => !t)}
            aria-pressed={table}
            className="rounded px-1.5 py-0.5 text-[12px] text-muted-foreground underline decoration-dotted decoration-border-strong underline-offset-[3px] hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
          >
            {table ? "Chart" : "Table"}
          </button>
        </div>
      </div>

      {table ? (
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-[12.5px]">
            <thead>
              <tr className="border-b border-border text-left text-muted-foreground">
                <th className="px-3 py-1.5 font-medium">Month</th>
                <th className="px-3 py-1.5 text-right font-medium">Total</th>
                {hasEng ? <th className="px-3 py-1.5 text-right font-medium">Engineering</th> : null}
              </tr>
            </thead>
            <tbody>
              {pts.map((p) => (
                <tr key={p.date} className="border-b border-border last:border-b-0">
                  <td className="px-3 py-1">{monthLabel(p.date)}</td>
                  <td className="num px-3 py-1 text-right">{fmtNum(p.total)}</td>
                  {hasEng ? <td className="num px-3 py-1 text-right">{typeof p.engineering === "number" ? fmtNum(p.engineering) : <span className="text-muted-foreground">not yet published</span>}</td> : null}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div ref={wrap} className="relative w-full select-none" style={{ minHeight: narrow ? 200 : 240 }}>
          {geom ? (
            <>
              <svg
                width={width}
                height={geom.h}
                viewBox={`0 0 ${width} ${geom.h}`}
                role="img"
                aria-label={summary}
                aria-describedby={`${id}-tip`}
                tabIndex={0}
                className="block touch-none overflow-visible focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
                onPointerMove={(e) => pick(e.clientX)}
                onPointerDown={(e) => pick(e.clientX)}
                onPointerLeave={() => setHover(null)}
                onFocus={() => setFocused(true)}
                onBlur={() => {
                  setFocused(false);
                  setHover(null);
                }}
                onKeyDown={onKey}
              >
                {/* gridlines and y ticks */}
                {geom.ticks.map((v) => (
                  <g key={v}>
                    <line x1={geom.margin.left} x2={geom.margin.left + geom.plotW} y1={geom.y(v)} y2={geom.y(v)} stroke={v === 0 ? "var(--line-strong)" : "var(--line)"} strokeWidth={1} shapeRendering="crispEdges" />
                    <text x={geom.margin.left - 6} y={geom.y(v)} dy="0.35em" textAnchor="end" fontSize={11} fill="var(--text-muted)" style={{ fontVariantNumeric: "tabular-nums" }}>
                      {compact(v)}
                    </text>
                  </g>
                ))}
                {/* x labels */}
                {pts.map((p, i) =>
                  geom.labelIdx.has(i) ? (
                    <text key={p.date} x={geom.x(p.date)} y={geom.margin.top + geom.plotH + 17} textAnchor={i === pts.length - 1 ? "end" : i === 0 ? "start" : "middle"} fontSize={11} fill="var(--text-muted)">
                      {narrow ? shortLabel(p.date) : monthLabel(p.date)}
                    </text>
                  ) : null,
                )}
                {/* crosshair */}
                {activePt ? (
                  <line x1={geom.x(activePt.date)} x2={geom.x(activePt.date)} y1={geom.margin.top} y2={geom.margin.top + geom.plotH} stroke="var(--border-strong)" strokeWidth={1} shapeRendering="crispEdges" />
                ) : null}
                {/* lines */}
                <path d={geom.totalPath} fill="none" stroke={SERIES.total.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
                {hasEng ? <path d={geom.engPath} fill="none" stroke={SERIES.engineering.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" /> : null}
                {/* end markers and end labels (value at the end of each line; text in ink, identity from the marker) */}
                <circle cx={geom.x(last.date)} cy={geom.y(last.total)} r={4} fill={SERIES.total.color} stroke="var(--card)" strokeWidth={2} />
                <text x={geom.x(last.date) + 8} y={geom.y(last.total)} dy="0.35em" fontSize={11.5} fontWeight={500} fill="var(--foreground)" paintOrder="stroke" stroke="var(--card)" strokeWidth={3} style={{ fontVariantNumeric: "tabular-nums" }}>
                  {compact(last.total)}
                </text>
                {hasEng && geom.lastEng ? (
                  <>
                    <circle cx={geom.x(geom.lastEng.date)} cy={geom.y(geom.lastEng.engineering as number)} r={4} fill={SERIES.engineering.color} stroke="var(--card)" strokeWidth={2} />
                    <text x={geom.x(geom.lastEng.date) + 8} y={geom.y(geom.lastEng.engineering as number)} dy="0.35em" fontSize={11.5} fontWeight={500} fill="var(--foreground)" paintOrder="stroke" stroke="var(--card)" strokeWidth={3} style={{ fontVariantNumeric: "tabular-nums" }}>
                      {compact(geom.lastEng.engineering as number)}
                    </text>
                  </>
                ) : null}
                {/* hovered markers */}
                {activePt ? (
                  <>
                    <circle cx={geom.x(activePt.date)} cy={geom.y(activePt.total)} r={4.5} fill={SERIES.total.color} stroke="var(--card)" strokeWidth={2} />
                    {typeof activePt.engineering === "number" ? <circle cx={geom.x(activePt.date)} cy={geom.y(activePt.engineering)} r={4.5} fill={SERIES.engineering.color} stroke="var(--card)" strokeWidth={2} /> : null}
                  </>
                ) : null}
              </svg>
              {/* tooltip: values lead, labels follow; keyed by a short stroke of the series colour */}
              <div
                id={`${id}-tip`}
                role="status"
                aria-live="polite"
                className={cn(
                  "pointer-events-none absolute top-1 z-10 min-w-[150px] rounded-md border border-border bg-popover px-2.5 py-1.5 text-[12px] text-popover-foreground shadow-md transition-opacity",
                  activePt ? "opacity-100" : "opacity-0",
                )}
                style={
                  activePt
                    ? geom.x(activePt.date) + 170 > width
                      ? { right: Math.max(0, width - geom.x(activePt.date) + 10) }
                      : { left: geom.x(activePt.date) + 10 }
                    : { left: 0 }
                }
              >
                {activePt ? (
                  <>
                    <div className="mb-1 text-muted-foreground">{monthLabel(activePt.date)}</div>
                    <div className="flex items-center gap-2">
                      <span aria-hidden className="inline-block h-0.5 w-3 rounded-full" style={{ background: SERIES.total.color }} />
                      <span className="num font-semibold">{fmtNum(activePt.total)}</span>
                      <span className="text-muted-foreground">total</span>
                    </div>
                    {hasEng ? (
                      <div className="flex items-center gap-2">
                        <span aria-hidden className="inline-block h-0.5 w-3 rounded-full" style={{ background: SERIES.engineering.color }} />
                        {typeof activePt.engineering === "number" ? (
                          <>
                            <span className="num font-semibold">{fmtNum(activePt.engineering)}</span>
                            <span className="text-muted-foreground">engineering</span>
                          </>
                        ) : (
                          <span className="text-muted-foreground">engineering not yet published</span>
                        )}
                      </div>
                    ) : null}
                  </>
                ) : null}
              </div>
            </>
          ) : null}
        </div>
      )}
      <p className="sr-only">{summary}{name ? ` (${name})` : ""}</p>
    </div>
  );
}
