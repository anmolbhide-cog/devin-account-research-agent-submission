"use client";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { NotionIconBlock } from "@/components/notion/notion-icon-block";

/** One signal as its emoji, named in a tooltip (and to screen readers). */
export function SignalEmoji({ emoji, title }: { emoji: string; title: string }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span tabIndex={0} className="inline-flex rounded-[3px] outline-none hover:bg-foreground/5 focus-visible:ring-2 focus-visible:ring-ring">
          <NotionIconBlock emoji={emoji} label={title} />
        </span>
      </TooltipTrigger>
      <TooltipContent side="top">{title}</TooltipContent>
    </Tooltip>
  );
}

export function SignalEmojis({ signals, none = "None found" }: { signals: { key: string; emoji: string; title: string }[]; none?: string }) {
  if (!signals.length) return <span className="text-[12px] text-ink-3">{none}</span>;
  return (
    <span className="flex flex-wrap items-center gap-0.5">
      {signals.map((s) => (
        <SignalEmoji key={s.key} emoji={s.emoji} title={s.title} />
      ))}
    </span>
  );
}
