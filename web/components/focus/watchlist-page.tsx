"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, ChevronDown, Loader2, Search, Users } from "lucide-react";
import { api, isReadOnlyError, type WatchCompany, type WatchTier } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { useCurrentRep } from "@/lib/current-rep";
import { toast } from "@/lib/toast";
import { waysIn, type WayIn } from "@/lib/ways-in";
import { CompanyLogo } from "@/components/company-logo";
import { Face } from "@/components/person-face";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Change, compactNum, hostName, primaryBtn, SampleNote, shortDate, TierBadge } from "./bits";
import { useRepNetwork } from "./use-network";
import { TrackButton } from "./track-button";
import { cn } from "@/lib/utils";

const TIERS = [
  { value: "", label: "All" },
  { value: "hot", label: "Hot" },
  { value: "warm", label: "Warm" },
  { value: "watch", label: "Watch" },
];

/** The weekly efficiency-pressure ranking (GET /watchlist): the default result on Find companies until the rep runs
 *  a search of their own. One card per company, one action per card. */
export function EfficiencyList() {
  const { id: rep } = useCurrentRep();
  const [tier, setTier] = useState<WatchTier | "">("");
  const [onlyWarm, setOnlyWarm] = useState(false);
  const wl = useApi(() => api.watchlist({ limit: 50 }), []);
  const accounts = useApi(() => api.accounts(), []);
  const { payload: net } = useRepNetwork(rep);
  const conns = useMemo(() => net?.connections ?? [], [net]);

  const researched = useMemo(() => new Set((accounts.data ?? []).filter((a) => a.latest_run || a.run_count > 0).map((a) => a.account.domain)), [accounts.data]);
  const rows = useMemo(() => {
    const all = (wl.data?.companies ?? []).map((c) => ({ c, ways: waysIn(conns, c.name, c.domain), researched: c.researched || researched.has(c.domain) }));
    return all.filter((r) => (!tier || r.c.tier === tier) && (!onlyWarm || r.ways.length > 0));
  }, [wl.data, conns, researched, tier, onlyWarm]);
  const warmCount = useMemo(() => (wl.data?.companies ?? []).filter((c) => waysIn(conns, c.name, c.domain).length).length, [wl.data, conns]);

  return (
    <section className="space-y-4">
      <div className="space-y-1">
        <h2 className="text-[22px] font-semibold tracking-tight">This week&apos;s efficiency pressure</h2>
        <p className="max-w-[62ch] text-[14px] leading-relaxed text-muted-foreground">
          {wl.data?.universe === "fortune1000" || !wl.data ? "Fortune 1000" : wl.data.universe} companies under pressure to do more with fewer engineers, from the weekly refresh
          {wl.data?.refreshed_at ? ` (${shortDate(wl.data.refreshed_at, true)})` : ""}. Run a search above to see your own list instead.
        </p>
      </div>

      {wl.data?.fixture ? <SampleNote>Sample list. The live watchlist replaces it as soon as the scoring service is running.</SampleNote> : null}

      <div className="flex flex-wrap items-center gap-3">
        <SegmentedControl label="Filter by priority" options={TIERS} value={tier} onValueChange={(v) => setTier(v as WatchTier | "")} className="min-w-[260px]" />
        <button
          type="button"
          onClick={() => setOnlyWarm((v) => !v)}
          aria-pressed={onlyWarm}
          className={cn(
            "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-[13px] font-medium transition-colors",
            onlyWarm ? "border-success bg-success-soft text-success" : "border-border text-muted-foreground hover:bg-muted",
          )}
        >
          <Users className="size-3.5" /> Where I know someone{warmCount ? ` (${warmCount})` : ""}
        </button>
      </div>

      {wl.error ? <ErrorBanner error={wl.error} /> : null}
      {wl.loading && !wl.data ? <Loading rows={5} /> : null}
      {wl.data && rows.length === 0 ? (
        <EmptyState title="Nothing matches" description={onlyWarm ? "None of these companies has someone from your network yet. Upload your LinkedIn connections on My network." : "Try another filter."} />
      ) : null}

      <ol className="space-y-3">
        {rows.map((r, i) => (
          <WatchCard key={r.c.domain} rank={i + 1} c={r.c} ways={r.ways} researched={r.researched} rep={rep} />
        ))}
      </ol>
    </section>
  );
}

