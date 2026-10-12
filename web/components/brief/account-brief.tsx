"use client";

import { useMemo } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowRight, ChevronDown, Download, ExternalLink } from "lucide-react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { api, type Brief } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { fmtDate, fmtNum, fmtUsd, relTime } from "@/lib/format";
import { PageHeader } from "@/components/page-header";
import { ErrorBanner, EmptyState, Loading } from "@/components/empty-state";
import { ModeBadge, StageBadge, TERMINAL_STAGES } from "@/components/badges";
import { ConfidenceChip } from "@/components/confidence-chip";
import { RunForm } from "@/components/run-form";
import { CompanyLogo } from "@/components/company-logo";
import { OverviewTab } from "./overview-tab";
import { PeopleSection } from "./buying-map-tab";
import { SignalsTab } from "./signals-tab";
import { MessagesSection } from "./messages-tab";
import { cn } from "@/lib/utils";
import { PersonProvider } from "./person-sheet";
import { OrgChartProvider } from "@/components/orgchart/context";

const SECTIONS = [
  { id: "brief", label: "Brief" },
  { id: "people", label: "People" },
  { id: "why-now", label: "Why now" },
  { id: "messages", label: "Messages" },
] as const;
type SectionId = (typeof SECTIONS)[number]["id"];

/** Old seven-tab links keep working: each lands on the section that now holds it. */
const LEGACY: Record<string, SectionId> = {
  overview: "brief",
  "buying-map": "people",
  "warm-paths": "people",
  "touch-map": "people",
  signals: "why-now",
  conversations: "messages",
  messages: "messages",
};

function sectionOf(raw: string | null): SectionId {
  if (!raw) return "brief";
  if (SECTIONS.some((s) => s.id === raw)) return raw as SectionId;
  return LEGACY[raw] ?? "brief";
}

function count(brief: Brief | null, k: keyof Brief): number {
  const v = brief?.[k];
  return Array.isArray(v) ? v.length : 0;
}

