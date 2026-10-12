"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, isStatic, subscribeDataMode } from "@/lib/api";
import { LOCAL_LOGOS } from "@/lib/logos.generated";
import { domainForName } from "@/components/company-logo";
import { AUTO_LIMIT, autoSelect, companyKey, viewCounts, type NetworkMap, type View } from "@/lib/network";
import { askNetwork, clearLocal, fetchNetwork, fetchWarmPaths, importNetwork, loadLocal, type NetworkPayload, type WarmPathsPayload } from "@/lib/network-api";
import { NetworkCanvas, type Filter } from "@/components/network/canvas";
import { ACTION_QUESTIONS, NetworkChat, urlKey, type AccountOption, type Msg } from "@/components/network/chat";

const STEP = 100;
const ACCOUNT_KEY = (rep: string) => `ara.network.account.${rep}`;

/* Stems of the committed logos ("capitalone" -> capitalone.com), so a company on the map gets its logo without a lookup. */
const STEMS = new Map<string, string>();
for (const d of Object.keys(LOCAL_LOGOS)) { const stem = d.split(".")[0].replace(/[^a-z0-9]/g, ""); if (!STEMS.has(stem)) STEMS.set(stem, d); }

/* The relationship map page body, a port of the GTM OS NetworkView: canvas on the left, question bar and warm routes
 * on the right. Owns the map document, the upload, the question -> filter cycle and the account the rep is working. */
