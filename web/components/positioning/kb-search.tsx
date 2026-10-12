"use client";

/** Search across the positioning pages only: page titles, section headings, body text and table rows. */

import { useMemo, useState } from "react";
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { NotionIconBlock } from "@/components/notion/notion-icon-block";
import { tableSearchRows, type CleanCtx, type KbPageMeta, type KbSection } from "./kb";

export interface KbSearchHit {
  pageId: string;
  sectionId: string | null;
}

interface Entry extends KbSearchHit {
  icon: string;
  page: string;
  heading: string | null;
  text: string;
  hay: string;
}

function plain(s: string): string {
  return s
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/[`*_|]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function snippet(text: string, terms: string[]): string {
  const lower = text.toLowerCase();
  const at = Math.min(...terms.map((t) => lower.indexOf(t)).filter((i) => i >= 0), text.length);
  if (at >= text.length) return text.slice(0, 120);
  const start = Math.max(0, at - 50);
  return (start > 0 ? "…" : "") + text.slice(start, start + 140).trim() + (start + 140 < text.length ? "…" : "");
}

function Highlight({ text, terms }: { text: string; terms: string[] }) {
  if (!terms.length) return <>{text}</>;
  const re = new RegExp(`(${terms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi");
  return (
    <>
      {text.split(re).map((part, i) =>
        i % 2 ? (
          <mark key={i} className="rounded-[2px] bg-[#fdecc8] px-px text-inherit dark:bg-[#89632a]">
            {part}
          </mark>
        ) : (
          part
        ),
      )}
    </>
  );
}

export function KbSearch({
  open,
  onOpenChange,
  pages,
  sections,
  onPick,
  ctx,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  pages: KbPageMeta[];
  /** Parsed sections per page id. */
  sections: Record<string, KbSection[]>;
  onPick: (hit: KbSearchHit) => void;
  ctx: CleanCtx;
}) {
  const [query, setQuery] = useState("");

  const entries = useMemo(() => {
    const out: Entry[] = [];
    for (const p of pages) {
      out.push({ pageId: p.id, sectionId: null, icon: p.icon, page: p.title, heading: null, text: p.subtitle, hay: `${p.title} ${p.subtitle}`.toLowerCase() });
      for (const s of sections[p.id] ?? []) {
        const lines: string[] = [];
        for (const b of s.blocks) {
          if (b.kind === "table") lines.push(...tableSearchRows(b.table, ctx));
          else lines.push(...b.text.split("\n"));
        }
        for (const l of lines) {
          const text = plain(l.replace(/^\s*[-*]\s+/, ""));
          if (text.length < 3) continue;
          out.push({ pageId: p.id, sectionId: s.id, icon: p.icon, page: p.title, heading: s.heading, text, hay: `${p.title} ${s.heading ?? ""} ${text}`.toLowerCase() });
        }
      }
    }
    return out;
  }, [pages, sections, ctx]);

  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const hits = terms.length ? entries.filter((e) => terms.every((t) => e.hay.includes(t))).slice(0, 40) : entries.filter((e) => e.sectionId === null);

  const groups = new Map<string, Entry[]>();
  for (const h of hits) groups.set(h.pageId, [...(groups.get(h.pageId) ?? []), h]);

  const pick = (e: Entry) => {
    onOpenChange(false);
    setQuery("");
    onPick({ pageId: e.pageId, sectionId: e.sectionId });
  };

  return (
    <CommandDialog open={open} onOpenChange={onOpenChange} title="Search what we say about Devin" description="Find a claim, customer, product or rule" className="sm:max-w-[600px]">
      <Command shouldFilter={false}>
        <CommandInput placeholder="Search a customer, product, number or rule..." value={query} onValueChange={setQuery} />
        <CommandList className="max-h-[min(60vh,440px)]">
          <CommandEmpty>Nothing on these pages mentions that.</CommandEmpty>
          {[...groups.entries()].map(([pageId, list]) => (
            <CommandGroup key={pageId} heading={terms.length ? list[0].page : "Pages"}>
              {list.map((e, i) => (
                <CommandItem key={`${e.pageId}-${e.sectionId}-${i}`} value={`${e.pageId}-${e.sectionId}-${i}`} onSelect={() => pick(e)} className="items-start gap-2.5 py-2">
                  <NotionIconBlock emoji={e.icon} className="mt-px" />
                  <div className="min-w-0 flex-1">
                    {e.sectionId === null ? (
                      <>
                        <div className="text-[14px] font-medium">{e.page}</div>
                        {e.text ? <div className="line-clamp-1 text-[12.5px] text-muted-foreground">{e.text}</div> : null}
                      </>
                    ) : (
                      <>
                        {e.heading ? <div className="text-[12px] text-muted-foreground">{e.heading}</div> : null}
                        <div className="line-clamp-2 text-[13.5px] leading-[1.45]">
                          <Highlight text={snippet(e.text, terms)} terms={terms} />
                        </div>
                      </>
                    )}
                  </div>
                </CommandItem>
              ))}
            </CommandGroup>
          ))}
        </CommandList>
      </Command>
    </CommandDialog>
  );
}
