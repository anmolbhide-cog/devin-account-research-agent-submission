"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { ArrowLeft, ArrowRight, Check, History, Loader2, Play } from "lucide-react";
import { isReadOnlyError } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { useCurrentRep } from "@/lib/current-rep";
import { toast } from "@/lib/toast";
import {
  labelWords,
  patterns,
  patternsUseFixtures,
  precisionWords,
  seenAtWords,
  type DealPattern,
  type PatternScreen,
  type PatternScreenRow,
  type PatternUniverse,
  type ScreenParams,
} from "@/lib/patterns";
import { CompanyLogo } from "@/components/company-logo";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { PatternTag } from "@/components/hierarchy/patterns-section";
import { signalInfo } from "@/components/hierarchy/model";
import { primaryBtn, SampleNote, shortDate } from "./bits";
import { SourceLink } from "./signal-bits";
import { TrackButton } from "./track-button";
import { cn } from "@/lib/utils";

const UNIVERSES: { value: PatternUniverse; label: string; long: string }[] = [
  { value: "watchlist", label: "Watchlist", long: "the efficiency watchlist, hottest first" },
  { value: "fortune1000", label: "Fortune 1000", long: "the Fortune 1000, by rank" },
  { value: "domains", label: "Domains", long: "companies you name" },
];
const LIMITS = ["25", "50", "100"];
const MAX_CREDITS = 40;

