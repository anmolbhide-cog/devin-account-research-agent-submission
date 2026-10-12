"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { ArrowRight, CircleAlert, CircleCheck, Loader2 } from "lucide-react";
import { api, isStatic, type RunEvent, type RunSummary } from "@/lib/api";
import { duration, fmtDate, fmtNum, fmtUsd, titleCase } from "@/lib/format";
import { PageHeader } from "./page-header";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { ModeBadge, StageBadge, TERMINAL_STAGES } from "./badges";
import { EmptyState, ErrorBanner } from "./empty-state";
import { cn } from "@/lib/utils";

const PIPELINE = ["resolve", "company", "org", "signals", "warm_paths", "touches", "conversations", "next_step", "draft"];
const STAGE_LABEL: Record<string, string> = { resolve: "Find the company", company: "Company facts", org: "Who to talk to", signals: "Why now", warm_paths: "Warm routes in", touches: "Already in conversation", conversations: "Calls", next_step: "Next step", draft: "Messages", deep: "Colleague ties (ARA_DEEP)", photos: "Faces (ARA_PHOTOS)", hierarchy: "Reporting lines" };

type Json = Record<string, unknown>;

function parseDetail(detail: string): { text: string; json: Json | null } {
  const t = (detail ?? "").trim();
  if (t.startsWith("{")) {
    try {
      return { text: "", json: JSON.parse(t) as Json };
    } catch {
      /* fallthrough */
    }
  }
  return { text: t, json: null };
}

interface StageGroup {
  stage: string;
  label: string;
  startedAt: string | null;
  endedAt: string | null;
  seconds: number | null;
  credits: number;
  usd: number;
  counts: Record<string, number>;
  errors: number;
  status: "done" | "running" | "error" | "pending";
  events: RunEvent[];
}

function groupStages(events: RunEvent[], terminal: boolean): StageGroup[] {
  const map = new Map<string, StageGroup>();
  for (const ev of events) {
    const key = ev.stage;
    const g = map.get(key) ?? { stage: key, label: STAGE_LABEL[key] ?? titleCase(key), startedAt: ev.at, endedAt: null, seconds: null, credits: 0, usd: 0, counts: {}, errors: 0, status: "running", events: [] };
    g.events.push(ev);
    const { json } = parseDetail(ev.detail);
    if (ev.kind === "error") g.errors += 1;
    if (ev.kind === "done" || json?.seconds !== undefined) {
      g.endedAt = ev.at;
      if (typeof json?.seconds === "number") g.seconds = json.seconds;
      const cost = (json?.cost ?? {}) as Json;
      g.credits += Number(cost.crustdata_credits ?? 0);
      g.usd += Number(cost.anthropic_usd ?? 0) + Number(cost.together_usd ?? 0) + Number(cost.other_usd ?? 0);
      const counts = (json?.counts ?? {}) as Record<string, number>;
      for (const [k, v] of Object.entries(counts)) g.counts[k] = (g.counts[k] ?? 0) + Number(v);
    }
    map.set(key, g);
  }
  const out = [...map.values()];
  for (const g of out) {
    g.status = g.errors ? "error" : g.endedAt ? "done" : terminal ? "done" : "running";
  }
  return out.sort((a, b) => new Date(a.startedAt ?? 0).getTime() - new Date(b.startedAt ?? 0).getTime());
}

function fmtSecs(s: number | null): string {
  if (s === null) return "";
  if (s < 1) return `${(s * 1000).toFixed(0)}ms`;
  if (s < 60) return `${s.toFixed(1)}s`;
  const m = Math.floor(s / 60);
  return `${m}m ${Math.round(s - m * 60)}s`;
}

