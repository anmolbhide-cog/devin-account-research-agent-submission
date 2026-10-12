"use client";

import type { Evidence } from "@/lib/api";
import { cn } from "@/lib/utils";
import { EvidencePopover } from "./evidence-popover";

export type Band = "solid" | "outlined" | "muted";

export function bandOf(c: number | null | undefined): Band {
  if (c === null || c === undefined) return "muted";
  if (c >= 0.8) return "solid";
  if (c >= 0.6) return "outlined";
  return "muted";
}

/** The rep-facing word for a confidence band. */
export const BAND_WORD: Record<Band, string> = { solid: "verified", outlined: "likely", muted: "unsure" };

const BAND_DOT: Record<Band, string> = {
  solid: "bg-success",
  outlined: "bg-purple",
  muted: "bg-border-strong",
};

export interface ConfidenceChipProps {
  confidence: number | null | undefined;
  evidence?: Evidence[];
  /** Optional prefix, e.g. "resolved". */
  label?: string;
  className?: string;
  size?: "sm" | "md";
  /** Extra lines to show in the popover (e.g. rationale, agreement). */
  extra?: { label: string; value: string | null | undefined }[];
}

/**
 * How sure we are, in a word: a small dot plus "verified" (>= .80), "likely" (.60-.79) or "unsure" (< .60).
 * Hover or focus opens the evidence popover (source, date, link, the exact score).
 */
export function ConfidenceChip({ confidence, evidence, label, className, size = "sm", extra }: ConfidenceChipProps) {
  const band = bandOf(confidence);
  const word = confidence === null || confidence === undefined ? "no score" : BAND_WORD[band];
  const interactive = (evidence && evidence.length > 0) || (extra && extra.some((e) => e.value));
  const chip = (
    <span
      data-band={band}
      tabIndex={interactive ? 0 : undefined}
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded leading-none text-muted-foreground",
        size === "sm" ? "text-[12px]" : "text-[12.5px]",
        interactive && "cursor-help underline decoration-dotted decoration-border-strong underline-offset-[3px] hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
        className,
      )}
      aria-label={`${label ? `${label}, ` : ""}${word}${confidence != null ? ` (${confidence.toFixed(2)})` : ""}${interactive ? ", sources on hover" : ""}`}
    >
      <span aria-hidden className={cn("size-1.5 shrink-0 rounded-full", BAND_DOT[band])} />
      {label ? <span>{label}</span> : null}
      {word}
    </span>
  );
  if (!interactive) return chip;
  return (
    <EvidencePopover evidence={evidence ?? []} confidence={confidence ?? null} extra={extra}>
      {chip}
    </EvidencePopover>
  );
}
