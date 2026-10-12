"use client";

import { useMemo, useState } from "react";
import { CircleAlert, CircleCheck, ExternalLink, History, ListFilter } from "lucide-react";
import type { Brief, DealEvidence, Signal } from "@/lib/api";
import { fmtDate, hostOf, proseDates, titleCase } from "@/lib/format";
import { ConfidenceChip } from "@/components/confidence-chip";
import { StrengthMeter } from "@/components/score-bar";
import { SignalClassBadge } from "@/components/badges";
import { EmptyState } from "@/components/empty-state";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Guidance } from "@/components/page-header";
import { CompanyLogo } from "@/components/company-logo";
import { Face } from "@/components/person-face";
import { cn } from "@/lib/utils";
import { PersonLink } from "./person-sheet";

const SEARCHED = [
  "modernization and platform programs (press, blogs, filings)",
  "engineering hiring velocity and job descriptions",
  "leadership changes in engineering and AI",
  "GitHub activity and language mix",
  "executive and engineer posts on LinkedIn",
  "earnings call and 10-K language on software and automation",
];

function LabeledChip({ label, children, className }: { label: string; children: React.ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex max-w-full items-start gap-1.5 rounded-md border border-line bg-inset px-2 py-1 text-[12px] leading-4", className)}>
      <span className="shrink-0 text-muted-foreground">{label}</span>
      <span className="min-w-0 text-foreground">{children}</span>
    </span>
  );
}

/** "Seen at 9 of 14 customers before they bought, about 4 months ahead." */
export function dealEvidenceSentence(de: DealEvidence): string | null {
  if (!de.of) return null;
  const months = de.median_lead_days ? Math.max(1, Math.round(de.median_lead_days / 30)) : 0;
  let s = `Seen at ${de.seen_in} of ${de.of} customers before they bought`;
  if (months) s += `, about ${months} month${months === 1 ? "" : "s"} ahead`;
  s += ".";
  if (de.lift && de.lift > 1) s += ` ${de.lift.toFixed(1).replace(/\.0$/, "")}x the rate at lookalikes that did not buy.`;
  return s;
}

/** Past-deal context under a signal: the pattern sentence, then up to three cited customer events ("Itaú: <event> (102 days before)").
 *  Shared by the signal card and the plan page's why-now list. */
