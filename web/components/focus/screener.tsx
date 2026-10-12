"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, ArrowRight, Check, ChevronDown, History, Loader2, Play, Search } from "lucide-react";
import { api, isReadOnlyError } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { useCurrentRep } from "@/lib/current-rep";
import { toast } from "@/lib/toast";
import { waysIn, type WayIn } from "@/lib/ways-in";
import type { Connection } from "@/lib/network";
import {
  screener,
  screenerUsesFixtures,
  UNIVERSES,
  WINDOWS,
  windowWords,
  type Estimate,
  type Hit,
  type MatchMode,
  type RunParams,
  type ScreenerResult,
  type ScreenerRun,
  type ScreenerSignal,
  type ScreenWindow,
  type Universe,
} from "@/lib/screener";
import { CompanyLogo } from "@/components/company-logo";
import { Face } from "@/components/person-face";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { primaryBtn, SampleNote, shortDate } from "./bits";
import { cleanQuote, leadWords, liftWords, PersonLine, seenWords, signalEmoji, SignalChip, SourceLink, StrengthTag } from "./signal-bits";
import { TrackButton } from "./track-button";
import { useRepNetwork } from "./use-network";
import { EfficiencyList } from "./watchlist-page";
import { DealPatterns } from "./deal-patterns";
import { cn } from "@/lib/utils";

const MATCH = [
  { value: "any", label: "Any signal" },
  { value: "all", label: "All signals" },
];
const MODES = [
  { value: "signals", label: "Single signals" },
  { value: "patterns", label: "Deal patterns" },
];

/** Find companies: single signals (pick signals and a timeframe, see the cost, run) or deal patterns (a combination
 *  learned from past deals, run over a universe). The mode lives in the URL (?mode=patterns&pattern=<id>&screen=<id>). */
export function FindCompanies({ runId, onRun }: { runId: string | null; onRun: (id: string | null) => void }) {
  const sp = useSearchParams();
  const router = useRouter();
  const mode = sp.get("mode") === "patterns" ? "patterns" : "signals";
  const setMode = (m: string) => {
    const q = new URLSearchParams(sp.toString());
    if (m === "patterns") q.set("mode", "patterns");
    else {
      q.delete("mode");
      q.delete("pattern");
      q.delete("screen");
    }
    const s = q.toString();
    router.push(s ? `?${s}` : "?", { scroll: false });
  };
  const setScreen = (id: string | null) => {
    const q = new URLSearchParams(sp.toString());
    if (id) q.set("screen", id);
    else q.delete("screen");
    router.push(`?${q.toString()}`, { scroll: false });
  };
  const modeSwitch = (
    <SegmentedControl label="Find by" options={MODES} value={mode} onValueChange={setMode} className="w-full sm:max-w-[320px]" />
  );
  if (mode === "patterns") {
    return (
      <div className="space-y-6">
        {modeSwitch}
        <DealPatterns screenId={sp.get("screen")} onScreen={setScreen} initialPattern={sp.get("pattern")} />
      </div>
    );
  }
  return (
    <div className="space-y-6">
      {modeSwitch}
      <FindBySignals runId={runId} onRun={onRun} />
    </div>
  );
}