/** Deal patterns inside Find companies: pick a pattern learned from past deals, run it over a universe, read who shows it now. */
export function DealPatterns({ screenId, onScreen, initialPattern }: { screenId: string | null; onScreen: (id: string | null) => void; initialPattern?: string | null }) {
  const { id: rep } = useCurrentRep();
  const doc = useApi(() => patterns.doc(), []);
  const rows = useMemo(() => doc.data?.patterns ?? [], [doc.data]);
  const [picked, setPicked] = useState<string | null>(initialPattern ?? null);
  const pattern = rows.find((p) => p.id === picked) ?? rows[0] ?? null;
  const [universe, setUniverse] = useState<PatternUniverse>("watchlist");
  const [limit, setLimit] = useState("25");
  const [domains, setDomains] = useState("");
  const [tick, setTick] = useState(0);
  const recent = useApi(() => patterns.screens(rep), [rep, tick], { enabled: !!rep });
  const [starting, setStarting] = useState(false);

  const params: ScreenParams | null = pattern
    ? {
        pattern_id: pattern.id,
        universe,
        limit: parseInt(limit, 10),
        domains: universe === "domains" ? domains.split(/[\s,]+/).map((d) => d.trim().toLowerCase()).filter(Boolean) : [],
        max_credits: MAX_CREDITS,
        rep,
      }
    : null;
  const ready = !!params && (params.universe !== "domains" || (params.domains?.length ?? 0) > 0);

  const run = async () => {
    if (!params) return;
    setStarting(true);
    try {
      const r = await patterns.start(params);
      onScreen(r.id);
      setTick((t) => t + 1);
      setTimeout(() => document.getElementById("pattern-screen")?.scrollIntoView({ behavior: "smooth", block: "start" }), 150);
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not start the search.", { tone: "warning" });
    } finally {
      setStarting(false);
    }
  };

  return (
    <div className="space-y-8">
      <section className="space-y-4" aria-labelledby="pattern-pick">
        <div>
          <h2 id="pattern-pick" className="text-[18px] font-semibold tracking-tight">
            Which pattern
          </h2>
          <p className="text-[14px] text-muted-foreground">
            Combinations of signals that came before past Devin deals, strongest first. Pick one; the search looks for companies showing it in the last six months.
            {doc.data?.generated_at ? ` Learned from ${doc.data.universe.customers} customers and ${doc.data.universe.controls} lookalikes.` : ""}
          </p>
        </div>
        <ErrorBanner error={doc.error} />
        {doc.loading && !doc.data ? <Loading rows={3} /> : null}
        {doc.data && !rows.length ? <EmptyState title="No pattern measured yet" description="Patterns appear once customer and lookalike dossiers have been compared (ara signals patterns)." /> : null}
        <div className="grid gap-3 sm:grid-cols-2">
          {rows.slice(0, 8).map((p) => (
            <PatternPick key={p.id} p={p} on={pattern?.id === p.id} onPick={() => setPicked(p.id)} />
          ))}
        </div>
      </section>

      <section className="space-y-4 rounded-xl border border-border bg-card p-4 sm:p-5" aria-label="Search settings">
        <div className="grid gap-3 sm:grid-cols-[112px_1fr] sm:items-center">
          <span className="text-[13px] font-medium text-muted-foreground">Look at</span>
          <SegmentedControl label="Which companies" options={UNIVERSES.map((u) => ({ value: u.value, label: u.label }))} value={universe} onValueChange={(v) => setUniverse(v as PatternUniverse)} className="w-full sm:max-w-[380px]" />
          {universe === "domains" ? (
            <>
              <span className="text-[13px] font-medium text-muted-foreground">Domains</span>
              <textarea
                value={domains}
                onChange={(e) => setDomains(e.target.value)}
                rows={2}
                placeholder="ford.com, capitalone.com"
                className="w-full rounded-lg border border-border bg-background px-3 py-2 text-[14px] sm:max-w-[440px]"
                aria-label="Company domains, one per line or comma-separated"
              />
            </>
          ) : (
            <>
              <span className="text-[13px] font-medium text-muted-foreground">How many</span>
              <SegmentedControl label="How many companies" options={LIMITS.map((l) => ({ value: l, label: `Top ${l}` }))} value={limit} onValueChange={setLimit} className="w-full sm:max-w-[300px]" />
            </>
          )}
        </div>
        <div className="flex flex-col gap-3 border-t border-border pt-4 sm:flex-row sm:items-center">
          <p className="min-w-0 flex-1 text-[14px] leading-snug text-muted-foreground">
            {pattern ? (
              <>
                <span className="font-medium text-foreground">{pattern.name}</span> over {UNIVERSES.find((u) => u.value === universe)?.long}. Stops at {MAX_CREDITS} Crustdata credits; headcount comes from the weekly refresh for free.
              </>
            ) : (
              "Pick a pattern."
            )}
          </p>
          <button type="button" onClick={run} disabled={!ready || starting} className={cn(primaryBtn, "w-full sm:w-auto")}>
            {starting ? <Loader2 className="size-4 animate-spin" /> : <Play className="size-4" />} Run
          </button>
        </div>
      </section>

      <RecentScreens rows={recent.data ?? []} active={screenId} onOpen={onScreen} />

      {screenId ? <ScreenView id={screenId} rep={rep} onBack={() => onScreen(null)} onFinished={() => setTick((t) => t + 1)} /> : null}
    </div>
  );
}

function PatternPick({ p, on, onPick }: { p: DealPattern; on: boolean; onPick: () => void }) {
  const seen = seenAtWords(p);
  return (
    <button
      type="button"
      role="radio"
      aria-checked={on}
      onClick={onPick}
      className={cn(
        "flex w-full gap-3 rounded-xl border p-4 text-left transition-colors focus-visible:outline-2 focus-visible:outline-ring",
        on ? "border-primary bg-primary/[0.06]" : "border-border bg-card hover:bg-muted/60",
      )}
    >
      <span className="flex shrink-0 items-center gap-0.5 text-[20px] leading-none" aria-hidden>
        {p.features.map((f, i) => (
          <span key={f} className="inline-flex items-center gap-0.5">
            {i > 0 ? <span className="text-[10px] text-muted-foreground">{p.ordered ? "→" : "+"}</span> : null}
            <span>{signalInfo(f).emoji}</span>
          </span>
        ))}
      </span>
      <span className="min-w-0 flex-1 space-y-1">
        <span className="flex items-start justify-between gap-2">
          <span className="text-[15px] font-semibold leading-snug">{p.name}</span>
          <span className="flex shrink-0 items-center gap-2">
            <PatternTag label={p.label} />
            <span className={cn("flex size-5 items-center justify-center rounded-full border", on ? "border-primary bg-primary text-primary-foreground" : "border-border bg-background")}>
              {on ? <Check className="size-3.5" strokeWidth={3} /> : null}
            </span>
          </span>
        </span>
        <span className="block text-[13px] leading-snug">
          <span className="font-medium">{precisionWords(p)}</span>
          {seen ? <span className="text-muted-foreground">; {seen}</span> : null}
        </span>
        <span className="block text-[12px] leading-snug text-muted-foreground" title={labelWords(p.label).help}>
          {p.plain}
        </span>
      </span>
    </button>
  );
}

