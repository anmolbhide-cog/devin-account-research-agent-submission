import type { ReactNode } from "react";
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/cnippet-empty";
import { cn } from "@/lib/utils";

/** Thin wrapper over the 21st composable Empty, drawn as a quiet Notion gray block. */
export function EmptyState({
  title,
  description,
  action,
  className,
  compact,
}: {
  title: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
  className?: string;
  compact?: boolean;
}) {
  return (
    <Empty className={cn("rounded-md border-0 bg-muted", compact ? "gap-2 px-4 py-6 md:py-6" : "gap-3 px-6 py-10 md:py-12", className)}>
      <EmptyHeader className="max-w-md">
        <EmptyTitle className="text-[14px] font-medium leading-5">{title}</EmptyTitle>
        {description ? <EmptyDescription className="text-[13px] leading-5 text-muted-foreground">{description}</EmptyDescription> : null}
      </EmptyHeader>
      {action ? <EmptyContent className="gap-2">{action}</EmptyContent> : null}
    </Empty>
  );
}

export function ErrorBanner({ error, hint }: { error: { status: number; message: string } | null; hint?: ReactNode }) {
  if (!error) return null;
  return (
    <div role="alert" className="rounded-[4px] bg-danger-soft px-3 py-2.5 text-[13px] text-danger">
      <span className="font-medium">{error.status ? `HTTP ${error.status}: ` : ""}</span>
      {error.message}
      {hint ? <div className="mt-1 text-danger/80">{hint}</div> : null}
    </div>
  );
}

export function Loading({ rows = 3, className }: { rows?: number; className?: string }) {
  return (
    <div className={cn("space-y-2", className)} aria-busy="true" aria-live="polite">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="h-8 animate-pulse rounded-md bg-muted" style={{ width: `${100 - (i % 3) * 12}%` }} />
      ))}
    </div>
  );
}
