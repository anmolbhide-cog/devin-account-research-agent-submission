"use client";

import { useEffect, useMemo, useState } from "react";
import { CheckCircle2, Eye, EyeOff, KeyRound, Loader2, XCircle } from "lucide-react";
import { api, isReadOnlyError, isStatic, type SettingKey } from "@/lib/api";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { SectionHeading } from "@/components/focus/bits";

/* Keys and switches, set from here instead of a .env file. Secrets are never read back: a row shows only whether a
 * key is set and its last four characters. Saving applies at once on the server (no restart). */

const GROUPS: { id: string; title: string; subtitle: string; test?: string }[] = [
  { id: "heyreach", title: "Sending: HeyReach (LinkedIn)", subtitle: "The only path that sends. Dry run until the key, the switch and the allowlist are all set.", test: "heyreach" },
  { id: "hubspot", title: "CRM: HubSpot", subtitle: "Read-only: prior touches on each contact. Without it the plan uses the built-in sample CRM.", test: "hubspot" },
  { id: "data", title: "Data: Crustdata, Sumble, Parallel", subtitle: "People, companies, posts, tech stack and web reads. Every run is capped.", test: "crustdata" },
  { id: "models", title: "Models: Anthropic, Together", subtitle: "Claude writes and judges; Together carries your voice.", test: "anthropic" },
];

