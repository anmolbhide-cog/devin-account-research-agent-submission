"use client";

import { useState } from "react";
import { BellPlus, BellRing, Loader2 } from "lucide-react";
import { useTracker } from "@/lib/use-tracker";
import { cn } from "@/lib/utils";

/** Track / Tracking toggle for any company. Secondary weight, so it never competes with a card's main action. */
export function TrackButton({ domain, name, size = "md", className }: { domain: string; name?: string | null; size?: "sm" | "md"; className?: string }) {
  const { isTracked, toggle, loading } = useTracker();
  const [busy, setBusy] = useState(false);
  const on = isTracked(domain);
  const click = async () => {
    setBusy(true);
    try {
      await toggle(domain, name);
    } finally {
      setBusy(false);
    }
  };
  const Icon = busy ? Loader2 : on ? BellRing : BellPlus;
  return (
    <button
      type="button"
      onClick={click}
      disabled={busy || loading}
      aria-pressed={on}
      title={on ? `Stop tracking ${name ?? domain}` : `Get updates on ${name ?? domain} when a deal signal shows up`}
      className={cn(
        "inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg border font-medium transition-colors focus-visible:outline-2 focus-visible:outline-ring disabled:opacity-60",
        size === "sm" ? "h-8 px-2.5 text-[13px]" : "h-10 px-3.5 text-[14px]",
        on ? "border-transparent bg-success-soft text-success hover:bg-success-soft/70" : "border-border bg-background text-foreground hover:bg-muted",
        className,
      )}
    >
      <Icon className={cn("size-4", busy && "animate-spin")} aria-hidden />
      {on ? "Tracking" : "Track"}
    </button>
  );
}
