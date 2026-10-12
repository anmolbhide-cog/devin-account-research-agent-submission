"use client";

/**
 * Sidebar, ported from notion-kit (https://github.com/steeeee0223/notion-kit), packages/ui/src/sidebar
 * (sidebar.tsx, sidebar-layout.tsx, sidebar-menu-item.tsx, sidebar-provider.tsx, constants.ts).
 * MIT License; see LICENSE.notion-kit.
 *
 * Kept from notion-kit: the 248px column on the sidebar fill, offcanvas collapse on desktop with the
 * Cmd/Ctrl+\ shortcut, 27px menu items in the sidebar ink with default/5 hover and default/10 selected,
 * 12px group labels. Changed: on phones the sidebar drops down from the top bar as a drawer instead of a
 * side sheet. Dropped: drag-to-resize, cookies, the workspace store.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { cn } from "@/lib/utils";

export const SIDEBAR_WIDTH = 248;
const STORAGE_KEY = "cog:sidebar";
const PHONE = "(max-width: 767px)";

interface SidebarState {
  /** Desktop column expanded. */
  open: boolean;
  setOpen: (open: boolean) => void;
  /** Phone drawer open. */
  openMobile: boolean;
  setOpenMobile: (open: boolean) => void;
  /** Opens the drawer on phones, collapses or expands the column on desktop. */
  toggle: () => void;
}

const SidebarContext = createContext<SidebarState | null>(null);

export function useSidebar(): SidebarState {
  const ctx = useContext(SidebarContext);
  if (!ctx) throw new Error("useSidebar must be used inside <SidebarProvider>");
  return ctx;
}

export function isPhone(): boolean {
  return typeof window !== "undefined" && window.matchMedia(PHONE).matches;
}

export function SidebarProvider({ children }: { children: ReactNode }) {
  const [open, setOpenState] = useState(true);
  const [openMobile, setOpenMobile] = useState(false);

  useEffect(() => {
    try {
      if (window.localStorage.getItem(STORAGE_KEY) === "collapsed") setOpenState(false);
    } catch {
      /* storage blocked: start expanded */
    }
  }, []);

  const setOpen = useCallback((next: boolean) => {
    setOpenState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next ? "expanded" : "collapsed");
    } catch {
      /* ignore */
    }
  }, []);

  const toggle = useCallback(() => {
    if (isPhone()) setOpenMobile((o) => !o);
    else setOpen(!open);
  }, [open, setOpen]);

  // Notion's shortcut: Cmd/Ctrl + backslash.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "\\") {
        e.preventDefault();
        toggle();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggle]);

  const value = useMemo(() => ({ open, setOpen, openMobile, setOpenMobile, toggle }), [open, setOpen, openMobile, toggle]);
  return <SidebarContext.Provider value={value}>{children}</SidebarContext.Provider>;
}

/** Desktop: a sticky full-height column that slides off to the left when collapsed. */
export function Sidebar({ children, label = "Sidebar" }: { children: ReactNode; label?: string }) {
  const { open } = useSidebar();
  return (
    <div
      data-state={open ? "expanded" : "collapsed"}
      className="relative hidden shrink-0 transition-[width] duration-200 ease-linear md:block"
      style={{ width: open ? SIDEBAR_WIDTH : 0 }}
    >
      <aside
        aria-label={label}
        aria-hidden={!open || undefined}
        inert={!open || undefined}
        className="fixed inset-y-0 z-20 flex h-svh flex-col bg-sidebar text-sidebar-foreground shadow-[inset_-1px_0_0_var(--sidebar-border)] transition-[left] duration-200 ease-linear"
        style={{ width: SIDEBAR_WIDTH, left: open ? 0 : -SIDEBAR_WIDTH }}
      >
        {children}
      </aside>
    </div>
  );
}

/**
 * Phones: the same sidebar drops down under the top bar as a drawer over a dimmed page.
 * Escape, a tap outside or a navigation closes it; focus moves into it on open and back to the opener on close.
 */
