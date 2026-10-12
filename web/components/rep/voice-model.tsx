"use client";

/**
 * The learning side of the Your voice page: the rules table (on/off, how each one is checked), team hints from the
 * redacted cross-rep corpus, and the model card for the rep's voice adapter (version, score trend, training
 * progress toward the thresholds, Retrain and Rollback).
 */

import { useEffect, useState } from "react";
import { Loader2, RotateCcw, Sparkles } from "lucide-react";
import { api, isReadOnlyError, type RepRule, type TeamHint, type VoiceCard } from "@/lib/api";
import { Checkbox } from "@/components/ui/checkbox";
import { Badge } from "@/components/ui/badge";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

export function ruleList(raw: unknown): RepRule[] {
  const arr = Array.isArray(raw) ? raw : raw && typeof raw === "object" && Array.isArray((raw as { rules?: unknown }).rules) ? (raw as { rules: unknown[] }).rules : [];
  return arr.filter((r): r is RepRule => !!r && typeof r === "object" && typeof (r as RepRule).text === "string" && typeof (r as RepRule).id === "string");
}

function CheckBadge({ rule }: { rule: RepRule }) {
  const label = rule.check_label ?? (rule.check ? rule.check.kind : "prompt only");
  const coded = rule.check !== null && label !== "prompt only";
  return (
    <span title={coded ? "Enforced by a code check on every draft" : "Given to the model as an instruction; not enforced in code"} className={cn("inline-flex max-w-full items-center rounded-md px-1.5 py-0.5 text-[11px]", coded ? "bg-success-soft text-success" : "bg-muted text-muted-foreground")}>
      <span className="truncate">{coded ? label : "prompt only"}</span>
    </span>
  );
}

