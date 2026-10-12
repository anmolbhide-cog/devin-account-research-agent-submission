"use client";

import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { ArrowLeft, Check, Copy, ExternalLink, GraduationCap, Pencil, RotateCw, Send, ThumbsDown, ThumbsUp, X, ChevronDown } from "lucide-react";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { api, type Brief, type Contact, type Draft, type DraftCheck, type DraftGap, type Fact, type Signal, type TouchStatus, type WarmPath, isReadOnlyError, THUMBS_DOWN_REASONS, type TeamHint } from "@/lib/api";
import { OutcomeButtons, TeachBox } from "@/components/rep/teach-box";
import { TeamHints } from "@/components/rep/voice-model";
import { fmtDate, titleCase } from "@/lib/format";
import { DraftStatusBadge, RoleBadge, Chip, Tag, type DotTone } from "@/components/badges";
import { EvidencePopover } from "@/components/evidence-popover";
import { EmptyState } from "@/components/empty-state";
import { useCurrentRep } from "@/lib/current-rep";
import { Guidance } from "@/components/page-header";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { ConversationsTab } from "./conversations-tab";
import { StrengthMeter } from "@/components/score-bar";
import { PriorityBadge } from "@/components/plan";
import { cn } from "@/lib/utils";
import { writeClipboard } from "@/components/focus/bits";
import { Face } from "@/components/person-face";
import { PersonLink } from "./person-sheet";

const FORMAT_LABEL: Record<Draft["format"], string> = {
  email: "Email",
  email_followup: "Follow-up",
  linkedin_note: "LinkedIn note",
  linkedin_message: "LinkedIn message",
  internal_forward: "Internal forward",
};

const VARIANT_LABEL: Record<Draft["variant"], string> = {
  signal_led: "Leads with why now",
  warm_path_led: "Leads with the intro",
  use_case_led: "Leads with the use case",
  call_led: "Follows up the call",
};

function checkEntries(checks: Draft["checks"]): { name: string; passed: boolean; detail: string }[] {
  return Object.entries(checks ?? {}).map(([name, v]) => {
    if (typeof v === "boolean") return { name, passed: v, detail: "" };
    const c = (v ?? {}) as DraftCheck;
    return { name, passed: Boolean(c.passed), detail: typeof c.detail === "string" ? c.detail : c.detail ? JSON.stringify(c.detail) : "" };
  });
}

function contactSummary(drafts: Draft[], touch: TouchStatus | undefined): { label: string; tone: DotTone } {
  if (touch === "blocked") return { label: "Blocked: opted out", tone: "danger" };
  if (touch === "owner_review") return { label: "Teammate owns this", tone: "warning" };
  if (drafts.some((d) => d.status === "sent")) return { label: "Sent", tone: "brand" };
  if (drafts.some((d) => d.status === "approved")) return { label: "Approved", tone: "success" };
  if (drafts.every((d) => d.status === "rejected" || d.status === "skipped")) return { label: "Skipped", tone: "neutral" };
  if (drafts.some((d) => d.passed_all_checks)) return { label: "Ready to send", tone: "success" };
  return { label: "Needs a look", tone: "warning" };
}

const TOUCH_RANK: Record<TouchStatus, number> = { blocked: 4, suppressed: 3, owner_review: 2, align_to_campaign: 1, clear: 0 };

function draftLabel(d: Draft, i: number, emailCount: number): string {
  if (d.format === "email") return emailCount > 1 ? `Email ${String.fromCharCode(65 + i)}` : "Email";
  return FORMAT_LABEL[d.format] ?? d.format;
}

