"use client";

/**
 * A Notion toggle block: a disclosure triangle and a title; the body shows when open.
 * Pattern from notion-kit (MIT, (c) 2023 Julius Marminge, https://github.com/notion-kit)
 * packages/ui/src/tree (expand indicator), restyled to Tailwind v4. Controlled or uncontrolled.
 */

import { useId, useState, type ReactNode } from "react";
import { cn } from "@/lib/utils";

export function NotionToggleBlock({
  title,
  children,
  defaultOpen = false,
  open: openProp,
  onOpenChange,
  className,
  titleClassName,
  id,
}: {
  title: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  className?: string;
  titleClassName?: string;
  id?: string;
}) {
  const [inner, setInner] = useState(defaultOpen);
  const open = openProp ?? inner;
  const bodyId = useId();
  const set = (v: boolean) => {
    if (openProp === undefined) setInner(v);
    onOpenChange?.(v);
  };
  return (
    <div data-slot="notion-toggle" data-state={open ? "open" : "closed"} className={className} id={id}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={bodyId}
        onClick={() => set(!open)}
        className={cn(
          "group -ml-1 flex w-full items-center gap-1 rounded-[4px] py-0.5 pl-0 pr-1 text-left transition-colors hover:bg-foreground/[0.04]",
          titleClassName,
        )}
      >
        <span className="flex size-6 shrink-0 items-center justify-center rounded-[4px] text-muted-foreground group-hover:bg-foreground/[0.06]" aria-hidden="true">
          <svg viewBox="0 0 100 100" className={cn("size-2.5 fill-current transition-transform duration-150", open ? "rotate-180" : "rotate-90")}>
            <polygon points="5.9,88.2 50,11.8 94.1,88.2" />
          </svg>
        </span>
        <span className="min-w-0 flex-1">{title}</span>
      </button>
      <div id={bodyId} hidden={!open} className="pl-6">
        {open ? children : null}
      </div>
    </div>
  );
}