export function SettingsPage() {
  const [keys, setKeys] = useState<SettingKey[] | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [show, setShow] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [tests, setTests] = useState<Record<string, { ok: boolean; detail: string }>>({});
  const [err, setErr] = useState<string | null>(null);
  const readOnly = isStatic();

  const load = async () => {
    try { setKeys((await api.settings()).keys); setErr(null); } catch (e) { setErr(e instanceof Error ? e.message : "Could not load settings."); }
  };
  useEffect(() => { void load(); }, []);

  const byGroup = useMemo(() => {
    const m: Record<string, SettingKey[]> = {};
    for (const k of keys ?? []) (m[k.group] ??= []).push(k);
    return m;
  }, [keys]);

  const save = async (group: string) => {
    const values: Record<string, string> = {};
    for (const k of byGroup[group] ?? []) if (k.key in draft) values[k.key] = draft[k.key];
    if (!Object.keys(values).length) { toast("Nothing changed."); return; }
    setBusy(group);
    try {
      const r = await api.saveSettings(values);
      setKeys(r.keys);
      setDraft((d) => { const n = { ...d }; for (const k of Object.keys(values)) delete n[k]; return n; });
      toast(r.changed.length ? `Saved ${r.changed.length} ${r.changed.length === 1 ? "setting" : "settings"}.` : "Nothing changed.");
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not save.", { tone: "warning" });
    } finally { setBusy(null); }
  };

  const test = async (service: string) => {
    setBusy(`test:${service}`);
    try { setTests((t) => ({ ...t, [service]: {} as never })); const r = await api.testSetting(service); setTests((t) => ({ ...t, [service]: r })); }
    catch (e) { if (!isReadOnlyError(e)) setTests((t) => ({ ...t, [service]: { ok: false, detail: e instanceof Error ? e.message : "failed" } })); }
    finally { setBusy(null); }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <header>
        <h1 className="flex items-center gap-2 text-[28px] font-semibold tracking-tight"><KeyRound className="size-6 text-muted-foreground" /> Settings</h1>
        <p className="text-[14px] text-muted-foreground">Paste a key, save, and it applies right away. Keys are stored on the server, never shown again in full.</p>
        {readOnly ? <p className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-[13px] text-amber-900 dark:bg-amber-900/30 dark:text-amber-200">Read-only demo: settings can be viewed but not changed here. Use the live console.</p> : null}
        {err ? <p className="mt-2 text-[13px] text-danger">{err}</p> : null}
      </header>

      {GROUPS.map((g) => (
        <section key={g.id} className="space-y-3">
          <SectionHeading title={g.title} subtitle={g.subtitle} />
          <div className="divide-y divide-border rounded-xl border border-border bg-card">
            {(byGroup[g.id] ?? []).map((k) => (
              <div key={k.key} className="grid gap-2 px-4 py-3 sm:grid-cols-[220px_minmax(0,1fr)] sm:gap-4">
                <div>
                  <label htmlFor={k.key} className="block text-[14px] font-medium">{k.label}</label>
                  <p className="text-[12px] text-muted-foreground">{k.help}</p>
                  <p className="mt-1 text-[11.5px] text-muted-foreground">
                    {k.set ? <span className="text-success">Set{k.masked ? ` · ${k.masked}` : ""}{k.source === "env" ? " (from .env)" : ""}</span> : "Not set"}
                  </p>
                </div>
                {k.kind === "switch" ? (
                  <label className="flex items-center gap-2 text-[14px]">
                    <input id={k.key} type="checkbox" disabled={readOnly} checked={(draft[k.key] ?? (k.set ? "1" : "")) === "1"} onChange={(e) => setDraft((d) => ({ ...d, [k.key]: e.target.checked ? "1" : "" }))} className="size-4" />
                    {(draft[k.key] ?? (k.set ? "1" : "")) === "1" ? "On: live sends to allowlisted people" : "Off: every send is a dry run"}
                  </label>
                ) : k.kind === "list" ? (
                  <textarea id={k.key} disabled={readOnly} rows={3} placeholder={"https://www.linkedin.com/in/your-profile\n* for everyone"} value={draft[k.key] ?? (k.masked ?? "").split(",").join("\n")} onChange={(e) => setDraft((d) => ({ ...d, [k.key]: e.target.value }))}
                    className="w-full rounded-md border bg-background px-2.5 py-1.5 text-[13px] outline-none focus:ring-2 focus:ring-ring" />
                ) : (
                  <div className="flex items-center gap-1.5">
                    <input id={k.key} type={k.secret && !show[k.key] ? "password" : "text"} disabled={readOnly} autoComplete="off" spellCheck={false}
                      placeholder={k.secret ? (k.set ? "paste a new key to replace it" : "paste the key") : (k.masked ?? "")}
                      value={draft[k.key] ?? ""} onChange={(e) => setDraft((d) => ({ ...d, [k.key]: e.target.value }))}
                      className="h-9 w-full rounded-md border bg-background px-2.5 text-[13px] outline-none focus:ring-2 focus:ring-ring" />
                    {k.secret ? (
                      <button type="button" onClick={() => setShow((s) => ({ ...s, [k.key]: !s[k.key] }))} className="rounded-md border p-2 text-muted-foreground hover:bg-muted" aria-label={show[k.key] ? "Hide" : "Show"}>
                        {show[k.key] ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                      </button>
                    ) : null}
                  </div>
                )}
              </div>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" disabled={readOnly || busy === g.id} onClick={() => save(g.id)} className="inline-flex h-9 items-center gap-1.5 rounded-md bg-primary px-3.5 text-[13.5px] font-medium text-primary-foreground disabled:opacity-50">
              {busy === g.id ? <Loader2 className="size-3.5 animate-spin" /> : null} Save
            </button>
            {g.test ? (
              <button type="button" disabled={busy === `test:${g.test}`} onClick={() => test(g.test!)} className="inline-flex h-9 items-center gap-1.5 rounded-md border px-3 text-[13.5px] font-medium hover:bg-muted disabled:opacity-50">
                {busy === `test:${g.test}` ? <Loader2 className="size-3.5 animate-spin" /> : null} Test connection
              </button>
            ) : null}
            {g.test && tests[g.test]?.detail ? (
              <span className={cn("inline-flex items-center gap-1 text-[13px]", tests[g.test].ok ? "text-success" : "text-danger")}>
                {tests[g.test].ok ? <CheckCircle2 className="size-4" /> : <XCircle className="size-4" />} {tests[g.test].detail}
              </span>
            ) : null}
          </div>
        </section>
      ))}
    </div>
  );
}
