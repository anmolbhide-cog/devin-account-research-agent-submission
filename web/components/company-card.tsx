"use client";

import { ExternalLink } from "lucide-react";
import type { CompanyCard, CompanyCardLeaf, HeadcountSeries } from "@/lib/api";
import { fmtDate, hostOf, proseDates } from "@/lib/format";
import { ConfidenceChip } from "@/components/confidence-chip";
import { HeadcountChart, monthLabel } from "@/components/headcount-chart";
import { CompanyStatsBento, type BentoExtra } from "@/components/company-stats-bento";
import { cn } from "@/lib/utils";

/**
 * The company card: the questions a rep asks first, answered in plain words, two columns, one line each. Every answer
 * carries a confidence dot ("verified" / "likely" / "unsure", hover for the sources), a link to the source it came
 * from and the date it was true. Below the lines: employee count over time as a line chart (total, and engineering
 * when Crustdata has it). A question the run could not answer shows "not found" with the reason on hover. `compact`
 * is the plan-page version (no sources footer, no engineering-locations line). Long answers wrap; nothing is clipped.
 */

type Row = { key: string; label: string; leaf: CompanyCardLeaf | undefined; render?: (leaf: CompanyCardLeaf) => React.ReactNode; hideWhenEmpty?: boolean };

const has = (l: CompanyCardLeaf | undefined | null): boolean => !!l && l.value !== null && l.value !== undefined;

/** The dot, the word, the source link and the date: the same trailer under every answer. */
function Meta({ leaf, note }: { leaf: CompanyCardLeaf; note?: string | null }) {
  const asOf = leaf.as_of ? fmtDate(leaf.as_of) : null;
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[12px] text-muted-foreground">
      <ConfidenceChip
        confidence={leaf.confidence}
        evidence={leaf.evidence}
        extra={[
          { label: "as of", value: asOf },
          { label: "agreement", value: leaf.agreement },
          { label: "fact", value: leaf.fact_id },
        ]}
      />
      {leaf.url ? (
        <a href={leaf.url} target="_blank" rel="noreferrer" className="inline-flex max-w-full items-center gap-1 hover:text-foreground" title={`${leaf.source ?? "source"}: ${leaf.url}`}>
          <span className="truncate">{hostOf(leaf.url)}</span> <ExternalLink className="size-3 shrink-0" />
        </a>
      ) : leaf.source ? (
        <span>{leaf.source}</span>
      ) : null}
      {note === undefined ? (asOf ? <span>{asOf}</span> : null) : note ? <span>{note}</span> : null}
    </span>
  );
}

function Answer({ leaf, children, meta = true }: { leaf: CompanyCardLeaf; children?: React.ReactNode; meta?: boolean }) {
  if (!has(leaf)) {
    return (
      <span className="text-muted-foreground" title={leaf.reason ?? "not found"}>
        {leaf.reason && !leaf.reason.startsWith("not found") ? leaf.reason : "not found"}
      </span>
    );
  }
  return (
    <span className="block min-w-0 space-y-0.5">
      <span className="block min-w-0 whitespace-normal text-foreground [overflow-wrap:anywhere]">{children ?? proseDates(leaf.display ?? String(leaf.value))}</span>
      {meta ? <Meta leaf={leaf} /> : null}
    </span>
  );
}

function SellsTo({ leaf }: { leaf: CompanyCardLeaf }) {
  const v = (leaf.value ?? {}) as { segments?: { name: string; who: string }[]; summary?: string; how?: string; where?: string };
  return (
    <Answer leaf={leaf}>
      <span className="block space-y-1.5">
        {v.summary ? <span className="block">{proseDates(v.summary)}</span> : null}
        {v.segments?.length ? (
          <span className="block divide-y divide-border rounded-lg border border-border">
            {v.segments.map((s) => (
              <span key={s.name} className="block whitespace-normal px-3 py-1.5 text-[13px] leading-snug [overflow-wrap:anywhere]">
                <span className="font-medium text-foreground">{s.name}</span>
                {s.who ? <span className="text-muted-foreground"> · {s.who}</span> : null}
              </span>
            ))}
          </span>
        ) : null}
        {v.how || v.where ? (
          <span className="block text-[13px] text-muted-foreground">
            {v.how ? <span className="block">How they sell: {v.how.replace(/\.$/, "")}.</span> : null}
            {v.where ? <span className="block">Where: {v.where.replace(/\.$/, "")}.</span> : null}
          </span>
        ) : null}
      </span>
    </Answer>
  );
}

function Money({ leaf, kind }: { leaf: CompanyCardLeaf; kind: "revenue" | "net_income" }) {
  if (!has(leaf)) return <Answer leaf={leaf} />;
  let text = leaf.display ?? String(leaf.value);
  if (kind === "net_income" && typeof leaf.value === "number" && leaf.value < 0 && text.startsWith("-")) text = `Loss of ${text.slice(1)}`;
  return <Answer leaf={leaf}>{text}</Answer>;
}

function Employees({ card }: { card: CompanyCard }) {
  const hc = card.headcount;
  const total = hc.total;
  const sec = hc.sec_reported;
  const eng = hc.engineering;
  if (!has(total) && !has(sec)) return <Answer leaf={total} />;
  return (
    <span className="block space-y-1.5">
      {has(total) ? (
        <span className="block space-y-0.5">
          <span className="block whitespace-normal [overflow-wrap:anywhere]">
            <span className="num">{total.display}</span> on LinkedIn
            {has(eng) ? <span className="text-muted-foreground"> ({eng.display} in engineering)</span> : null}
          </span>
          <Meta leaf={total} />
        </span>
      ) : null}
      {sec && has(sec) ? (
        <span className="block space-y-0.5">
          <span className="block whitespace-normal [overflow-wrap:anywhere]">
            <span className="num">{sec.display}</span> reported in the 10-K
          </span>
          <Meta leaf={sec} />
        </span>
      ) : null}
    </span>
  );
}