function RecentScreens({ rows, active, onOpen }: { rows: PatternScreen[]; active: string | null; onOpen: (id: string | null) => void }) {
  const [open, setOpen] = useState(false);
  if (!rows.length) return null;
  const shown = open ? rows : rows.slice(0, 3);
  return (
    <section className="space-y-2" aria-labelledby="recent-screens">
      <h2 id="recent-screens" className="flex items-center gap-1.5 text-[13px] font-medium text-muted-foreground">
        <History className="size-3.5" /> Recent pattern searches
      </h2>
      <ul className="divide-y divide-border rounded-xl border border-border bg-card">
        {shown.map((r) => (
          <li key={r.id}>
            <button type="button" onClick={() => onOpen(r.id)} aria-current={active === r.id || undefined} className={cn("flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-muted/60", active === r.id && "bg-muted")}>
              <span className="min-w-0 flex-1 truncate text-[14px]">
                {r.pattern_name} · {UNIVERSES.find((u) => u.value === r.params.universe)?.label ?? r.params.universe}
              </span>
              <span className="shrink-0 text-[12px] text-muted-foreground">
                {r.status === "done" || r.status === "capped" ? `${r.matched ?? r.results?.length ?? 0} found` : r.status === "failed" ? "Failed" : "Running"}
                {r.started_at ? ` · ${shortDate(r.started_at)}` : ""}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {rows.length > 3 ? (
        <button type="button" onClick={() => setOpen((o) => !o)} className="text-[13px] text-muted-foreground hover:text-foreground">
          {open ? "Show fewer" : `Show all ${rows.length}`}
        </button>
      ) : null}
    </section>
  );
}

function ScreenView({ id, rep, onBack, onFinished }: { id: string; rep: string | null; onBack: () => void; onFinished: () => void }) {
  const [screen, setScreen] = useState<PatternScreen | null>(null);
  const [error, setError] = useState<{ status: number; message: string } | null>(null);
  const cb = useRef(onFinished);
  cb.current = onFinished;
  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    setScreen(null);
    setError(null);
    const tick = async () => {
      try {
        const s = await patterns.screen(id, rep);
        if (!alive) return;
        setScreen(s);
        if (s.status === "queued" || s.status === "running") timer = setTimeout(tick, 1500);
        else cb.current();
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

  const back = (
    <button type="button" onClick={onBack} className="inline-flex items-center gap-1.5 text-[13px] text-muted-foreground hover:text-foreground">
      <ArrowLeft className="size-3.5" /> Back to patterns
    </button>
  );
  if (error) return <div className="space-y-3">{back}<ErrorBanner error={error} /></div>;
  if (!screen) return <div id="pattern-screen" className="scroll-mt-6"><Loading rows={4} /></div>;
  const working = screen.status === "queued" || screen.status === "running";
  const results = screen.results ?? [];
  const pct = screen.progress.total ? Math.round((100 * screen.progress.done) / screen.progress.total) : 0;
  return (
    <section id="pattern-screen" className="scroll-mt-6 space-y-4" aria-labelledby="screen-title" aria-busy={working}>
      {back}
      <div className="space-y-1">
        <h2 id="screen-title" className="text-[22px] font-semibold tracking-tight">
          {working ? "Searching…" : screen.status === "failed" ? "The search failed" : `${results.length} ${results.length === 1 ? "company shows" : "companies show"} this pattern`}
        </h2>
        <p className="text-[13px] text-muted-foreground">
          {screen.pattern_name} · {UNIVERSES.find((u) => u.value === screen.params.universe)?.long ?? screen.params.universe}
          {screen.companies !== null ? ` · ${screen.companies} checked` : ""}
          {screen.credits_used !== null ? ` · ${Math.round(screen.credits_used * 10) / 10} credits` : ""}
          {screen.window_end ? ` · as of ${shortDate(screen.window_end, true)}` : ""}
        </p>
      </div>
      {screen.fixture || patternsUseFixtures() ? <SampleNote>Sample results from saved research. A live search replaces them once the API is running.</SampleNote> : null}
      {working ? (
        <div className="space-y-2 rounded-xl border border-border bg-card p-4">
          <div className="flex items-baseline justify-between text-[14px]">
            <span>
              Checked <span className="num font-medium">{screen.progress.done}</span> of {screen.progress.total} companies
            </span>
            <span className="num text-muted-foreground">{pct}%</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
            <div className="h-full rounded-full bg-primary transition-[width] duration-700" style={{ width: `${Math.max(3, pct)}%` }} />
          </div>
        </div>
      ) : null}
      {screen.notes?.map((n) => (
        <SampleNote key={n}>{n}</SampleNote>
      ))}
      {screen.status === "failed" ? <ErrorBanner error={{ status: 0, message: screen.error ?? "Something went wrong." }} /> : null}
      {!working && screen.status !== "failed" && !results.length ? <EmptyState title="No company shows this pattern right now" description="Try a bigger set of companies, or a pattern with more customers behind it." /> : null}
      <ol className="space-y-3">
        {results.map((r) => (
          <MatchCard key={r.domain} r={r} />
        ))}
      </ol>
    </section>
  );
}

function MatchCard({ r }: { r: PatternScreenRow }) {
  return (
    <li className="rounded-xl border border-border bg-card p-4 sm:p-5">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
        <div className="flex min-w-0 flex-1 gap-3.5">
          <CompanyLogo domain={r.domain} name={r.name} size="xl" />
          <div className="min-w-0 flex-1 space-y-2">
            <div>
              <h3 className="text-[18px] font-semibold leading-tight">{r.name}</h3>
              <p className="text-[13px] text-muted-foreground">{[r.industry, r.fortune_rank ? `Fortune ${r.fortune_rank}` : null].filter(Boolean).join(" · ")}</p>
            </div>
            <p className="text-[14px] font-medium">Matches the pattern as of {shortDate(r.matched_on, true)}</p>
            <ol className="space-y-1.5 border-l border-border pl-3 text-[14px]">
              {r.events.map((e, i) => (
                <li key={i} className="leading-snug">
                  <span aria-hidden className="mr-1">
                    {signalInfo(e.feature).emoji}
                  </span>
                  <span className="font-medium">{e.label}:</span> {e.title} <SourceLink url={e.url} date={e.date} />
                  {e.quote ? <p className="mt-0.5 line-clamp-2 text-[13px] italic text-muted-foreground">&ldquo;{e.quote}&rdquo;</p> : null}
                </li>
              ))}
            </ol>
          </div>
        </div>
        <div className="flex shrink-0 gap-2 sm:flex-col sm:items-stretch sm:pt-1">
          <Link href={`/accounts/${r.domain}`} className={cn(primaryBtn, "flex-1 sm:flex-none")}>
            Open plan <ArrowRight className="size-4" />
          </Link>
          <TrackButton domain={r.domain} name={r.name} />
        </div>
      </div>
    </li>
  );
}
