"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { ArrowLeft, BellOff, ChevronDown, ChevronRight, FileText, Info, Loader2, RefreshCw, Sparkles } from "lucide-react";
import { useApi } from "@/lib/use-api";
import { useCurrentRep } from "@/lib/current-rep";
import { toast } from "@/lib/toast";
import { RELEVANCE_RULES, screenerUsesFixtures, tracker, windowWords, type ScreenWindow, type TrackedCompany, type TrackerUpdate, type UpdatesFeed } from "@/lib/screener";
import { matchPatterns, patterns, precisionWords, type PatternMatch, type PatternsDoc } from "@/lib/patterns";
import { refreshTracker, useTracker } from "@/lib/use-tracker";
import { CompanyLogo } from "@/components/company-logo";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { PatternTag } from "@/components/hierarchy/patterns-section";
import { signalInfo } from "@/components/hierarchy/model";
import { SampleNote, secondaryBtn, shortDate } from "./bits";
import { cleanQuote, PersonLine, signalEmoji, SignalChip, SourceLink } from "./signal-bits";
import { TrackButton } from "./track-button";
import { cn } from "@/lib/utils";

/** Deal patterns a company's feed satisfies. The feed is read over its longest window (90 days) whatever the rep is
 *  looking at, because a pattern is two or three events spread over months. */
function feedEvents(f: UpdatesFeed | null | undefined) {
  return (f?.updates ?? []).map((u) => ({ signal: u.signal, date: u.date, title: u.title, url: u.source.url }));
}

function usePatternMatches(rep: string | null, domain: string, name: string | null | undefined): { matches: PatternMatch[]; doc: PatternsDoc | null } {
  const doc = useApi(() => patterns.doc(), []);
  const long = useApi(() => tracker.updates(rep, domain, "90d", name), [rep, domain], { enabled: !!rep });
  const matches = useMemo(() => matchPatterns(feedEvents(long.data), doc.data, long.data?.checked_at ?? undefined), [long.data, doc.data]);
  return { matches, doc: doc.data };
}

/** "Matches pattern X as of <date>": the top update of a tracked company's feed, above every single signal. */
export function PatternMatchCard({ m, compact }: { m: PatternMatch; compact?: boolean }) {
  const p = m.pattern;
  return (
    <li className={cn("space-y-2.5 rounded-xl border border-primary/60 bg-card p-4 sm:p-5", compact && "p-3")}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex h-6 items-center gap-1 rounded-full bg-primary/10 px-2 text-[12px] font-medium text-foreground">
          <Sparkles className="size-3.5" aria-hidden /> Deal pattern
        </span>
        <PatternTag label={p.label} />
        <span className="ml-auto text-[12px] text-muted-foreground">as of {shortDate(m.matched_on, true)}</span>
      </div>
      <p className="text-[16px] font-medium leading-snug">Matches pattern: {p.name}</p>
      <ol className="space-y-1 border-l border-border pl-3 text-[14px]">
        {m.events.map((e, i) => (
          <li key={i} className="leading-snug">
            <span aria-hidden className="mr-1">
              {signalInfo(e.feature).emoji}
            </span>
            {e.title || signalInfo(e.feature).title} <SourceLink url={e.url} date={e.date} />
          </li>
        ))}
      </ol>
      <p className="rounded-md bg-muted px-3 py-2 text-[13px] leading-snug">
        <span className="font-medium">Why this matters: </span>
        <span className="text-muted-foreground">
          {precisionWords(p)}; a completed pattern outranks any single update.{" "}
          <Link href={`/signals`} className="underline decoration-border hover:text-foreground">
            How it was measured
          </Link>
          .
        </span>
      </p>
    </li>
  );
}

const FEED_WINDOWS = [
  { value: "7d", label: "Week" },
  { value: "30d", label: "Month" },
  { value: "90d", label: "3 months" },
];

export function NewBadge({ n, className }: { n: number; className?: string }) {
  if (!n) return null;
  return <span className={cn("inline-flex h-5 shrink-0 items-center rounded-full bg-primary px-2 text-[11px] font-semibold text-primary-foreground", className)}>{n} new</span>;
}