export function DealEvidenceBlock({ de, compact, className }: { de: DealEvidence | null | undefined; compact?: boolean; className?: string }) {
  if (!de || !de.of) return null;
  const sentence = dealEvidenceSentence(de);
  const examples = de.examples.slice(0, compact ? 1 : 3);
  return (
    <div className={cn("rounded-md border border-line bg-inset px-2.5 py-2 text-[12px] leading-4", className)}>
      <p className="flex items-start gap-1.5 text-foreground">
        <History className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" aria-hidden />
        <span>
          <span className="text-muted-foreground">Past deals · </span>
          {sentence}
        </span>
      </p>
      {examples.length ? (
        <ul className="mt-1 space-y-0.5 pl-5 text-text-secondary">
          {examples.map((e, i) => (
            <li key={i} className="flex min-w-0 flex-wrap items-baseline gap-x-1">
              <span className="font-medium text-foreground">{e.customer}:</span>
              <span className="min-w-0 truncate" title={e.quote ?? e.title}>
                {e.title}
              </span>
              {e.days_before_buy !== null && e.days_before_buy !== undefined ? (
                <span className="num text-muted-foreground">({e.days_before_buy === 0 ? "the week they bought" : `${e.days_before_buy} days before`})</span>
              ) : null}
              {e.url ? (
                <a href={e.url} target="_blank" rel="noreferrer" className="inline-flex items-center text-muted-foreground hover:text-foreground" aria-label={`Source for ${e.customer}`}>
                  <ExternalLink className="size-3" />
                </a>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function SignalCard({ s, contactName, contactPhoto }: { s: Signal; contactName?: string | null; contactPhoto?: string | null }) {
  const contactId = contactName && s.contact_id ? s.contact_id : null;
  return (
    <article className="card flex flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <SignalClassBadge cls={s.cls} />
        <StrengthMeter n={s.strength} showValue />
        {s.quote_verified ? (
          <span className="inline-flex items-center gap-1 text-[12px] text-success" title="Cog found this exact quote on the source page">
            <CircleCheck className="size-3.5" /> Quote checked
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 text-[12px] text-warning" title="Cog could not find this exact quote on the page; read the source before you use it">
            <CircleAlert className="size-3.5" /> Check the source
          </span>
        )}
        <span className="ml-auto">
          <ConfidenceChip
            confidence={s.confidence}
            evidence={s.evidence}
            extra={[
              { label: "published", value: s.published_at ? fmtDate(s.published_at) : null },
              { label: "verified", value: s.quote_verified ? "quote found verbatim on page" : "quote not verified" },
            ]}
          />
        </span>
      </div>
      <p className="text-[14px] font-medium leading-5">{proseDates(s.claim)}</p>
      <blockquote cite={s.url} className="border-l-2 border-border-strong pl-3">
        <p className="line-clamp-6 text-[12.5px] leading-5 text-text-secondary">{s.quote}</p>
        <footer className="num mt-1.5 flex flex-wrap items-center gap-x-2 text-[11px] text-muted-foreground">
          <a href={s.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-foreground hover:underline">
            <CompanyLogo domain={hostOf(s.url)} name={hostOf(s.url)} className="size-4 rounded-[4px] text-[8px]" />
            {hostOf(s.url)}
            <ExternalLink className="size-3" />
          </a>
          {s.published_at ? <span>{fmtDate(s.published_at)}</span> : <span>date unknown</span>}
          {contactName ? (
            <span className="inline-flex items-center gap-1">
              via <Face name={contactName} src={contactPhoto} size={14} />{" "}
              {contactId ? <PersonLink id={contactId} className="text-foreground">{contactName}</PersonLink> : contactName}
            </span>
          ) : null}
        </footer>
      </blockquote>
      <DealEvidenceBlock de={s.deal_evidence} />
      {s.devin_use_case || s.proof_point ? (
        <div className="flex flex-wrap gap-1.5">
          {s.devin_use_case ? <LabeledChip label="How Devin helps">{s.devin_use_case}</LabeledChip> : null}
          {s.proof_point ? <LabeledChip label="Proof">{titleCase(s.proof_point)}</LabeledChip> : null}
        </div>
      ) : null}
    </article>
  );
}

/** Rank for the list: strength x confidence x deal weight when the run recorded it, else strength then confidence. */
function rankOf(s: Signal): number {
  return s.rank_score ?? s.strength * s.confidence * (s.deal_weight ?? 1);
}

export function SignalsTab({ brief }: { brief: Brief }) {
  const byId = useMemo(() => new Map(brief.contacts.map((c) => [c.id, c])), [brief.contacts]);
  const [minStrength, setMinStrength] = useState("1");
  const [cls, setCls] = useState("all");
  const classes = useMemo(() => [...new Set(brief.signals.map((s) => s.cls))].sort(), [brief.signals]);
  const filtered = useMemo(() => {
    const min = Number(minStrength);
    return [...brief.signals]
      .filter((s) => s.strength >= min)
      .filter((s) => cls === "all" || s.cls === cls)
      .sort((a, b) => rankOf(b) - rankOf(a) || b.strength - a.strength || b.confidence - a.confidence);
  }, [brief.signals, minStrength, cls]);
  const active = (minStrength !== "1" ? 1 : 0) + (cls !== "all" ? 1 : 0);

  if (brief.signals.length === 0) {
    return (
      <div className="space-y-4">
        <Guidance>Reasons this account would care about Devin right now, strongest first.</Guidance>
        <EmptyState
          title="No reason to reach out right now"
          description={
            <div className="space-y-2 text-left">
              <p>That is a real answer, not a gap: Cog looked and found nothing current. It checked:</p>
              <ul className="list-disc space-y-0.5 pl-5">
                {SEARCHED.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ul>
              <p>Run a Quick scan in a few weeks, or lead with a warm route from the People section.</p>
            </div>
          }
        />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Guidance>Reasons this account would care about Devin right now, strongest first. Each one quotes its source and shows how often the same signal showed up at customers before they bought.</Guidance>
        <div className="flex items-center gap-2">
          <span className="num text-[12.5px] text-muted-foreground">
            {filtered.length} of {brief.signals.length}
          </span>
          <Popover>
            <PopoverTrigger asChild>
              <button type="button" className={cn("inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-[13px] hover:bg-muted", active ? "border-purple text-purple-ink" : "border-line bg-card text-muted-foreground")}>
                <ListFilter className="size-3.5" />
                Filter{active ? ` (${active})` : ""}
              </button>
            </PopoverTrigger>
            <PopoverContent align="end" className="w-72 space-y-3 p-3">
              <div className="space-y-1.5">
                <div className="text-[12px] font-medium text-muted-foreground">How strong</div>
                <SegmentedControl
                  label="Minimum strength"
                  value={minStrength}
                  onValueChange={setMinStrength}
                  options={[
                    { value: "1", label: "Any" },
                    { value: "3", label: "3+" },
                    { value: "4", label: "4+" },
                    { value: "5", label: "5 only" },
                  ]}
                />
              </div>
              <div className="space-y-1.5">
                <div className="text-[12px] font-medium text-muted-foreground">Kind of reason</div>
                <Select value={cls} onValueChange={(v) => v && setCls(v)}>
                  <SelectTrigger className="h-8 w-full text-[13px]" aria-label="Kind of reason">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All kinds</SelectItem>
                    {classes.map((c) => (
                      <SelectItem key={c} value={c}>
                        {titleCase(c)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              {active ? (
                <button
                  type="button"
                  onClick={() => {
                    setMinStrength("1");
                    setCls("all");
                  }}
                  className="text-[12.5px] text-purple hover:underline"
                >
                  Clear filters
                </button>
              ) : null}
            </PopoverContent>
          </Popover>
        </div>
      </div>
      {filtered.length === 0 ? (
        <EmptyState compact title="Nothing matches these filters" description="Open Filter and choose Any strength or All kinds." />
      ) : (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {filtered.map((s) => (
            <SignalCard key={s.id} s={s} contactName={s.contact_id ? byId.get(s.contact_id)?.name : null} contactPhoto={s.contact_id ? byId.get(s.contact_id)?.photo_url : null} />
          ))}
        </div>
      )}
    </div>
  );
}
