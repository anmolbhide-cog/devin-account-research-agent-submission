"use client";

import type { ReactNode } from "react";
import { usePathname } from "next/navigation";
import { NotionPageIcon } from "@/components/notion/notion-page-icon";
import { useCurrentRep } from "@/lib/current-rep";
import { navItemFor, SUBPAGE_EMOJI } from "@/lib/nav";
import { cn } from "@/lib/utils";

export interface Crumb {
  label: string;
  href?: string;
}

/** The page's Notion icon: its top-level page's emoji, or the sub-page emoji for runs. */
function usePageEmoji(): string | undefined {
  const pathname = usePathname() ?? "/";
  const { id } = useCurrentRep();
  if (pathname.startsWith("/runs/")) return SUBPAGE_EMOJI.run;
  return navItemFor(pathname, id)?.emoji;
}

/**
 * Notion page head: the page icon (an emoji by default, or what `icon` passes, such as a company logo), a 40px
 * bold title, one muted line under it, actions to the right. Breadcrumbs live in the top bar, so `crumbs` is
 * accepted for callers but not drawn.
 */
export function PageHeader({
  title,
  description,
  icon,
  actions,
  className,
  meta,
}: {
  title: ReactNode;
  description?: ReactNode;
  /** Page icon; defaults to the page's emoji. Pass null for none. */
  icon?: ReactNode;
  crumbs?: Crumb[];
  actions?: ReactNode;
  meta?: ReactNode;
  className?: string;
}) {
  const emoji = usePageEmoji();
  const pageIcon = icon === undefined ? emoji : icon;
  return (
    <header data-slot="page-header" className={cn("flex flex-col pb-1", className)}>
      {pageIcon ? (
        typeof pageIcon === "string" ? (
          <NotionPageIcon icon={pageIcon} size="lg" className="mb-3 -ml-1 max-sm:size-12 max-sm:text-[40px] max-sm:leading-[48px]" />
        ) : (
          <div className="mb-3">{pageIcon}</div>
        )
      ) : null}
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-[min(100%,28rem)] flex-1">
          <h1 className="break-words text-[30px] font-bold leading-tight tracking-[-0.01em] sm:text-[40px]">{title}</h1>
          {description ? <div className="mt-2 max-w-[72ch] text-[15px] leading-6 text-muted-foreground">{description}</div> : null}
          {meta ? <div className="mt-3 flex flex-wrap items-center gap-2">{meta}</div> : null}
        </div>
        {actions ? <div className="flex shrink-0 flex-wrap items-center gap-1">{actions}</div> : null}
      </div>
    </header>
  );
}

/** A Notion heading block with an optional muted line and actions. `size="sm"` for headings inside panels. */
export function Section({
  title,
  description,
  children,
  actions,
  className,
  id,
  size = "md",
}: {
  title: ReactNode;
  description?: ReactNode;
  children: ReactNode;
  actions?: ReactNode;
  className?: string;
  id?: string;
  size?: "sm" | "md";
}) {
  return (
    <section id={id} className={cn("space-y-3", className)}>
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div className="min-w-0">
          <h2 className={cn("font-semibold", size === "sm" ? "text-[15px] leading-5" : "text-[20px] leading-[1.3]")}>{title}</h2>
          {description ? <p className="mt-0.5 text-[14px] leading-5 text-muted-foreground">{description}</p> : null}
        </div>
        {actions ? <div className="flex items-center gap-1">{actions}</div> : null}
      </div>
      {children}
    </section>
  );
}

/** Notion's small group label: 12px medium in the secondary ink. */
export function Eyebrow({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("eyebrow", className)}>{children}</div>;
}

/** The one sentence of guidance that opens a section of the account page. */
export function Guidance({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cn("text-[14px] leading-6 text-muted-foreground", className)}>{children}</p>;
}

/** A Notion property-style counter: the number in the page ink over a 12px muted label, on a hairline block. */
export function Counter({ label, value, tone, className }: { label: string; value: ReactNode; tone?: "red" | "green"; className?: string }) {
  return (
    <div className={cn("min-w-[92px] rounded-md border border-border px-3 py-2", className)}>
      <div className={cn("num text-[20px] font-semibold leading-none", tone === "red" ? "text-danger" : tone === "green" ? "text-success" : "text-foreground")}>{value}</div>
      <div className="mt-1 text-[12px] text-muted-foreground">{label}</div>
    </div>
  );
}