/** "What counts as relevant": the tracker's rules in plain words. */
export function RelevanceExplainer() {
  return (
    <Popover>
      <PopoverTrigger className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[13px] text-muted-foreground hover:bg-muted hover:text-foreground">
        <Info className="size-3.5" aria-hidden /> What counts as relevant
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[min(92vw,380px)] space-y-2 text-[13px]">
        <p className="font-medium">An update shows up when all of these are true</p>
        <ol className="list-decimal space-y-1.5 pl-4 text-muted-foreground">
          {RELEVANCE_RULES.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ol>
        <p className="text-[12px] text-muted-foreground">Anything else lands under &ldquo;Filtered out&rdquo; with the reason, so you can see what was dropped.</p>
      </PopoverContent>
    </Popover>
  );
}

/** Tracking: the companies a rep follows, and each one's feed of signal updates. */
export function Tracking({ company, onOpen }: { company: string | null; onOpen: (domain: string | null) => void }) {
  if (company) return <CompanyFeed domain={company} onBack={() => onOpen(null)} />;
  return <TrackedList onOpen={onOpen} />;
}

function TrackedList({ onOpen }: { onOpen: (domain: string) => void }) {
  const { companies, loading, error } = useTracker();
  const sorted = [...(companies ?? [])].sort((a, b) => b.new_updates - a.new_updates || (b.top_update?.date ?? "").localeCompare(a.top_update?.date ?? "") || a.name.localeCompare(b.name));
  return (
    <section className="space-y-4" aria-labelledby="tracked-title">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h2 id="tracked-title" className="text-[18px] font-semibold tracking-tight">
            Companies you track
          </h2>
          <p className="text-[14px] text-muted-foreground">What changed at each one in the last month, limited to the five deal signals.</p>
        </div>
        <RelevanceExplainer />
      </div>
      {screenerUsesFixtures() && companies?.length ? <SampleNote>Sample updates from saved research. Tracking is kept in this browser until the tracker service is running.</SampleNote> : null}
      {error ? <ErrorBanner error={{ status: 0, message: error }} /> : null}
      {loading ? <Loading rows={3} /> : null}
      {companies && !companies.length ? (
        <EmptyState title="You are not tracking any company yet" description="Press Track on a company in Find companies, on an account plan or on My network. Updates on its deal signals show up here." />
      ) : null}
      {sorted.length ? (
        <ul className="divide-y divide-border rounded-xl border border-border bg-card">
          {sorted.map((c) => (
            <TrackedRow key={c.domain} c={c} onOpen={() => onOpen(c.domain)} />
          ))}
        </ul>
      ) : null}
    </section>
  );
}

function TrackedRow({ c, onOpen }: { c: TrackedCompany; onOpen: () => void }) {
  const { id: rep } = useCurrentRep();
  const { matches } = usePatternMatches(rep, c.domain, c.name);
  const top = matches[0];
  return (
    <li>
      <button type="button" onClick={onOpen} className="flex w-full items-center gap-3 px-4 py-3.5 text-left transition-colors hover:bg-muted/60">
        <CompanyLogo domain={c.domain} name={c.name} size="lg" />
        <span className="min-w-0 flex-1 space-y-0.5">
          <span className="flex items-center gap-2">
            <span className="truncate text-[16px] font-semibold">{c.name}</span>
            <NewBadge n={c.new_updates} />
          </span>
          {top ? (
            <span className="flex min-w-0 items-baseline gap-1.5 text-[14px] leading-snug">
              <Sparkles className="size-3.5 shrink-0 translate-y-0.5 text-primary" aria-hidden />
              <span className="line-clamp-2 min-w-0">
                Matches pattern: {top.pattern.name} <span className="text-muted-foreground">as of {shortDate(top.matched_on, true)}</span>
              </span>
            </span>
          ) : c.top_update ? (
            <span className="flex min-w-0 items-baseline gap-1.5 text-[14px] leading-snug">
              <span aria-hidden className="shrink-0">
                {signalEmoji(c.top_update.signal)}
              </span>
              <span className="line-clamp-2 min-w-0">{c.top_update.title}</span>
            </span>
          ) : (
            <span className="block text-[14px] text-muted-foreground">Nothing relevant in the last month.</span>
          )}
          <span className="block text-[12px] text-muted-foreground">
            {c.top_update?.date ? `${shortDate(c.top_update.date, true)} · ` : ""}
            {c.last_checked ? `checked ${shortDate(c.last_checked)}` : "not checked yet"}
          </span>
        </span>
        <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden />
      </button>
    </li>
  );
}

/* ---------------------------------------------------------------- one company's feed */

function CompanyFeed({ domain, onBack }: { domain: string; onBack: () => void }) {
  const { id: rep } = useCurrentRep();
  const { companies, isTracked, toggle } = useTracker();
  const known = companies?.find((c) => c.domain === domain);
  const [win, setWin] = useState<ScreenWindow>("30d");
  const feed = useApi(() => tracker.updates(rep, domain, win, known?.name), [rep, domain, win], { enabled: !!rep });
  const [checking, setChecking] = useState(false);
  const [showFiltered, setShowFiltered] = useState(false);

  /* Opening the feed marks its updates as seen (the badge clears on the list and in the nav). */
  const marked = useRef<string | null>(null);
  useEffect(() => {
    if (!feed.data || !rep || marked.current === domain) return;
    marked.current = domain;
    tracker.markSeen(rep, domain);
    void refreshTracker(rep);
  }, [feed.data, rep, domain]);

  const check = async () => {
    setChecking(true);
    try {
      const ok = await tracker.check(rep, domain);
      if (ok === null) toast("Sample data: checking for new updates needs the live tracker service.", { tone: "warning" });
      else {
        feed.reload();
        void refreshTracker(rep);
        toast("Checked. The feed is up to date.");
      }
    } catch (e) {
      toast(e instanceof Error ? e.message : "Could not check now.", { tone: "warning" });
    } finally {
      setChecking(false);
    }
  };
  const untrack = async () => {
    const nowTracked = await toggle(domain, known?.name ?? feed.data?.name);
    if (!nowTracked) onBack();
  };

  const f = feed.data;
  const name = f?.name ?? known?.name ?? domain;
  const tracked = isTracked(domain);
  const updates = f?.updates ?? [];
  const suppressed = f?.suppressed ?? [];
  const { matches } = usePatternMatches(rep, domain, name);

  return (
    <section className="space-y-5" aria-labelledby="feed-title">
      <button type="button" onClick={onBack} className="inline-flex items-center gap-1.5 text-[13px] text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-3.5" /> All tracked companies
      </button>

      <header className="flex flex-wrap items-start gap-3">
        <CompanyLogo domain={domain} name={name} size="xl" />
        <div className="min-w-0 flex-1">
          <h2 id="feed-title" className="text-[22px] font-semibold leading-tight tracking-tight">
            {name}
          </h2>
          <p className="text-[13px] text-muted-foreground">
            Deal-signal updates in the {windowWords(win)}
            {f?.checked_at ? ` · checked ${shortDate(f.checked_at, true)}` : ""}
          </p>
        </div>
        <div className="flex w-full flex-wrap gap-2 sm:w-auto">
          {companies && !tracked ? <TrackButton domain={domain} name={name} className="flex-1 sm:flex-none" /> : null}
          <button type="button" onClick={check} disabled={checking} className={cn(secondaryBtn, "flex-1 sm:flex-none")}>
            {checking ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />} Check now
          </button>
          <Link href={`/accounts/${domain}`} className={cn(secondaryBtn, "flex-1 sm:flex-none")}>
            <FileText className="size-4" /> Plan
          </Link>
        </div>
      </header>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <SegmentedControl label="Timeframe" options={FEED_WINDOWS} value={win} onValueChange={(v) => setWin(v as ScreenWindow)} className="min-w-[240px]" />
        <RelevanceExplainer />
      </div>

      {f?.fixture ? <SampleNote>Sample updates built from saved research. The live tracker replaces them once it is running.</SampleNote> : null}
      <ErrorBanner error={feed.error} />
      {feed.loading && !f ? <Loading rows={4} /> : null}

      {matches.length ? (
        <ol className="space-y-3" aria-label="Deal patterns this company matches">
          {matches.slice(0, 2).map((m) => (
            <PatternMatchCard key={m.pattern.id} m={m} />
          ))}
        </ol>
      ) : null}

      {f && !updates.length && !matches.length ? (
        <EmptyState
          title={`Nothing relevant in the ${windowWords(win)}`}
          description={suppressed.length ? `${suppressed.length} ${suppressed.length === 1 ? "item was" : "items were"} filtered out; see why below.${win !== "90d" ? " Or look at a longer timeframe." : ""}` : win !== "90d" ? "Try a longer timeframe." : "We will show new updates here when a signal turns up."}
        />
      ) : null}

      <ol className="space-y-3">
        {updates.map((u) => (
          <UpdateCard key={u.id} u={u} />
        ))}
      </ol>

      {suppressed.length ? (
        <div className="rounded-xl border border-border">
          <button type="button" onClick={() => setShowFiltered((o) => !o)} aria-expanded={showFiltered} className="flex w-full items-center gap-1.5 px-4 py-3 text-left text-[14px] text-muted-foreground hover:text-foreground">
            <ChevronDown className={cn("size-4 transition-transform", showFiltered && "rotate-180")} />
            Filtered out ({suppressed.length})
            <span className="ml-auto hidden text-[12px] sm:inline">Found, but not counted as relevant</span>
          </button>
          {showFiltered ? (
            <ul className="divide-y divide-border border-t border-border">
              {suppressed.map((s, i) => (
                <li key={i} className="space-y-0.5 px-4 py-2.5">
                  <p className="text-[14px] leading-snug">{s.title}</p>
                  <p className="text-[13px] leading-snug text-muted-foreground">{s.reason}</p>
                  {s.url || s.date ? <SourceLink url={s.url} date={s.date} /> : null}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      {tracked ? (
        <div className="border-t border-border pt-4">
          <button type="button" onClick={untrack} className="inline-flex items-center gap-1.5 text-[13px] text-muted-foreground hover:text-danger">
            <BellOff className="size-3.5" /> Stop tracking {name}
          </button>
        </div>
      ) : null}
    </section>
  );
}

function UpdateCard({ u }: { u: TrackerUpdate }) {
  const why = u.relevance.reasons.slice(0, 2).join(". ");
  return (
    <li className={cn("space-y-2.5 rounded-xl border bg-card p-4 sm:p-5", u.new ? "border-primary/50" : "border-border")}>
      <div className="flex flex-wrap items-center gap-2">
        <SignalChip signal={u.signal} label={u.label} />
        {u.new ? <span className="inline-flex h-5 items-center rounded-full bg-primary px-2 text-[11px] font-semibold text-primary-foreground">New</span> : null}
        <span className="ml-auto text-[12px] text-muted-foreground">{u.date ? shortDate(u.date, true) : ""}</span>
      </div>
      <p className="text-[16px] font-medium leading-snug">{u.title}</p>
      {u.detail ? <p className="text-[14px] leading-snug text-muted-foreground">{u.detail}</p> : null}
      {u.source.quote && !u.people.length ? (
        <blockquote cite={u.source.url ?? undefined} className="line-clamp-3 border-l-2 border-border pl-3 text-[13px] italic leading-relaxed text-muted-foreground">
          &ldquo;{cleanQuote(u.source.quote)}&rdquo;
        </blockquote>
      ) : null}
      {u.source.url ? <SourceLink url={u.source.url} date={null} /> : null}
      {u.people.length ? (
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          {u.people.map((p) => (
            <PersonLine key={p.name} name={p.name} title={p.title} photo={p.photo} linkedin={p.linkedin} started={p.started_on} />
          ))}
        </div>
      ) : null}
      {why ? (
        <p className="rounded-md bg-muted px-3 py-2 text-[13px] leading-snug">
          <span className="font-medium">Why this matters: </span>
          <span className="text-muted-foreground">{why}.</span>
        </p>
      ) : null}
    </li>
  );
}
