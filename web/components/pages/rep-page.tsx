"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowRight, Waypoints } from "lucide-react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { fmtDate, fmtNum, relTime, titleCase } from "@/lib/format";
import { Counter, PageHeader, Section } from "@/components/page-header";
import { LearnedSummary, StyleCardSummary } from "@/components/rep/voice-summary";
import { ModelCard, RulesTable, TeamHints, ruleList } from "@/components/rep/voice-model";
import { TeachBox } from "@/components/rep/teach-box";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/data-table/data-table";
import { Badge } from "@/components/ui/badge";
import { RepBackgroundPanel } from "@/components/rep/background-card";
import { fetchBackground } from "@/lib/me";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { fetchNetwork } from "@/lib/network-api";
import { useCurrentRep } from "@/lib/current-rep";

type Rule = Record<string, unknown>;

function rulesOf(raw: unknown): Rule[] {
  if (Array.isArray(raw)) return raw as Rule[];
  if (raw && typeof raw === "object") {
    const o = raw as Record<string, unknown>;
    if (Array.isArray(o.rules)) return o.rules as Rule[];
  }
  return [];
}

const FEEDBACK_LABEL: Record<string, string> = {
  thumbs_up: "Approved",
  thumbs_down: "Not right",
  replied: "They replied",
  positive_reply: "Positive reply",
  meeting: "Meeting booked",
  bounced: "Bounced",
  teach: "Taught Cog",
  edit: "Edited",
  regenerate: "Asked for a rewrite",
  skip: "Skipped",
  sent: "Sent",
  fact_correction: "Corrected a fact",
};

/** The Connections card: how many LinkedIn connections Cog knows for this rep, and the way into My network. */
function ConnectionsCard({ repId }: { repId: string }) {
  const [state, setState] = useState<{ n: number; at: string | null } | null | "none">(null);
  useEffect(() => {
    let alive = true;
    fetchNetwork(repId)
      .then((p) => alive && setState(p.connections.length ? { n: p.connections.length, at: p.uploaded_at } : "none"))
      .catch(() => alive && setState("none"));
    return () => {
      alive = false;
    };
  }, [repId]);
  return (
    <Link href={`/reps/${encodeURIComponent(repId)}/network`} className="card card-link flex items-center gap-4 p-4">
      <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-lg bg-purple-tint text-purple-ink">
        <Waypoints className="size-5" />
      </span>
      <div className="min-w-0 flex-1">
        <div className="text-[15px] font-medium">Connections</div>
        <p className="text-[13px] text-muted-foreground">
          {state === null
            ? "Checking your network…"
            : state === "none"
              ? "Upload your LinkedIn connections and Cog finds the warmest way into every account."
              : `${fmtNum(state.n)} LinkedIn connections${state.at ? `, uploaded ${relTime(state.at)}` : ""}. See who can introduce you.`}
        </p>
      </div>
      <span className="inline-flex shrink-0 items-center gap-1 text-[13px] font-medium text-purple">
        My network <ArrowRight className="size-3.5" />
      </span>
    </Link>
  );
}

type RuleRow = { key: string; text: string; status: "Active" | "Suggestion"; seen: number | null };
type FeedbackRow = { id: string; at: string; what: string; note: string };

const RULE_COLUMNS: ColumnDef<RuleRow>[] = [
  { id: "text", header: "Rule", accessorFn: (r) => r.text, enableHiding: false, meta: { grow: true, className: "whitespace-normal" }, cell: ({ row }) => <span className="font-medium">{row.original.text}</span> },
  {
    id: "status",
    header: "Status",
    accessorFn: (r) => r.status,
    size: 120,
    cell: ({ row }) =>
      row.original.status === "Active" ? <Badge variant="outline" className="border-success/40 bg-success-soft text-success">Active</Badge> : <Badge variant="outline" className="text-muted-foreground">Suggestion</Badge>,
  },
  { id: "seen", header: "Times seen", accessorFn: (r) => r.seen ?? 0, size: 110, cell: ({ row }) => <span className="num text-muted-foreground">{row.original.seen ?? ""}</span> },
];

const FEEDBACK_COLUMNS: ColumnDef<FeedbackRow>[] = [
  { id: "at", header: "When", accessorFn: (r) => r.at, size: 180, cell: ({ row }) => <span className="num whitespace-nowrap text-muted-foreground">{fmtDate(row.original.at, { time: true })}</span> },
  { id: "what", header: "What you did", accessorFn: (r) => r.what, size: 170, enableHiding: false, cell: ({ row }) => <Badge variant="outline">{row.original.what}</Badge> },
  { id: "note", header: "Note", accessorFn: (r) => r.note, enableSorting: false, meta: { grow: true }, cell: ({ row }) => <span className="block truncate text-muted-foreground" title={row.original.note || undefined}>{row.original.note}</span> },
];

