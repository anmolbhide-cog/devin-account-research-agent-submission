"use client";

import { Bot, Briefcase, Cpu, Layers, Scissors, Sparkles, TrendingUp, UserPlus, Wrench } from "lucide-react";
import type { WhyNowItem } from "@/lib/api";
import { RecentActivityFeed, type ActivityItem } from "@/components/ui/dashboard-activities";
import { hostName, shortDate } from "./bits";

/* Why now as an activity feed (the 21st.dev dashboard-activities structure): one row per signal, a bold headline that
 * names the concrete thing, one line on why it matters, and a single hard number: how many Cognition customers showed
 * the same signal before they bought. Only deal-correlated signals reach this list (ara/breakin/plan.py why_now). */

const ICON: Record<string, { icon: ActivityItem["icon"]; cls: string }> = {
  new_leader_champion_role: { icon: UserPlus, cls: "text-blue-700 bg-blue-100 dark:text-blue-300 dark:bg-blue-900/50" },
  ai_native_mandate: { icon: Sparkles, cls: "text-purple-700 bg-purple-100 dark:text-purple-300 dark:bg-purple-900/50" },
  devex_platform_org: { icon: Layers, cls: "text-emerald-700 bg-emerald-100 dark:text-emerald-300 dark:bg-emerald-900/50" },
  applied_ai_team: { icon: Bot, cls: "text-indigo-700 bg-indigo-100 dark:text-indigo-300 dark:bg-indigo-900/50" },
  efficiency_pressure: { icon: Scissors, cls: "text-amber-700 bg-amber-100 dark:text-amber-300 dark:bg-amber-900/50" },
  modernization_program: { icon: Wrench, cls: "text-orange-700 bg-orange-100 dark:text-orange-300 dark:bg-orange-900/50" },
  ai_tooling_in_jobs: { icon: Cpu, cls: "text-sky-700 bg-sky-100 dark:text-sky-300 dark:bg-sky-900/50" },
  headcount_acceleration: { icon: TrendingUp, cls: "text-teal-700 bg-teal-100 dark:text-teal-300 dark:bg-teal-900/50" },
};

function months(days: number | null | undefined): string | null {
  if (!days) return null;
  const m = Math.round(days / 30);
  return m <= 1 ? "about a month ahead" : `about ${m} months ahead`;
}

export function WhyNowFeed({ items }: { items: WhyNowItem[] }) {
  const activities: ActivityItem[] = items.map((w, i) => {
    const de = w.deal_evidence;
    const style = ICON[w.cls ?? ""] ?? { icon: Briefcase, cls: "text-muted-foreground bg-muted" };
    const headline = (w.headline ?? w.text).replace(/\.$/, "");
    return {
      id: w.id ?? `${i}`,
      icon: style.icon,
      iconColorClass: style.cls,
      message: <span className="text-[15px] font-semibold leading-snug">{headline}</span>,
      timestamp: (
        <span className="inline-flex flex-wrap items-center gap-x-2">
          {w.so_what ? <span className="text-[13px] text-foreground/80">{w.so_what}</span> : null}
          {w.url ? (
            <a href={w.url} target="_blank" rel="noreferrer" className="hover:text-foreground">
              {hostName(w.url)}{w.date ? ` · ${shortDate(w.date, true)}` : ""}
            </a>
          ) : null}
        </span>
      ),
      detail: de && de.of ? (
        <p className="text-[13px] text-muted-foreground">
          <span className="num font-semibold text-foreground">{de.seen_in} of {de.of}</span> Cognition customers showed this before they bought
          {months(de.median_lead_days) ? `, ${months(de.median_lead_days)}` : ""}
          {de.lift && de.lift > 1 ? <>; <span className="num font-semibold text-foreground">{de.lift.toFixed(1)}x</span> the rate at lookalikes that did not</> : null}.
        </p>
      ) : null,
    };
  });
  return <RecentActivityFeed activities={activities} cardTitle={null} emptyText="No signal here has preceded a Cognition deal yet. The full research view lists everything found." />;
}
