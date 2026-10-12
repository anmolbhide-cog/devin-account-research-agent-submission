"use client";

/**
 * Navbar, ported from notion-kit (https://github.com/steeeee0223/notion-kit), packages/ui/src/navbar
 * (core/navbar.tsx and the title preset). MIT License; see LICENSE.notion-kit.
 *
 * The 44px bar over a Notion page: breadcrumbs of page icon and title on the left, small icon buttons on
 * the right. Crumbs before the last are hidden on phones.
 */
import type { ReactNode } from "react";
import Link from "next/link";
import { NotionPageIcon } from "./notion-page-icon";
import { cn } from "@/lib/utils";

export function Navbar({ className, ...props }: React.ComponentProps<"nav">) {
  return <nav className={cn("flex h-11 w-full items-center gap-x-2 bg-background px-3", className)} {...props} />;
}

export function NavbarItem({ hint, className, children, ...props }: React.ComponentProps<"button"> & { hint: string }) {
  return (
    <button
      type="button"
      aria-label={hint}
      title={hint}
      className={cn("inline-flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-sm px-2 text-[14px] text-foreground transition-colors hover:bg-notion-hover [&_svg]:size-4", className)}
      {...props}
    >
      {children}
    </button>
  );
}

export interface NavCrumb {
  label: string;
  href?: string;
  icon?: ReactNode;
}

export function NavbarBreadcrumbs({ crumbs }: { crumbs: NavCrumb[] }) {
  return (
    <ol aria-label="Breadcrumb" className="flex min-w-0 flex-1 items-center text-[14px] text-foreground">
      {crumbs.map((c, i) => {
        const last = i === crumbs.length - 1;
        const body = (
          <>
            {c.icon ? <NotionPageIcon icon={c.icon} /> : null}
            <span className="truncate">{c.label}</span>
          </>
        );
        const cls = "flex h-6 min-w-0 items-center gap-1.5 rounded-sm px-1.5 leading-tight";
        return (
          <li key={i} className={cn("flex min-w-0 items-center", !last && "max-sm:hidden", !last && "shrink-[2]")}>
            {c.href && !last ? (
              <Link href={c.href} prefetch={false} className={cn(cls, "hover:bg-notion-hover")}>
                {body}
              </Link>
            ) : (
              <span aria-current={last ? "page" : undefined} className={cls}>
                {body}
              </span>
            )}
            {!last ? <span aria-hidden className="mx-0.5 text-muted-foreground/60">/</span> : null}
          </li>
        );
      })}
    </ol>
  );
}
