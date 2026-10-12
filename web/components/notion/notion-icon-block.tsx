/**
 * A Notion page icon: an emoji (or a letter fallback) in a fixed square, so rows line up.
 * Ported from notion-kit (MIT, (c) 2023 Julius Marminge, https://github.com/notion-kit)
 * packages/ui/src/icon-block, emoji and letter cases only, restyled to Tailwind v4.
 */

import { cn } from "@/lib/utils";

const SIZE = {
  sm: "size-5 rounded-[3px] text-[14px] leading-5",
  md: "size-8 rounded-md text-[20px] leading-8",
  lg: "size-10 rounded-md text-[26px] leading-10",
} as const;

export function NotionIconBlock({
  emoji,
  fallback = " ",
  size = "sm",
  className,
  label,
}: {
  emoji?: string | null;
  fallback?: string;
  size?: keyof typeof SIZE;
  className?: string;
  /** Spoken name; without it the icon is decorative. */
  label?: string;
}) {
  const content = emoji || (fallback.trim().slice(0, 1).toUpperCase() || " ");
  return (
    <span
      data-slot="notion-icon-block"
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      className={cn(
        "inline-flex shrink-0 select-none items-center justify-center text-center",
        !emoji && "bg-foreground/5 font-sans text-[0.7em] font-medium text-muted-foreground",
        SIZE[size],
        className,
      )}
    >
      {content}
    </span>
  );
}
