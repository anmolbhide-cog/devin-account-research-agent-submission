"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { ArrowRight, ChevronDown, Info } from "lucide-react";
import { useApi } from "@/lib/use-api";
import { fmtDate } from "@/lib/format";
import { labelWords, leadWords, patterns, precisionWords, seenAtWords, type DealPattern, type PatternExample } from "@/lib/patterns";
import { Section } from "@/components/page-header";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import { NotionTag } from "@/components/notion/notion-tag";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { signalInfo } from "@/components/hierarchy/model";
import { SourceLink } from "@/components/focus/signal-bits";
import { cn } from "@/lib/utils";

const LABEL_COLOR: Record<string, "green" | "blue" | "yellow"> = { "strong pattern": "green", promising: "blue", hypothesis: "yellow" };

export function PatternTag({ label }: { label: string }) {
  const w = labelWords(label);
  return (
    <NotionTag color={LABEL_COLOR[label] ?? "gray"} title={w.help}>
      {w.label}
    </NotionTag>
  );
}

/** "Combinations that predict a deal" on the What predicts a deal page: plain cards, strength badge, expandable examples. */
export function PatternsSection({ max = 8 }: { max?: number }) {
  const { data, error, loading } = useApi(() => patterns.doc(), []);
  const rows = useMemo(() => (data?.patterns ?? []).slice(0, max), [data, max]);
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, 4);
  return (
    <Section
      title="Combinations that predict a deal"
      description="Two or three signals together, sometimes in a set order, seen in the six months before customers bought and checked against lookalikes that did not. Pick one to track it on the Watchlist."
      actions={
        data?.generated_at ? (
          <span className="text-[12px] text-muted-foreground">
            {data.universe.customers} customers vs {data.universe.controls} lookalikes · updated {fmtDate(data.generated_at)}
          </span>
        ) : null
      }
    >
      <ErrorBanner error={error} />
      {loading && !data ? <Loading rows={3} /> : null}
      {data && !rows.length ? <EmptyState compact title="No combination measured yet" description="This appears once customer and lookalike dossiers have been compared (ara signals patterns)." /> : null}
      {shown.length ? (
        <div className="grid gap-3 md:grid-cols-2">
          {shown.map((p) => (
            <PatternCard key={p.id} p={p} />
          ))}
        </div>
      ) : null}
      {rows.length > 4 ? (
        <button type="button" onClick={() => setAll((o) => !o)} className="text-[13px] text-muted-foreground hover:text-foreground">
          {all ? "Show fewer" : `Show all ${rows.length}`}
        </button>
      ) : null}
    </Section>
  );
}

function PatternCard({ p }: { p: DealPattern }) {
  const [open, setOpen] = useState(false);
  const seen = seenAtWords(p);
  const lead = leadWords(p.median_lead_days);
  return (
    <article className="card flex min-w-0 flex-col gap-3 p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1 text-[18px] leading-none" aria-hidden>
            {p.features.map((f, i) => (
              <span key={f} className="inline-flex items-center gap-1">
                {i > 0 ? <span className="text-[11px] text-muted-foreground">{p.ordered ? "then" : "+"}</span> : null}
                <span>{signalInfo(f).emoji}</span>
              </span>
            ))}
          </div>
          <h3 className="mt-2 text-[15px] font-semibold leading-snug tracking-tight">
            {p.rank ? <span className="num mr-1.5 font-normal text-ink-3">{p.rank}</span> : null}
            {p.name}
          </h3>
        </div>
        <PatternTag label={p.label} />
      </div>
      <p className="text-[14px] leading-snug">
        <span className="font-medium">{precisionWords(p)}</span>
        {seen ? <span className="text-muted-foreground">; {seen}.</span> : null}
      </p>
      <p className="text-[13px] leading-snug text-muted-foreground">
        {p.plain}
        {lead ? ` It ${lead}.` : ""}
      </p>
      <div className="mt-auto flex flex-wrap items-center justify-between gap-2 text-[12px] text-muted-foreground">
        <span>
          Found at {p.customers_with} of {p.customers} customers
          {p.firm_only ? ` · ${Math.round(p.firm_only.precision * 100)}% precision on firm dates` : ""}
        </span>
        <Popover>
          <PopoverTrigger className="inline-flex items-center gap-1 rounded px-1 text-[12px] text-muted-foreground hover:bg-hover hover:text-foreground">
            <Info className="size-3.5" aria-hidden /> How sure
          </PopoverTrigger>
          <PopoverContent align="end" className="w-72 space-y-2 text-[13px]">
            <p className="font-medium">{labelWords(p.label).label}</p>
            <p className="text-muted-foreground">{labelWords(p.label).help}</p>
            <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 text-[12px]">
              <dt className="text-muted-foreground">Customers with it</dt>
              <dd className="num text-right">{p.customers_with} of {p.customers}</dd>
              <dt className="text-muted-foreground">Lookalikes with it</dt>
              <dd className="num text-right">{p.controls_with} of {p.controls}</dd>
              <dt className="text-muted-foreground">Could it be luck?</dt>
              <dd className="num text-right">{Math.round(p.fisher_p * 100)}%</dd>
              <dt className="text-muted-foreground">Lift</dt>
              <dd className="num text-right">{p.lift !== null ? `${p.lift.toFixed(1)}x` : "n/a"}</dd>
            </dl>
            <p className="text-[12px] text-ink-3">Precision counts only customers that have a matched lookalike. With a few dozen companies most combinations cannot reach 5%.</p>
          </PopoverContent>
        </Popover>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-2">
        <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="inline-flex items-center gap-1 text-[13px] text-muted-foreground hover:text-foreground">
          <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} /> Examples ({p.examples.length})
        </button>
        <Link href={`/watchlist?mode=patterns&pattern=${encodeURIComponent(p.id)}`} className="inline-flex items-center gap-1 text-[13px] font-medium text-foreground hover:underline">
          Find companies with this <ArrowRight className="size-3.5" />
        </Link>
      </div>
      {open ? (
        <ul className="space-y-3">
          {p.examples.map((ex) => (
            <ExampleRow key={ex.slug} ex={ex} />
          ))}
        </ul>
      ) : null}
    </article>
  );
}

export function ExampleRow({ ex }: { ex: PatternExample }) {
  return (
    <li className="space-y-1.5 text-[13px]">
      <p className="font-medium">
        <Link href={`/customers/${ex.slug}`} className="hover:underline">
          {ex.customer}
        </Link>
        <span className="font-normal text-muted-foreground">
          {" "}
          · bought {fmtDate(ex.conversion_date)}
          {ex.firm_date ? "" : " (date approximate)"} · pattern complete {ex.lead_days} days before
        </span>
      </p>
      <ol className="space-y-1 border-l border-border pl-3">
        {ex.events.map((e, i) => (
          <li key={i} className="leading-snug">
            <span aria-hidden className="mr-1">
              {signalInfo(e.feature).emoji}
            </span>
            <span className="font-medium">{e.label}:</span> {e.title} <SourceLink url={e.url} date={e.date} />
          </li>
        ))}
      </ol>
    </li>
  );
}