export function RepPage({ repId }: { repId: string }) {
  const { id: me } = useCurrentRep();
  const mine = me === repId;
  const { data, error, loading } = useApi(() => api.rep(repId), [repId]);
  const [repName, setRepName] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    fetchBackground(repId)
      .then((bg) => alive && setRepName(bg?.name ?? null))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [repId]);
  const rules = useMemo(() => rulesOf(data?.rules), [data]);
  const typedRules = useMemo(() => ruleList(data?.rules), [data]);
  const active = rules.filter((r) => r.status === undefined || r.status === "active" || r.status === "rule" || r.promoted === true);
  const candidates = rules.filter((r) => !active.includes(r));
  const ruleRows = useMemo<RuleRow[]>(
    () =>
      [...active, ...candidates].map((r, i) => ({
        key: String(i),
        text: String(r.text ?? r.rule ?? r.description ?? r.name ?? "A writing preference"),
        status: active.includes(r) ? "Active" : "Suggestion",
        seen: typeof r.n === "number" ? r.n : null,
      })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [rules],
  );
  const feedbackRows = useMemo<FeedbackRow[]>(
    () =>
      (data?.feedback ?? []).map((f) => ({
        id: f.id,
        at: f.at,
        what: FEEDBACK_LABEL[f.kind] ?? titleCase(f.kind),
        note: f.note ?? (f.kind === "edit" && f.after ? `Edited to ${f.after.length} characters` : ""),
      })),
    [data],
  );
  const kinds = useMemo(() => {
    const m: Record<string, number> = {};
    for (const f of data?.feedback ?? []) m[f.kind] = (m[f.kind] ?? 0) + 1;
    return m;
  }, [data]);

  return (
    <div className="space-y-6">
      <PageHeader
        title={mine ? "Your voice and learning" : repName ? `Voice and learning: ${repName}` : "Voice and learning"}
        description="Who you are, how Cog writes like you, and what it has learned from your edits. The more you approve and edit, the closer the drafts get."
      />

      <section className="card p-4 sm:p-5">
        <RepBackgroundPanel repId={repId} />
      </section>
      <ConnectionsCard repId={repId} />

      <ErrorBanner error={error} />
      {loading && !data ? <Loading rows={5} /> : null}
      {data ? (
        <>
          <div className="flex flex-wrap gap-2">
            <Counter label="messages reviewed" value={fmtNum(data.feedback.length)} />
            <Counter label="approved" value={fmtNum(kinds.thumbs_up ?? 0)} tone="green" />
            <Counter label="edited" value={fmtNum(kinds.edit ?? 0)} />
            <Counter label="sent" value={fmtNum(kinds.sent ?? 0)} />
            <Counter label="writing rules learned" value={fmtNum(active.length)} />
          </div>

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
            <Section title="What Cog has learned" description="A summary of your feedback so far.">
              <div className="card p-4 sm:p-5">
                {data.summary_markdown ? (
                  <LearnedSummary markdown={data.summary_markdown} />
                ) : (
                  <EmptyState compact title="Nothing learned yet" description="Approve, edit or reject a few messages on any account and Cog starts writing more like you." />
                )}
              </div>
            </Section>
            <Section title="Writing rules" description="Rules you teach are active at once and checked in code on every draft; rules mined from edits become active after Cog sees them enough times.">
              {typedRules.length ? (
                <RulesTable rep={repId} rules={typedRules} mine={mine} />
              ) : rules.length === 0 ? (
                <EmptyState compact title="No rules yet" description="Teach Cog below, or keep editing messages the way you like them. Repeated edits turn into rules here." />
              ) : (
<DataTable<RuleRow>
                  data={ruleRows}
                  columns={RULE_COLUMNS}
                  getRowId={(r) => r.key}
                  label="Writing rules"
                  searchText={ruleRows.length > 5 ? (r) => r.text : undefined}
                  searchPlaceholder="Filter rules..."
                  facet={{ columnId: "status", label: "Status", order: ["Active", "Suggestion"] }}
                  hideViewOptions
                  initialHidden={ruleRows.some((r) => r.seen !== null) ? {} : { seen: false }}
                  pageSize={5}
                  emptyMessage="No rule matches. Clear the filter."
                />
              )}
            </Section>
          </div>

          <Section title="Teach your voice" description="Say it in plain words. Cog turns it into rules it checks in code, updates how it writes for you, and shows which open drafts change.">
            <TeachBox rep={repId} />
          </Section>

          {data.hints?.length ? (
            <Section title="What converts for the team" description="From every rep's sent messages, names and companies redacted; aggregates only.">
              <div className="card p-4"><TeamHints hints={data.hints} title="Across reps" /></div>
            </Section>
          ) : null}

          {data.voice ? (
            <Section title="Your voice model" description="A small model fine-tuned on your accepted messages voices the drafts once there is enough of your writing. Until then: the base model plus your style card.">
              <ModelCard rep={repId} voice={data.voice} mine={mine} />
            </Section>
          ) : null}

          <Section title="Recent feedback" description="Newest first.">
            {data.feedback.length === 0 ? (
              <EmptyState compact title="No feedback yet" description="Open an account, go to Messages, and approve or edit a draft." />
            ) : (
<DataTable<FeedbackRow>
                data={feedbackRows}
                columns={FEEDBACK_COLUMNS}
                getRowId={(r) => r.id}
                label="Recent feedback"
                searchText={(r) => `${r.what} ${r.note}`}
                searchPlaceholder="Filter feedback..."
                facet={{ columnId: "what", label: "Kind" }}
                initialSorting={[{ id: "at", desc: true }]}
                emptyMessage="No feedback matches. Clear the filter."
              />
            )}
          </Section>

          <Collapsible>
            <CollapsibleTrigger className="inline-flex w-auto text-[13px] font-normal text-muted-foreground hover:text-foreground">How you write</CollapsibleTrigger>
            <CollapsibleContent>
              {data.style_card ? (
                <StyleCardSummary card={data.style_card} />
              ) : (
                <p className="mt-2 text-[13px] text-muted-foreground">Cog has not read enough of your sent messages yet to describe how you write.</p>
              )}
            </CollapsibleContent>
          </Collapsible>
        </>
      ) : null}
    </div>
  );
}
