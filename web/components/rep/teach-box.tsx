"use client";

/**
 * Teach your voice: a plain-words instruction ("shorter, never say 'I hope this finds you well', always mention a
 * number") goes to POST /reps/{rep}/teach. The coach answers with rules that are checked in code, a style-card
 * patch, and a checked before/after of the current draft. The rep can apply the rewrite to this draft or regenerate
 * every open draft the new rules now fail. Also: Replied / Meeting booked buttons after a draft went out.
 */

import { useState } from "react";
import { CalendarCheck, Check, GraduationCap, Loader2, MessageSquareReply, RotateCw, X } from "lucide-react";
import { api, isReadOnlyError, READ_ONLY_MESSAGE, type CoachResult, type Draft } from "@/lib/api";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

const btn = "inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11.5px] font-medium transition-colors disabled:opacity-50";

export function TeachBox({
  rep,
  draftId,
  draftText,
  format,
  onApply,
  onRegenerated,
  compact,
}: {
  rep: string;
  draftId?: string | null;
  draftText?: string | null;
  format?: string | null;
  /** Apply the coach's rewrite to the draft on screen. */
  onApply?: (after: string) => Promise<void> | void;
  /** Regenerated drafts came back (stored drafts only). */
  onRegenerated?: (drafts: Draft[]) => void;
  compact?: boolean;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<"teach" | "apply" | "regen" | null>(null);
  const [res, setRes] = useState<CoachResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [applied, setApplied] = useState(false);
  const [regenDone, setRegenDone] = useState<number | null>(null);

  const teach = async () => {
    if (!text.trim()) return;
    setBusy("teach");
    setError(null);
    setApplied(false);
    setRegenDone(null);
    try {
      const r = await api.teach(rep, { instruction: text.trim(), draft_id: draftId ?? null, draft_text: draftId ? null : draftText ?? null, format: format ?? null });
      setRes(r);
    } catch (e) {
      // In the read-only demo the toast says so; repeat it here so the box itself does not look like nothing happened.
      setError(isReadOnlyError(e) ? `${READ_ONLY_MESSAGE}. Nothing was changed.` : (e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const apply = async () => {
    if (!res?.after || !onApply) return;
    setBusy("apply");
    try {
      await onApply(res.after);
      setApplied(true);
    } finally {
      setBusy(null);
    }
  };

  const regenerate = async () => {
    if (!res?.affected_draft_ids.length) return;
    setBusy("regen");
    try {
      const r = await api.regenerateMany(rep, { draft_ids: res.affected_draft_ids.slice(0, 10), note: res.instruction });
      setRegenDone(r.regenerated.length);
      onRegenerated?.(r.regenerated);
    } catch (e) {
      if (!isReadOnlyError(e)) setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className={cn("space-y-2 rounded-md border bg-background p-3", compact && "p-2.5")}>
      <div className="flex items-center gap-1.5 text-[12px] font-medium">
        <GraduationCap className="size-3.5 text-brand" /> Teach your voice
        <span className="font-normal text-muted-foreground"> · say it in plain words; Cog turns it into rules it checks in code</span>
      </div>
      <Textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={2}
        placeholder="e.g. shorter, drop the pleasantries, never say 'I hope this finds you well', always mention a number"
        className="text-[12.5px]"
      />
      <div className="flex flex-wrap items-center gap-1.5">
        <button type="button" onClick={teach} disabled={busy !== null || !text.trim()} className={cn(btn, "bg-primary text-primary-foreground border-primary hover:opacity-90")}>
          {busy === "teach" ? <Loader2 className="size-3 animate-spin" /> : <GraduationCap className="size-3" />} Teach
        </button>
        {error ? <span className="text-[11.5px] text-danger">{error}</span> : null}
      </div>

      {res ? (
        <div className="space-y-2 border-t pt-2 text-[12px]">
          <p className="text-text-secondary">{res.summary}</p>
          <ul className="space-y-1">
            {res.added.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center gap-1.5">
                <Check className="size-3 text-success" />
                <span>{a.merged_into ? "Merged into: " : "Added rule: "}{a.text}</span>
                <span className={cn("rounded-md px-1.5 py-0.5 text-[10.5px]", a.check_label && a.check_label !== "prompt only" ? "bg-success-soft text-success" : "bg-muted text-muted-foreground")}>
                  {a.check_label && a.check_label !== "prompt only" ? `${a.check_label} · checked in code` : "prompt only"}
                </span>
                {a.severity === "advisory" ? <span className="rounded-md bg-muted px-1.5 py-0.5 text-[10.5px] text-muted-foreground">advisory</span> : null}
                {a.formats.length ? <span className="text-[10.5px] text-muted-foreground">{a.formats.join(", ")}</span> : null}
              </li>
            ))}
            {res.retired.map((r) => (
              <li key={r.id} className="flex items-center gap-1.5 text-muted-foreground">
                <X className="size-3" /> Retired: {r.text} ({r.relation === "duplicates" ? "merged into the new rule" : "contradicted"})
              </li>
            ))}
            {res.refused.map((r) => (
              <li key={r} className="flex items-center gap-1.5 text-warning">
                <X className="size-3" /> Refused: {r}
              </li>
            ))}
            {res.style_card_changes.length ? <li className="text-muted-foreground">Style card: {res.style_card_changes.join("; ")}.</li> : null}
            {res.clarification ? <li className="text-warning">{res.clarification}</li> : null}
          </ul>

          {res.after ? (
            <div className="grid gap-2 sm:grid-cols-2">
              <div>
                <div className="mb-1 text-[11px] font-medium text-muted-foreground">Before</div>
                <div className="draft-body rounded-md bg-muted px-2.5 py-2 text-[12px] opacity-80">{res.before}</div>
              </div>
              <div>
                <div className="mb-1 flex items-center gap-1.5 text-[11px] font-medium text-muted-foreground">
                  After
                  {res.after_passed === true ? <span className="text-success">passes checks</span> : null}
                  {res.after_passed === false ? <span className="text-warning" title={res.after_failures.join("; ")}>fails {res.after_failures.length} check{res.after_failures.length === 1 ? "" : "s"}</span> : null}
                </div>
                <div className="draft-body rounded-md bg-success-soft/40 px-2.5 py-2 text-[12px]">{res.after}</div>
              </div>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-1.5">
            {res.after && onApply ? (
              <button type="button" onClick={apply} disabled={busy !== null || applied} className={cn(btn, "border-success/40 bg-success-soft text-success")}>
                {busy === "apply" ? <Loader2 className="size-3 animate-spin" /> : <Check className="size-3" />} {applied ? "Applied" : "Apply to this draft"}
              </button>
            ) : null}
            {res.open_drafts ? (
              <span className="text-[11.5px] text-muted-foreground">
                Affects {res.affected} of your {res.open_drafts} open drafts.
              </span>
            ) : null}
            {res.affected > 0 && onRegenerated ? (
              <button type="button" onClick={regenerate} disabled={busy !== null || regenDone !== null} className={cn(btn, "text-muted-foreground hover:bg-muted hover:text-foreground")}>
                {busy === "regen" ? <Loader2 className="size-3 animate-spin" /> : <RotateCw className="size-3" />}
                {regenDone !== null ? `Regenerated ${regenDone}` : `Regenerate ${Math.min(res.affected, 10)} draft${res.affected === 1 ? "" : "s"}`}
              </button>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** Replied / Meeting booked, shown once a draft went out. `onRecord` does the API call for the surface it lives on. */
export function OutcomeButtons({
  sent,
  recorded,
  busy,
  onRecord,
}: {
  sent: boolean;
  recorded: Set<string>;
  busy: boolean;
  onRecord: (kind: "replied" | "meeting") => Promise<void>;
}) {
  if (!sent) return null;
  return (
    <>
      <button type="button" disabled={busy || recorded.has("replied")} onClick={() => onRecord("replied")} className={cn(btn, recorded.has("replied") ? "border-brand/40 bg-brand-soft text-brand" : "text-muted-foreground hover:bg-muted hover:text-foreground")}>
        <MessageSquareReply className="size-3" /> {recorded.has("replied") ? "Replied" : "They replied"}
      </button>
      <button type="button" disabled={busy || recorded.has("meeting")} onClick={() => onRecord("meeting")} className={cn(btn, recorded.has("meeting") ? "border-success/40 bg-success-soft text-success" : "text-muted-foreground hover:bg-muted hover:text-foreground")}>
        <CalendarCheck className="size-3" /> {recorded.has("meeting") ? "Meeting booked" : "Meeting booked?"}
      </button>
    </>
  );
}
