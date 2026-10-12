"use client";

import { useMemo, useState } from "react";
import { ExternalLink, Phone, Mail, MessageSquare, StickyNote } from "lucide-react";
import type { Brief, Interaction, Utterance } from "@/lib/api";
import { fmtDate, proseDates, titleCase } from "@/lib/format";
import { ConfidenceChip } from "@/components/confidence-chip";
import { Tag } from "@/components/badges";
import { EmptyState } from "@/components/empty-state";
import { Section } from "@/components/page-header";
import { cn } from "@/lib/utils";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/data-table/data-table";

const SOURCE_NAME: Record<string, string> = { gong: "Gong", fathom: "Fathom", salesforce: "Salesforce", hubspot: "HubSpot", slack: "Slack", outreach: "Outreach", salesloft: "Salesloft", fixture: "Sample call", manual: "Added by hand" };

const ICON = { call: Phone, email: Mail, slack: MessageSquare, note: StickyNote } as const;

type Cited = { text?: string; value?: unknown; utterance_ids?: string[]; confidence?: number; quote?: string } | string;

function asCited(v: unknown): { text: string; ids: string[]; confidence: number | null } {
  if (typeof v === "string") return { text: v, ids: [], confidence: null };
  if (v && typeof v === "object") {
    const o = v as Record<string, unknown>;
    // Commitments come as {who, what, due}; next-step evidence as {speaker, quote}. Never show the raw object.
    const what = typeof o.what === "string" ? `${typeof o.who === "string" && o.who ? `${o.who}: ` : ""}${o.what}${typeof o.due === "string" && o.due ? ` (by ${o.due})` : ""}` : null;
    const quote = typeof o.quote === "string" ? `${typeof o.speaker === "string" && o.speaker ? `${o.speaker}: ` : ""}“${o.quote}”` : null;
    const text = proseDates(String(o.text ?? o.value ?? o.name ?? o.summary ?? what ?? quote ?? ""));
    const ids = Array.isArray(o.utterance_ids)
      ? (o.utterance_ids as string[])
      : Array.isArray(o.utterances)
        ? (o.utterances as string[])
        : typeof o.utterance_id === "string"
          ? [o.utterance_id]
          : [];
    const confidence = typeof o.confidence === "number" ? o.confidence : null;
    return { text, ids, confidence };
  }
  return { text: String(v), ids: [], confidence: null };
}

function listOf(ex: Record<string, unknown>, key: string): Cited[] {
  const v = ex[key];
  return Array.isArray(v) ? (v as Cited[]) : [];
}

function UtteranceQuote({ ids, utterances }: { ids: string[]; utterances: Utterance[] }) {
  const byId = new Map(utterances.map((u) => [u.id, u]));
  const found = ids.map((id) => byId.get(id)).filter(Boolean) as Utterance[];
  if (found.length === 0) return null;
  return (
    <div className="mt-1 space-y-1">
      {found.slice(0, 3).map((u) => (
        <blockquote key={u.id} className="border-l-2 pl-2 text-[12px] text-muted-foreground">
          <span className={cn("mr-1 font-medium", u.speaker_side === "prospect" ? "text-brand" : "text-foreground")}>{u.speaker}:</span>
          {u.text}
          {u.t_seconds !== null ? <span className="num ml-1 text-[10.5px]">@{Math.floor(u.t_seconds / 60)}:{String(Math.floor(u.t_seconds % 60)).padStart(2, "0")}</span> : null}
        </blockquote>
      ))}
    </div>
  );
}

