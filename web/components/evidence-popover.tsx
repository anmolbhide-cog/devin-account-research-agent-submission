"use client";

import type { ReactNode } from "react";
import { ExternalLink } from "lucide-react";
import type { Evidence } from "@/lib/api";
import { fmtDate, hostOf } from "@/lib/format";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import { TierBadge } from "./badges";

export function EvidencePopover({
  evidence,
  confidence,
  extra,
  children,
}: {
  evidence: Evidence[];
  confidence: number | null;
  extra?: { label: string; value: string | null | undefined }[];
  children: ReactNode;
}) {
  return (
    <HoverCard openDelay={120} closeDelay={80}>
      <HoverCardTrigger asChild>
        <span className="inline-flex">{children}</span>
      </HoverCardTrigger>
      <HoverCardContent align="start" className="w-[22rem] max-w-[calc(100vw-2rem)] p-0 text-[12px]">
        <div className="flex items-center justify-between border-b px-3 py-2">
          <span className="font-medium">Where this comes from</span>
          <span className="num text-muted-foreground">
            {confidence === null ? "no score" : `${confidence >= 0.8 ? "verified" : confidence >= 0.6 ? "likely" : "unsure"} · ${confidence.toFixed(2)}`}
            {evidence.length ? ` · ${evidence.length} source${evidence.length === 1 ? "" : "s"}` : ""}
          </span>
        </div>
        {extra && extra.some((e) => e.value) ? (
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 border-b px-3 py-2 text-muted-foreground">
            {extra
              .filter((e) => e.value)
              .map((e) => (
                <div key={e.label} className="contents">
                  <dt className="text-[11px]">{e.label}</dt>
                  <dd className="text-foreground">{e.value}</dd>
                </div>
              ))}
          </dl>
        ) : null}
        <ul className="max-h-72 divide-y overflow-y-auto scrollbar-thin">
          {evidence.length === 0 ? (
            <li className="px-3 py-2 text-muted-foreground">No source attached.</li>
          ) : (
            evidence.map((ev, i) => <EvidenceRow key={i} ev={ev} />)
          )}
        </ul>
      </HoverCardContent>
    </HoverCard>
  );
}

export function EvidenceRow({ ev }: { ev: Evidence }) {
  return (
    <li className="space-y-1 px-3 py-2">
      <div className="flex items-center gap-2">
        <TierBadge tier={ev.tier} />
        <span className="truncate font-medium">{ev.source}</span>
      </div>
      {ev.quote ? <p className="line-clamp-4 border-l-2 pl-2 text-muted-foreground italic">{ev.quote}</p> : null}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-muted-foreground">
        {ev.observed_at ? <span>published {fmtDate(ev.observed_at)}</span> : <span>published n/a</span>}
        <span>retrieved {fmtDate(ev.retrieved_at)}</span>
        {ev.extractor ? <span className="truncate">via {ev.extractor}</span> : null}
        {ev.url ? (
          <a
            href={ev.url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-brand hover:underline"
          >
            {hostOf(ev.url)}
            <ExternalLink className="size-3" />
          </a>
        ) : null}
      </div>
    </li>
  );
}
