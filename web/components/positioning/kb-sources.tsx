"use client";

/** The public pages the positioning was written from, grouped by site, behind a toggle. */

import { CompanyLogo } from "@/components/company-logo";
import { NotionToggleBlock } from "@/components/notion/notion-toggle-block";
import type { SourceGroup } from "./kb";

export function KbSources({ groups }: { groups: SourceGroup[] }) {
  if (!groups.length) return null;
  const total = groups.reduce((n, g) => n + g.pages.length, 0);
  return (
    <NotionToggleBlock
      title={
        <span className="flex items-baseline gap-2 text-[15px] font-medium">
          Sources
          <span className="text-[13px] font-normal text-muted-foreground">
            {total} public pages on {groups.length} sites
          </span>
        </span>
      }
      className="max-w-[720px]"
    >
      <div className="space-y-4 pb-2 pt-2">
        {groups.map((g) => (
          <div key={g.host}>
            <div className="flex items-center gap-2 text-[14px] font-medium">
              <CompanyLogo domain={g.host} name={g.host} className="size-5 rounded-[4px] text-[10px] [&>img]:size-3.5" />
              {g.host}
              <span className="text-[12.5px] font-normal text-muted-foreground">{g.pages.length}</span>
            </div>
            <ul className="mt-1 space-y-px pl-7">
              {g.pages.map((p) => (
                <li key={p.url} className="min-w-0">
                  <a
                    href={p.url}
                    target="_blank"
                    rel="noreferrer"
                    title={p.url}
                    className="block truncate rounded-[4px] px-1.5 py-0.5 text-[13.5px] text-muted-foreground transition-colors hover:bg-foreground/[0.05] hover:text-foreground"
                  >
                    {p.label}
                  </a>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </NotionToggleBlock>
  );
}
