"use client";

import { Info } from "lucide-react";
import { cn } from "@/lib/utils";
import { fmtNum } from "@/lib/format";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { NotionIconBlock } from "@/components/notion/notion-icon-block";
import { NotionTag } from "@/components/notion/notion-tag";
import { STRENGTH_COLOR, STRENGTH_HELP, type SignalView } from "./model";

function months(days: number | null): string {
  if (!days) return "";
  const m = Math.max(1, Math.round(days / 30));
  return `about ${m} month${m === 1 ? "" : "s"} before they bought`;
}

/** One ranked signal: emoji, plain title, one-line definition, a bar for how much more often it shows up at customers. */
export function SignalCard({ s, maxLift, customers, controls, rank }: { s: SignalView; maxLift: number; customers: number; controls: number; rank?: number }) {
  const muted = !s.predictive || s.strength === "Not predictive";
  const width = s.lift ? Math.max(4, Math.min(100, (s.lift / maxLift) * 100)) : 0;
  return (
    <article className={cn("card flex min-w-0 flex-col gap-3 p-4", muted && "bg-surface-muted/50")}>
      <div className="flex items-start gap-3">
        <NotionIconBlock emoji={s.emoji} size="md" className="bg-foreground/[0.04]" />
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-2">
            <h3 className="text-[14px] font-semibold leading-5 tracking-tight">
              {rank ? <span className="num mr-1.5 font-normal text-ink-3">{rank}</span> : null}
              {s.title}
            </h3>
            <NotionTag color={STRENGTH_COLOR[s.strength]} title={STRENGTH_HELP[s.strength]}>
              {s.strength}
            </NotionTag>
          </div>
          {s.line ? <p className="mt-0.5 text-[13px] leading-5 text-muted-foreground">{s.line}</p> : null}
        </div>
      </div>

      <div className="space-y-1.5">
        <div className="flex items-baseline justify-between gap-2 text-[12px]">
          <span className="text-muted-foreground">How much more often at customers</span>
          <span className="num font-medium text-foreground">{s.lift !== null ? `${fmtNum(s.lift, 1)}x` : "Not measured"}</span>
        </div>
        <div className="h-1.5 overflow-hidden rounded-full bg-foreground/[0.06]" role="img" aria-label={s.lift !== null ? `${fmtNum(s.lift, 1)} times as often at customers` : "Not measured"}>
          <div className={cn("h-full rounded-full", muted ? "bg-ink-3/60" : "bg-brand")} style={{ width: `${width}%` }} />
        </div>
      </div>

      <div className="mt-auto flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[12px] leading-5 text-muted-foreground">
        <span>
          {s.customersSeen !== null && s.controlsSeen !== null ? (
            <>
              Seen at <span className="num font-medium text-foreground">{s.customersSeen}</span> of {customers} customers vs{" "}
              <span className="num font-medium text-foreground">{s.controlsSeen}</span> of {controls} lookalikes
            </>
          ) : null}
          {s.leadDays ? <span className="block">Showed up {months(s.leadDays)}</span> : null}
        </span>
        <Popover>
          <PopoverTrigger className="inline-flex items-center gap-1 rounded px-1 text-[12px] text-muted-foreground hover:bg-hover hover:text-foreground">
            <Info className="size-3.5" aria-hidden />
            How sure
          </PopoverTrigger>
          <PopoverContent align="end" className="w-64 space-y-2 text-[13px]">
            <p className="font-medium">{s.strength}</p>
            <p className="text-muted-foreground">{STRENGTH_HELP[s.strength]}</p>
            <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 text-[12px]">
              <dt className="text-muted-foreground">Companies with this signal</dt>
              <dd className="num text-right">{s.support ?? "Not measured"}</dd>
              <dt className="text-muted-foreground">Could it be luck?</dt>
              <dd className="num text-right">{s.pValue !== null ? `${Math.round(s.pValue * 100)}%` : "Not measured"}</dd>
            </dl>
            <p className="text-[12px] text-ink-3">The chance a gap this size is just luck. Under 5% is what we would call Strong.</p>
          </PopoverContent>
        </Popover>
      </div>
    </article>
  );
}