function ActionButton({ onClick, icon, label, active, tone, disabled, primary }: { onClick?: () => void; icon: React.ReactNode; label: string; active?: boolean; tone?: "success" | "danger" | "brand"; disabled?: boolean; primary?: boolean }) {
  const toneCls = primary
    ? "bg-primary text-primary-foreground border-primary hover:opacity-90"
    : active
      ? tone === "danger"
        ? "border-danger/40 bg-danger-soft text-danger"
        : tone === "brand"
          ? "border-brand/40 bg-brand-soft text-brand"
          : "border-success/40 bg-success-soft text-success"
      : "text-muted-foreground hover:bg-muted hover:text-foreground";
  return (
    <button type="button" onClick={onClick} disabled={disabled} className={cn("inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11.5px] font-medium transition-colors disabled:opacity-50", toneCls)}>
      {icon}
      {label}
    </button>
  );
}

function NotePopover({ label, icon, placeholder, onSubmit, tone, busy, chips }: { label: string; icon: React.ReactNode; placeholder: string; onSubmit: (note: string, reasons: string[]) => Promise<void>; tone?: "danger" | "brand"; busy?: boolean; chips?: readonly string[] }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [reasons, setReasons] = useState<string[]>([]);
  const toggleReason = (r: string) => setReasons((rs) => (rs.includes(r) ? rs.filter((x) => x !== r) : [...rs, r]));
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button type="button" disabled={busy} className="inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11.5px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-50">
          {icon}
          {label}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" side="top" className="w-80 space-y-2 p-3">
        <div className="text-[12px] font-medium">{label}</div>
        {chips?.length ? (
          <div className="flex flex-wrap gap-1">
            {chips.map((c) => (
              <button key={c} type="button" onClick={() => toggleReason(c)} aria-pressed={reasons.includes(c)} className={cn("rounded-full border px-2 py-0.5 text-[11px]", reasons.includes(c) ? "border-danger/40 bg-danger-soft text-danger" : "text-muted-foreground hover:bg-muted")}>
                {c}
              </button>
            ))}
          </div>
        ) : null}
        <Textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder={placeholder} rows={3} className="text-[12.5px]" autoFocus />
        <div className="flex justify-end gap-2">
          <button type="button" onClick={() => setOpen(false)} className="h-7 rounded-md px-2 text-[11.5px] text-muted-foreground hover:bg-muted">
            Cancel
          </button>
          <button
            type="button"
            onClick={async () => {
              await onSubmit(note, reasons);
              setNote("");
              setReasons([]);
              setOpen(false);
            }}
            className={cn("h-7 rounded-md px-2.5 text-[11.5px] font-medium", tone === "danger" ? "bg-danger text-white" : "bg-primary text-primary-foreground")}
          >
            Submit
          </button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

function FactChip({ fact }: { fact: Fact }) {
  const label = titleCase(fact.field.split(".").slice(1).join(" "));
  return (
    <EvidencePopover evidence={fact.evidence} confidence={fact.confidence} extra={[{ label: "value", value: typeof fact.value === "object" ? JSON.stringify(fact.value).slice(0, 160) : String(fact.value) }, { label: "rationale", value: fact.rationale }]}>
      <Chip tone="strong" className="cursor-help hover:ring-2 hover:ring-ring/25" title={fact.field}>
        {label}
        <span className="num text-muted-foreground">{fact.confidence.toFixed(2)}</span>
      </Chip>
    </EvidencePopover>
  );
}

function SignalChip({ signal }: { signal: Signal }) {
  return (
    <EvidencePopover evidence={signal.evidence} confidence={signal.confidence} extra={[{ label: "claim", value: signal.claim }, { label: "published", value: signal.published_at ? fmtDate(signal.published_at) : null }]}>
      <Chip tone="brand" className="cursor-help hover:ring-2 hover:ring-ring/25" title={signal.claim}>
        {titleCase(signal.cls)}
        <StrengthMeter n={signal.strength} />
      </Chip>
    </EvidencePopover>
  );
}

function WarmChip({ path }: { path: WarmPath }) {
  return (
    <EvidencePopover evidence={path.evidence} confidence={path.score} extra={[{ label: "route", value: path.route }, { label: "ask", value: path.suggested_ask }]}>
      <Chip tone="success" className="cursor-help hover:ring-2 hover:ring-ring/25">
        via {path.via}
      </Chip>
    </EvidencePopover>
  );
}

export function DraftReader({ draft, contact, brief, onChange }: { draft: Draft; contact: Contact | undefined; brief: Brief; onChange: (d: Draft) => void }) {
  const { id: rep, name: repName } = useCurrentRep();
  const [editing, setEditing] = useState(false);
  const [body, setBody] = useState(draft.body);
  const [voice, setVoice] = useState<"voiced" | "pre">("voiced");
  const [busy, setBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [showPassed, setShowPassed] = useState(false);
  const [teachOpen, setTeachOpen] = useState(false);
  const [hints, setHints] = useState<TeamHint[]>([]);
  const [outcomes, setOutcomes] = useState<Set<string>>(() => new Set());
  const checks = useMemo(() => checkEntries(draft.checks), [draft.checks]);
  const failed = checks.filter((c) => !c.passed);
  const passed = checks.filter((c) => c.passed);
  const facts = useMemo(() => draft.fact_ids.map((id) => brief.facts.find((f) => f.id === id)).filter(Boolean) as Fact[], [draft.fact_ids, brief.facts]);
  const signals = useMemo(() => draft.signal_ids.map((id) => brief.signals.find((s) => s.id === id)).filter(Boolean) as Signal[], [draft.signal_ids, brief.signals]);
  const warm = draft.warm_path_id ? brief.warm_paths.find((w) => w.id === draft.warm_path_id) : null;
  const hasPreVoice = Boolean(draft.body_pre_voice);
  const samePreVoice = hasPreVoice && draft.body_pre_voice === draft.body;
  const shown = voice === "pre" && draft.body_pre_voice ? draft.body_pre_voice : draft.body;

  useEffect(() => {
    setBody(draft.body);
    setEditing(false);
    setVoice("voiced");
    setOutcomes(new Set());
  }, [draft.id, draft.body]);

  // Team hint chip: what converted for this signal class / persona / format across reps (aggregates only).
  const leadSignal = typeof draft.checks?.lead_signal_cls === "string" ? (draft.checks.lead_signal_cls as string) : brief.signals.find((s) => draft.signal_ids.includes(s.id))?.cls ?? null;
  const persona = draft.persona ?? contact?.buying_role ?? null;
  useEffect(() => {
    let alive = true;
    api.hints(rep || draft.rep_id, { signal_cls: leadSignal, persona, format: draft.format })
      .then((h) => alive && setHints(h.hints.slice(0, 2)))
      .catch(() => alive && setHints([]));
    return () => {
      alive = false;
    };
  }, [rep, draft.rep_id, draft.format, leadSignal, persona]);

  const flash = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 2500);
  };

  const send = async (kind: "thumbs_up" | "thumbs_down" | "edit" | "sent" | "skip" | "replied" | "meeting", extra: { note?: string; before?: string; after?: string; reasons?: string[] } = {}) => {
    setBusy(kind);
    try {
      const res = await api.feedback(draft.id, { rep_id: rep || draft.rep_id, kind, ...extra });
      onChange(res.draft);
      flash(`${titleCase(kind)} recorded`);
    } catch (e) {
      if (!isReadOnlyError(e)) flash(`Failed: ${(e as Error).message}`);
    } finally {
      setBusy(null);
    }
  };

  const regenerate = async (note: string) => {
    setBusy("regenerate");
    try {
      const res = await api.regenerate(draft.id, { note, rep_id: rep || draft.rep_id });
      onChange(res.draft);
      setBody(res.draft.body);
      flash("Regenerated");
    } catch (e) {
      if (isReadOnlyError(e)) return;
      const err = e as { status?: number; message: string };
      flash(err.status === 501 ? "Regenerate is not available yet (drafter.regenerate missing)" : `Failed: ${err.message}`);
    } finally {
      setBusy(null);
    }
  };

  const copy = async () => {
    if (await writeClipboard(draft.subject ? `Subject: ${draft.subject}\n\n${shown}` : shown)) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } else flash("Clipboard unavailable");
  };

  const isEmail = draft.format === "email" || draft.format === "email_followup";

  return (
    <div className="flex min-h-full flex-col">
      <div className="flex-1 space-y-4 p-4 sm:p-5">
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
          <DraftStatusBadge status={draft.status} />
          <Tag>{VARIANT_LABEL[draft.variant] ?? draft.variant}</Tag>
          <Tag>{FORMAT_LABEL[draft.format] ?? draft.format}</Tag>
          <span className={cn("num inline-flex items-center gap-1", draft.passed_all_checks ? "text-success" : failed.length ? "text-warning" : "")}>
            {draft.passed_all_checks ? <Check className="size-3" /> : null}
            {checks.length ? `${passed.length}/${checks.length} checks` : "no checks"}
          </span>
          <span className="num ml-auto" title={fmtDate(draft.created_at, { time: true })}>
            {fmtDate(draft.created_at, { time: true })}
          </span>
        </div>

        <header className="rounded-md border bg-background">
          <dl className="divide-y text-[12px]">
            <div className="grid grid-cols-[64px_minmax(0,1fr)] items-baseline gap-2 px-3 py-1.5">
              <dt className="text-muted-foreground">To</dt>
              <dd className="flex min-w-0 items-center gap-1.5 truncate">
                <Face name={contact?.name ?? "?"} src={contact?.photo_url} size={16} className="self-center" />
                <span className="font-medium text-foreground">{contact?.name ?? "Unknown person"}</span>
                {contact?.title ? <span className="text-muted-foreground"> · {contact.title}</span> : null}
              </dd>
            </div>
            <div className="grid grid-cols-[64px_minmax(0,1fr)] items-baseline gap-2 px-3 py-1.5">
              <dt className="text-muted-foreground">From</dt>
              <dd className="min-w-0 truncate text-foreground">
                {rep && draft.rep_id === rep ? repName ?? "You" : draft.rep_id === "admin" ? "Admin" : titleCase(draft.rep_id)}
                {draft.voice_profile_id ? <span className="text-muted-foreground"> · in your voice</span> : null}
              </dd>
            </div>
            {isEmail ? (
              <div className="grid grid-cols-[64px_minmax(0,1fr)] items-baseline gap-2 px-3 py-2">
                <dt className="text-muted-foreground">Subject</dt>
                <dd className="min-w-0 text-[14px] font-semibold leading-5 tracking-tight text-foreground">
                  {draft.subject ?? <span className="font-normal text-muted-foreground">no subject</span>}
                  {draft.subject ? <span className="num ml-2 text-[11px] font-normal text-muted-foreground">{draft.subject.length} chars</span> : null}
                </dd>
              </div>
            ) : null}
          </dl>
        </header>

        {hints.length ? <TeamHints hints={hints} title="Team" /> : null}

        {hasPreVoice ? (
          <div className="flex flex-wrap items-center gap-2">
            <SegmentedControl
              label="Voice"
              value={voice}
              onValueChange={(v) => setVoice(v as "voiced" | "pre")}
              options={[
                { value: "voiced", label: "In your voice" },
                { value: "pre", label: "Before" },
              ]}
            />
            <span className="text-[12px] text-muted-foreground">{samePreVoice ? "No voice applied yet: both versions are the same." : "Before is the draft as written, ahead of matching your writing style."}</span>
          </div>
        ) : null}

        {editing ? (
          <div className="space-y-2">
            <Textarea value={body} onChange={(e) => setBody(e.target.value)} rows={Math.max(8, body.split("\n").length + 2)} className="draft-body max-w-none font-sans" />
            <span className="num text-[11px] text-muted-foreground">{body.length} chars</span>
          </div>
        ) : (
          <div className="draft-body text-foreground">{shown}</div>
        )}

        {draft.offer || facts.length || signals.length || warm || draft.utterance_ids.length ? (
          <div className="space-y-2 border-t pt-3">
            {draft.offer ? (
              <p className="text-[12px] leading-5 text-muted-foreground">
                <span className="text-foreground">Offer</span> · {draft.offer}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-1.5">
              {facts.map((f) => (
                <FactChip key={f.id} fact={f} />
              ))}
              {signals.map((s) => (
                <SignalChip key={s.id} signal={s} />
              ))}
              {warm ? <WarmChip path={warm} /> : null}
              {draft.utterance_ids.length ? <Tag>{draft.utterance_ids.length} call quotes</Tag> : null}
              {!facts.length && !signals.length && !warm && !draft.utterance_ids.length ? <span className="text-[11px] text-muted-foreground">No fact or signal citations.</span> : null}
            </div>
          </div>
        ) : null}

        {teachOpen ? (
          <TeachBox
            rep={rep || draft.rep_id}
            draftId={draft.id}
            format={draft.format}
            onApply={async (after) => {
              await send("edit", { before: draft.body, after });
              setBody(after);
            }}
            onRegenerated={(ds) => {
              for (const d of ds) onChange(d);
              flash(`Regenerated ${ds.length} draft${ds.length === 1 ? "" : "s"}`);
            }}
          />
        ) : null}

        {checks.length ? (
          <div className="space-y-1 border-t pt-3 text-[11.5px]">
            {failed.map((c) => (
              <div key={c.name} className="flex items-start gap-1.5">
                <X className="mt-0.5 size-3 shrink-0 text-danger" />
                <span>
                  <span className="font-medium">{titleCase(c.name)}</span>
                  {c.detail ? <span className="text-muted-foreground"> · {c.detail}</span> : null}
                </span>
              </div>
            ))}
            <button type="button" onClick={() => setShowPassed((v) => !v)} className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground" aria-expanded={showPassed}>
              <Check className="size-3 text-success" />
              {passed.length} passed
              <ChevronDown className={cn("size-3 transition-transform", showPassed && "rotate-180")} />
            </button>
            {showPassed ? (
              <ul className="grid grid-cols-1 gap-x-4 gap-y-0.5 pl-4 text-muted-foreground sm:grid-cols-2">
                {passed.map((c) => (
                  <li key={c.name} title={c.detail}>
                    {titleCase(c.name)}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
      </div>

      <div className="sticky bottom-0 z-10 flex flex-wrap items-center gap-1.5 border-t bg-card/95 px-4 py-2 backdrop-blur sm:px-5">
        {editing ? (
          <>
            <ActionButton
              primary
              icon={<Check className="size-3" />}
              label="Save edit"
              disabled={busy !== null || body === draft.body}
              onClick={async () => {
                await send("edit", { before: draft.body, after: body });
                setEditing(false);
              }}
            />
            <ActionButton
              icon={<X className="size-3" />}
              label="Cancel"
              onClick={() => {
                setBody(draft.body);
                setEditing(false);
              }}
            />
          </>
        ) : (
          <>
            <ActionButton icon={<ThumbsUp className="size-3" />} label="Approve" tone="success" active={draft.status === "approved"} disabled={busy !== null} onClick={() => send("thumbs_up")} />
            <NotePopover label="Not right" icon={<ThumbsDown className="size-3" />} placeholder="What is off? Anything beyond the chips..." tone="danger" busy={busy !== null} chips={THUMBS_DOWN_REASONS} onSubmit={(note, reasons) => send("thumbs_down", { note, reasons })} />
            <ActionButton icon={<Pencil className="size-3" />} label="Edit" tone="brand" disabled={busy !== null} onClick={() => setEditing(true)} />
            <NotePopover label="Rewrite" icon={<RotateCw className={cn("size-3", busy === "regenerate" && "animate-spin")} />} placeholder="How should it change? e.g. shorter, lead with the hiring news" busy={busy !== null} onSubmit={regenerate} />
            <ActionButton icon={<Send className="size-3" />} label={draft.status === "sent" ? "Sent" : "Mark sent"} tone="brand" active={draft.status === "sent"} disabled={busy !== null || draft.status === "sent"} onClick={() => send("sent")} />
            <OutcomeButtons
              sent={draft.status === "sent"}
              recorded={outcomes}
              busy={busy !== null}
              onRecord={async (kind) => {
                await send(kind);
                setOutcomes((o) => new Set([...o, kind]));
              }}
            />
            <ActionButton icon={<GraduationCap className="size-3" />} label="Teach" active={teachOpen} tone="brand" onClick={() => setTeachOpen((v) => !v)} />
            <ActionButton primary icon={copied ? <Check className="size-3" /> : <Copy className="size-3" />} label={copied ? "Copied" : "Copy to send"} onClick={copy} />
          </>
        )}
        {toast ? (
          <span className="ml-auto text-[11px] text-muted-foreground" role="status">
            {toast}
          </span>
        ) : null}
      </div>
    </div>
  );
}

export function MessagesTab({ brief, onBriefChange }: { brief: Brief; onBriefChange: (updater: (prev: Brief | null) => Brief | null) => void }) {
  const contacts = useMemo(() => new Map(brief.contacts.map((c) => [c.id, c])), [brief.contacts]);
  const planItems = useMemo(() => brief.plan?.contacts ?? {}, [brief.plan]);
  const groups = useMemo(() => {
    const m = new Map<string, Draft[]>();
    for (const d of brief.drafts) m.set(d.contact_id, [...(m.get(d.contact_id) ?? []), d]);
    // Plan order first (P1 before P2 before P3, anchors first within a band), rank score as the fallback.
    const order = (id: string) => planItems[id]?.rank ?? 10_000 - (contacts.get(id)?.rank_score ?? -1);
    return [...m.entries()].sort((a, b) => order(a[0]) - order(b[0])).map(([cid, drafts]) => {
      const emails = drafts.filter((d) => d.format === "email");
      const others = drafts.filter((d) => d.format !== "email");
      return { cid, drafts: [...emails, ...others], emails: emails.length };
    });
  }, [brief.drafts, contacts, planItems]);

  const touchBy = useMemo(() => {
    const m = new Map<string, TouchStatus>();
    for (const t of brief.touches) {
      if (!t.contact_id) continue;
      const prev = m.get(t.contact_id);
      if (!prev || TOUCH_RANK[t.status] > TOUCH_RANK[prev]) m.set(t.contact_id, t.status);
    }
    return m;
  }, [brief.touches]);
  const params = useSearchParams();
  const wanted = params?.get("contact") ?? null;
  const [selectedContact, setSelectedContact] = useState<string | null>(wanted);
  useEffect(() => {
    if (wanted) setSelectedContact(wanted);
  }, [wanted]);
  const [selectedDraft, setSelectedDraft] = useState<Record<string, string>>({});
  const [mobileList, setMobileList] = useState(true);
  const cid = selectedContact && groups.some((g) => g.cid === selectedContact) ? selectedContact : groups[0]?.cid ?? null;
  const group = groups.find((g) => g.cid === cid) ?? null;
  const draftId = group ? (selectedDraft[group.cid] && group.drafts.some((d) => d.id === selectedDraft[group.cid]) ? selectedDraft[group.cid] : group.drafts[0]?.id) : null;
  const draft = group?.drafts.find((d) => d.id === draftId) ?? null;

  const update = (d: Draft) => onBriefChange((prev) => (prev ? { ...prev, drafts: prev.drafts.map((x) => (x.id === d.id ? d : x)) } : prev));
  const gaps = useMemo(() => brief.draft_gaps ?? [], [brief.draft_gaps]);
  const gapsFor = (contactId: string | null) => gaps.filter((g) => g.contact_id === contactId);
  // people whose every draft failed its checks: nothing to read, but the gap is shown rather than hidden
  const onlyGaps = useMemo(() => {
    const seen = new Set<string>();
    return gaps.filter((g) => g.all_rejected && !groups.some((x) => x.cid === g.contact_id) && !seen.has(g.contact_id) && seen.add(g.contact_id));
  }, [gaps, groups]);

  if (brief.drafts.length === 0) {
    return (
      <div className="space-y-3">
        <EmptyState title="No messages yet" description="Cog writes messages last, only to people no teammate is already talking to. Run Full research on this account to get them." />
        {onlyGaps.length ? <GapLines gaps={gaps} /> : null}
      </div>
    );
  }

  return (
    <div className="card grid min-h-[560px] grid-cols-1 overflow-hidden lg:grid-cols-[288px_minmax(0,1fr)]">
      <aside className={cn("border-b lg:border-b-0 lg:border-r", !mobileList && "hidden lg:block")} aria-label="Contacts with drafts">
        <div className="flex h-9 items-center justify-between border-b px-3 text-[11px] text-muted-foreground">
          <span>
            {groups.length} contact{groups.length === 1 ? "" : "s"} · {brief.drafts.length} drafts
          </span>
        </div>
        <ul className="divide-y">
          {groups.map((g) => {
            const c = contacts.get(g.cid);
            const sum = contactSummary(g.drafts, touchBy.get(g.cid));
            const active = g.cid === cid;
            return (
              <li key={g.cid}>
                <button
                  type="button"
                  aria-current={active ? "true" : undefined}
                  onClick={() => {
                    setSelectedContact(g.cid);
                    setMobileList(false);
                  }}
                  className={cn("flex w-full flex-col gap-1 px-3 py-2.5 text-left transition-colors hover:bg-hover", active && "bg-purple-tint/60")}
                >
                  <span className="flex items-center justify-between gap-2">
                    <span className="flex min-w-0 items-center gap-2">
                      {planItems[g.cid] ? <PriorityBadge p={planItems[g.cid].priority} /> : null}
                      <Face name={c?.name ?? "?"} src={c?.photo_url} size={22} />
                      <span className="truncate text-[13px] font-medium">{c?.name ?? "Unknown person"}</span>
                    </span>
                    <span className="num shrink-0 text-[11px] text-muted-foreground">{g.drafts.length}</span>
                  </span>
                  <span className="truncate text-[11.5px] text-muted-foreground">{c?.title ?? ""}</span>
                  {planItems[g.cid] ? <span className="line-clamp-2 text-[11.5px] leading-4 text-text-secondary">{planItems[g.cid].do}</span> : null}
                  <span className="flex items-center gap-1.5">
                    <Chip tone={sum.tone}>{sum.label}</Chip>
                    {c ? <RoleBadge role={c.buying_role} short /> : null}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </aside>
      <section className={cn("flex min-w-0 flex-col", mobileList && "hidden lg:flex")} aria-label="Draft reader">
        {group && draft ? (
          <>
            <div className="flex items-center gap-2 border-b px-3 py-2">
              <button type="button" onClick={() => setMobileList(true)} className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted lg:hidden" aria-label="Back to contacts">
                <ArrowLeft className="size-4" />
              </button>
              <Face name={contacts.get(group.cid)?.name ?? "?"} src={contacts.get(group.cid)?.photo_url} size={32} />
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <PersonLink id={group.cid} className="truncate text-[13px] font-semibold" title="Open background">
                    {contacts.get(group.cid)?.name ?? "Unknown person"}
                  </PersonLink>
                  {contacts.get(group.cid)?.linkedin_url ? (
                    <a href={contacts.get(group.cid)!.linkedin_url!} target="_blank" rel="noreferrer" className="text-muted-foreground hover:text-foreground" aria-label="LinkedIn profile">
                      <ExternalLink className="size-3" />
                    </a>
                  ) : null}
                </div>
                <div className="truncate text-[11.5px] text-muted-foreground">{contacts.get(group.cid)?.title}</div>
              </div>
            </div>
            <div className="overflow-x-auto border-b px-3 scrollbar-thin">
              <Tabs value={draft.id} onValueChange={(v) => setSelectedDraft((s) => ({ ...s, [group.cid]: v }))}>
                <TabsList variant="line" className="h-9 w-max gap-0 rounded-none p-0">
                  {group.drafts.map((d, i) => (
                    <TabsTrigger key={d.id} value={d.id} className="h-9 rounded-none px-2.5 text-[12px]">
                      {draftLabel(d, i, group.emails)}
                      <span className="ml-1 hidden text-muted-foreground sm:inline">{VARIANT_LABEL[d.variant]}</span>
                      {!d.passed_all_checks ? <span className="ml-1 size-1.5 rounded-full bg-warning" aria-label="has failing checks" /> : null}
                    </TabsTrigger>
                  ))}
                </TabsList>
              </Tabs>
            </div>
            <DraftReader key={draft.id} draft={draft} contact={contacts.get(group.cid)} brief={brief} onChange={update} />
            {gapsFor(group.cid).length ? <GapLines gaps={gapsFor(group.cid)} className="border-t px-4 py-3" /> : null}
          </>
        ) : (
          <EmptyState compact className="m-4" title="Pick a person" description="Their messages open here." />
        )}
      </section>
      {onlyGaps.length ? <GapLines gaps={onlyGaps} className="border-t px-4 py-3 lg:col-span-2" /> : null}
    </div>
  );
}

/** "No draft cleared the checks for X: email / signal_led failed no_extra_links, genericity_judge." Shown in place of a
 *  rejected draft; the draft itself never reaches the reader. */
function GapLines({ gaps, className }: { gaps: DraftGap[]; className?: string }) {
  return (
    <ul className={cn("space-y-1 text-[12px] leading-4 text-muted-foreground", className)} aria-label="Drafts that failed their checks">
      {gaps.map((g) => (
        <li key={g.draft_id ?? `${g.contact_id}-${g.format}-${g.variant}`} className="flex items-start gap-1.5">
          <X className="mt-0.5 size-3 shrink-0 text-warning" aria-hidden />
          <span>{g.text}</span>
        </li>
      ))}
    </ul>
  );
}

/** Messages: the two-pane reader, then calls and the proposed next step folded into one panel. */
export function MessagesSection({ brief, onBriefChange }: { brief: Brief; onBriefChange: (updater: (prev: Brief | null) => Brief | null) => void }) {
  const [open, setOpen] = useState(false);
  const calls = brief.interactions.length;
  return (
    <div className="space-y-4">
      <Guidance>One drafted message per person, best person first. Read it, edit if you like, then copy it into your own email or LinkedIn. Cog never sends anything.</Guidance>
      <MessagesTab brief={brief} onBriefChange={onBriefChange} />
      <Collapsible variant="card" open={open} onOpenChange={setOpen} className="border-line">
        <CollapsibleTrigger className="px-4 py-3">
          <span className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
            <span className="text-[14px] font-semibold tracking-tight">Calls and next step</span>
            <span className="text-[13px] font-normal text-muted-foreground">
              {calls ? `${calls} call${calls === 1 ? "" : "s"} on record${brief.next_step ? " · next step proposed" : ""}` : "no calls on record yet"}
            </span>
          </span>
        </CollapsibleTrigger>
        <CollapsibleContent>{open ? <ConversationsTab brief={brief} /> : null}</CollapsibleContent>
      </Collapsible>
    </div>
  );
}
