"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowLeft, CalendarCheck, ExternalLink, Loader2, MessageSquareReply, RefreshCw, Send } from "lucide-react";
import { api, isReadOnlyError, type OutreachContact, type OutreachDoc, type OutreachReport, type OutreachStatus, type OutreachSummary, type ReplyLabel } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { useCurrentRep } from "@/lib/current-rep";
import { toast } from "@/lib/toast";
import { CompanyLogo } from "@/components/company-logo";
import { Face } from "@/components/person-face";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import { LinkedinIcon, Pill, primaryBtn, SampleNote, secondaryBtn, shortDate } from "./bits";
import { cn } from "@/lib/utils";

const STATUS: Record<OutreachStatus, { label: string; cls: string }> = {
  pending: { label: "Pending", cls: "bg-muted text-muted-foreground" },
  queued: { label: "Queued in HeyReach", cls: "bg-tag-red text-tag-red-foreground" },
  sent: { label: "Sent", cls: "bg-tag-red text-tag-red-foreground" },
  dry_run: { label: "Dry run", cls: "bg-tag-yellow text-tag-yellow-foreground" },
  skipped: { label: "Skipped", cls: "bg-tag-gray text-tag-gray-foreground" },
  handoff: { label: "Handed to CRM", cls: "bg-tag-gray text-tag-gray-foreground" },
  replied: { label: "Replied", cls: "bg-success-soft text-success" },
  meeting: { label: "Meeting booked", cls: "bg-success-soft text-success" },
};

const LABEL: Record<ReplyLabel, string> = { positive: "Positive", neutral: "Neutral", negative: "Negative", out_of_office: "Out of office" };

function StatusPill({ status }: { status: OutreachStatus }) {
  const s = STATUS[status] ?? STATUS.pending;
  return <Pill className={s.cls}>{s.label}</Pill>;
}

function ModeBanner({ mode, reason }: { mode: string; reason?: string | null }) {
  const live = mode === "live";
  return (
    <div className={cn("rounded-lg px-4 py-2.5 text-[14px]", live ? "bg-tag-red text-tag-red-foreground" : "bg-tag-yellow text-tag-yellow-foreground")}>
      <span className="font-semibold">{live ? "LIVE" : mode === "handoff" ? "CRM HANDOFF" : "DRY RUN"}</span>
      {live ? ": messages were queued in HeyReach." : mode === "handoff" ? ": email drafts became CRM task proposals; nothing was emailed." : ": nothing was sent. Every HeyReach payload is stored below."}
      {reason && !live ? <span className="text-[13px]"> ({reason})</span> : null}
    </div>
  );
}

/* ---------------------------------------------------------------- /outreach */