export function RulesTable({ rep, rules: initial, mine }: { rep: string; rules: RepRule[]; mine: boolean }) {
  const [rules, setRules] = useState(initial);
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => setRules(initial), [initial]);
  const live = rules.filter((r) => r.status !== "retired");
  const retired = rules.filter((r) => r.status === "retired");
  const toggle = async (r: RepRule) => {
    setBusy(r.id);
    try {
      const res = await api.setRule(rep, r.id, !r.enabled);
      setRules((rs) => rs.map((x) => (x.id === r.id ? { ...x, ...res.rule } : x)));
    } catch (e) {
      if (!isReadOnlyError(e)) toast((e as Error).message, { tone: "warning" });
    } finally {
      setBusy(null);
    }
  };
  if (!rules.length) return null;
  return (
    <div className="card overflow-hidden">
      <table className="w-full text-[12.5px]">
        <thead className="bg-muted/50 text-left text-[11px] uppercase tracking-wide text-muted-foreground">
          <tr>
            <th className="px-3 py-2 font-medium">On</th>
            <th className="px-3 py-2 font-medium">Rule</th>
            <th className="px-3 py-2 font-medium">How it is checked</th>
            <th className="hidden px-3 py-2 font-medium sm:table-cell">Applies to</th>
            <th className="hidden px-3 py-2 font-medium sm:table-cell">Status</th>
          </tr>
        </thead>
        <tbody className="divide-y">
          {live.map((r) => (
            <tr key={r.id} className={cn(!r.enabled && "opacity-60")}>
              <td className="px-3 py-2">
                <Checkbox checked={r.enabled} disabled={!mine || busy === r.id} onCheckedChange={() => toggle(r)} aria-label={`Rule ${r.enabled ? "on" : "off"}`} />
              </td>
              <td className="px-3 py-2">
                <span className="font-medium">{r.text}</span>
                {r.severity === "advisory" ? <span className="ml-1.5 text-[11px] text-muted-foreground">advisory</span> : null}
              </td>
              <td className="px-3 py-2"><CheckBadge rule={r} /></td>
              <td className="hidden px-3 py-2 text-muted-foreground sm:table-cell">
                {r.formats.length ? r.formats.map((f) => f.replace(/_/g, " ")).join(", ") : "every format"}
                {r.scope !== "rep" && r.scope_id ? ` · ${r.scope} ${r.scope_id}` : ""}
              </td>
              <td className="hidden px-3 py-2 sm:table-cell">
                {r.status === "active" ? <Badge variant="outline" className="border-success/40 bg-success-soft text-success">Active</Badge> : <Badge variant="outline" className="text-muted-foreground">Suggestion</Badge>}
                <span className="ml-1.5 text-[11px] text-muted-foreground">{r.source === "coach" ? "you taught it" : r.source === "note" ? "from a note" : `seen ${r.support}x`}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {retired.length ? (
        <details className="border-t px-3 py-2 text-[12px] text-muted-foreground">
          <summary className="cursor-pointer">{retired.length} retired rule{retired.length === 1 ? "" : "s"}</summary>
          <ul className="mt-1 space-y-0.5">
            {retired.map((r) => (
              <li key={r.id} className="line-through decoration-muted-foreground/50">{r.text}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}

export function TeamHints({ hints, title = "What converts for the team" }: { hints: TeamHint[]; title?: string }) {
  if (!hints.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-[11.5px] text-muted-foreground">{title}:</span>
      {hints.map((h) => (
        <span
          key={h.text}
          title={`${h.label}${h.p !== null ? `, p=${h.p}` : ""}; ${Math.round(h.rate * 100)}% vs ${Math.round(h.rate_rest * 100)}% for the rest`}
          className={cn("inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11.5px]", h.direction === "up" ? "border-success/30 bg-success-soft/60 text-success" : "border-border bg-muted text-muted-foreground")}
        >
          <Sparkles className="size-3" /> {h.text}
          {h.label === "insufficient" ? <span className="opacity-70">(early)</span> : null}
        </span>
      ))}
    </div>
  );
}

function Progress({ label, have, need }: { label: string; have: number; need: number }) {
  const pct = Math.min(100, Math.round((have / Math.max(need, 1)) * 100));
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-[11.5px]">
        <span className="text-muted-foreground">{label}</span>
        <span className="num">{have}/{need}</span>
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
        <div className={cn("h-full rounded-full", pct >= 100 ? "bg-success" : "bg-brand/70")} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

export function ModelCard({ rep, voice: initial, mine }: { rep: string; voice: VoiceCard; mine: boolean }) {
  const [voice, setVoice] = useState(initial);
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => setVoice(initial), [initial]);
  const refresh = async () => {
    try {
      setVoice(await api.voice(rep));
    } catch {
      /* keep what we have */
    }
  };
  const run = async (what: string, fn: () => Promise<unknown>, ok: string) => {
    setBusy(what);
    try {
      await fn();
      toast(ok);
      await refresh();
    } catch (e) {
      if (!isReadOnlyError(e)) toast((e as Error).message, { tone: "warning" });
    } finally {
      setBusy(null);
    }
  };
  const active = voice.active;
  const p = voice.progress;
  const scored = voice.trend.filter((t) => t.voice_score !== null);
  return (
    <div className="card space-y-4 p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[15px] font-medium">Your voice model</div>
          <p className="text-[12.5px] text-muted-foreground">
            {active ? (
              <>
                Adapter v{active.version} ({active.stage.toUpperCase()}) on {active.base}
                {active.eval?.voice_score !== undefined ? `, voice score ${active.eval.voice_score}` : ""}. Drafts are voiced by it first, the base model next, Claude last; every stage is checked in code.
              </>
            ) : (
              <>No adapter yet: drafts are voiced by the base model with your style card and your own accepted messages, then checked in code. An adapter trains once there is enough of your writing.</>
            )}
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <button
            type="button"
            disabled={!mine || busy !== null || !voice.can_train}
            title={voice.can_train ? "Submit a LoRA fine-tune on Together (costs money)" : voice.reasons.join("; ") || "thresholds not met"}
            onClick={() => run("train", () => api.voiceTrain(rep, { dry_run: false }), "Training submitted")}
            className="inline-flex h-7 items-center gap-1 rounded-md border bg-primary px-2 text-[11.5px] font-medium text-primary-foreground disabled:opacity-50"
          >
            {busy === "train" ? <Loader2 className="size-3 animate-spin" /> : <Sparkles className="size-3" />} Retrain
          </button>
          <button
            type="button"
            disabled={!mine || busy !== null}
            onClick={() => run("dry", () => api.voiceTrain(rep, { dry_run: true }), "Dry run written: datasets and plan under context/reps")}
            className="inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11.5px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
          >
            {busy === "dry" ? <Loader2 className="size-3 animate-spin" /> : null} Dry run
          </button>
          <button
            type="button"
            disabled={!mine || busy !== null || !active}
            onClick={() => run("rollback", () => api.voiceRollback(rep), "Rolled back")}
            className="inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11.5px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
          >
            {busy === "rollback" ? <Loader2 className="size-3 animate-spin" /> : <RotateCcw className="size-3" />} Rollback
          </button>
        </div>
      </div>
      {p ? (
        <div className="grid gap-3 sm:grid-cols-3">
          <Progress label="accepted messages (SFT)" have={p.sft.have} need={p.sft.need} />
          <Progress label="preference pairs (DPO)" have={p.dpo.have} need={p.dpo.need} />
          <Progress label="new rows since last adapter" have={Math.max(0, p.new_rows.have)} need={p.new_rows.need} />
        </div>
      ) : null}
      {voice.reasons.length && !voice.can_train ? <p className="text-[11.5px] text-muted-foreground">Retrain unlocks when: {voice.reasons.join("; ")}.</p> : null}
      {scored.length ? (
        <div>
          <div className="mb-1 text-[11.5px] text-muted-foreground">Voice score by version (0-100: rubric 50%, checks 30%, blind holdout 20%; promote at active + 2 and 95% checks)</div>
          <div className="flex flex-wrap gap-1.5">
            {scored.map((t) => (
              <span key={t.version} className={cn("num inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11.5px]", t.status === "active" ? "border-success/40 bg-success-soft text-success" : "text-muted-foreground")}>
                v{t.version} {t.voice_score}{t.pass_rate !== null ? ` · ${Math.round(t.pass_rate * 100)}% checks` : ""} · {t.status.replace("_", " ")}
              </span>
            ))}
          </div>
        </div>
      ) : null}
      {voice.ab_by_adapter && Object.keys(voice.ab_by_adapter.cells).length ? (
        <div className="text-[11.5px] text-muted-foreground">
          Reply rate given sent, by adapter:{" "}
          {Object.values(voice.ab_by_adapter.cells)
            .filter((c) => c.sent > 0)
            .map((c) => `${c.variant} ${c.format.replace(/_/g, " ")}: ${c.replied}/${c.sent}${c.reply_rate !== null ? ` (${Math.round(c.reply_rate * 100)}%)` : ""} ${c.label}`)
            .join("; ") || "nothing sent yet"}
        </div>
      ) : null}
    </div>
  );
}
