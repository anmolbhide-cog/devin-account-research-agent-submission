"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, SlidersHorizontal } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { api, type RunMode, isReadOnlyError } from "@/lib/api";
import { useDataMode } from "@/lib/use-api";
import { useCurrentRep } from "@/lib/current-rep";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

const DEPTHS: { value: RunMode; label: string; hint: string }[] = [
  { value: "full", label: "Full research", hint: "Company, people, reasons to reach out now, and draft messages. A few minutes." },
  { value: "watch", label: "Quick scan", hint: "Checks an account you already researched for anything new since last time." },
  { value: "ae", label: "Account plan for an AE", hint: "Starts from your call notes and proposes the next step and follow-ups." },
];

const VOICE_KEY = "cog.voice";

type RepOption = { id: string; name: string };

/** Reps whose voice a draft can be written in: the signed-in rep first, then everyone in the exported index. */
function useVoices(): RepOption[] {
  const { id, name } = useCurrentRep();
  const [index, setIndex] = useState<RepOption[]>([]);
  useEffect(() => {
    let alive = true;
    fetch("/data/reps/index.json", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : { reps: [] }))
      .then((j: { reps?: { id: string; name?: string | null }[] }) => alive && setIndex((j.reps ?? []).map((r) => ({ id: r.id, name: r.name || r.id }))))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);
  const out: RepOption[] = [];
  if (id) out.push({ id, name: name ?? id });
  for (const r of index) if (!out.some((o) => o.id === r.id)) out.push(r);
  if (!out.some((o) => o.id === "default")) out.push({ id: "default", name: "Neutral house style" });
  return out;
}

function cleanDomain(v: string): string {
  return v.trim().toLowerCase().replace(/^https?:\/\//, "").replace(/^www\./, "").split("/")[0];
}

/**
 * The one obvious action: type a company domain and press Research. Depth and voice sit behind "Options"
 * with plain-language labels. In the read-only demo an already-researched domain opens its account instead.
 */
export function RunForm({ initialDomain = "", className, knownDomains = [], onStarted }: { initialDomain?: string; className?: string; knownDomains?: string[]; onStarted?: (runId: string) => void }) {
  const router = useRouter();
  const mode = useDataMode();
  const voices = useVoices();
  const { id: me } = useCurrentRep();
  const [domain, setDomain] = useState(initialDomain);
  const [depth, setDepth] = useState<RunMode>("full");
  const [voice, setVoice] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialDomain) setDomain(initialDomain);
  }, [initialDomain]);
  useEffect(() => {
    try {
      const v = window.localStorage.getItem(VOICE_KEY);
      if (v) setVoice(v);
    } catch {
      /* ignore */
    }
  }, []);
  const voiceId = voice || me || "default";
  const pickVoice = (v: string) => {
    setVoice(v);
    try {
      window.localStorage.setItem(VOICE_KEY, v);
    } catch {
      /* ignore */
    }
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const d = cleanDomain(domain);
    if (!d || !d.includes(".")) {
      setError("Enter a company domain, for example ford.com.");
      return;
    }
    setError(null);
    if (mode === "static") {
      if (knownDomains.includes(d)) {
        router.push(`/accounts/${encodeURIComponent(d)}`);
        return;
      }
      toast(`This demo shows saved research only. Open ${knownDomains.slice(0, 2).join(" or ") || "a saved account"}, or connect the API to research ${d}.`, { tone: "warning" });
      return;
    }
    setBusy(true);
    try {
      const { run_id } = await api.startRun({ domain: d, mode: depth, rep_id: voiceId });
      onStarted?.(run_id);
      router.push(`/runs/${run_id}`);
    } catch (err) {
      if (!isReadOnlyError(err)) setError((err as Error).message);
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className={cn("card p-4 sm:p-5", className)} aria-label="Research an account">
      <label htmlFor="domain" className="text-[14px] font-semibold tracking-tight">
        Research an account
      </label>
      <div className="mt-3 flex flex-col gap-2 sm:flex-row">
        <input
          id="domain"
          value={domain}
          onChange={(e) => setDomain(e.target.value)}
          placeholder="Company domain, e.g. ford.com"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          inputMode="url"
          className="h-12 w-full min-w-0 shrink-0 rounded-lg border sm:w-auto sm:flex-1 border-input bg-card px-4 text-[16px] outline-none placeholder:text-ink-3 focus:border-purple focus:ring-4 focus:ring-purple/15"
        />
        <button
          type="submit"
          disabled={busy}
          className="inline-flex h-12 items-center justify-center gap-2 rounded-lg bg-primary px-5 text-[15px] font-medium text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-60"
        >
          {busy ? "Starting…" : "Research"}
          <ArrowRight className="size-4" />
        </button>
      </div>
      {error ? (
        <p role="alert" className="mt-2 text-[13px] text-danger">
          {error}
        </p>
      ) : null}

      <Collapsible className="mt-3">
        <CollapsibleTrigger className="inline-flex w-auto gap-1.5 text-[13px] font-medium text-muted-foreground hover:text-foreground">
          <span className="inline-flex items-center gap-1.5">
            <SlidersHorizontal className="size-3.5" />
            Options
            <span className="font-normal text-ink-3">
              · {DEPTHS.find((d) => d.value === depth)?.label} · voice: {voices.find((v) => v.id === voiceId)?.name ?? voiceId}
            </span>
          </span>
        </CollapsibleTrigger>
        <CollapsibleContent>
          <div className="space-y-4 pt-2">
            <fieldset>
              <legend className="mb-2 text-[12.5px] font-medium text-muted-foreground">Depth</legend>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                {DEPTHS.map((d) => (
                  <label
                    key={d.value}
                    className={cn(
                      "flex cursor-pointer flex-col gap-0.5 rounded-lg border px-3 py-2.5 transition-colors",
                      depth === d.value ? "border-purple bg-purple-tint/60" : "border-line hover:bg-muted",
                    )}
                  >
                    <span className="flex items-center gap-2 text-[13.5px] font-medium">
                      <input type="radio" name="depth" value={d.value} checked={depth === d.value} onChange={() => setDepth(d.value)} className="accent-[var(--purple)]" />
                      {d.label}
                    </span>
                    <span className="pl-5 text-[12.5px] leading-5 text-muted-foreground">{d.hint}</span>
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor="voice" className="text-[12.5px] font-medium text-muted-foreground">
                Write in the voice of
              </label>
              <select
                id="voice"
                value={voiceId}
                onChange={(e) => pickVoice(e.target.value)}
                className="h-9 rounded-md border border-input bg-card px-2 text-[13.5px] outline-none focus:border-purple"
              >
                {voices.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                    {v.id === me ? " (you)" : ""}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </CollapsibleContent>
      </Collapsible>
      {mode === "static" ? (
        <p className="mt-3 text-[12.5px] text-muted-foreground">This demo shows saved research. Researching a new company needs the live API.</p>
      ) : null}
    </form>
  );
}