export function AccountBrief({ domain }: { domain: string }) {
  const router = useRouter();
  const params = useSearchParams();
  const runId = params?.get("run_id") ?? null;
  const section = sectionOf(params?.get("tab") ?? null);
  const { data: brief, error, loading, setData } = useApi(() => api.brief(domain, runId), [domain, runId]);
  // the inferred org chart (GET /accounts/<domain>/org-chart), read by the People section and the person sheet
  const orgChart = useApi(() => api.orgChart(domain, runId), [domain, runId]);
  const orgChartState = useMemo(() => ({ chart: orgChart.data, loading: orgChart.loading, error: orgChart.error }), [orgChart.data, orgChart.loading, orgChart.error]);

  const setParam = (key: string, value: string | null) => {
    const next = new URLSearchParams(params?.toString() ?? "");
    if (value) next.set(key, value);
    else next.delete(key);
    const qs = next.toString();
    router.replace(`/accounts/${encodeURIComponent(domain)}${qs ? `?${qs}` : ""}`, { scroll: false });
  };

  const account = brief?.account;
  const run = brief?.run ?? null;
  const title = account?.name ?? domain;
  const counts = useMemo(
    () => ({ people: count(brief, "contacts"), "why-now": count(brief, "signals"), messages: count(brief, "drafts") }) as Record<string, number>,
    [brief],
  );

  if (error && error.status === 404) {
    return (
      <div className="space-y-6">
        <PageHeader crumbs={[{ label: "Accounts", href: "/" }, { label: domain }]} title={domain} description="Cog has not researched this company yet." />
        <RunForm initialDomain={domain} />
      </div>
    );
  }

  const live = run ? !TERMINAL_STAGES.has(run.stage) : false;
  const usd = run ? (run.cost?.anthropic_usd ?? 0) + (run.cost?.together_usd ?? 0) + (run.cost?.other_usd ?? 0) : 0;

  return (
    <div className="space-y-5">
      <PageHeader
        crumbs={[{ label: "Accounts", href: "/" }, { label: title }]}
        icon={<CompanyLogo domain={domain} name={title} size="xl" className="size-16 rounded-lg text-[24px] max-sm:size-12 [&>img]:size-11 max-sm:[&>img]:size-8" />}
        title={title}
        description={
          account ? (
            <span className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[14px]">
              {account.industries?.length ? <span>{account.industries[0]}</span> : null}
              {account.employee_range ? <span className="num">{account.employee_range} employees</span> : null}
              {account.hq ? <span>{account.hq.split(",")[0]}</span> : null}
              <a href={`https://${domain}`} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 hover:text-foreground">
                {domain}
                <ExternalLink className="size-3" />
              </a>
            </span>
          ) : null
        }
      />
      <ErrorBanner error={error && error.status !== 404 ? error : null} />

      {live && run ? (
        <div className="card flex flex-wrap items-center gap-3 border-purple/40 bg-purple-tint/40 px-4 py-3">
          <StageBadge stage={run.stage} />
          <span className="flex-1 text-[13.5px]">Cog is still researching this account. What you see below fills in as it finishes.</span>
          <Link href={`/runs/${run.run_id}`} className="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-[13px] font-medium text-primary-foreground hover:opacity-90">
            Watch progress <ArrowRight className="size-3.5" />
          </Link>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line">
        <nav aria-label="Account sections" className="no-scrollbar -mb-px flex min-w-0 items-center gap-1 overflow-x-auto">
          {SECTIONS.map((s) => {
            const active = s.id === section;
            const n = counts[s.id];
            return (
              <button
                key={s.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setParam("tab", s.id === "brief" ? null : s.id)}
                className={cn(
                  "relative inline-flex h-9 flex-none items-center gap-1.5 whitespace-nowrap px-2 text-[14px] transition-colors after:absolute after:inset-x-1 after:bottom-0 after:h-[2px] after:rounded-full",
                  active ? "font-medium text-foreground after:bg-foreground" : "text-muted-foreground after:bg-transparent hover:text-foreground",
                )}
              >
                {s.label}
                {n !== undefined && brief ? <span className="num -ml-1 text-[12px] text-muted-foreground">{fmtNum(n)}</span> : null}
              </button>
            );
          })}
        </nav>
        {run ? (
          <Popover>
            <PopoverTrigger asChild>
              <button type="button" className="mb-1 inline-flex h-7 items-center gap-1 rounded-[4px] px-2 text-[14px] text-muted-foreground hover:bg-notion-hover hover:text-foreground">
                Details <ChevronDown className="size-3.5" />
              </button>
            </PopoverTrigger>
            <PopoverContent align="end" className="w-[min(380px,calc(100vw-2rem))] p-0">
              <div className="space-y-3 p-3 text-[12.5px]">
                <div className="flex flex-wrap items-center gap-2">
                  <StageBadge stage={run.stage} />
                  <ModeBadge mode={run.mode} />
                  {account ? <ConfidenceChip confidence={account.resolution_confidence} label="company match" extra={[{ label: "how", value: account.resolution_rationale }]} /> : null}
                </div>
                <p className="num text-muted-foreground">
                  Researched {relTime(run.started_at)} ({fmtDate(run.started_at, { time: true })}) · cost {fmtNum(run.cost?.crustdata_credits ?? 0, 1)} data credits and {fmtUsd(usd)} of AI
                  
                </p>
                {brief && brief.runs.length > 1 ? (
                  <Select value={run.run_id} onValueChange={(v) => setParam("run_id", v)}>
                    <SelectTrigger className="h-8 w-full text-[12.5px]" aria-label="Choose an earlier research run">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {brief.runs.map((r) => (
                        <SelectItem key={r.run_id} value={r.run_id}>
                          {fmtDate(r.started_at, { time: true })} · {r.mode} · {r.stage}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                ) : null}
                <div className="flex flex-wrap gap-2">
                  <Link href={`/runs/${run.run_id}`} className="inline-flex h-7 items-center gap-1 rounded-md border border-line px-2 hover:bg-muted">
                    Research log
                  </Link>
                  <a href={api.briefMdUrl(domain, run.run_id)} target="_blank" rel="noreferrer" className="inline-flex h-7 items-center gap-1 rounded-md border border-line px-2 hover:bg-muted">
                    <Download className="size-3.5" /> Download brief
                  </a>
                  {account?.linkedin_url ? (
                    <a href={account.linkedin_url} target="_blank" rel="noreferrer" className="inline-flex h-7 items-center gap-1 rounded-md border border-line px-2 hover:bg-muted">
                      LinkedIn <ExternalLink className="size-3" />
                    </a>
                  ) : null}
                </div>
              </div>
            </PopoverContent>
          </Popover>
        ) : null}
      </div>

      {loading && !brief ? (
        <Loading rows={6} />
      ) : brief ? (
        <OrgChartProvider value={orgChartState}>
        <PersonProvider brief={brief}>
          <div>
            {section === "brief" ? <OverviewTab brief={brief} /> : null}
            {section === "people" ? <PeopleSection brief={brief} /> : null}
            {section === "why-now" ? <SignalsTab brief={brief} /> : null}
            {section === "messages" ? <MessagesSection brief={brief} onBriefChange={setData} /> : null}
          </div>
        </PersonProvider>
        </OrgChartProvider>
      ) : (
        <EmptyState title="Nothing to show yet" description="This account has no research. Go back to Accounts and press Research." />
      )}
    </div>
  );
}
