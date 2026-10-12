/**
 * IconBlock, ported from notion-kit (https://github.com/steeeee0223/notion-kit), packages/ui/src/icon-block.
 * MIT License; see LICENSE.notion-kit.
 *
 * A page icon: an emoji, any element (a lucide icon, a company logo), or a letter on a soft tile when the
 * string is not an emoji. Sizes follow notion-kit: sm 20px for sidebar rows and breadcrumbs, md 36px,
 * lg 64px and xl 78px for a page head.
 */
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

const SIZE = {
  sm: "size-5 rounded-sm text-[15px] leading-5",
  md: "size-9 rounded-md text-[28px] leading-9",
  lg: "size-16 rounded-md text-[52px] leading-[64px]",
  xl: "size-[78px] rounded-lg text-[64px] leading-[78px]",
} as const;

export type NotionPageIconSize = keyof typeof SIZE;

function isEmoji(s: string): boolean {
  return /\p{Extended_Pictographic}/u.test(s);
}

export function NotionPageIcon({ icon, size = "sm", className, label }: { icon: ReactNode; size?: NotionPageIconSize; className?: string; label?: string }) {
  if (typeof icon === "string") {
    if (isEmoji(icon)) {
      return (
        <span
          role={label ? "img" : undefined}
          aria-label={label}
          aria-hidden={label ? undefined : true}
          className={cn("inline-flex shrink-0 select-none items-center justify-center text-center", SIZE[size], className)}
        >
          {icon}
        </span>
      );
    }
    return (
      <span aria-hidden className={cn("inline-flex shrink-0 select-none items-center justify-center bg-notion-selected text-center font-medium text-muted-foreground", SIZE[size], size === "sm" ? "text-[11px]" : "text-[0.5em]", className)}>
        {icon.trim().slice(0, 1).toUpperCase() || " "}
      </span>
    );
  }
  return <span aria-hidden className={cn("inline-flex shrink-0 select-none items-center justify-center text-notion-icon [&_svg]:size-[18px]", SIZE[size], className)}>{icon}</span>;
}
