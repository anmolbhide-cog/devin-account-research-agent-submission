"use client";

import { ExternalLink } from "lucide-react";
import type { Connector, Evidence, WarmPath } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import { cn } from "@/lib/utils";
import { Face } from "@/components/person-face";

type RouteLike = Pick<WarmPath, "type" | "evidence" | "reasons" | "similarity" | "connector" | "proxy_label" | "reciprocity">;

/** Where a piece of route evidence came from, in words a rep reads. */
function sourceWord(source: string): string {
  if (source.startsWith("rep_network")) return "Your LinkedIn connections";
  if (source.includes("social_post")) return "LinkedIn post";
  if (source.includes("person_enrich") || source.includes("person_search")) return "LinkedIn profile";
  return "Public profile data";
}

function linkWord(source: string): string {
  if (source.includes("social_post")) return "Open the post";
  return "Open the profile";
}

export { Face };

function EvidenceList({ evidence }: { evidence: Evidence[] }) {
  if (!evidence.length) return null;
  return (
    <ul className="max-h-56 divide-y overflow-y-auto border-t scrollbar-thin">
      {evidence.map((ev, i) => (
        <li key={i} className="space-y-1 px-3 py-2">
          <div className="text-[11px] font-medium text-muted-foreground">{sourceWord(ev.source)}</div>
          {ev.quote ? <p className="line-clamp-3 border-l-2 pl-2 text-[12px] italic text-muted-foreground">{ev.quote}</p> : null}
          <div className="flex flex-wrap items-center gap-x-3 text-[11px] text-muted-foreground">
            {ev.observed_at ? <span>{fmtDate(ev.observed_at)}</span> : null}
            {ev.url ? (
              <a href={ev.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-brand hover:underline">
                {linkWord(ev.source)} <ExternalLink className="size-3" />
              </a>
            ) : null}
          </div>
        </li>
      ))}
    </ul>
  );
}

const chipBase =
  "inline-flex max-w-full min-w-0 cursor-help items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11.5px] leading-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50";

const BASIS_WORD: Record<Connector["basis"], string> = {
  engaged_with_target: "engaged with their post",
  shared_engager: "engages with both of you",
  colleague_at_account: "works there too",
  shared_employer: "worked where they did",
  shared_school: "studied where they did",
};

/** "🤝 Mutual: <face> <name>" with the reasoning and evidence on hover. Always says it is inferred. */
export function MutualChip({ path, compact }: { path: RouteLike; compact?: boolean }) {
  const c = path.connector;
  if (path.type !== "mutual_connection" || !c) return null;
  return (
    <HoverCard openDelay={120} closeDelay={80}>
      <HoverCardTrigger asChild>
        <span tabIndex={0} className={cn(chipBase, "border-success/40 bg-success-soft text-success")} aria-label={`Likely mutual: ${c.name}. ${c.why}`}>
          <span aria-hidden>🤝</span>
          {compact ? null : <span className="shrink-0">Mutual:</span>}
          <Face name={c.name} src={c.photo_url} size={16} />
          <span className="truncate font-medium">{c.name}</span>
        </span>
      </HoverCardTrigger>
      <HoverCardContent align="start" className="w-[22rem] max-w-[calc(100vw-2rem)] p-0 text-[12px]">
        <div className="flex items-start gap-2.5 px-3 py-2.5">
          <Face name={c.name} src={c.photo_url} size={32} />
          <div className="min-w-0">
            <div className="flex items-center gap-1.5">
              {c.url ? (
                <a href={c.url} target="_blank" rel="noreferrer" className="truncate font-medium hover:underline">{c.name}</a>
              ) : (
                <span className="truncate font-medium">{c.name}</span>
              )}
              {c.in_rep_network ? <span className="flex-none rounded bg-muted px-1.5 text-[10.5px] text-muted-foreground">your connection</span> : null}
            </div>
            {c.headline ? <div className="line-clamp-2 text-[11.5px] text-muted-foreground">{c.headline}</div> : null}
          </div>
        </div>
        <div className="space-y-1.5 border-t px-3 py-2">
          <p className="text-foreground">
            <span className="font-medium">Why we think they know each other: </span>
            {c.why || BASIS_WORD[c.basis]}.
            {path.reciprocity ? " They replied to each other." : ""}
          </p>
          {path.proxy_label ? <p className="text-[11.5px] text-muted-foreground">{path.proxy_label}</p> : null}
          {c.post_url ? (
            <a href={c.post_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[11.5px] text-brand hover:underline">
              Open the post{c.at ? ` from ${fmtDate(c.at)}` : ""} <ExternalLink className="size-3" />
            </a>
          ) : null}
        </div>
        <EvidenceList evidence={path.evidence} />
      </HoverCardContent>
    </HoverCard>
  );
}

function lowerFirst(s: string): string {
  return s.replace(/^You both /, "");
}

/** "🧬 You both <strongest reason>" with every shared thing on hover. */
export function SimilarityChip({ path }: { path: RouteLike }) {
  const reasons = path.reasons ?? [];
  if (path.type !== "profile_similarity" || !reasons.length) return null;
  return (
    <HoverCard openDelay={120} closeDelay={80}>
      <HoverCardTrigger asChild>
        <span tabIndex={0} className={cn(chipBase, "border-brand/30 bg-brand-soft text-brand")} aria-label={`${reasons[0]}. ${reasons.length - 1} more in common.`}>
          <span aria-hidden>🧬</span>
          <span className="truncate">You both {lowerFirst(reasons[0])}</span>
          {reasons.length > 1 ? <span className="flex-none text-brand/70">+{reasons.length - 1}</span> : null}
        </span>
      </HoverCardTrigger>
      <HoverCardContent align="start" className="w-[22rem] max-w-[calc(100vw-2rem)] p-0 text-[12px]">
        <div className="px-3 py-2">
          <div className="mb-1 font-medium">What you have in common</div>
          <ul className="list-disc space-y-0.5 pl-4 text-foreground">
            {reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
          <p className="mt-1.5 text-[11.5px] text-muted-foreground">From both LinkedIn profiles. Shared background, not a sign you know each other.</p>
        </div>
        <EvidenceList evidence={path.evidence} />
      </HoverCardContent>
    </HoverCard>
  );
}

/** Both chips for one route, or nothing for other route kinds. */
export function RouteChips({ path, className }: { path: RouteLike; className?: string }) {
  if (path.type !== "mutual_connection" && path.type !== "profile_similarity") return null;
  return (
    <span className={cn("flex min-w-0 flex-wrap items-center gap-1", className)}>
      <MutualChip path={path} />
      <SimilarityChip path={path} />
    </span>
  );
}
