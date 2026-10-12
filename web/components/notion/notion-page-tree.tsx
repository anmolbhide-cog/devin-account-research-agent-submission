"use client";

/**
 * A Notion sidebar page list: emoji + title rows, 28px tall, soft hover and selected fills,
 * arrow-key navigation (role=tree). Ported from notion-kit (MIT, (c) 2023 Julius Marminge,
 * https://github.com/notion-kit) packages/ui/src/tree and sidebar/core/sidebar-menu-item.tsx,
 * flat lists only, restyled to Tailwind v4 and this app's tokens.
 */

import { useRef, type KeyboardEvent, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { NotionIconBlock } from "./notion-icon-block";

export interface NotionTreePage {
  id: string;
  title: string;
  icon?: string;
}

export function NotionSidebarItem({
  icon,
  label,
  hint,
  onClick,
  className,
}: {
  icon: ReactNode;
  label: ReactNode;
  hint?: ReactNode;
  onClick?: () => void;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "flex h-7 w-full items-center gap-2 rounded-[6px] px-2 text-left text-[14px] font-medium text-muted-foreground transition-colors hover:bg-foreground/[0.05] hover:text-foreground",
        className,
      )}
    >
      <span className="flex size-5 shrink-0 items-center justify-center" aria-hidden="true">
        {icon}
      </span>
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {hint ? <span className="shrink-0 text-[12px] font-normal text-muted-foreground/80">{hint}</span> : null}
    </button>
  );
}

export function NotionPageTree({
  pages,
  selected,
  onSelect,
  label,
  className,
}: {
  pages: NotionTreePage[];
  selected: string | null;
  onSelect: (id: string) => void;
  label: string;
  className?: string;
}) {
  const refs = useRef(new Map<string, HTMLButtonElement>());
  const onKey = (e: KeyboardEvent, i: number) => {
    const next = e.key === "ArrowDown" ? i + 1 : e.key === "ArrowUp" ? i - 1 : e.key === "Home" ? 0 : e.key === "End" ? pages.length - 1 : null;
    if (next === null) return;
    e.preventDefault();
    const p = pages[Math.max(0, Math.min(pages.length - 1, next))];
    refs.current.get(p.id)?.focus();
  };
  return (
    <div role="tree" aria-label={label} className={cn("space-y-px", className)}>
      {pages.map((p, i) => {
        const active = p.id === selected;
        return (
          <button
            key={p.id}
            ref={(el) => {
              if (el) refs.current.set(p.id, el);
              else refs.current.delete(p.id);
            }}
            type="button"
            role="treeitem"
            aria-selected={active}
            aria-current={active ? "page" : undefined}
            tabIndex={active || (!selected && i === 0) ? 0 : -1}
            onClick={() => onSelect(p.id)}
            onKeyDown={(e) => onKey(e, i)}
            className={cn(
              "flex h-7 w-full items-center gap-2 rounded-[6px] px-2 text-left text-[14px] transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring/60",
              active ? "bg-foreground/[0.08] font-medium text-foreground" : "text-muted-foreground hover:bg-foreground/[0.05] hover:text-foreground",
            )}
          >
            <NotionIconBlock emoji={p.icon} fallback={p.title} />
            <span className="min-w-0 flex-1 truncate">{p.title}</span>
          </button>
        );
      })}
    </div>
  );
}
