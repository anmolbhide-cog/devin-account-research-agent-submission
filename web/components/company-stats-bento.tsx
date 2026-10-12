"use client";

import type React from "react";
import { Building2, MapPin } from "lucide-react";
import type { CompanyCard, CompanyCardLeaf, HeadcountSeries } from "@/lib/api";
import { fmtNum } from "@/lib/format";
import { cn } from "@/lib/utils";

/* The company card's headline numbers as a bento (the stats-bento layout from components/ui, fed by real data):
 * employees as the primary tile, 12-month growth with bars drawn from the actual headcount series, revenue, and
 * HQ with industry. Every tile names its source; the detail list below keeps the evidence links. */

const has = (l: CompanyCardLeaf | undefined | null): l is CompanyCardLeaf => !!l && l.value !== null && l.value !== undefined;

function pct(v: unknown): number | null {
  if (typeof v === "number") return v;
  if (v && typeof v === "object" && "pct" in (v as Record<string, unknown>)) return Number((v as Record<string, unknown>).pct) || null;
  return null;
}

function num(v: unknown): number | null {
  if (typeof v === "number") return v;
  if (v && typeof v === "object" && "count" in (v as Record<string, unknown>)) return Number((v as Record<string, unknown>).count) || null;
  return null;
}

function shortMoney(display: string | null): string | null {
  if (!display) return null;
  const m = display.match(/^(-?\$[\d.,]+\s?[KMBT]?)/);
  return m ? m[1] : display.split(" (")[0];
}

/** The remaining answers, rendered by the card (sells-to segments, money, fiscal year) and laid out here as tiles. */
export interface BentoExtra { key: string; label: string; content: React.ReactNode; leaf: CompanyCardLeaf | null | undefined }

const SPAN: Record<string, string> = {
  sells_to: "md:col-span-4 md:row-span-2", net_income: "md:col-span-2", fiscal_year_end: "md:col-span-2",
  business_model: "md:col-span-2", ownership: "md:col-span-2", founded: "md:col-span-1", funding: "md:col-span-1",
};

