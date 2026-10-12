"use client";

import { useMemo } from "react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { fmtDate } from "@/lib/format";
import { PageHeader, Section } from "@/components/page-header";
import { Markdown } from "@/components/markdown";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { SignalCard } from "@/components/hierarchy/signal-card";
import { CompanyPairs } from "@/components/hierarchy/company-pairs";
import { WeightsList } from "@/components/hierarchy/weights-list";
import { PatternsSection } from "@/components/hierarchy/patterns-section";
import { buildPairs, buildSignals, buildWeights, readableMarkdown, STRENGTH_ORDER, windowWords, type BacktestPayload } from "@/components/hierarchy/model";

export function SignalsHierarchyPage() {
  const { data, error, loading } = useApi(() => api.hierarchy(), []);
  const p = data as unknown as BacktestPayload | null;
  const customers = p?.meta?.customers ?? 0;
  const controls = p?.meta?.controls ?? 0;
  const span = windowWords(p?.meta?.window_days ?? 180);

  const signals = useMemo(() => (p ? buildSignals(p) : []), [p]);
  const ranked = useMemo(() => signals
        .filter((s) => s.strength !== "Not predictive")
        // Trustworthy signals first: a Hypothesis seen at one company should not outrank a Weak signal seen at nine.
        .sort((a, b) => STRENGTH_ORDER.indexOf(a.strength) - STRENGTH_ORDER.indexOf(b.strength) || (b.lift ?? 0) - (a.lift ?? 0)), [signals]);
  const flat = useMemo(() => signals.filter((s) => s.strength === "Not predictive").sort((a, b) => (b.lift ?? 0) - (a.lift ?? 0)), [signals]);
  const pairs = useMemo(() => (p ? buildPairs(p) : []), [p]);
  const weights = useMemo(() => (p ? buildWeights(p) : []), [p]);
  const md = useMemo(() => (p?.markdown ? readableMarkdown(p.markdown, p) : ""), [p]);
  const maxLift = Math.max(1, ...signals.map((s) => s.lift ?? 0));
  const generated = p?.generated_at ?? p?.weights?.generated ?? null;

  return (
    <div className="space-y-8">
      <PageHeader
        title="What predicts a deal"
        description="Which signals showed up before companies bought Devin, compared with similar companies that did not."
        meta={
          p && customers ? (
            <span className="text-[13px] text-muted-foreground">
              {customers} customers vs {controls} lookalikes · the {span} before each purchase{generated ? ` · updated ${fmtDate(generated)}` : ""}
            </span>
          ) : null
        }
      />
      <ErrorBanner error={error} />
      {loading && !data ? <Loading rows={5} /> : null}
      {p ? (
        signals.length === 0 && pairs.length === 0 ? (
          <EmptyState title="Nothing measured yet" description="This appears once customer stories have been compared with lookalike companies." />
        ) : (
          <>
            <Section title="Signals that showed up more at customers" description="Ranked by how sure we are, then by how much more often each one appeared at customers. Lead with the top ones when an account has them.">
              {ranked.length ? (
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {ranked.map((s, i) => (
                    <SignalCard key={s.key} s={s} rank={i + 1} maxLift={maxLift} customers={customers} controls={controls} />
                  ))}
                </div>
              ) : (
                <EmptyState compact title="No signal stood out" description="None of the signals was more common at customers than at lookalikes." />
              )}
            </Section>

            <PatternsSection />

            {flat.length ? (
              <Section title="Not predictive" description="Just as common, or more common, at companies that did not buy. Do not lead with these.">
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {flat.map((s) => (
                    <SignalCard key={s.key} s={s} maxLift={maxLift} customers={customers} controls={controls} />
                  ))}
                </div>
              </Section>
            ) : null}

            {pairs.length ? (
              <Section title="Customers and their lookalikes" description="Each customer next to a similar company that did not buy, with the signals each had. Hover an emoji for its name; click a row for the customer story.">
                <CompanyPairs pairs={pairs} />
              </Section>
            ) : null}

            {weights.length ? (
              <Section title="How much each signal counts" description="Why now cards on account briefs are ranked with these weights.">
                <WeightsList weights={weights} />
              </Section>
            ) : null}

            {md ? (
              <Collapsible>
                <CollapsibleTrigger className="inline-flex w-auto text-[13px] font-normal text-muted-foreground hover:text-foreground">Details</CollapsibleTrigger>
                <CollapsibleContent>
                  <div className="card mt-2 p-4 sm:p-5">
                    <Markdown logoCells>{md}</Markdown>
                  </div>
                </CollapsibleContent>
              </Collapsible>
            ) : null}
          </>
        )
      ) : null}
    </div>
  );
}
