"use client";

/** One positioning page rendered as a Notion document: headings, callouts, toggles and tables. */

import { NotionCallout } from "@/components/notion/notion-callout";
import { NotionToggleBlock } from "@/components/notion/notion-toggle-block";
import { cn } from "@/lib/utils";
import type { CleanCtx, KbBlock, KbSection } from "./kb";
import { KbInline, KbProse } from "./kb-prose";
import { KbTable } from "./kb-table";

export function sectionAnchor(pageId: string, sectionId: string) {
  return `kb-${pageId}-${sectionId}`;
}

function Block({ block, ctx, label }: { block: KbBlock; ctx: CleanCtx; label: string }) {
  switch (block.kind) {
    case "md":
      return <KbProse className="max-w-[720px]">{block.text}</KbProse>;
    case "source":
      return (
        <p className="max-w-[720px] text-[13px] leading-[1.6] text-muted-foreground">
          <KbInline>{block.text}</KbInline>
        </p>
      );
    case "callout":
      return (
        <NotionCallout icon={block.icon} tone={block.tone} className="my-3 max-w-[720px] text-[15px] leading-[1.6]">
          <KbInline>{block.text}</KbInline>
        </NotionCallout>
      );
    case "table":
      return (
        <div className="my-4">
          <KbTable table={block.table} ctx={ctx} label={label} />
        </div>
      );
  }
}

function Blocks({ blocks, ctx, label }: { blocks: KbBlock[]; ctx: CleanCtx; label: string }) {
  return (
    <>
      {blocks.map((b, i) => (
        <Block key={i} block={b} ctx={ctx} label={label} />
      ))}
    </>
  );
}

const H2 = "text-[22px] font-semibold leading-[1.3] tracking-[-0.005em] sm:text-[24px]";

export function KbDocument({
  pageId,
  pageTitle,
  sections,
  ctx,
  open,
  onToggle,
}: {
  pageId: string;
  pageTitle: string;
  sections: KbSection[];
  ctx: CleanCtx;
  /** Section ids whose toggle is open. */
  open: Set<string>;
  onToggle: (sectionId: string, open: boolean) => void;
}) {
  return (
    <div className="space-y-1">
      {sections.map((s) => {
        const anchor = sectionAnchor(pageId, s.id);
        const label = s.heading ? `${pageTitle}: ${s.heading}` : pageTitle;
        if (!s.heading) {
          return (
            <section key={s.id} id={anchor} className="space-y-2 pb-2">
              <Blocks blocks={s.blocks} ctx={ctx} label={label} />
            </section>
          );
        }
        if (s.warn) {
          return (
            <section key={s.id} id={anchor} className="scroll-mt-24 pt-6">
              <NotionCallout icon="🚫" tone="red" className="max-w-[720px]">
                <h2 className="text-[16px] font-semibold leading-[1.5]">
                  <KbInline>{s.heading}</KbInline>
                </h2>
                <div className="[&_ul]:my-1 [&_ul]:pl-5 [&_p]:my-1 text-[15px]">
                  <Blocks blocks={s.blocks} ctx={ctx} label={label} />
                </div>
              </NotionCallout>
            </section>
          );
        }
        if (s.long) {
          return (
            <section key={s.id} id={anchor} className="scroll-mt-24 pt-6">
              <NotionToggleBlock
                open={open.has(s.id)}
                onOpenChange={(v) => onToggle(s.id, v)}
                title={
                  <h2 className={H2}>
                    <KbInline>{s.heading}</KbInline>
                  </h2>
                }
                titleClassName="max-w-[744px]"
              >
                <Blocks blocks={s.blocks} ctx={ctx} label={label} />
              </NotionToggleBlock>
            </section>
          );
        }
        return (
          <section key={s.id} id={anchor} className="scroll-mt-24 pt-6">
            <h2 className={cn(H2, "mb-1.5 max-w-[720px]")}>
              <KbInline>{s.heading}</KbInline>
            </h2>
            <Blocks blocks={s.blocks} ctx={ctx} label={label} />
          </section>
        );
      })}
    </div>
  );
}
