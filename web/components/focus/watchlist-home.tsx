"use client";

import { Suspense, useCallback } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { BellRing, Search } from "lucide-react";
import { useTracker } from "@/lib/use-tracker";
import { cn } from "@/lib/utils";
import { FindCompanies } from "./screener";
import { Tracking } from "./tracking";

type Tab = "find" | "tracking";

/** Home: Watchlist with two tabs. Find companies (signals, timeframe, run) and Tracking (followed companies' updates).
 *  State lives in the URL: ?tab=tracking&company=<domain>, ?run=<id>. */
export function WatchlistPage() {
  return (
    <Suspense>
      <WatchlistBody />
    </Suspense>
  );
}

function WatchlistBody() {
  const sp = useSearchParams();
  const router = useRouter();
  const pathname = usePathname() ?? "/";
  const tab: Tab = sp.get("tab") === "tracking" ? "tracking" : "find";
  const { newCount, companies } = useTracker();

  const go = useCallback(
    (next: Record<string, string | null>) => {
      const q = new URLSearchParams(sp.toString());
      for (const [k, v] of Object.entries(next)) {
        if (v === null) q.delete(k);
        else q.set(k, v);
      }
      const s = q.toString();
      router.push(s ? `${pathname}?${s}` : pathname, { scroll: false });
    },
    [sp, router, pathname],
  );

  const tabs: { id: Tab; label: string; icon: typeof Search; badge?: number }[] = [
    { id: "find", label: "Find companies", icon: Search },
    { id: "tracking", label: "Tracking", icon: BellRing, badge: newCount },
  ];

  return (
    <div className="mx-auto w-full max-w-[880px] space-y-6">
      <header className="space-y-2">
        <h1 className="text-[28px] font-semibold leading-tight tracking-tight sm:text-[32px]">Who to go after</h1>
        <p className="max-w-[60ch] text-[16px] leading-relaxed text-muted-foreground">
          Find companies showing the signals that came before past Devin deals, and keep an eye on the ones you care about.
        </p>
      </header>

      <div role="tablist" aria-label="Watchlist" className="flex gap-1 border-b border-border">
        {tabs.map((t) => {
          const on = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              role="tab"
              id={`tab-${t.id}`}
              aria-selected={on}
              aria-controls={`panel-${t.id}`}
              onClick={() => go(t.id === "find" ? { tab: null, company: null } : { tab: "tracking", run: null })}
              className={cn(
                "-mb-px inline-flex h-11 items-center gap-2 border-b-2 px-3 text-[15px] font-medium transition-colors",
                on ? "border-foreground text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              <t.icon className="size-4" aria-hidden />
              {t.label}
              {t.id === "tracking" && companies ? (
                t.badge ? (
                  <span className="num inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-primary px-1.5 text-[11px] font-semibold text-primary-foreground" aria-label={`${t.badge} new`}>
                    {t.badge}
                  </span>
                ) : (
                  <span className="num text-[13px] font-normal text-muted-foreground">{companies.length}</span>
                )
              ) : null}
            </button>
          );
        })}
      </div>

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === "find" ? (
          <FindCompanies runId={sp.get("run")} onRun={(id) => go({ run: id })} />
        ) : (
          <Tracking company={sp.get("company")} onOpen={(d) => go({ company: d })} />
        )}
      </div>
    </div>
  );
}
