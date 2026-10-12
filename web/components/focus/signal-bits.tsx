"use client";

import { ExternalLink } from "lucide-react";
import { signalInfo, STRENGTH_COLOR, STRENGTH_HELP, type Strength } from "@/components/hierarchy/model";
import { NotionTag } from "@/components/notion/notion-tag";
import { Face } from "@/components/person-face";
import type { ScreenerSignal } from "@/lib/screener";
import { cn } from "@/lib/utils";
import { hostName, shortDate } from "./bits";

/* Plain-language pieces shared by Find companies and Tracking. Copy follows "What predicts a deal". */

export const signalEmoji = (key: string) => signalInfo(key).emoji;

/** Scraped quotes arrive mid-sentence with list items run together ("workflowsMentor"): space them out and mark the cuts. */
export function cleanQuote(q: string | null | undefined): string {
  let s = (q ?? "").replace(/([a-z)])([A-Z][a-z])/g, "$1. $2").replace(/\s+/g, " ").trim();
  if (!s) return "";
  if (/^[a-z]/.test(s)) s = `…${s}`;
  if (!/[.!?"”)]$/.test(s)) s = `${s}…`;
  return s;
}

/** "1.5x more often at customers" */
export function liftWords(s: Pick<ScreenerSignal, "lift">): string | null {
  return s.lift ? `${s.lift.toFixed(1).replace(/\.0$/, "")}x more often at customers` : null;
}

/** "seen at 9 of 14 customers vs 6 of 14 lookalikes" */
export function seenWords(s: Pick<ScreenerSignal, "customers_seen" | "customers_total" | "lookalikes_seen">): string | null {
  if (s.customers_seen === null || s.customers_total === null) return null;
  return `seen at ${s.customers_seen} of ${s.customers_total} customers vs ${s.lookalikes_seen ?? 0} of ${s.customers_total} lookalikes`;
}

/** "Shows up about 4 months before they buy" */
export function leadWords(days: number | null | undefined): string | null {
  if (!days) return null;
  const m = Math.max(1, Math.round(days / 30));
  return `Shows up about ${m} month${m === 1 ? "" : "s"} before they buy`;
}

export function StrengthTag({ strength }: { strength: string }) {
  const s = (["Strong", "Weak", "Hypothesis"].includes(strength) ? strength : "Weak") as Strength;
  const help = s === "Hypothesis" ? "Seen at too few companies to be sure yet." : STRENGTH_HELP[s];
  return (
    <NotionTag color={STRENGTH_COLOR[s]} title={help}>
      {s}
    </NotionTag>
  );
}

/** One signal as a small chip: emoji, label and an optional count. */
export function SignalChip({ signal, label, count, className }: { signal: string; label: string; count?: number; className?: string }) {
  return (
    <span className={cn("inline-flex h-6 max-w-full items-center gap-1 rounded-full border border-border bg-background px-2 text-[12px] font-medium text-foreground", className)}>
      <span aria-hidden>{signalEmoji(signal)}</span>
      <span className="truncate">{label}</span>
      {count && count > 1 ? <span className="num text-muted-foreground">· {count}</span> : null}
    </span>
  );
}

export function SourceLink({ url, date, className }: { url: string | null | undefined; date: string | null | undefined; className?: string }) {
  return (
    <span className={cn("text-[12px] text-muted-foreground", className)}>
      {date ? shortDate(date, true) : null}
      {date && url ? " · " : null}
      {url ? (
        <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 underline decoration-border hover:text-foreground hover:decoration-current">
          {hostName(url) || "source"}
          <ExternalLink className="size-3" aria-hidden />
        </a>
      ) : null}
    </span>
  );
}

/** A person named in a hit or update: face (or initials), name, title, start month. */
export function PersonLine({ name, title, photo, linkedin, started }: { name: string; title: string | null; photo?: string | null; linkedin?: string | null; started?: string | null }) {
  return (
    <div className="flex min-w-0 items-center gap-2.5">
      <Face name={name} src={photo ?? undefined} size={32} />
      <div className="min-w-0 text-[13px] leading-tight">
        <p className="truncate font-medium">
          {linkedin ? (
            <a href={linkedin} target="_blank" rel="noreferrer" className="hover:underline">
              {name}
            </a>
          ) : (
            name
          )}
        </p>
        <p className="truncate text-muted-foreground">
          {title}
          {started ? ` · started ${shortDate(started.length === 7 ? `${started}-01` : started, true).replace(/ \d+,/, "")}` : ""}
        </p>
      </div>
    </div>
  );
}
