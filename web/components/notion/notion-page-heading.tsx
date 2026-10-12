/**
 * A Notion page head: large emoji icon, 40px bold title, one muted line under it.
 * Pattern from notion-kit (MIT, (c) 2023 Julius Marminge, https://github.com/notion-kit)
 * packages/ui/src/cover and icon-block (page header without a cover image), restyled to Tailwind v4.
 */

import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export function NotionPageHeading({
  icon,
  title,
  subtitle,
  className,
}: {
  icon?: string;
  title: ReactNode;
  subtitle?: ReactNode;
  className?: string;
}) {
  return (
    <header data-slot="notion-page-heading" className={cn("space-y-2", className)}>
      {icon ? (
        <div aria-hidden="true" className="select-none text-[56px] leading-none sm:text-[64px]">
          {icon}
        </div>
      ) : null}
      <h1 className="pt-2 text-[30px] font-bold leading-[1.2] tracking-[-0.01em] text-foreground sm:text-[40px]">{title}</h1>
      {subtitle ? <p className="text-[16px] leading-[1.5] text-muted-foreground">{subtitle}</p> : null}
    </header>
  );
}