function CitedList({ title, items, utterances }: { title: string; items: Cited[]; utterances: Utterance[] }) {
  return (
    <div className="space-y-1.5">
      <div className="text-[11px] font-medium text-muted-foreground">
        {title} <span className="num">({items.length})</span>
      </div>
      {items.length === 0 ? (
        <div className="text-[12px] text-muted-foreground">None extracted.</div>
      ) : (
        <ul className="space-y-1.5">
          {items.map((it, i) => {
            const c = asCited(it);
            return (
              <li key={i} className="text-[12.5px]">
                <div className="flex items-start gap-2">
                  <span className="flex-1">{c.text}</span>
                  {c.confidence !== null ? <ConfidenceChip confidence={c.confidence} /> : null}
                  {c.ids.length ? <span className="num text-[10.5px] text-muted-foreground">{c.ids.length} cite{c.ids.length === 1 ? "" : "s"}</span> : null}
                </div>
                <UtteranceQuote ids={c.ids} utterances={utterances} />
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

const MEDDPICC = ["metrics", "economic_buyer", "decision_criteria", "decision_process", "paper_process", "identify_pain", "champion", "competition"];

const MEDDPICC_LABEL: Record<string, string> = {
  metrics: "Metrics they care about",
  economic_buyer: "Who signs",
  decision_criteria: "How they will decide",
  decision_process: "Steps to a decision",
  paper_process: "Paperwork and legal",
  identify_pain: "Pain",
  champion: "Champion",
  competition: "Competition",
};

type MedRow = { key: string; label: string; present: boolean; text: string; ids: string[]; confidence: number | null };

function MeddpiccTable({ ex, utterances }: { ex: Record<string, unknown>; utterances: Utterance[] }) {
  const med = useMemo(() => (ex.meddpicc ?? ex.MEDDPICC ?? {}) as Record<string, unknown>, [ex]);
  const rows = useMemo<MedRow[]>(() => {
    const keys = [...new Set([...MEDDPICC, ...Object.keys(med)])];
    return keys.map((k) => {
      const c = asCited(med[k]);
      const present = med[k] !== undefined && med[k] !== null && c.text !== "" && c.text !== "null";
      return { key: k, label: MEDDPICC_LABEL[k] ?? titleCase(k), present, text: c.text, ids: c.ids, confidence: c.confidence };
    });
  }, [med]);
  const columns = useMemo<ColumnDef<MedRow>[]>(
    () => [
      { id: "element", header: "Element", accessorFn: (r) => r.label, size: 190, enableHiding: false, cell: ({ row }) => <span className="font-medium">{row.original.label}</span> },
      {
        id: "value",
        header: "What we heard",
        accessorFn: (r) => (r.present ? r.text : ""),
        enableSorting: false,
        meta: { grow: true, className: "whitespace-normal" },
        cell: ({ row: { original: r } }) =>
          r.present ? (
            <>
              {r.text}
              <UtteranceQuote ids={r.ids} utterances={utterances} />
            </>
          ) : (
            <span className="text-muted-foreground">Not discussed</span>
          ),
      },
      {
        id: "confidence",
        header: "Confidence",
        accessorFn: (r) => (r.present ? (r.confidence ?? -1) : -2),
        size: 130,
        cell: ({ row: { original: r } }) => (r.present && r.confidence !== null ? <ConfidenceChip confidence={r.confidence} /> : null),
      },
    ],
    [utterances],
  );
  if (Object.keys(med).length === 0) return <div className="text-[12px] text-muted-foreground">No deal checklist for this call yet.</div>;
  return <DataTable<MedRow> data={rows} columns={columns} getRowId={(r) => r.key} label="Deal checklist" hideViewOptions pageSize={10} />;
}

function InteractionCard({ it, utterances }: { it: Interaction; utterances: Utterance[] }) {
  const Icon = ICON[it.kind] ?? StickyNote;
  const ex = it.extracted ?? {};
  const [showTranscript, setShowTranscript] = useState(false);
  return (
    <article className="space-y-4 rounded-lg border border-line bg-card p-4">
      <header className="flex flex-wrap items-center gap-2">
        <span className="flex size-6 items-center justify-center rounded-md bg-muted text-muted-foreground">
          <Icon className="size-3.5" />
        </span>
        <span className="text-[13.5px] font-semibold">{it.title ?? titleCase(it.kind)}</span>
        <Tag>{SOURCE_NAME[it.source] ?? titleCase(it.source)}</Tag>
        <span className="num text-[11.5px] text-muted-foreground">{fmtDate(it.at, { time: true })}</span>
        {it.participants.length ? <span className="text-[11.5px] text-muted-foreground">{it.participants.map((p) => p.replace(/\s*<[^>]*@[^>]*>/g, "").trim()).join(", ")}</span> : null}
        {it.url ? (
          <a href={it.url} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 text-[11.5px] text-brand hover:underline">
            recording <ExternalLink className="size-3" />
          </a>
        ) : null}
      </header>
      {typeof ex.summary === "string" ? <p className="text-[13px] text-text-secondary">{ex.summary}</p> : null}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <CitedList title="Pains" items={listOf(ex, "pains")} utterances={utterances} />
        <CitedList title="Objections" items={listOf(ex, "objections")} utterances={utterances} />
        <CitedList title="Commitments" items={listOf(ex, "commitments")} utterances={utterances} />
        <CitedList title="People mentioned" items={listOf(ex, "people_mentioned")} utterances={utterances} />
      </div>
      <div className="space-y-1.5">
        <div className="text-[12px] font-medium text-muted-foreground">Deal checklist (MEDDPICC)</div>
        <MeddpiccTable ex={ex} utterances={utterances} />
      </div>
      {utterances.length ? (
        <div>
          <button type="button" onClick={() => setShowTranscript((v) => !v)} className="text-[12px] text-muted-foreground hover:text-foreground">
            {showTranscript ? "Hide" : "Show"} transcript ({utterances.length} utterances)
          </button>
          {showTranscript ? (
            <ol className="mt-2 max-h-96 space-y-1 overflow-y-auto rounded-md border bg-background p-3 text-[12.5px] scrollbar-thin">
              {utterances.map((u) => (
                <li key={u.id} id={`utt-${u.id}`} className="flex gap-2">
                  <span className="num w-12 shrink-0 text-[10.5px] text-muted-foreground">
                    {u.t_seconds !== null ? `${Math.floor(u.t_seconds / 60)}:${String(Math.floor(u.t_seconds % 60)).padStart(2, "0")}` : ""}
                  </span>
                  <span className={cn("w-24 shrink-0 truncate font-medium", u.speaker_side === "prospect" ? "text-brand" : "")}>{u.speaker}</span>
                  <span className="text-text-secondary">{u.text}</span>
                </li>
              ))}
            </ol>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}

type NextStep = {
  error?: string;
  step?: { action?: string; rule?: string; their_deadline?: string | null; contact_name?: string | null; utterance_ids?: string[] } | null;
  alternatives?: { action?: string; rule?: string }[];
  evidence?: { utterance_id?: string; speaker?: string; quote?: string }[];
  rationale?: string;
  rules_fired?: string[];
  // legacy flat shape
  action?: string;
  summary?: string;
  rule?: string;
  quotes?: unknown[];
};

export function ConversationsTab({ brief }: { brief: Brief }) {
  const next = (brief.next_step ?? null) as NextStep | null;
  const step = next?.step ?? null;
  const action = step?.action ?? next?.action ?? next?.summary ?? null;
  const rule = step?.rule ?? next?.rule ?? null;
  const nextEvidence = useMemo(() => {
    if (!next) return [] as { text: string; ids: string[] }[];
    const raw = (next.evidence ?? next.quotes ?? []) as unknown[];
    return raw.map((q) => {
      const c = asCited(q);
      const o = (q ?? {}) as { utterance_id?: string; speaker?: string };
      const ids = c.ids.length ? c.ids : o.utterance_id ? [o.utterance_id] : [];
      return { text: o.speaker ? `${o.speaker}: ${c.text}` : c.text, ids };
    });
  }, [next]);
  const allUtterances = useMemo(() => Object.values(brief.utterances ?? {}).flat(), [brief.utterances]);
  const nextDue = typeof step?.their_deadline === "string" && step.their_deadline ? fmtDate(step.their_deadline) : null;

  if (brief.interactions.length === 0) {
    return (
      <EmptyState
        compact
        title="No calls yet"
        description="Once you have a call with this account, Cog reads the recording, pulls out pains, objections and commitments with the exact quotes, and proposes the next step."
      />
    );
  }

  return (
    <div className="space-y-5">
      {next ? (
        <Section title="Proposed next step" description="Based on the latest call, with the quotes it rests on.">
          <div className="rounded-lg border border-purple/30 bg-purple-tint/40 p-4">
            {"error" in next ? (
              <p className="text-[12.5px] text-muted-foreground">Cog could not work out the next step from the latest call this time.</p>
            ) : !action ? (
              <p className="text-[12.5px] text-muted-foreground">{next.rationale ? proseDates(next.rationale) : "Nothing stands out from the latest call yet."}</p>
            ) : (
              <>
                <p className="text-[14px] font-medium">{proseDates(action)}</p>
                {nextDue ? <div className="mt-1 text-[12px] text-warning">They asked for it by {nextDue}</div> : null}
                {next.rationale ? <p className="mt-1 text-[12.5px] text-text-secondary">{proseDates(next.rationale)}</p> : null}
                {rule ? <div className="mt-2 text-[11.5px] text-muted-foreground">Why: {rule.replace(/_/g, " ")}</div> : null}
                {next.alternatives?.length ? (
                  <ol className="mt-2 list-decimal space-y-0.5 pl-5 text-[12px] text-muted-foreground">
                    {next.alternatives.map((a, i) => (
                      <li key={i}>{proseDates(a.action ?? "")}</li>
                    ))}
                  </ol>
                ) : null}
                {nextEvidence.length ? (
                  <div className="mt-3 space-y-1.5">
                    {nextEvidence.slice(0, 6).map((q, i) => (
                      <div key={i}>
                        {/* The transcript line when we can find it (speaker, words, timestamp); the quoted text otherwise. */}
                        {q.ids.some((id) => allUtterances.some((u) => u.id === id)) ? (
                          <UtteranceQuote ids={q.ids} utterances={allUtterances} />
                        ) : (
                          <blockquote className="border-l-2 border-brand/40 pl-2 text-[12.5px] italic text-text-secondary">{q.text}</blockquote>
                        )}
                      </div>
                    ))}
                  </div>
                ) : null}
              </>
            )}
          </div>
        </Section>
      ) : null}
      <Section title="Calls" description="Newest first. Every point quotes what was actually said.">
        <div className="space-y-3">
          {brief.interactions.map((it) => (
            <InteractionCard key={it.id} it={it} utterances={brief.utterances?.[it.id] ?? []} />
          ))}
        </div>
      </Section>
    </div>
  );
}