function WatchCard({ rank, c, ways, researched, rep }: { rank: number; c: WatchCompany; ways: WayIn[]; researched: boolean; rep: string | null }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const research = async () => {
    setBusy(true);
    try {
      const r = await api.startRun({ domain: c.domain, mode: "full", rep_id: rep });
      toast(`Researching ${c.name}. This takes about 15 minutes.`);
      router.push(`/runs/${r.run_id}`);
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not start research.", { tone: "warning" });
    } finally {
      setBusy(false);
    }
  };
  const current = ways.filter((w) => w.kind === "current");
  const h = c.headcount;
  return (
    <li className="rounded-xl border border-border bg-card p-4 transition-shadow hover:shadow-sm sm:p-5">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
        <div className="flex min-w-0 flex-1 gap-3.5">
          <div className="flex flex-col items-center gap-1.5">
            <CompanyLogo domain={c.domain} name={c.name} size="xl" />
            <span className="num text-[12px] text-muted-foreground" title={c.fortune_rank ? `Fortune ${c.fortune_rank}` : undefined}>
              #{rank}
            </span>
          </div>
          <div className="min-w-0 flex-1 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-[18px] font-semibold leading-tight">{c.name}</h2>
              <TierBadge tier={c.tier} />
            </div>
            <p className="text-[15px] leading-snug text-foreground">{c.why_now}</p>
            <p className="flex flex-wrap gap-x-3 gap-y-0.5 text-[13px] text-muted-foreground">
              <span>
                {compactNum(h.now)} people, <Change pct={h.d180_pct} /> in 6 months
              </span>
              {h.eng_now ? (
                <span>
                  {compactNum(h.eng_now)} engineers{h.eng_d180_pct !== null ? <>, <Change pct={h.eng_d180_pct} /></> : null}
                </span>
              ) : null}
              {c.industry ? <span>{c.industry}</span> : null}
            </p>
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
            <Link href={`/accounts/${c.domain}`} className={cn(primaryBtn, "flex-1 sm:flex-none")}>
              Open plan <ArrowRight className="size-4" />
            </Link>
          ) : (
            <button type="button" onClick={research} disabled={busy} className={cn(primaryBtn, "flex-1 bg-foreground text-background hover:bg-foreground/85 sm:flex-none")}>
              {busy ? <Loader2 className="size-4 animate-spin" /> : <Search className="size-4" />} Research
            </button>
          )}
          <TrackButton domain={c.domain} name={c.name} />
        </div>
      </div>
      {c.evidence.length || c.devin_angle ? (
        <div className="mt-3 border-t border-border pt-2">
          <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="inline-flex items-center gap-1 text-[13px] text-muted-foreground hover:text-foreground">
            <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} /> Why we think so
          </button>
          {open ? (
            <div className="mt-2 space-y-2 text-[14px]">
              {c.devin_angle ? (
                <p>
                  <span className="text-muted-foreground">Where Devin helps: </span>
                  {c.devin_angle}
                </p>
              ) : null}
              <ul className="space-y-1.5">
                {c.evidence.map((e, i) => (
                  <li key={i} className="leading-snug">
                    {e.text}
                    {e.quote ? <span className="block text-[13px] italic text-muted-foreground">&ldquo;{e.quote}&rdquo;</span> : null}
                    <span className="block text-[12px] text-muted-foreground">
                      {e.url ? (
                        <a href={e.url} target="_blank" rel="noreferrer" className="underline decoration-border hover:decoration-current">
                          {hostName(e.url)}
                        </a>
                      ) : null}
                      {e.url && e.date ? " · " : null}
                      {e.date ? shortDate(e.date, true) : null}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}
