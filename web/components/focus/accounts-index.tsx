"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { CompanyLogo } from "@/components/company-logo";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import { RunForm } from "@/components/run-form";
import { primaryBtn, shortDate } from "./bits";
import { cn } from "@/lib/utils";

/** /accounts: the accounts you have research for, each with one action (Open plan), and a box to research another. */
export function AccountsIndex() {
  const rows = useApi(() => api.accounts(), []);
  const list = (rows.data ?? []).filter((a) => a.latest_run || a.run_count > 0);
  return (
    <div className="mx-auto w-full max-w-[880px] space-y-6">
      <header className="space-y-2">
        <h1 className="text-[28px] font-semibold leading-tight tracking-tight sm:text-[32px]">Your accounts</h1>
        <p className="max-w-[60ch] text-[16px] leading-relaxed text-muted-foreground">Each one has a break-in plan: who to reach, how to get in, and what to send.</p>
      </header>
      {rows.error ? <ErrorBanner error={rows.error} /> : null}
      {rows.loading && !rows.data ? <Loading rows={3} /> : null}
      {rows.data && !list.length ? <EmptyState title="No accounts yet" description="Pick one from the Watchlist, or type a company's website below." /> : null}
      <ul className="space-y-3">
        {list.map((a) => (
          <li key={a.account.domain} className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4 sm:flex-row sm:items-center sm:p-5">
            <div className="flex min-w-0 flex-1 items-center gap-3.5">
              <CompanyLogo domain={a.account.domain} name={a.account.name} size="xl" />
              <div className="min-w-0">
                <h2 className="text-[18px] font-semibold leading-tight">{a.account.name ?? a.account.domain}</h2>
                <p className="text-[13px] text-muted-foreground">
                  {a.account.domain}
                  {a.latest_run?.finished_at ? ` · researched ${shortDate(a.latest_run.finished_at, true)}` : ""}
                </p>
                {a.plan?.do ? <p className="mt-1 text-[14px] leading-snug">Next: {a.plan.do}</p> : null}
              </div>
            </div>
            <Link href={`/accounts/${a.account.domain}`} className={cn(primaryBtn, "w-full sm:w-auto")}>
              Open plan <ArrowRight className="size-4" />
            </Link>
          </li>
        ))}
      </ul>
      <section className="space-y-2 pt-2">
        <h2 className="text-[16px] font-semibold">Research another company</h2>
        <RunForm knownDomains={list.map((a) => a.account.domain)} />
      </section>
    </div>
  );
}