export function SidebarDrawer({ children, label = "Sidebar", top = 44 }: { children: ReactNode; label?: string; top?: number }) {
  const { openMobile, setOpenMobile } = useSidebar();
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!openMobile) return;
    const opener = document.activeElement as HTMLElement | null;
    const first = panel.current?.querySelector<HTMLElement>("a,button");
    first?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpenMobile(false);
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = prev;
      opener?.focus?.();
    };
  }, [openMobile, setOpenMobile]);
  // Close if the window grows past the phone breakpoint.
  useEffect(() => {
    const mq = window.matchMedia(PHONE);
    const on = () => !mq.matches && setOpenMobile(false);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [setOpenMobile]);
  return (
    <div className={cn("md:hidden", !openMobile && "pointer-events-none")} aria-hidden={!openMobile || undefined} inert={!openMobile || undefined}>
      <div
        className={cn("fixed inset-x-0 bottom-0 z-30 bg-black/25 transition-opacity duration-200", openMobile ? "opacity-100" : "opacity-0")}
        style={{ top }}
        onClick={() => setOpenMobile(false)}
      />
      <div
        ref={panel}
        id="sidebar-drawer"
        role="dialog"
        aria-modal="true"
        aria-label={label}
        className={cn(
          "fixed inset-x-0 z-40 flex max-h-[calc(100dvh-60px)] flex-col overflow-hidden border-b border-sidebar-border bg-sidebar text-sidebar-foreground shadow-notion transition-[transform,opacity] duration-200 ease-out",
          openMobile ? "translate-y-0 opacity-100" : "-translate-y-3 opacity-0",
        )}
        style={{ top }}
      >
        {children}
      </div>
    </div>
  );
}

export function SidebarHeader({ className, ...props }: React.ComponentProps<"div">) {
  return <div data-slot="sidebar-header" className={cn("flex flex-col gap-px p-1 pt-2", className)} {...props} />;
}

export function SidebarContent({ className, ...props }: React.ComponentProps<"div">) {
  return <div data-slot="sidebar-content" className={cn("scrollbar-thin mt-3 flex min-h-0 w-full flex-1 flex-col gap-y-4 overflow-y-auto px-1 pb-2", className)} {...props} />;
}

export function SidebarFooter({ className, ...props }: React.ComponentProps<"div">) {
  return <div data-slot="sidebar-footer" className={cn("flex flex-col gap-px border-t border-sidebar-border p-1 py-1.5", className)} {...props} />;
}

/** A labelled group: Notion's 12px medium label over a column of items. */
export function SidebarGroup({ label, action, children, className }: { label?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div data-slot="sidebar-group" role="group" className={cn("flex flex-col gap-px", className)}>
      {label ? (
        <div className="mx-1 flex h-[30px] items-center justify-between rounded-md px-2 text-[12px] font-medium text-muted-foreground">
          <span className="truncate">{label}</span>
          {action}
        </div>
      ) : null}
      {children}
    </div>
  );
}

/** Classes for a sidebar row; exported so the tree and other rows share one look. */
export const SIDEBAR_ROW =
  "mx-1 flex min-h-[27px] w-[calc(100%-8px)] cursor-pointer select-none items-center gap-2 rounded-md px-2 text-left text-[14px] leading-tight font-medium text-sidebar-foreground transition-colors duration-100 hover:bg-notion-hover aria-[current=page]:bg-notion-selected aria-[current=page]:text-foreground focus-visible:outline-2 focus-visible:outline-ring max-md:min-h-[36px]";

interface MenuItemProps {
  label: ReactNode;
  icon?: ReactNode;
  /** Right-hand slot: a shortcut, a count, a pill. */
  trailing?: ReactNode;
  href?: string;
  external?: boolean;
  selected?: boolean;
  onClick?: () => void;
  title?: string;
  className?: string;
}

export function SidebarMenuItem({ label, icon, trailing, href, external, selected, onClick, title, className }: MenuItemProps) {
  const body = (
    <>
      {icon ? <span className="flex size-5 shrink-0 items-center justify-center text-notion-icon [&_svg]:size-[18px]">{icon}</span> : null}
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {trailing ? <span className="ml-auto flex shrink-0 items-center text-[12px] font-normal text-muted-foreground">{trailing}</span> : null}
    </>
  );
  const cls = cn(SIDEBAR_ROW, className);
  if (href && external) {
    return (
      <a href={href} target="_blank" rel="noreferrer" title={title} className={cls} onClick={onClick}>
        {body}
      </a>
    );
  }
  if (href) {
    return (
      <Link href={href} prefetch={false} title={title} aria-current={selected ? "page" : undefined} className={cls} onClick={onClick}>
        {body}
      </Link>
    );
  }
  return (
    <button type="button" title={title} className={cls} onClick={onClick}>
      {body}
    </button>
  );
}