export function CompanyStatsBento({ card, meta, extra = [], className }: {
  card: CompanyCard; meta?: (leaf: CompanyCardLeaf) => React.ReactNode; extra?: BentoExtra[]; className?: string;
}) {
  const hc = card.headcount;
  const total = num(hc.total?.value);
  const eng = num(hc.engineering?.value);
  const series = hc.series && has(hc.series) ? (hc.series.value as HeadcountSeries) : null;
  const points = series?.points ?? [];
  const growth12 = pct(hc.growth_12m?.value) ?? (points.length >= 2 && points[0].total ? ((points[points.length - 1].total - points[0].total) / points[0].total) * 100 : null);
  const bars = points.slice(-12).map((p) => p.total);
  const barMax = bars.length ? Math.max(...bars) : 0;
  const barMin = bars.length ? Math.min(...bars) : 0;
  const revenue = has(card.revenue) ? shortMoney(card.revenue.display) : null;
  const revenueNote = has(card.revenue) ? (card.revenue.prior?.change_pct != null ? `${card.revenue.prior.change_pct > 0 ? "up" : "down"} ${Math.abs(card.revenue.prior.change_pct).toFixed(1)}% on ${card.revenue.prior.fiscal_year ?? "the prior year"}` : (card.revenue.display ?? "").replace(/^.*?\(/, "(").replace(/\)$/, ")")) : null;
  const hq = has(card.hq) ? card.hq.display : null;
  const industry = has(card.industry) ? (card.industry.display ?? "").replace(/\s*\(SIC.*$/, "") : null;
  const secCount = hc.sec_reported && has(hc.sec_reported) ? num(hc.sec_reported.value) : null;
  if (total === null && revenue === null && hq === null) return null;

  return (
    <div className={cn("grid grid-cols-1 gap-3 md:auto-rows-auto md:grid-cols-6", className)} aria-label="Company at a glance">
      {/* employees: the primary tile */}
      <div className="relative flex flex-col justify-between overflow-hidden rounded-2xl bg-primary p-6 md:col-span-3 md:row-span-2 md:p-8">
        <div className="pointer-events-none absolute inset-0 bg-[repeating-linear-gradient(45deg,#808080_0px_1px,transparent_1px_10px)] opacity-30 [mask-image:radial-gradient(ellipse_80%_50%_at_100%_0%,#000_70%,transparent_110%)]" />
        <div>
          <span className="mb-5 inline-block rounded-full bg-primary-foreground/10 px-3 py-1 text-[10px] font-semibold uppercase tracking-widest text-primary-foreground/60">
            Employees
          </span>
          <p className="num text-5xl tracking-tighter text-primary-foreground md:text-6xl">{total !== null ? fmtNum(total) : "unknown"}</p>
        </div>
        <p className="mt-6 max-w-xs text-sm text-primary-foreground/70">
          {total !== null ? "On LinkedIn via Crustdata" : "No headcount on file"}
          {eng !== null ? `; ${fmtNum(eng)} in engineering` : ""}
          {secCount !== null ? `. The 10-K reports ${fmtNum(secCount)}.` : "."}
        </p>
        {meta && has(hc.total) ? <div className="mt-3 [&_*]:text-primary-foreground/70 [&_a:hover]:text-primary-foreground">{meta(hc.total)}</div> : null}
      </div>

      {/* growth with bars from the real series */}
      <div className="flex items-center justify-between gap-4 rounded-2xl border border-border bg-muted p-5 md:col-span-3 md:p-6">
        <div className="min-w-0">
          <p className="mb-1 text-xs font-semibold uppercase tracking-widest text-muted-foreground">Growth, 12 months</p>
          <p className={cn("num text-3xl text-foreground", growth12 !== null && growth12 < 0 && "text-danger")}>
            {growth12 !== null ? `${growth12 > 0 ? "+" : ""}${growth12.toFixed(1)}%` : "n/a"}
          </p>
          {hc.summary ? <p className="mt-1 line-clamp-2 text-[12px] text-muted-foreground">{hc.summary}</p> : null}
          {meta && has(hc.growth_12m) ? <div className="mt-1.5">{meta(hc.growth_12m)}</div> : null}
        </div>
        {bars.length >= 2 ? (
          <div className="flex h-10 shrink-0 items-end gap-1" aria-hidden="true" title={`Headcount, last ${bars.length} months`}>
            {bars.map((v, i) => {
              const h = barMax > barMin ? 25 + ((v - barMin) / (barMax - barMin)) * 75 : 60;
              return <div key={i} className="w-1.5 rounded-full bg-foreground" style={{ height: `${h}%` }} />;
            })}
          </div>
        ) : null}
      </div>

      {/* revenue */}
      <div className="flex flex-col justify-center rounded-2xl border border-border bg-card p-5 text-center md:col-span-1">
        <p className="num text-2xl text-foreground">{revenue ?? "n/a"}</p>
        <p className="text-xs font-semibold uppercase tracking-widest text-muted-foreground">Revenue</p>
        {revenueNote ? <p className="mt-1 text-[11px] text-muted-foreground">{revenueNote}</p> : null}
        {meta && has(card.revenue) ? <div className="mt-1.5 flex justify-center">{meta(card.revenue)}</div> : null}
      </div>

      {/* hq + industry */}
      <div className="flex items-center gap-4 rounded-2xl bg-muted p-5 md:col-span-2">
        <div className="flex size-10 shrink-0 items-center justify-center rounded-full bg-background text-foreground shadow-sm">
          {hq ? <MapPin className="size-5" /> : <Building2 className="size-5" />}
        </div>
        <div className="min-w-0">
          <p className="truncate text-sm leading-none text-foreground">{hq ?? "HQ unknown"}</p>
          <p className="mt-1 truncate text-xs font-semibold text-muted-foreground">{industry ?? "Industry unknown"}</p>
          {meta && has(card.hq) ? <div className="mt-1">{meta(card.hq)}</div> : null}
        </div>
      </div>

      {/* everything else the card answers, as tiles too: sells-to wide, the rest small */}
      {extra.filter((x) => x.content !== null).map((x) => (
        <div key={x.key} className={cn("flex min-w-0 flex-col rounded-2xl border border-border bg-card p-5", SPAN[x.key] ?? "md:col-span-2", x.key === "sells_to" && "bg-muted")}>
          <p className="mb-1.5 text-xs font-semibold uppercase tracking-widest text-muted-foreground">{x.label}</p>
          <div className="min-w-0 text-[13.5px] leading-5 text-foreground">{x.content}</div>
        </div>
      ))}
    </div>
  );
}
