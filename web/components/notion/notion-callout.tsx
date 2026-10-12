/**
 * A Notion callout: an emoji beside a block of text on a soft fill.
 * Pattern from notion-kit (MIT, (c) 2023 Julius Marminge, https://github.com/notion-kit)
 * design/notion-theme.css block colors, restyled to Tailwind v4 and this app's tokens.
 */

import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

const TONE = {
  gray: "bg-[#f1f1ef] dark:bg-[#252525]",
  red: "bg-[#fdebec] dark:bg-[#36221f]",
  yellow: "bg-[#fbf3db] dark:bg-[#38301f]",
  blue: "bg-[#e7f3f8] dark:bg-[#1f2c36]",
  green: "bg-[#edf3ec] dark:bg-[#1f2d25]",
} as const;

export type NotionCalloutTone = keyof typeof TONE;

export function NotionCallout({
  icon = "💡",
  tone = "gray",
  children,
  className,
}: {
  icon?: string;
  tone?: NotionCalloutTone;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div data-slot="notion-callout" className={cn("flex gap-3 rounded-[4px] px-4 py-3.5", TONE[tone], className)}>
      <span aria-hidden="true" className="select-none text-[18px] leading-[1.45]">
        {icon}
      </span>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}
