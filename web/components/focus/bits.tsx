"use client";

import { useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";
import type { WatchTier } from "@/lib/api";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

/* Small shared pieces for the three rep screens (Watchlist, Account plan, My network). */

const TIER: Record<WatchTier, { label: string; cls: string; hint: string }> = {
  hot: { label: "Hot", cls: "bg-tag-red text-tag-red-foreground", hint: "Strong signs they need to do more with less, right now" },
  warm: { label: "Warm", cls: "bg-tag-yellow text-tag-yellow-foreground", hint: "Clear pressure, less urgent" },
  watch: { label: "Watch", cls: "bg-tag-gray text-tag-gray-foreground", hint: "Worth keeping an eye on" },
};

export function TierBadge({ tier, className }: { tier: WatchTier; className?: string }) {
  const t = TIER[tier] ?? TIER.watch;
  return (
    <span title={t.hint} className={cn("inline-flex h-6 shrink-0 items-center rounded-full px-2.5 text-[12px] font-medium", t.cls, className)}>
      {t.label}
    </span>
  );
}

export function Pill({ children, className, title }: { children: ReactNode; className?: string; title?: string }) {
  return (
    <span title={title} className={cn("inline-flex h-6 shrink-0 items-center gap-1 rounded-full bg-muted px-2.5 text-[12px] font-medium text-muted-foreground", className)}>
      {children}
    </span>
  );
}

/** Copy plain text; falls back to a hidden textarea on http: origins and older browsers. True when it worked. */
export async function writeClipboard(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      return ok;
    } catch {
      return false;
    }
  }
}

/** Copy text, flip to a check for a moment, and confirm with a toast. */
export function CopyButton({ text, label = "Copy", className, primary }: { text: string; label?: string; className?: string; primary?: boolean }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    const ok = await writeClipboard(text);
    if (ok) {
      setDone(true);
      toast("Copied. Paste it into your email or LinkedIn.");
      setTimeout(() => setDone(false), 1600);
    } else toast("Could not copy; select the text instead.", { tone: "warning" });
  };
  return (
    <button
      type="button"
      onClick={copy}
      className={cn(
        "inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg px-3.5 text-[14px] font-medium transition-colors focus-visible:outline-2 focus-visible:outline-ring",
        primary ? "bg-primary text-primary-foreground hover:bg-primary/85" : "border border-border bg-background text-foreground hover:bg-muted",
        className,
      )}
    >
      {done ? <Check className="size-4" /> : <Copy className="size-4" />}
      {done ? "Copied" : label}
    </button>
  );
}

/** One big obvious button (link or action) used as the single primary action of a card. */
export const primaryBtn =
  "inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-primary px-4 text-[14px] font-medium text-primary-foreground transition-colors hover:bg-primary/85 focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-60";
export const secondaryBtn =
  "inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-border bg-background px-4 text-[14px] font-medium text-foreground transition-colors hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-60";

/** "+4.8%" / "-12.1%" with a calm colour: red for shrinking, green for growing. */
export function Change({ pct, className }: { pct: number | null | undefined; className?: string }) {
  if (pct === null || pct === undefined || Number.isNaN(pct)) return <span className={cn("text-muted-foreground", className)}>n/a</span>;
  const down = pct < 0;
  return (
    <span className={cn("num font-medium", down ? "text-danger" : pct > 0 ? "text-success" : "text-muted-foreground", className)}>
      {pct > 0 ? "+" : down ? "−" : ""}
      {Math.abs(pct).toFixed(1)}%
    </span>
  );
}

export function compactNum(n: number | null | undefined): string {
  if (n === null || n === undefined) return "n/a";
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  if (n >= 10_000) return `${Math.round(n / 1000)}k`;
  if (n >= 1000) return `${(n / 1000).toFixed(1).replace(/\.0$/, "")}k`;
  return String(n);
}

export function shortDate(iso: string | null | undefined, withYear = false): string {
  if (!iso) return "";
  const d = new Date(iso.length <= 10 ? `${iso}T12:00:00Z` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", ...(withYear ? { year: "numeric" } : {}), timeZone: "UTC" });
}

export function hostName(url: string | null | undefined): string {
  try {
    return new URL(url ?? "").hostname.replace(/^www\./, "").replace(/^(in|uk)\./, "");
  } catch {
    return "";
  }
}

/** LinkedIn mark (lucide dropped brand icons). */
export function LinkedinIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" className={cn("size-4", className)}>
      <path d="M20.45 20.45h-3.56v-5.57c0-1.33-.02-3.04-1.85-3.04-1.86 0-2.14 1.45-2.14 2.94v5.67H9.35V9h3.41v1.56h.05c.48-.9 1.64-1.85 3.37-1.85 3.6 0 4.27 2.37 4.27 5.46v6.28zM5.34 7.43a2.06 2.06 0 1 1 0-4.13 2.06 2.06 0 0 1 0 4.13zM7.12 20.45H3.56V9h3.56v11.45zM22.22 0H1.77C.79 0 0 .77 0 1.73v20.54C0 23.23.79 24 1.77 24h20.45c.98 0 1.78-.77 1.78-1.73V1.73C24 .77 23.2 0 22.22 0z" />
    </svg>
  );
}

/** One heading style for the sections of the rep screens (plan, outreach, network): 22px title, optional subtitle,
 *  optional right-hand slot (a count, a link). Keeps the merged sections of the plan page on one scale. */
export function SectionHeading({ id, title, subtitle, aside, className }: { id?: string; title: ReactNode; subtitle?: ReactNode; aside?: ReactNode; className?: string }) {
  return (
    <div className={cn("flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1", className)}>
      <div className="min-w-0">
        <h2 id={id} className="text-[22px] font-semibold tracking-tight">
          {title}
        </h2>
        {subtitle ? <p className="text-[14px] text-muted-foreground">{subtitle}</p> : null}
      </div>
      {aside ? <div className="shrink-0 text-[13px] text-muted-foreground">{aside}</div> : null}
    </div>
  );
}

/** Shown on pages that read the sample files shipped before the live endpoints. */
export function SampleNote({ children }: { children: ReactNode }) {
  return <p className="rounded-lg bg-tag-yellow/60 px-3 py-2 text-[13px] text-tag-yellow-foreground">{children}</p>;
}
