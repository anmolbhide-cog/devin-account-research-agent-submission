import { cn } from "@/lib/utils";

/** Thin horizontal bar for a 0..1 score; neutral track, one fill color. */
export function ScoreBar({
  value,
  className,
  width = 48,
  label,
  tone = "brand",
  showValue = true,
}: {
  value: number;
  className?: string;
  width?: number;
  label?: string;
  tone?: "brand" | "muted" | "success";
  showValue?: boolean;
}) {
  const v = Math.max(0, Math.min(1, value || 0));
  const fill = tone === "brand" ? "bg-brand" : tone === "success" ? "bg-success" : "bg-foreground/50";
  return (
    <span className={cn("inline-flex items-center gap-1.5", className)} title={label ?? v.toFixed(2)} aria-label={label ?? `score ${v.toFixed(2)}`}>
      <span className="h-1 overflow-hidden rounded-full bg-border-strong/50" style={{ width }} aria-hidden>
        <span className={cn("block h-full rounded-full", fill)} style={{ width: `${Math.round(v * 100)}%` }} />
      </span>
      {showValue ? <span className="num text-[11px] text-muted-foreground">{v.toFixed(2)}</span> : null}
    </span>
  );
}

/** Five-segment strength meter for signals (1-5). Filled segments in foreground, 4-5 in accent. */
export function StrengthMeter({ n, className, showValue }: { n: number; className?: string; showValue?: boolean }) {
  const v = Math.max(0, Math.min(5, Math.round(n)));
  return (
    <span className={cn("inline-flex items-center gap-1.5", className)} aria-label={`strength ${v} of 5`} title={`strength ${v}/5`}>
      <span className="inline-flex items-center gap-[3px]" aria-hidden>
        {[1, 2, 3, 4, 5].map((i) => (
          <span key={i} className={cn("h-[9px] w-[5px] rounded-[1.5px]", i <= v ? (v >= 4 ? "bg-brand" : "bg-foreground/80") : "bg-border-strong/50")} />
        ))}
      </span>
      {showValue ? <span className="num text-[11px] text-muted-foreground">{v}/5</span> : null}
    </span>
  );
}