export function OutreachIndexPage() {
  const { id: rep } = useCurrentRep();
  const rows = useApi(() => api.outreachList(rep), [rep]);
  const [syncing, setSyncing] = useState(false);
  const sync = async () => {
    setSyncing(true);
    try {
      const r = await api.outreachSync(rep);
      toast(r.skipped ? r.skipped : `Checked ${r.checked} conversation(s); ${r.replies.length} new repl${r.replies.length === 1 ? "y" : "ies"}.`);
      rows.reload();
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Sync failed.", { tone: "warning" });
    } finally {
      setSyncing(false);
    }
  };
  const list = rows.data ?? [];
  return (
    <div className="mx-auto w-full max-w-[880px] space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-[28px] font-semibold leading-tight tracking-tight">Outreach</h1>
          <p className="text-[14px] text-muted-foreground">Every loop you ran: who got a message through HeyReach, who replied, and what to change next.</p>
        </div>
        <button type="button" onClick={sync} disabled={syncing} className={secondaryBtn}>
          {syncing ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />} Check HeyReach for replies
        </button>
      </header>
      {rows.loading && !rows.data ? <Loading rows={4} /> : null}
      {rows.error ? <ErrorBanner error={rows.error} /> : null}
      {rows.data && !list.length ? (
        <EmptyState
          title="No outreach yet"
          description="Open an account plan and press Send to HeyReach. The first run is a dry run: you see exactly what would go out."
          action={
            <Link href="/accounts" className={primaryBtn}>
              <Send className="size-4" /> Pick an account
            </Link>
          }
        />
      ) : null}
      <ul className="space-y-3">
        {list.map((d) => (
          <li key={d.outreach_id}>
            <LoopCard d={d} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function LoopCard({ d }: { d: OutreachSummary }) {
  const counts = d.counts ?? {};
  const chips = (["queued", "replied", "meeting", "dry_run", "handoff", "skipped"] as OutreachStatus[]).filter((k) => counts[k]);
  return (
    <Link href={`/outreach/${d.outreach_id}`} className="block rounded-xl border border-border bg-card p-4 transition-colors hover:bg-muted">
      <div className="flex flex-wrap items-center gap-3">
        <CompanyLogo domain={d.domain} name={d.account.name ?? d.domain} size="md" />
        <div className="min-w-0 flex-1">
          <p className="text-[16px] font-semibold leading-tight">{d.account.name ?? d.domain}</p>
          <p className="text-[13px] text-muted-foreground">
            {shortDate(d.created_at, true)} · {d.channel} · {d.rep}
          </p>
        </div>
        <Pill className={d.mode === "live" ? "bg-tag-red text-tag-red-foreground" : "bg-tag-yellow text-tag-yellow-foreground"}>{d.mode === "live" ? "LIVE" : d.mode === "handoff" ? "CRM handoff" : "DRY RUN"}</Pill>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <div className="flex -space-x-1.5">
          {d.contacts.slice(0, 6).map((c) => (
            <Face key={c.contact_id} name={c.name ?? "?"} src={c.photo} size={26} />
          ))}
        </div>
        {chips.map((k) => (
          <Pill key={k} className={STATUS[k].cls}>
            {counts[k]} {STATUS[k].label.toLowerCase()}
          </Pill>
        ))}
        {d.todos ? <Pill>{d.todos} intro to-do{d.todos === 1 ? "" : "s"}</Pill> : null}
      </div>
    </Link>
  );
}

/* ---------------------------------------------------------------- /outreach/<id> */

export function OutreachDetailPage({ id }: { id: string }) {
  const { id: rep } = useCurrentRep();
  const doc = useApi(() => api.outreach(id), [id]);
  const report = useApi(() => api.outreachReport(id), [id, doc.data?.updated_at]);
  const d = doc.data;
  return (
    <div className="mx-auto w-full max-w-[880px] space-y-8">
      <Link href="/outreach" className="inline-flex items-center gap-1.5 text-[14px] text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" /> All outreach
      </Link>
      {doc.loading && !d ? <Loading rows={6} /> : null}
      {doc.error && !d ? (
        doc.error.status === 404 ? (
          <EmptyState
            title="This outreach loop is not here"
            description="It may belong to another rep, or it was not part of the saved demo data. Start one from an account plan with Send to HeyReach."
            action={
              <Link href="/outreach" className={secondaryBtn}>
                All outreach
              </Link>
            }
          />
        ) : (
          <ErrorBanner error={doc.error} />
        )
      ) : null}
      {d ? (
        <>
          <header className="space-y-3">
            <div className="flex flex-wrap items-start gap-4">
              <CompanyLogo domain={d.domain} name={d.account.name ?? d.domain} size="xl" />
              <div className="min-w-0 flex-1">
                <h1 className="text-[28px] font-semibold leading-tight tracking-tight">{d.account.name ?? d.domain}</h1>
                <p className="text-[14px] text-muted-foreground">
                  Outreach {d.outreach_id}, {shortDate(d.created_at, true)} as {d.rep} · plan from {d.plan_generated_at ? shortDate(d.plan_generated_at, true) : "cache"} · research: {d.research_source}
                </p>
              </div>
              <Link href={`/accounts/${d.domain}`} className={secondaryBtn}>
                Open the plan
              </Link>
            </div>
            <ModeBanner mode={d.mode} reason={d.mode === "dry_run" ? (d.requested_dry_run ? "you asked for a dry run" : d.guard.reason) : null} />
          </header>

          <ReportSection report={report.data} loading={report.loading} error={report.error} />

          <section className="space-y-3">
            <h2 className="text-[22px] font-semibold tracking-tight">Who got what</h2>
            <div className="space-y-3">
              {d.contacts.map((c) => (
                <ContactCard key={c.contact_id} c={c} outreachId={d.outreach_id} rep={rep} onChange={(nd) => { doc.setData(nd); }} />
              ))}
            </div>
          </section>

          {d.todos.length ? (
            <section className="space-y-3">
              <h2 className="text-[22px] font-semibold tracking-tight">Your to-dos: intro requests</h2>
              <p className="text-[14px] text-muted-foreground">ARA never messages a connector for you. Send these yourself.</p>
              <ul className="space-y-3">
                {d.todos.map((t) => (
                  <li key={`${t.contact_id}-${t.via_name}`} className="rounded-xl border border-border bg-card p-4">
                    <p className="text-[15px] font-semibold">
                      Ask {t.via_name} for an intro to {t.for}
                      {t.via_linkedin ? (
                        <a href={t.via_linkedin} target="_blank" rel="noreferrer" className="ml-2 inline-flex items-center gap-1 text-[13px] font-normal text-muted-foreground hover:text-foreground">
                          <LinkedinIcon className="size-3.5" /> LinkedIn
                        </a>
                      ) : null}
                    </p>
                    <p className="draft-body mt-2 rounded-md bg-muted px-3 py-2 text-[14px]">{t.body}</p>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {d.heyreach.calls.length ? (
            <section className="space-y-2">
              <h2 className="text-[22px] font-semibold tracking-tight">HeyReach calls</h2>
              {d.heyreach.note ? <SampleNote>{d.heyreach.note}</SampleNote> : null}
              {d.heyreach.calls.map((call, i) => (
                <details key={i} className="rounded-lg border border-border bg-card px-4 py-2">
                  <summary className="cursor-pointer text-[14px]">
                    <span className="num font-medium">{call.path}</span> {call.dry_run ? <Pill className="ml-2 bg-tag-yellow text-tag-yellow-foreground">dry run: {call.reason}</Pill> : <Pill className="ml-2 bg-tag-red text-tag-red-foreground">sent</Pill>}
                  </summary>
                  <pre className="mt-2 max-h-72 overflow-auto rounded-md bg-muted p-3 text-[12px]">{JSON.stringify(call.dry_run ? call.payload : call.response, null, 1)}</pre>
                </details>
              ))}
            </section>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function pct(cell: { rate: number | null; replied: number; sent: number }) {
  return cell.rate === null ? "n/a" : `${Math.round(cell.rate * 100)}% (${cell.replied}/${cell.sent})`;
}

function ReportSection({ report, loading, error }: { report: OutreachReport | null; loading: boolean; error: { status: number; message: string } | null }) {
  if (loading && !report) return <Loading rows={3} />;
  if (error && !report) return <ErrorBanner error={error} />;
  if (!report) return null;
  const L = report.loop;
  const W = report.rep_wide;
  const cells = (title: string, m: Record<string, { rate: number | null; replied: number; sent: number }>) => {
    const keys = Object.keys(m).filter((k) => k !== "unknown");
    if (!keys.length) return null;
    return (
      <div>
        <p className="text-[12px] font-medium uppercase tracking-wide text-muted-foreground">{title}</p>
        <ul className="mt-1 space-y-0.5 text-[14px]">
          {keys.map((k) => (
            <li key={k} className="flex justify-between gap-3">
              <span className="truncate">{k.replace(/_/g, " ")}</span>
              <span className="num shrink-0">{pct(m[k])}</span>
            </li>
          ))}
        </ul>
      </div>
    );
  };
  return (
    <section className="space-y-4 rounded-xl border border-border bg-card p-4 sm:p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-[22px] font-semibold tracking-tight">Report</h2>
        <span className="num text-[13px] text-muted-foreground">
          {L.sent} sent · {L.replied} replied · {L.meetings} meeting{L.meetings === 1 ? "" : "s"}
          {L.dry_run ? ` · ${L.dry_run} dry run` : ""}
          {L.skipped ? ` · ${L.skipped} skipped` : ""}
        </span>
      </div>
      <p className="text-[16px] leading-relaxed">{report.paragraph}</p>
      {report.replied.length ? (
        <div className="grid gap-2 sm:grid-cols-2">
          {report.replied.map((r) => (
            <div key={r.contact_id} className="rounded-lg bg-muted px-3 py-2">
              <p className="text-[14px] font-medium">
                {r.name} <Pill className={r.label === "positive" ? "bg-success-soft text-success" : r.label === "negative" ? "bg-danger-soft text-danger" : ""}>{r.label ? LABEL[r.label] : "reply"}</Pill>
                {r.meeting ? <Pill className="ml-1 bg-success-soft text-success">meeting</Pill> : null}
              </p>
              {r.quote ? <p className="mt-1 text-[14px] text-muted-foreground">&ldquo;{r.quote}&rdquo;</p> : null}
            </div>
          ))}
        </div>
      ) : null}
      <div>
        <h3 className="text-[15px] font-semibold">What to change</h3>
        {report.what_to_change.length ? (
          <ol className="mt-1 space-y-2">
            {report.what_to_change.map((c, i) => (
              <li key={i} className="text-[14px] leading-snug">
                <span className="font-medium">{c.change}</span>
                <span className="block text-[13px] text-muted-foreground">because {c.because}</span>
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-[14px] text-muted-foreground">Nothing to change yet.</p>
        )}
      </div>
      {W.sent ? (
        <div className="grid gap-4 border-t border-border pt-3 sm:grid-cols-3">
          <div>
            <p className="text-[12px] font-medium uppercase tracking-wide text-muted-foreground">Across your loops</p>
            <p className="num mt-1 text-[14px]">
              {W.loops} loop{W.loops === 1 ? "" : "s"}, {W.sent} sent, {W.replied} replied, {W.meetings} meeting{W.meetings === 1 ? "" : "s"}
            </p>
          </div>
          {cells("By route", W.by_route)}
          {cells("By buying role", W.by_role)}
          {cells("By top signal", W.by_signal)}
        </div>
      ) : null}
      {report.model ? <p className="text-[12px] text-muted-foreground">Paragraph written by {report.model} from the numbers above; the list is computed in code.</p> : null}
    </section>
  );
}

function ContactCard({ c, outreachId, rep, onChange }: { c: OutreachContact; outreachId: string; rep: string | null; onChange: (d: OutreachDoc) => void }) {
  const [busy, setBusy] = useState(false);
  const [pasting, setPasting] = useState(false);
  const [text, setText] = useState("");
  const failed = Object.entries(c.checks ?? {}).filter(([, v]) => !v.passed).map(([k]) => k);
  const passed = Object.values(c.checks ?? {}).filter((v) => v.passed).length;
  const warm = c.route?.type === "warm" && !!c.route.via_name;

  const meeting = async () => {
    setBusy(true);
    try {
      onChange(await api.outreachMeeting(outreachId, c.contact_id, { rep }));
      toast("Marked as a booked meeting. The learning loop counts it.");
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not mark the meeting.", { tone: "warning" });
    } finally {
      setBusy(false);
    }
  };
  const paste = async () => {
    if (!text.trim()) return;
    setBusy(true);
    try {
      const r = await api.outreachManualReply(outreachId, c.contact_id, { text, rep });
      onChange(r.doc);
      toast(r.label ? `Recorded as ${LABEL[r.label].toLowerCase()}.` : "Recorded.");
      setPasting(false);
      setText("");
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not record the reply.", { tone: "warning" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <article className="rounded-xl border border-border bg-card p-4">
      <div className="flex gap-3">
        <Face name={c.name ?? "?"} src={c.photo} size={44} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-[16px] font-semibold leading-tight">{c.name}</h3>
            <StatusPill status={c.status} />
            {c.role ? <Pill>{c.role.replace(/_/g, " ")}</Pill> : null}
            {warm ? <Pill className="bg-success-soft text-success">warm via {c.route.via_name}</Pill> : c.route?.type ? <Pill>cold</Pill> : null}
          </div>
          <p className="text-[13px] text-muted-foreground">{c.title}</p>
          {c.reason ? <p className="mt-1 text-[13px] text-muted-foreground">{c.reason}</p> : null}
          {c.linkedin ? (
            <a href={c.linkedin} target="_blank" rel="noreferrer" className="mt-1 inline-flex items-center gap-1 text-[13px] text-muted-foreground hover:text-foreground">
              <LinkedinIcon className="size-3.5" /> LinkedIn <ExternalLink className="size-3" />
            </a>
          ) : null}
        </div>
      </div>
      {c.message ? (
        <div className="mt-3">
          <p className="text-[12px] font-medium uppercase tracking-wide text-muted-foreground">{c.status === "handoff" ? "Email draft (in the CRM task)" : "Message"}</p>
          <p className="draft-body mt-1 rounded-md bg-muted px-3 py-2 text-[14px]">{c.message}</p>
          {c.checks && Object.keys(c.checks).length ? (
            <p className="mt-1 text-[12px] text-muted-foreground">
              {passed} check{passed === 1 ? "" : "s"} passed{failed.length ? `; advisory or failed: ${failed.join(", ")}` : ""}
            </p>
          ) : null}
        </div>
      ) : null}
      {c.reply ? (
        <div className="mt-3 rounded-md bg-success-soft px-3 py-2">
          <p className="text-[12px] font-medium uppercase tracking-wide text-success">
            Reply · {LABEL[c.reply.label] ?? c.reply.label} · {shortDate(c.reply.at, true)} · via {c.reply.source.replace(/_/g, " ")}
          </p>
          <p className="mt-1 text-[14px]">&ldquo;{c.reply.quote}&rdquo;</p>
          {c.reply.reason ? <p className="mt-0.5 text-[12px] text-muted-foreground">{c.reply.reason}{c.reply.model ? ` (${c.reply.model})` : ""}</p> : null}
        </div>
      ) : null}
      {c.status === "replied" || c.status === "queued" || c.status === "sent" || c.status === "dry_run" ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {c.status === "replied" ? (
            <button type="button" onClick={meeting} disabled={busy} className={primaryBtn}>
              {busy ? <Loader2 className="size-4 animate-spin" /> : <CalendarCheck className="size-4" />} Meeting booked
            </button>
          ) : null}
          {!pasting ? (
            <button type="button" onClick={() => setPasting(true)} className={secondaryBtn}>
              <MessageSquareReply className="size-4" /> Paste a reply
            </button>
          ) : null}
        </div>
      ) : null}
      {pasting ? (
        <div className="mt-2 space-y-2">
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} placeholder="Paste what they wrote back" className="w-full rounded-md border border-border bg-background px-3 py-2 text-[14px]" />
          <div className="flex gap-2">
            <button type="button" onClick={paste} disabled={busy || !text.trim()} className={primaryBtn}>
              Record reply
            </button>
            <button type="button" onClick={() => setPasting(false)} className={secondaryBtn}>
              Cancel
            </button>
          </div>
        </div>
      ) : null}
    </article>
  );
}