function clock(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString("en-US", { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function DetailChips({ json }: { json: Json }) {
  const items: { k: string; v: string }[] = [];
  for (const [k, v] of Object.entries(json)) {
    if (k === "seconds" || k === "cost" || k === "counts") continue;
    items.push({ k, v: typeof v === "object" ? JSON.stringify(v).slice(0, 80) : String(v).slice(0, 120) });
  }
  if (!items.length) return null;
  return (
    <span className="flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-muted-foreground">
      {items.map((it) => (
        <span key={it.k}>
          <span className="text-muted-foreground/70">{it.k}</span> <span className="text-foreground">{it.v}</span>
        </span>
      ))}
    </span>
  );
}

export function RunConsole({ runId }: { runId: string }) {
  const [run, setRun] = useState<RunSummary | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [error, setError] = useState<{ status: number; message: string } | null>(null);
  const [connected, setConnected] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const seen = useRef(new Set<string>());

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    let es: EventSource | null = null;
    let cancelled = false;
    api
      .run(runId)
      .then(async (r) => {
        if (cancelled) return;
        setRun(r);
        if (isStatic()) {
          // Read-only demo: no SSE stream, replay the exported event list of the finished run.
          const list = await api.events(runId).catch(() => [] as RunEvent[]);
          if (cancelled) return;
          for (const ev of list) seen.current.add(`${ev.run_id}:${ev.id}`);
          setEvents(list);
          setConnected(false);
          return;
        }
        es = new EventSource(api.eventsUrl(runId));
        es.onopen = () => setConnected(true);
        es.addEventListener("progress", (e) => {
          const ev = JSON.parse((e as MessageEvent).data) as RunEvent;
          const key = `${ev.run_id}:${ev.id}`;
          if (seen.current.has(key)) return;
          seen.current.add(key);
          setEvents((prev) => [...prev, ev]);
        });
        es.addEventListener("status", (e) => setRun(JSON.parse((e as MessageEvent).data) as RunSummary));
        es.addEventListener("done", (e) => {
          setRun(JSON.parse((e as MessageEvent).data) as RunSummary);
          es?.close();
          setConnected(false);
        });
        es.onerror = () => setConnected(false);
      })
      .catch((e) => setError({ status: e.status ?? 0, message: e.message }));
    return () => {
      cancelled = true;
      es?.close();
    };
  }, [runId]);

  const terminal = run ? TERMINAL_STAGES.has(run.stage) : false;
  const done = run?.stage === "done";
  const failed = run ? run.stage === "failed" || run.stage === "aborted" : false;
  const groups = useMemo(() => groupStages(events, terminal), [events, terminal]);
  const byStage = useMemo(() => new Map(groups.map((g) => [g.stage, g])), [groups]);
  const rail = useMemo(() => {
    const known = PIPELINE.map((s) => byStage.get(s) ?? ({ stage: s, label: STAGE_LABEL[s], status: "pending", seconds: null, credits: 0, usd: 0, counts: {}, errors: 0, events: [], startedAt: null, endedAt: null } as StageGroup));
    const extra = groups.filter((g) => !PIPELINE.includes(g.stage) && g.stage !== "done" && g.stage !== "failed");
    return [...known, ...extra];
  }, [byStage, groups]);
  const doneCount = rail.filter((g) => g.status === "done").length;
  const cost = run?.cost;
  const briefHref = run ? `/accounts/${run.account_domain}?run_id=${run.effective_run_id ?? run.run_id}` : "#";
  const counts = run?.counts ?? {};

  return (
    <div className="space-y-4">
      <PageHeader
        crumbs={[{ label: "Accounts", href: "/" }, { label: run?.account_domain ?? runId, href: run ? `/accounts/${run.account_domain}` : undefined }, { label: "Run" }]}
        title={
          <span className="flex items-center gap-2">
            {run ? `Researching ${run.account_domain}` : "Research progress"}
            {run ? <StageBadge stage={run.stage} /> : null}
          </span>
        }
        description={
          run ? (
            <span className="num">
              Started {fmtDate(run.started_at, { time: true })}
              {run.finished_at ? ` · finished ${fmtDate(run.finished_at, { time: true })}` : ""}
            </span>
          ) : (
            "Loading this research run"
          )
        }
        meta={
          run ? (
            <>
              <ModeBadge mode={run.mode} />
              <span className={cn("inline-flex items-center gap-1 text-[11px]", connected ? "text-success" : "text-muted-foreground")}>
                {connected ? <Loader2 className="size-3 animate-spin" /> : null}
                {connected ? "live" : terminal ? "finished" : "reconnecting"}
              </span>
            </>
          ) : null
        }
        actions={
          run ? (
            <Link href={briefHref} className={cn("inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-[12px] font-medium", terminal ? "bg-primary text-primary-foreground hover:opacity-90" : "border text-muted-foreground hover:bg-muted")}>
              {terminal ? "Open the account" : "Open what is ready so far"}
              <ArrowRight className="size-3.5" />
            </Link>
          ) : null
        }
      />
      <ErrorBanner error={error} />

      {done ? (
        <div className="flex flex-wrap items-center gap-3 rounded-md border border-success/40 bg-success-soft/60 px-4 py-3">
          <CircleCheck className="size-4 shrink-0 text-success" />
          <div className="min-w-0 flex-1 text-[12.5px]">
            <span className="font-medium">Run finished in {duration(run!.started_at, run!.finished_at, now)}.</span>{" "}
            <span className="num text-text-secondary">
              {fmtNum(counts.facts ?? 0)} facts, {fmtNum(counts.contacts ?? 0)} contacts, {fmtNum(counts.signals ?? 0)} signals, {fmtNum(counts.warm_paths ?? 0)} warm paths, {fmtNum(counts.drafts ?? 0)} drafts. {fmtNum(cost?.crustdata_credits ?? 0, 1)} credits, {fmtUsd((cost?.anthropic_usd ?? 0) + (cost?.together_usd ?? 0) + (cost?.other_usd ?? 0))} LLM.
            </span>
          </div>
          <Link href={briefHref} className="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-[13px] font-medium text-primary-foreground hover:opacity-90">
            Open the account <ArrowRight className="size-3.5" />
          </Link>
        </div>
      ) : null}
      {failed ? (
        <div className="flex flex-wrap items-start gap-3 rounded-md border border-danger/40 bg-danger-soft px-4 py-3 text-[12.5px] text-danger">
          <CircleAlert className="mt-0.5 size-4 shrink-0" />
          <div className="min-w-0 flex-1">
            <div className="font-medium">Run {run!.stage} after {duration(run!.started_at, run!.finished_at, now)}.</div>
            {run!.errors.length ? (
              <ul className="mt-1 list-disc space-y-0.5 pl-4">
                {run!.errors.map((e, i) => (
                  <li key={i} className="break-words">{e}</li>
                ))}
              </ul>
            ) : (
              <div className="text-danger/80">No error detail recorded. The partial brief keeps whatever stages completed.</div>
            )}
          </div>
        </div>
      ) : null}
      {!failed && run?.errors?.length ? (
        <div className="rounded-md border border-danger/40 bg-danger-soft p-3 text-[12px] text-danger">
          <div className="mb-1 font-medium">Errors</div>
          <ul className="list-disc space-y-0.5 pl-4">
            {run.errors.map((e, i) => (
              <li key={i} className="break-words">{e}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {run?.notes?.length ? (
        <div className="rounded-md border bg-muted/40 p-3 text-[12px] text-muted-foreground">
          <div className="mb-1 font-medium text-foreground">Notes</div>
          <ul className="list-disc space-y-0.5 pl-4">
            {run.notes.map((n, i) => (
              <li key={i} className="break-words">{n}</li>
            ))}
          </ul>
        </div>
      ) : null}

      <p className="num text-[13px] text-muted-foreground">
        {run ? `${duration(run.started_at, run.finished_at, now)} so far · ${doneCount} of ${rail.length} steps · ${fmtNum(counts.contacts ?? 0)} people, ${fmtNum(counts.signals ?? 0)} reasons now, ${fmtNum(counts.drafts ?? 0)} messages · cost ${fmtNum(cost?.crustdata_credits ?? 0, 1)} data credits and ${fmtUsd((cost?.anthropic_usd ?? 0) + (cost?.together_usd ?? 0) + (cost?.other_usd ?? 0))} of AI` : "Waiting for the run to start…"}
      </p>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[232px_minmax(0,1fr)]">
        <aside className="lg:sticky lg:top-0 lg:self-start">
          <div className="card p-2">
            <div className="px-1 pb-1 text-[11px] font-medium text-muted-foreground">Progress</div>
            <ol className="relative ml-[9px] border-l">
              {rail.map((g) => {
                const current = g.status === "running";
                return (
                  <li key={g.stage} className="relative pl-4">
                    <span
                      className={cn(
                        "absolute -left-[5px] top-[9px] size-[9px] rounded-full border-2 border-card",
                        g.status === "done" ? "bg-success" : g.status === "error" ? "bg-danger" : current ? "animate-pulse bg-brand" : "bg-border-strong",
                      )}
                    />
                    <a href={`#stage-${g.stage}`} className={cn("flex h-7 items-center gap-2 rounded px-1 text-[12px] hover:bg-muted/60", g.status === "pending" ? "text-muted-foreground" : "text-foreground")}>
                      <span className="flex-1 truncate">{g.label}</span>
                      <span className="num text-[11px] text-muted-foreground">{g.seconds !== null ? fmtSecs(g.seconds) : current ? "…" : ""}</span>
                    </a>
                  </li>
                );
              })}
            </ol>
          </div>
        </aside>
        <Collapsible className="min-w-0">
          <CollapsibleTrigger className="inline-flex w-auto text-[13px] font-normal text-muted-foreground hover:text-foreground">Details: every step as it happened</CollapsibleTrigger>
          <CollapsibleContent>
        <div className="min-w-0 space-y-3 pt-2">
          {groups.length === 0 ? (
            <EmptyState compact title={terminal ? "No events were recorded for this run" : "Waiting for the first event"} description={terminal ? "The pipeline finished without emitting progress rows." : "The pipeline emits a row per stage; the feed updates as they arrive."} />
          ) : (
            groups.map((g) => (
              <section key={g.stage} id={`stage-${g.stage}`} className="rounded-md border bg-card">
                <header className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-3 py-2">
                  <span className={cn("size-2 rounded-full", g.status === "done" ? "bg-success" : g.status === "error" ? "bg-danger" : g.status === "running" ? "animate-pulse bg-brand" : "bg-border-strong")} />
                  <span className="text-[13px] font-semibold">{g.label}</span>
                  <span className="num text-[11px] text-muted-foreground">
                    {g.startedAt ? clock(g.startedAt) : ""}
                    {g.endedAt ? ` → ${clock(g.endedAt)}` : ""}
                  </span>
                  <span className="num ml-auto flex items-center gap-3 text-[11px] text-muted-foreground">
                    {Object.keys(g.counts).length ? (
                      <span className="text-foreground">
                        {Object.entries(g.counts)
                          .map(([k, v]) => `${fmtNum(v)} ${k.replace(/_/g, " ")}`)
                          .join(", ")}
                      </span>
                    ) : null}
                    {g.seconds !== null ? <span>{fmtSecs(g.seconds)}</span> : g.status === "running" ? <span>running {duration(g.startedAt, null, now)}</span> : null}
                    <span>
                      {fmtNum(g.credits, 1)} cr · {fmtUsd(g.usd)}
                    </span>
                  </span>
                </header>
                <ol className="divide-y">
                  {g.events.map((ev) => {
                    const { text, json } = parseDetail(ev.detail);
                    const isError = ev.kind === "error";
                    return (
                      <li key={ev.id} className={cn("grid grid-cols-[64px_72px_minmax(0,1fr)] items-start gap-2 px-3 py-1.5 text-[12px]", isError && "bg-danger-soft/40")}>
                        <span className="num text-[11px] text-muted-foreground">{clock(ev.at)}</span>
                        <span className={cn("text-[11px]", isError ? "text-danger" : ev.kind === "done" ? "text-success" : "text-muted-foreground")}>{ev.kind}</span>
                        <span className="min-w-0 break-words">
                          {text ? text : json ? <DetailChips json={json} /> : null}
                          {json && json.seconds !== undefined ? (
                            <span className="num ml-2 text-[11px] text-muted-foreground">
                              {fmtSecs(Number(json.seconds))}
                            </span>
                          ) : null}
                        </span>
                      </li>
                    );
                  })}
                </ol>
              </section>
            ))
          )}
        </div>
          </CollapsibleContent>
        </Collapsible>
      </div>
    </div>
  );
}
