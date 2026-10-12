"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { X } from "lucide-react";
import { api, type AccountRow } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { fmtNum, fmtUsd, relTime, fmtDate } from "@/lib/format";
import { PageHeader } from "@/components/page-header";
import { RunForm } from "@/components/run-form";
import { EmptyState, ErrorBanner } from "@/components/empty-state";
import { StageBadge, TERMINAL_STAGES } from "@/components/badges";
import { CompanyLogo } from "@/components/company-logo";

const FIRST_RUN_KEY = "cog.firstrun.dismissed";

const STEPS = [
  { n: 1, title: "Enter a domain", body: "Type the company's website, like ford.com, and press Research." },
  { n: 2, title: "Review who, why, what", body: "Who to talk to, why they would care now, and a drafted message for each." },
  { n: 3, title: "Edit, approve, send", body: "Copy the message into your own email or LinkedIn. Cog never sends anything." },
];

/** Dismissible three-step strip for reps who have never seen Cog. Remembered per browser. */
function FirstRunStrip() {
  const [hidden, setHidden] = useState(true);
  useEffect(() => {
    try {
      setHidden(window.localStorage.getItem(FIRST_RUN_KEY) === "1");
    } catch {
      setHidden(false);
    }
  }, []);
  if (hidden) return null;
  const dismiss = () => {
    setHidden(true);
    try {
      window.localStorage.setItem(FIRST_RUN_KEY, "1");
    } catch {
      /* ignore */
    }
  };
  return (
    <section aria-label="How Cog works" className="relative rounded-[4px] bg-[#f1f1ef] px-4 py-4 dark:bg-[#252525] sm:px-5">
      <div className="mb-3 flex items-center justify-between gap-2">
        <div className="eyebrow">How it works</div>
        <button type="button" onClick={dismiss} className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[12.5px] text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="Hide how it works">
          Got it <X className="size-3.5" />
        </button>
      </div>
      <ol className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {STEPS.map((s) => (
          <li key={s.n} className="flex gap-3">
            <span className="num inline-flex size-7 shrink-0 items-center justify-center rounded-full bg-background text-[13px] font-semibold text-foreground">{s.n}</span>
            <div className="min-w-0">
              <div className="text-[14px] font-medium">{s.title}</div>
              <p className="text-[13px] leading-5 text-muted-foreground">{s.body}</p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}

function Count({ n, label }: { n: number | undefined; label: string }) {
  return (
    <div className="min-w-0">
      <div className="num text-[18px] font-semibold leading-none text-foreground">{fmtNum(n ?? 0)}</div>
      <div className="mt-1 truncate text-[11.5px] text-muted-foreground">{label}</div>
    </div>
  );
}

function AccountCard({ r }: { r: AccountRow }) {
  const a = r.account;
  const run = r.latest_run;
  const c = run?.counts ?? {};
  const live = run ? !TERMINAL_STAGES.has(run.stage) : false;
  return (
    <Link href={`/accounts/${encodeURIComponent(a.domain)}`} className="card card-link group flex flex-col gap-4 p-4">
      <div className="flex items-center gap-3">
        <CompanyLogo domain={a.domain} name={a.name} size="lg" />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="truncate text-[15px] font-medium">{a.name ?? a.domain}</span>
            {live && run ? <StageBadge stage={run.stage} /> : null}
          </div>
          <div className="truncate text-[12.5px] text-muted-foreground">
            {[a.industries?.[0], a.employee_range ? `${a.employee_range} employees` : null].filter(Boolean).join(" · ") || a.domain}
          </div>
        </div>
      </div>
      <div className="grid grid-cols-3 gap-2 border-t border-line pt-3">
        <Count n={c.contacts} label="people" />
        <Count n={c.signals} label="reasons now" />
        <Count n={c.drafts} label="messages" />
      </div>
      <div className="-mt-1 text-[12px] text-muted-foreground" title={run ? fmtDate(run.started_at, { time: true }) : undefined}>
        {run ? `Researched ${relTime(run.started_at)}` : "Not researched yet"}
      </div>
    </Link>
  );
}
import { UpNext } from "@/components/up-next";

export function AccountsPage() {
  const params = useSearchParams();
  const initialDomain = params?.get("domain") ?? "";
  const { data, error, loading } = useApi(() => api.accounts(), []);
  const rows = useMemo(() => [...(data ?? [])].sort((a, b) => (b.latest_run?.started_at ?? "").localeCompare(a.latest_run?.started_at ?? "")), [data]);
  const [filter, setFilter] = useState("");
  const shown = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter((r) => `${r.account.name ?? ""} ${r.account.domain} ${r.account.industries?.join(" ") ?? ""}`.toLowerCase().includes(q));
  }, [rows, filter]);

  const spend = useMemo(() => {
    let credits = 0;
    let usd = 0;
    for (const r of rows) {
      credits += r.latest_run?.cost?.crustdata_credits ?? 0;
      usd += (r.latest_run?.cost?.anthropic_usd ?? 0) + (r.latest_run?.cost?.together_usd ?? 0) + (r.latest_run?.cost?.other_usd ?? 0);
    }
    return { credits, usd };
  }, [rows]);

  return (
    <div className="space-y-6">
      <PageHeader title="Accounts" description="Enter a company domain. Cog returns who to talk to, why now, and what to say." />
      <FirstRunStrip />
      <RunForm initialDomain={initialDomain} knownDomains={rows.map((r) => r.account.domain)} />
      <ErrorBanner error={error} hint="The research API is not answering. Start it with `.venv/bin/uvicorn ara.api:app --port 8787`." />
      <UpNext rows={rows} />

      <section className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="text-[14px] font-semibold tracking-tight">Researched accounts</h2>
            <p className="text-[13px] text-muted-foreground">Open one to see who to talk to, why now, and the drafted messages.</p>
          </div>
          {rows.length > 6 ? (
            <input
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Filter accounts"
              aria-label="Filter accounts"
              className="h-9 w-full rounded-md border border-input bg-card px-3 text-[13.5px] outline-none focus:border-purple sm:w-56"
            />
          ) : null}
        </div>
        {loading && !data ? (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <div key={i} className="card h-[164px] animate-pulse bg-muted/40" />
            ))}
          </div>
        ) : shown.length === 0 ? (
          <EmptyState
            title={rows.length ? "No account matches that filter" : "No accounts yet"}
            description={rows.length ? "Clear the filter to see every account." : "Type a company domain in the box above, like ford.com, and press Research. Results land here in a few minutes."}
          />
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {shown.map((r) => (
              <AccountCard key={r.account.domain} r={r} />
            ))}
          </div>
        )}
        {rows.length ? (
          <p className="num text-[12px] text-ink-3">
            Research cost so far: {fmtNum(spend.credits, 1)} data credits and {fmtUsd(spend.usd)} of AI across {fmtNum(rows.length)} account{rows.length === 1 ? "" : "s"}.
          </p>
        ) : null}
      </section>
    </div>
  );
}