export function NetworkView({ rep, owner }: { rep: string; owner: string | null }) {
  const [payload, setPayload] = useState<NetworkPayload | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [reading, setReading] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>(null);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [busy, setBusy] = useState(false);
  const [focus, setFocus] = useState<string | null>(null);
  const [viewPick, setViewPick] = useState<View | null>(null);
  const [limit, setLimit] = useState(AUTO_LIMIT);
  const [extra, setExtra] = useState<Set<string>>(() => new Set());
  const [hidden, setHidden] = useState<Set<string>>(() => new Set());
  const [staticMode, setStaticMode] = useState(false);
  useEffect(() => { setStaticMode(isStatic()); return subscribeDataMode((m) => setStaticMode(m === "static")); }, []);

  const load = useCallback(async () => {
    setLoadErr(null);
    try { setPayload(await fetchNetwork(rep)); } catch (e) { setLoadErr(e instanceof Error ? e.message : "Could not load the network."); }
  }, [rep]);
  useEffect(() => { void load(); }, [load]);

  const map: NetworkMap = useMemo(() => ({
    rep_id: rep, owner: payload?.owner ?? null, uploaded_at: payload?.uploaded_at ?? null, file: payload?.file ?? null,
    connections: payload?.connections ?? [], enrich: payload?.enrich ?? { done: 0, total: 0, credits: 0, at: null },
    second: payload?.second ?? { at: null, question: null, count: 0 }, logos: payload?.logos ?? {},
  }), [payload, rep]);
  const connections = map.connections;
  const local = payload?.source === "local";

  const resetUi = () => { setFilter(null); setViewPick(null); setLimit(AUTO_LIMIT); setExtra(new Set()); setHidden(new Set()); setMessages([]); setFocus(null); };
  const onFile = useCallback(async (file: File) => {
    setError(null); setReading(file.name);
    try { const p = await importNetwork(rep, file, owner); resetUi(); setPayload(p); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not read that file."); }
    finally { setReading(null); }
  }, [rep, owner]);
  const reset = useCallback(async () => {
    if (!confirm("Remove the uploaded file from this browser? The sample network comes back.")) return;
    clearLocal(rep); resetUi(); await load();
  }, [rep, load]);

  /* accounts the rep can work, and the one picked */
  const [accounts, setAccounts] = useState<AccountOption[]>([]);
  const [domain, setDomain] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    api.accounts().then((rows) => {
      if (!alive) return;
      const opts = rows.filter((r) => r.run_count > 0 || r.latest_run).map((r) => ({ domain: r.account.domain, name: r.account.name ?? r.account.domain }));
      setAccounts(opts);
      let saved: string | null = null; try { saved = window.localStorage.getItem(ACCOUNT_KEY(rep)); } catch { /* ignore */ }
      setDomain((d) => d ?? (opts.find((o) => o.domain === saved) ?? opts.find((o) => o.domain === "ford.com") ?? opts[0])?.domain ?? null);
    }).catch(() => alive && setAccounts([]));
    return () => { alive = false; };
  }, [rep, staticMode]);
  const pickDomain = (d: string) => { setDomain(d); try { window.localStorage.setItem(ACCOUNT_KEY(rep), d); } catch { /* ignore */ } };

  /* warm routes for the picked account, re-ranked whenever the map changes */
  const [warm, setWarm] = useState<WarmPathsPayload | null>(null);
  const [warmBusy, setWarmBusy] = useState(false);
  const [warmErr, setWarmErr] = useState<string | null>(null);
  useEffect(() => {
    if (!domain || !payload) return;
    let alive = true;
    setWarmBusy(true); setWarmErr(null);
    fetchWarmPaths(domain, rep, local ? loadLocal(rep) : null)
      .then((w) => { if (alive) setWarm(w); })
      .catch((e: unknown) => { if (alive) { setWarm(null); setWarmErr(e instanceof ApiError && e.status === 404 ? `No research for ${domain} yet: run it from Accounts first.` : e instanceof Error ? e.message : "Could not rank routes."); } })
      .finally(() => alive && setWarmBusy(false));
    return () => { alive = false; };
  }, [domain, rep, local, payload]);

  const byUrl = useMemo(() => { const m = new Map(); for (const c of connections) if (c.url) m.set(urlKey(c.url), c); return m as Map<string, (typeof connections)[number]>; }, [connections]);
  const warmIds = useMemo(() => new Set((warm?.warm_paths ?? []).map((p) => byUrl.get(urlKey(p.via_url))?.id).filter((x): x is string => !!x)), [warm, byUrl]);
  const warmLabel = `Warm into ${warm?.account.name ?? domain ?? ""}`;

  /* company -> domain for the cluster logos */
  const domainOf = useCallback((key: string, label: string, ids: string[]) => {
    const fromLogos = map.logos?.[key]?.domain; if (fromLogos) return fromLogos;
    const named = domainForName(label); if (named) return named;
    const acct = accounts.find((a) => companyKey(a.name) === key || companyKey(a.domain.split(".")[0]) === key); if (acct) return acct.domain;
    const byId = new Map(connections.map((c) => [c.id, c]));
    for (const id of ids) { const d = byId.get(id)?.enriched?.domain; if (d) return d; }
    const k = companyKey(label);
    const hit = STEMS.get(k.replace(/\s+/g, "")) ?? STEMS.get(k.split(" ")[0]);
    if (hit) return hit;
    /* a one-word company is almost always <name>.com (Datadog, Snowflake, GitLab); longer names are not guessed */
    return /^[a-z0-9]{3,}$/.test(k) ? `${k}.com` : null;
  }, [map.logos, accounts, connections]);

  const ask = useCallback(async (question: string, label: string) => {
    if (busy || !connections.length) return;
    setBusy(true); setError(null);
    setMessages((m) => [...m, { role: "user", text: label }]);
    try {
      const r = await askNetwork(rep, question, connections, local);
      setMessages((m) => [...m, { role: "assistant", text: r.answer, ids: r.ids, label }]);
      setFilter({ label, ids: new Set(r.ids) });
    } catch (e) { setMessages((m) => [...m, { role: "assistant", text: e instanceof Error ? e.message : "That did not work.", ids: [], label, error: true }]); }
    finally { setBusy(false); }
  }, [busy, connections, rep, local]);

  /* the same selection model as GTM OS */
  const first = connections.filter((c) => c.degree === 1).length;
  const view: View = viewPick ?? (first > AUTO_LIMIT ? "companies" : "all");
  const counts = useMemo(() => viewCounts(connections), [connections]);
  const auto = useMemo(() => autoSelect(connections, limit, view), [connections, limit, view]);
  const effective: Filter = useMemo(() => {
    const base = filter ? filter.ids : !auto ? null : new Set([...auto.ids, ...extra]);
    if (!base && hidden.size === 0) return null;
    const ids = new Set(base ?? connections.map((c) => c.id)); for (const h of hidden) ids.delete(h);
    return { label: filter ? filter.label : auto?.label ?? "Everyone", ids, auto: !filter };
  }, [filter, auto, extra, hidden, connections]);
  const total = view === "all" ? connections.length : counts[view];
  const selection = { auto: !filter && !!auto, showAll: view === "all", limit, first: total, hidden: hidden.size, canMore: !!auto && view !== "all" && limit < total, canLess: view !== "all" && limit > STEP };
  const pickView = (v: View) => { setFilter(null); setExtra(new Set()); setLimit(AUTO_LIMIT); setViewPick(v); };
  const ownerName = owner ?? payload?.owner ?? rep;
  /* A focus is a one-shot "fly to this face": it is cleared once applied, so a later view switch or filter refits
   * the map instead of snapping back to the last person focused. */
  const focusTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const focusOn = useCallback((id: string | null) => {
    if (focusTimer.current) clearTimeout(focusTimer.current);
    setFocus(null); requestAnimationFrame(() => setFocus(id));
    focusTimer.current = setTimeout(() => setFocus(null), 700);
  }, []);

  /* Fill the viewport below wherever the shell puts us (GTM OS: calc(100vh - header)); measured, so a shell change
   * (sidebar or top bar) never pushes the canvas's bottom bar off screen. */
  const root = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState<number | null>(null);
  useEffect(() => {
    const fit = () => { const el = root.current; if (!el) return; const top = el.getBoundingClientRect().top + (el.closest("main")?.scrollTop ?? window.scrollY); setHeight(Math.max(560, Math.round(window.innerHeight - top - 16))); };
    fit(); window.addEventListener("resize", fit); const t = setTimeout(fit, 300);
    return () => { window.removeEventListener("resize", fit); clearTimeout(t); };
  }, [payload === null]); // eslint-disable-line react-hooks/exhaustive-deps

  if (loadErr) return <div className="rounded-xl border bg-card p-6 text-[13px] text-danger">{loadErr} <button type="button" onClick={() => void load()} className="ml-2 text-brand hover:underline">Retry</button></div>;
  return (
    <div ref={root} className="flex flex-col gap-3 lg:h-[var(--net-h)] lg:flex-row" style={{ ["--net-h" as string]: height ? `${height}px` : "calc(100dvh - 140px)" }}>
      <div className="flex h-[62dvh] min-h-[460px] min-w-0 lg:h-auto lg:min-h-0 lg:flex-1">
        {payload ? (
          <NetworkCanvas map={map} logos={map.logos ?? {}} owner={ownerName} filter={effective} reading={reading} enriching={false} error={error} focus={focus}
            warm={warmIds} view={view} counts={counts} onView={pickView} selection={selection} onFile={onFile} onClear={() => setFilter(null)}
            onMore={() => setLimit((l) => Math.min(first, l + STEP))} onLess={() => setLimit((l) => Math.max(STEP, l - STEP))}
            onHide={(id) => setHidden((h) => new Set([...h, id]))} onRestore={() => setHidden(new Set())} onReset={reset} onRetry={() => undefined}
            canRemove={local} domainOf={domainOf} />
        ) : <div className="flex-1 animate-pulse rounded-xl border bg-card" />}
      </div>
      <NetworkChat connections={connections} messages={messages} busy={busy} filter={effective} disabled={!connections.length || !!reading} isStaticAsk={staticMode || local}
        onAsk={(text) => ask(text, text)} onAction={(id) => ask(ACTION_QUESTIONS[id] ?? id, ({ leaders: "Engineering leaders", platform: "Platform & DevEx", customers: "At Devin customers", founders: "Founders & CEOs" } as Record<string, string>)[id] ?? id)}
        onShow={(ids, label) => setFilter({ label, ids: new Set(ids) })}
        onAdd={(ids) => { setExtra((e) => new Set([...e, ...ids])); setHidden((h) => { const n = new Set(h); for (const id of ids) n.delete(id); return n; }); setFilter(null); }}
        onClear={() => setFilter(null)} onFocus={(id) => { focusOn(id); }}
        warm={{ accounts, domain, onDomain: pickDomain, data: warm, loading: warmBusy, error: warmErr, byUrl,
          onFocus: (id) => { if (id && effective && !effective.ids.has(id)) setFilter(null); focusOn(id); },
          onShowWarm: () => setFilter({ label: warmLabel, ids: new Set(warmIds) }), warmCount: warmIds.size, showingWarm: filter?.label === warmLabel, onClear: () => setFilter(null) }} />
    </div>
  );
}
