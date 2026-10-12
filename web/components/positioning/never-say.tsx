"use client";

/** The "Never say" page: claims we never make, each with why, then banned words as grouped chips. */

import { X } from "lucide-react";
import { NotionCallout } from "@/components/notion/notion-callout";
import { NotionTag } from "@/components/notion/notion-tag";
import type { BannedClaim, BannedGroup } from "./kb";

export function NeverSay({ claims, groups, anchor }: { claims: BannedClaim[]; groups: BannedGroup[]; anchor: (sectionId: string) => string }) {
  return (
    <div className="max-w-[720px] space-y-10">
      <NotionCallout icon="✍️" tone="gray" className="text-[15px] leading-[1.6]">
        Every draft is checked against this page before you see it. If a draft uses one of these, it is flagged and rewritten.
      </NotionCallout>

      {claims.length ? (
        <section id={anchor("claims")} className="scroll-mt-24 space-y-2">
          <h2 className="text-[22px] font-semibold leading-[1.3] sm:text-[24px]">Claims we never make</h2>
          <ul className="divide-y divide-border/70">
            {claims.map((c) => (
              <li key={c.claim} className="flex gap-3 py-2.5">
                <span className="mt-[3px] flex size-[18px] shrink-0 items-center justify-center rounded-full bg-[#fdebec] text-[#d44c47] dark:bg-[#36221f] dark:text-[#ff7369]" aria-hidden="true">
                  <X className="size-3" strokeWidth={2.5} />
                </span>
                <div className="min-w-0 text-[16px] leading-[1.55]">
                  <div className="text-foreground">{c.claim}</div>
                  {c.reason ? <div className="text-[14px] text-muted-foreground">{c.reason}</div> : null}
                </div>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {groups.length ? (
        <section id={anchor("words")} className="scroll-mt-24 space-y-5">
          <div className="space-y-1">
            <h2 className="text-[22px] font-semibold leading-[1.3] sm:text-[24px]">Words we never use</h2>
            <p className="text-[15px] text-muted-foreground">Matched as whole words, any capitalization.</p>
          </div>
          {groups.map((g) => (
            <div key={g.title} className="space-y-2">
              <h3 className="text-[16px] font-semibold">{g.title}</h3>
              <p className="text-[14.5px] leading-[1.55] text-muted-foreground">{g.reason}</p>
              <div className="flex flex-wrap gap-1.5 pt-0.5">
                {g.words.map((w) => (
                  <NotionTag key={w} color={g.color} className="h-6 px-2 text-[13px] leading-6">
                    {w}
                  </NotionTag>
                ))}
              </div>
            </div>
          ))}
        </section>
      ) : null}
    </div>
  );
}
