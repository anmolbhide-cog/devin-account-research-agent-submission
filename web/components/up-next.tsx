"use client";

import type { AccountRow, Priority } from "@/lib/api";
import { DeskRow, PRIORITY_LABEL, tabHref } from "@/components/plan";

/**
 * Up next: every account, banded Now / This week / Later, each with the single thing to do.
 * This is the rep's to-do list; the table below is the inventory.
 */
export function UpNext({ rows }: { rows: AccountRow[] }) {
  const planned = rows
    .filter((r) => r.plan)
    .sort((a, b) => a.plan!.priority - b.plan!.priority || (b.latest_run?.started_at ?? "").localeCompare(a.latest_run?.started_at ?? ""));
  if (planned.length === 0) return null;

  return (
    <section aria-labelledby="up-next" className="space-y-4">
      <div className="px-1">
        <h2 id="up-next" className="text-[13px] font-semibold leading-5">
          Up next
        </h2>
        <p className="text-[12px] leading-5 text-muted-foreground">One thing to do per account. Open it for every contact&apos;s priority.</p>
      </div>
      {([1, 2, 3] as Priority[]).map((p) => {
        const band = planned.filter((r) => r.plan!.priority === p);
        if (band.length === 0) return null;
        return (
          <div key={p} className="space-y-2">
            <div className="flex items-baseline gap-2 px-1">
              <h3 className="text-[13px] font-semibold">{PRIORITY_LABEL[p]}</h3>
              <span className="num text-[12px] text-muted-foreground">{band.length}</span>
            </div>
            <ol className="divide-y overflow-hidden rounded-md border bg-card">
              {band.map((r) => {
                const plan = r.plan!;
                const c = plan.counts;
                return (
                  <DeskRow
                    key={r.account.domain}
                    p={plan.priority}
                    href={tabHref(r.account.domain, plan.tab, plan.contact_id)}
                    who={r.account.name ?? r.account.domain}
                    sub={c ? `${c.p1} now, ${c.p2} this week, ${c.p3} later` : r.account.domain}
                    action={plan.do}
                    why={plan.why}
                    status={plan.status}
                  />
                );
              })}
            </ol>
          </div>
        );
      })}
    </section>
  );
}
