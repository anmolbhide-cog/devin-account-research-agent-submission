/**
 * A Notion select tag: small rounded fill, one of Notion's ten colors.
 * Ported from notion-kit (MIT, (c) 2023 Julius Marminge, https://github.com/notion-kit)
 * packages/ui/src/primitives/badge.tsx ("tag" variant) and tags-input, restyled to Tailwind v4.
 */

import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";
import { NOTION_TAG_CLASS, type NotionColor } from "./notion-colors";

export function NotionTag({ color = "default", className, ...props }: ComponentProps<"span"> & { color?: NotionColor }) {
  return (
    <span
      data-slot="notion-tag"
      className={cn(
        "inline-flex h-5 max-w-full shrink-0 items-center gap-1 truncate rounded-[3px] px-1.5 text-[12px] leading-5 font-normal whitespace-nowrap",
        NOTION_TAG_CLASS[color],
        className,
      )}
      {...props}
    />
  );
}
