import { fmtNum } from "@/lib/format";
import { NotionIconBlock } from "@/components/notion/notion-icon-block";
import type { WeightView } from "./model";

/** How much each signal counts when Cog ranks "Why now" cards, in the same emoji language as the cards. */
export function WeightsList({ weights }: { weights: WeightView[] }) {
  return (
    <ul className="card divide-y divide-line">
      {weights.map((w) => (
        <li key={w.key} className="flex items-center gap-3 px-3 py-2 text-[13px]">
          <NotionIconBlock emoji={w.emoji} />
          <span className="min-w-0 flex-1 truncate">{w.title}</span>
          {w.cap ? <span className="hidden text-[12px] text-ink-3 sm:inline">capped at {w.cap} points</span> : null}
          <span className={"num w-12 text-right font-medium " + (w.lift > 1 ? "text-foreground" : "text-ink-3")}>{fmtNum(w.lift, 1)}x</span>
        </li>
      ))}
    </ul>
  );
}