function FindBySignals({ runId, onRun }: { runId: string | null; onRun: (id: string | null) => void }) {
  const { id: rep } = useCurrentRep();
  const sigs = useApi(() => screener.signals(), []);
  const [selected, setSelected] = useState<string[] | null>(null);
  const [win, setWin] = useState<ScreenWindow>("30d");
  const [match, setMatch] = useState<MatchMode>("any");
  const [universe, setUniverse] = useState<Universe>("fortune1000");
  const [runsTick, setRunsTick] = useState(0);
  const runs = useApi(() => screener.runs(rep), [rep, runsTick], { enabled: !!rep });

  const chosen = useMemo(() => selected ?? (sigs.data ?? []).map((s) => s.key), [selected, sigs.data]);
  const toggle = (k: string) => setSelected((cur) => {
    const base = cur ?? (sigs.data ?? []).map((s) => s.key);
    return base.includes(k) ? base.filter((x) => x !== k) : [...base, k];
  });
  const params: RunParams = useMemo(() => ({ signals: chosen, window: win, universe, match: chosen.length < 2 ? "any" : match, rep }), [chosen, win, universe, match, rep]);

  /* The cost, re-estimated whenever the search changes. */
  const [est, setEst] = useState<Estimate | null>(null);
  const [estBusy, setEstBusy] = useState(false);
  const key = JSON.stringify(params);
  useEffect(() => {
    if (!params.signals.length || !rep) {
      setEst(null);
      return;
    }
    let alive = true;
    setEstBusy(true);
    const t = setTimeout(() => {
      screener
        .estimate(params)
        .then((e) => alive && setEst(e))
        .catch(() => alive && setEst(null))
        .finally(() => alive && setEstBusy(false));
    }, 250);
    return () => {
      alive = false;
      clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const [starting, setStarting] = useState(false);
  const run = async () => {
    setStarting(true);
    try {
      const r = await screener.start({ ...params, max_credits: est ? Math.ceil(est.credits_estimate * 1.25) : null });
      onRun(r.run_id);
      setRunsTick((t) => t + 1);
      setTimeout(() => document.getElementById("run-view")?.scrollIntoView({ behavior: "smooth", block: "start" }), 150);
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not start the search.", { tone: "warning" });
    } finally {
      setStarting(false);
    }
  };

  /* When a past search is opened, show its settings in the controls. */
  const restore = (p: RunParams) => {
    setSelected(p.signals);
    setWin(p.window);
    setUniverse(p.universe);
    setMatch(p.match);
  };

  return (
    <div className="space-y-8">
      <section className="space-y-4" aria-labelledby="look-for">
        <div>
          <h2 id="look-for" className="text-[18px] font-semibold tracking-tight">
            What to look for
          </h2>
          <p className="text-[14px] text-muted-foreground">The five signals that showed up at customers before they bought Devin. Pick one or more.</p>
        </div>
        <ErrorBanner error={sigs.error} />
        {sigs.loading && !sigs.data ? <Loading rows={3} /> : null}
        <div className="grid gap-3 sm:grid-cols-2">
          {(sigs.data ?? []).map((s) => (
            <SignalToggle key={s.key} s={s} on={chosen.includes(s.key)} onToggle={() => toggle(s.key)} />
          ))}
        </div>
      </section>

      <section className="space-y-4 rounded-xl border border-border bg-card p-4 sm:p-5" aria-label="Search settings">
        <div className="grid gap-3 sm:grid-cols-[112px_1fr] sm:items-center">
          <span className="text-[13px] font-medium text-muted-foreground">In the last</span>
          <SegmentedControl label="Timeframe" options={WINDOWS.map((w) => ({ value: w.value, label: w.label }))} value={win} onValueChange={(v) => setWin(v as ScreenWindow)} className="w-full sm:max-w-[440px]" />
          <span className="text-[13px] font-medium text-muted-foreground">Match</span>
          <SegmentedControl
            label="Match"
            options={MATCH.map((m) => ({ ...m, disabled: m.value === "all" && chosen.length < 2 }))}
            value={chosen.length < 2 ? "any" : match}
            onValueChange={(v) => setMatch(v as MatchMode)}
            className="w-full sm:max-w-[260px]"
          />
          <span className="text-[13px] font-medium text-muted-foreground">Look at</span>
          <SegmentedControl label="Which companies" options={UNIVERSES.map((u) => ({ value: u.value, label: u.label }))} value={universe} onValueChange={(v) => setUniverse(v as Universe)} className="w-full sm:max-w-[380px]" />
        </div>
        <div className="flex flex-col gap-3 border-t border-border pt-4 sm:flex-row sm:items-center">
          <p className="min-w-0 flex-1 text-[14px] leading-snug" aria-live="polite">
            {!chosen.length ? (
              <span className="text-muted-foreground">Pick at least one signal.</span>
            ) : est ? (
              <>
                <span className="font-medium">About {est.credits_estimate.toLocaleString()} Crustdata credits</span>
                <span className="text-muted-foreground">
                  {" "}
                  to check {est.companies.toLocaleString()} {est.companies === 1 ? "company" : "companies"}
                  {est.cached_share ? `, ${Math.round(est.cached_share * 100)}% already cached` : ""}.
                </span>
              </>
            ) : estBusy ? (
              <span className="text-muted-foreground">Working out the cost…</span>
            ) : (
              <span className="text-muted-foreground">Cost unknown.</span>
            )}
            {est?.calls.length ? <CostBreakdown est={est} /> : null}
          </p>
          <button type="button" onClick={run} disabled={!chosen.length || starting || estBusy || (est?.companies ?? 1) === 0} className={cn(primaryBtn, "w-full sm:w-auto")}>
            {starting ? <Loader2 className="size-4 animate-spin" /> : <Play className="size-4" />}
            {est ? `Run · about ${est.credits_estimate.toLocaleString()} credits` : "Run"}
          </button>
        </div>
      </section>

      <RecentRuns runs={runs.data ?? []} active={runId} onOpen={onRun} />

      {runId ? <RunView id={runId} rep={rep} onBack={() => onRun(null)} onParams={restore} onFinished={() => setRunsTick((t) => t + 1)} /> : <EfficiencyList />}
    </div>
  );
}

/* ---------------------------------------------------------------- signal toggles */

function SignalToggle({ s, on, onToggle }: { s: ScreenerSignal; on: boolean; onToggle: () => void }) {
  const lift = liftWords(s);
  const seen = seenWords(s);
  const lead = leadWords(s.lead_days);
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={on}
      onClick={onToggle}
      className={cn(
        "group flex w-full gap-3 rounded-xl border p-4 text-left transition-colors focus-visible:outline-2 focus-visible:outline-ring",
        on ? "border-primary bg-primary/[0.06]" : "border-border bg-card hover:bg-muted/60",
      )}
    >
      <span className="text-[22px] leading-none" aria-hidden>
        {signalEmoji(s.key)}
      </span>
      <span className="min-w-0 flex-1 space-y-1">
        <span className="flex items-start justify-between gap-2">
          <span className="text-[15px] font-semibold leading-snug">{s.label}</span>
          <span className="flex shrink-0 items-center gap-2">
            <StrengthTag strength={s.strength} />
            <span className={cn("flex size-5 items-center justify-center rounded-[5px] border", on ? "border-primary bg-primary text-primary-foreground" : "border-border bg-background")}>
              {on ? <Check className="size-3.5" strokeWidth={3} /> : null}
            </span>
          </span>
        </span>
        <span className="block text-[13px] leading-snug text-muted-foreground">{s.plain}</span>
        {lift ? (
          <span className="block text-[13px] leading-snug">
            <span className="font-medium">{lift}</span>
            {seen ? <span className="text-muted-foreground"> — {seen}</span> : null}
          </span>
        ) : null}
        {lead ? <span className="block text-[12px] text-muted-foreground">{lead}</span> : null}
      </span>
    </button>
  );
}

function CostBreakdown({ est }: { est: Estimate }) {
  const [open, setOpen] = useState(false);
  return (
    <span className="block">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="mt-1 inline-flex items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground">
        <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} /> What the credits pay for
      </button>
      {open ? (
        <span className="mt-1.5 block space-y-1">
          {est.calls.map((c) => (
            <span key={c.signal + c.what} className="flex gap-2 text-[12px] leading-snug">
              <span aria-hidden>{signalEmoji(c.signal)}</span>
              <span className="min-w-0 flex-1 text-muted-foreground">{c.what}</span>
              <span className="num shrink-0">{c.credits.toLocaleString()}</span>
            </span>
          ))}
        </span>
      ) : null}
    </span>
  );
}

/* ---------------------------------------------------------------- recent runs */

function paramsWords(p: RunParams): string {
  const n = p.signals.length;
  const what = n === 1 ? "1 signal" : `${p.match === "all" ? "all" : "any"} of ${n} signals`;
  return `${what} · ${windowWords(p.window)} · ${UNIVERSES.find((u) => u.value === p.universe)?.label ?? p.universe}`;
}

function RecentRuns({ runs, active, onOpen }: { runs: ScreenerRun[]; active: string | null; onOpen: (id: string | null) => void }) {
  const [open, setOpen] = useState(false);
  if (!runs.length) return null;
  const shown = open ? runs : runs.slice(0, 3);
  return (
    <section className="space-y-2" aria-labelledby="recent-runs">
      <h2 id="recent-runs" className="flex items-center gap-1.5 text-[13px] font-medium text-muted-foreground">
        <History className="size-3.5" /> Recent searches
      </h2>
      <ul className="divide-y divide-border rounded-xl border border-border bg-card">
        {shown.map((r) => (
          <li key={r.run_id}>
            <button
              type="button"
              onClick={() => onOpen(r.run_id)}
              aria-current={active === r.run_id || undefined}
              className={cn("flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-muted/60", active === r.run_id && "bg-muted")}
            >
              <span className="flex shrink-0 gap-0.5" aria-hidden>
                {r.params.signals.slice(0, 5).map((k) => (
                  <span key={k}>{signalEmoji(k)}</span>
                ))}
              </span>
              <span className="min-w-0 flex-1 truncate text-[14px]">{paramsWords(r.params)}</span>
              <span className="shrink-0 text-[12px] text-muted-foreground">
                {r.status === "done" || r.status === "capped"
                  ? `${r.result_count ?? r.results?.length ?? 0} found`
                  : r.status === "failed"
                    ? "Failed"
                    : "Running"}
                {r.started_at ? ` · ${shortDate(r.started_at)}` : ""}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {runs.length > 3 ? (
        <button type="button" onClick={() => setOpen((o) => !o)} className="text-[13px] text-muted-foreground hover:text-foreground">
          {open ? "Show fewer" : `Show all ${runs.length}`}
        </button>
      ) : null}
    </section>
  );
}

/* ---------------------------------------------------------------- one run */

function RunView({ id, rep, onBack, onParams, onFinished }: { id: string; rep: string | null; onBack: () => void; onParams: (p: RunParams) => void; onFinished: () => void }) {
  const [run, setRun] = useState<ScreenerRun | null>(null);
  const [error, setError] = useState<{ status: number; message: string } | null>(null);
  const restored = useRef<string | null>(null);
  const cb = useRef({ onParams, onFinished });
  cb.current = { onParams, onFinished };

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    setRun(null);
    setError(null);
    const tick = async () => {
      try {
        const r = await screener.run(id, rep);
        if (!alive) return;
        setRun(r);
        if (restored.current !== id) {
          restored.current = id;
          cb.current.onParams(r.params);
        }
        if (r.status === "queued" || r.status === "running") timer = setTimeout(tick, 1200);
        else cb.current.onFinished();
      } catch (e) {
        if (alive) setError(e instanceof Error ? { status: (e as { status?: number }).status ?? 0, message: e.message } : { status: 0, message: "Could not load the search." });
      }
    };
    void tick();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [id, rep]);

  const { payload: net } = useRepNetwork(rep);
  const conns = useMemo(() => net?.connections ?? [], [net]);
  const accounts = useApi(() => api.accounts(), []);
  const researched = useMemo(() => new Set((accounts.data ?? []).filter((a) => a.latest_run || a.run_count > 0).map((a) => a.account.domain)), [accounts.data]);

  const back = (
    <button type="button" onClick={onBack} className="inline-flex items-center gap-1.5 text-[13px] text-muted-foreground hover:text-foreground">
      <ArrowLeft className="size-3.5" /> Back to this week&apos;s efficiency pressure
    </button>
  );
  if (error) return <div className="space-y-3">{back}<ErrorBanner error={error} /></div>;
  if (!run) return <div id="run-view" className="scroll-mt-6"><Loading rows={4} /></div>;
  const working = run.status === "queued" || run.status === "running";
  const results = run.results ?? [];
  const pct = run.progress.total ? Math.round((100 * run.progress.done) / run.progress.total) : 0;

  return (
    <section id="run-view" className="scroll-mt-6 space-y-4" aria-labelledby="run-title" aria-busy={working}>
      {back}
      <div className="space-y-1">
        <h2 id="run-title" className="text-[22px] font-semibold tracking-tight">
          {working ? "Searching…" : run.status === "failed" ? "The search failed" : `${results.length} ${results.length === 1 ? "company matches" : "companies match"}`}
        </h2>
        <p className="text-[13px] text-muted-foreground">
          {paramsWords(run.params)}
          {run.credits_used !== null ? ` · ${Math.round(run.credits_used).toLocaleString()} credits used` : ""}
          {run.started_at ? ` · ${shortDate(run.started_at, true)}` : ""}
        </p>
      </div>
      {run.fixture ? (
        <SampleNote>Sample results replayed from saved research in this browser. A live search replaces them once the screener service is running.</SampleNote>
      ) : screenerUsesFixtures() ? (
        <SampleNote>A saved search from the export{run.finished_at ? `, finished ${shortDate(run.finished_at, true)}` : ""}. New searches need the live screener service; in this demo they replay over saved research.</SampleNote>
      ) : null}

      {working ? (
        <div className="space-y-2 rounded-xl border border-border bg-card p-4">
          <div className="flex items-baseline justify-between text-[14px]">
            <span>
              {run.status === "queued" ? "Starting" : "Checked"} <span className="num font-medium">{run.progress.done.toLocaleString()}</span> of {run.progress.total.toLocaleString()} companies
            </span>
            <span className="num text-muted-foreground">{pct}%</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
            <div className="h-full rounded-full bg-primary transition-[width] duration-700" style={{ width: `${Math.max(3, pct)}%` }} />
          </div>
        </div>
      ) : null}
      {run.status === "capped" ? (
        <SampleNote>Stopped at your credit limit after {run.progress.done.toLocaleString()} of {run.progress.total.toLocaleString()} companies. These are the matches so far.</SampleNote>
      ) : null}
      {run.status === "failed" ? <ErrorBanner error={{ status: 0, message: run.error ?? "Something went wrong." }} /> : null}

      {!working && run.status !== "failed" && results.length === 0 ? (
        <EmptyState title="No company matched" description={`Nothing in ${windowWords(run.params.window)}. Try a longer timeframe${run.params.match === "all" ? " or Match any signal" : ""}.`} />
      ) : null}

      <ol className="space-y-3">
        {results.map((r, i) => (
          <ResultCard key={r.domain} r={r} rank={i + 1} conns={conns} researched={r.researched || researched.has(r.domain)} rep={rep} />
        ))}
      </ol>
    </section>
  );
}

/* ---------------------------------------------------------------- one company */

function latestHit(r: ScreenerResult): Hit | null {
  return r.matched.flatMap((m) => m.hits).sort((a, b) => (b.date ?? "").localeCompare(a.date ?? ""))[0] ?? null;
}

function ResultCard({ r, rank, conns, researched, rep }: { r: ScreenerResult; rank: number; conns: Connection[]; researched: boolean; rep: string | null }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const ways: WayIn[] = useMemo(() => waysIn(conns, r.name, r.domain), [conns, r.name, r.domain]);
  const current = ways.filter((w) => w.kind === "current");
  const hit = latestHit(r);
  const total = r.matched.reduce((n, m) => n + m.count, 0);
  const research = async () => {
    setBusy(true);
    try {
      const run = await api.startRun({ domain: r.domain, mode: "full", rep_id: rep });
      toast(`Researching ${r.name}. This takes about 15 minutes.`);
      router.push(`/runs/${run.run_id}`);
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not start research.", { tone: "warning" });
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className="rounded-xl border border-border bg-card p-4 sm:p-5">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
        <div className="flex min-w-0 flex-1 gap-3.5">
          <div className="flex flex-col items-center gap-1.5">
            <CompanyLogo domain={r.domain} name={r.name} size="xl" />
            <span className="num text-[12px] text-muted-foreground" title={r.fortune_rank ? `Fortune ${r.fortune_rank}` : undefined}>
              #{rank}
            </span>
          </div>
          <div className="min-w-0 flex-1 space-y-2">
            <div>
              <h3 className="text-[18px] font-semibold leading-tight">{r.name}</h3>
              <p className="text-[13px] text-muted-foreground">{[r.industry, r.fortune_rank ? `Fortune ${r.fortune_rank}` : null].filter(Boolean).join(" · ")}</p>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {r.matched.map((m) => (
                <SignalChip key={m.signal} signal={m.signal} label={m.label} count={m.count} />
              ))}
            </div>
            {hit ? (
              <div className="space-y-1.5">
                <p className="text-[15px] leading-snug">{hit.text}</p>
                <SourceLink url={hit.url} date={hit.date} />
                {hit.person ? <PersonLine name={hit.person.name} title={hit.person.title} photo={hit.person.photo} linkedin={hit.person.linkedin} started={hit.person.started_on} /> : null}
              </div>
            ) : null}
            {ways.length ? (
              <div className="flex items-center gap-2 pt-0.5">
                <span className="flex -space-x-1.5">
                  {ways.slice(0, 3).map((w) => (
                    <Face key={w.person.id} name={w.person.name} src={w.person.enriched?.pic} size={22} className="ring-2 ring-card" />
                  ))}
                </span>
                <span className="text-[13px] font-medium text-success">
                  {current.length
                    ? `You know ${current.length === 1 ? current[0].person.name : `${current.length} people`} there`
                    : `${ways.length === 1 ? ways[0].person.name : `${ways.length} people`} used to work there`}
                </span>
              </div>
            ) : null}
          </div>
        </div>
        <div className="flex shrink-0 gap-2 sm:flex-col sm:items-stretch sm:pt-1">
          {researched ? (
            <Link href={`/accounts/${r.domain}`} className={cn(primaryBtn, "flex-1 sm:flex-none")}>
              Open plan <ArrowRight className="size-4" />
            </Link>
          ) : (
            <button type="button" onClick={research} disabled={busy} className={cn(primaryBtn, "flex-1 bg-foreground text-background hover:bg-foreground/85 sm:flex-none")}>
              {busy ? <Loader2 className="size-4 animate-spin" /> : <Search className="size-4" />} Research
            </button>
          )}
          <TrackButton domain={r.domain} name={r.name} />
        </div>
      </div>
      {total > 1 ? (
        <div className="mt-3 border-t border-border pt-2">
          <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="inline-flex items-center gap-1 text-[13px] text-muted-foreground hover:text-foreground">
            <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} /> Everything we found ({total})
          </button>
          {open ? (
            <div className="mt-2 space-y-4">
              {r.matched.map((m) => (
                <div key={m.signal} className="space-y-2">
                  <p className="text-[13px] font-medium">
                    <span aria-hidden>{signalEmoji(m.signal)}</span> {m.label}
                  </p>
                  <ul className="space-y-2.5 border-l border-border pl-3">
                    {m.hits.map((h, i) => (
                      <li key={i} className="space-y-1">
                        <p className="text-[14px] leading-snug">{h.text}</p>
                        {h.quote && !h.person ? <p className="line-clamp-2 text-[13px] italic text-muted-foreground">&ldquo;{cleanQuote(h.quote)}&rdquo;</p> : null}
                        <SourceLink url={h.url} date={h.date} />
                      </li>
                    ))}
                    {m.count > m.hits.length ? <li className="text-[12px] text-muted-foreground">and {m.count - m.hits.length} more</li> : null}
                  </ul>
                </div>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}