function Growth({ card }: { card: CompanyCard }) {
  const hc = card.headcount;
  const lead = has(hc.growth_12m) ? hc.growth_12m : hc.series && has(hc.series) ? hc.series : has(hc.growth_6m) ? hc.growth_6m : null;
  if (!lead || !hc.summary) return <Answer leaf={hc.growth_12m} />;
  const sign = typeof hc.growth_12m?.value === "number" ? hc.growth_12m.value : typeof hc.growth_6m?.value === "number" ? hc.growth_6m.value : null;
  const tone = sign === null || Math.abs(sign) < 1 ? "" : sign < 0 ? "text-danger" : "text-success";
  return (
    <Answer leaf={lead}>
      <span className={cn(tone)}>{hc.summary}</span>
    </Answer>
  );
}

function FiscalYear({ leaf }: { leaf: CompanyCardLeaf }) {
  if (!has(leaf)) return <Answer leaf={leaf} />;
  const v = leaf.value as { label?: string; month_name?: string };
  return (
    <Answer leaf={leaf}>
      Ends {v.label ?? v.month_name ?? leaf.display}
      <span className="text-muted-foreground"> (budgets are usually settled in the quarter before)</span>
    </Answer>
  );
}

const IN_BENTO = new Set(["hq", "industry", "revenue", "employees", "growth"]);

export function CompanyCardView({ card, compact = false, className }: { card: CompanyCard; compact?: boolean; className?: string }) {
  const left: Row[] = [
    { key: "hq", label: "HQ", leaf: card.hq },
    { key: "industry", label: "Industry", leaf: card.industry },
    { key: "sells_to", label: "Sells to", leaf: card.sells_to, render: (l) => <SellsTo leaf={l} /> },
    { key: "business_model", label: "Business model", leaf: card.business_model },
    { key: "ownership", label: "Ownership", leaf: card.ownership },
    { key: "founded", label: "Founded", leaf: card.founded },
  ];
  const right: Row[] = [
    { key: "revenue", label: "Revenue", leaf: card.revenue, render: (l) => <Money leaf={l} kind="revenue" /> },
    { key: "net_income", label: "Net income", leaf: card.net_income, render: (l) => <Money leaf={l} kind="net_income" /> },
    { key: "fiscal_year_end", label: "Fiscal year", leaf: card.fiscal_year_end, render: (l) => <FiscalYear leaf={l} />, hideWhenEmpty: true },
    { key: "employees", label: "Employees", leaf: card.headcount.total, render: () => <Employees card={card} /> },
    { key: "growth", label: "Growth", leaf: card.headcount.growth_12m, render: () => <Growth card={card} /> },
    { key: "funding", label: "Funding", leaf: card.funding },
    ...(compact ? [] : [{ key: "eng_locations", label: "Engineering roles posted", leaf: card.engineering_locations, hideWhenEmpty: true } as Row]),
  ];
  const one = card.one_liner;
  const sources = card.sources ?? [];
  const seriesLeaf = card.headcount.series;
  const series = seriesLeaf && has(seriesLeaf) ? (seriesLeaf.value as HeadcountSeries) : null;

  return (
    <div className={cn("space-y-4", className)}>
      {has(one) ? (
        <p className={cn("flex flex-wrap items-baseline gap-x-2 leading-relaxed", compact ? "text-[15px]" : "text-[16px]")}>
          <span className="min-w-0 whitespace-normal [overflow-wrap:anywhere]">{proseDates(String(one.display ?? one.value))}</span>
          <ConfidenceChip confidence={one.confidence} evidence={one.evidence} extra={[{ label: "fact", value: one.fact_id }]} />
        </p>
      ) : (
        <p className="text-[13px] text-muted-foreground">No one-line description yet: it is written only from the facts below once a full run has them.</p>
      )}
      {/* every answer is a tile: the headline numbers first, then the rest (sells-to wide, small tiles after) */}
      <CompanyStatsBento card={card} meta={(l) => <Meta leaf={l} />} extra={[...left, ...right]
        .filter((r) => !IN_BENTO.has(r.key) && !(r.hideWhenEmpty && !has(r.leaf)))
        .map((r): BentoExtra => ({ key: r.key, label: r.label, leaf: r.leaf,
          content: r.leaf && has(r.leaf) ? (r.render ? r.render(r.leaf) : <Answer leaf={r.leaf} />) : <span className="text-muted-foreground">not found</span> }))} />
      {series && seriesLeaf && series.points?.length >= 2 ? (
        <div className="space-y-1.5 border-t border-line pt-3">
          <HeadcountChart points={series.points} name={card.name} />
          <Meta leaf={seriesLeaf} note={series.as_of ? `to ${monthLabel(series.as_of)}` : null} />
        </div>
      ) : null}
      {card.basis ? <p className="text-[12px] leading-5 text-muted-foreground">{card.basis}</p> : null}
      {!compact && sources.length ? (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-muted-foreground">
          <span>Sources</span>
          {sources.map((s) =>
            s.url ? (
              <a key={`${s.source}|${s.url}`} href={s.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 hover:text-foreground" title={`${s.source}: ${s.fields.join(", ")}`}>
                {hostOf(s.url)} <ExternalLink className="size-3" />
              </a>
            ) : (
              <span key={`${s.source}|none`} title={s.fields.join(", ")}>
                {s.source}
              </span>
            ),
          )}
        </p>
      ) : null}
    </div>
  );
}
