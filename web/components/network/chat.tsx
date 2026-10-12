"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronDown, Copy, Crown, Hash, Landmark, Loader2, Plus, Route, Sparkles, Users } from "lucide-react";
import { useRouter } from "next/navigation";
import { api, isReadOnlyError } from "@/lib/api";
import { toast } from "@/lib/toast";
import { ActionSearchBar, type Action } from "@/components/network/action-search-bar";
import { CompanyLogo, companyInText } from "@/components/company-logo";
import { Face as ChipFace, RouteChips } from "@/components/brief/warm-chips";
import { currentCompany, currentTitle, type Connection } from "@/lib/network";
import type { NetWarmPath, WarmPathsPayload } from "@/lib/network-api";
import type { Filter } from "@/components/network/canvas";
import { cn } from "@/lib/utils";
import { writeClipboard } from "@/components/focus/bits";
import { plainRoute } from "@/lib/format";

export type Msg = { role: "user" | "assistant"; text: string; ids?: string[]; label?: string; error?: boolean; note?: string };
export const urlKey = (u: string | null | undefined) => (u ?? "").toLowerCase().replace(/\/+$/, "");
export type AccountOption = { domain: string; name: string };

const ACTIONS: Action[] = [
  { id: "leaders", label: "Engineering leaders", icon: <Crown className="size-4 text-brand" />, description: "VPs, heads, directors", end: "Claude" },
  { id: "platform", label: "Platform & DevEx", icon: <Sparkles className="size-4 text-brand" />, description: "platform, SRE, developer experience", end: "Claude" },
  { id: "customers", label: "At Devin customers", icon: <Users className="size-4 text-success" />, description: "bridges into accounts", end: "Claude" },
  { id: "founders", label: "Founders & CEOs", icon: <Landmark className="size-4 text-warning" />, description: "who runs a company", end: "Claude" },
];
export const ACTION_QUESTIONS: Record<string, string> = {
  leaders: "Engineering leaders: VPs, heads and directors of engineering, CTOs",
  platform: "People in platform engineering, SRE, infrastructure or developer experience",
  customers: "People who work at Devin customers or Cognition partners",
  founders: "Founders, co-founders and CEOs",
};

const TYPE: Record<string, { label: string; tone: string }> = {
  first_degree: { label: "1st-degree", tone: "bg-success-soft text-success" },
  second_degree: { label: "2nd-degree", tone: "bg-brand-soft text-brand" },
  connection_alumni: { label: "Ex-employee", tone: "bg-brand-soft text-brand" },
  connection_bridge: { label: "Bridge", tone: "bg-muted text-foreground" },
  shared_background: { label: "Shared background", tone: "bg-muted text-foreground" },
  direct_engagement: { label: "Engaged", tone: "bg-muted text-muted-foreground" },
  prior_exposure: { label: "Prior exposure", tone: "bg-muted text-muted-foreground" },
  alumni_bridge: { label: "Alumni", tone: "bg-muted text-muted-foreground" },
  vendor_cluster: { label: "Vendor cluster", tone: "bg-muted text-muted-foreground" },
  shared_community: { label: "Community", tone: "bg-muted text-muted-foreground" },
  mutual_connection: { label: "Likely mutual", tone: "bg-success-soft text-success" },
  profile_similarity: { label: "In common", tone: "bg-brand-soft text-brand" },
};
const SOURCE: Record<string, string> = { live: "live API", export: "sample export", local: "your upload, ranked in the browser" };

function Face({ c, name, size = 22 }: { c?: Connection | null; name: string; size?: number }) {
  const pic = c?.enriched?.pic;
  const ini = (c ? `${c.first?.[0] ?? ""}${c.last?.[0] ?? ""}` : name.split(/\s+/).slice(0, 2).map((w) => w[0]).join("")).toUpperCase() || "?";
  // eslint-disable-next-line @next/next/no-img-element
  return pic ? <img src={pic} alt="" width={size} height={size} className="flex-none rounded-full object-cover ring-1 ring-brand/40" referrerPolicy="no-referrer" />
    : <span className="inline-flex flex-none items-center justify-center rounded-full bg-brand-soft text-[9px] font-semibold text-brand" style={{ width: size, height: size }}>{ini}</span>;
}

function CopyAsk({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    if (!(await writeClipboard(text))) return;
    setDone(true); setTimeout(() => setDone(false), 1400);
  };
  return (
    <button type="button" onClick={copy} className="inline-flex items-center gap-1 rounded-md border bg-card px-1.5 py-0.5 text-[11px] text-muted-foreground hover:border-brand hover:text-brand" aria-label="Copy the ask">
      {done ? <Check className="size-3 text-success" /> : <Copy className="size-3" />}{done ? "Copied" : "Copy ask"}
    </button>
  );
}

/* Right-hand panel, as in GTM OS: the question bar on top, then (where GTM OS keeps the ICP box) the warm routes into
 * the account being worked, then the thread of answers. Every answer is a filter on the map. */
export function NetworkChat({ connections, messages, busy, filter, disabled, isStaticAsk, onAsk, onAction, onShow, onAdd, onClear, onFocus, warm }: {
  connections: Connection[]; messages: Msg[]; busy: boolean; filter: Filter; disabled: boolean; isStaticAsk: boolean;
  onAsk: (text: string) => void; onAction: (id: string) => void; onShow: (ids: string[], label: string) => void; onAdd: (ids: string[]) => void; onClear: () => void; onFocus: (id: string | null) => void;
  warm: WarmRoutesProps;
}) {
  const by = useMemo(() => new Map(connections.map((c) => [c.id, c])), [connections]);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { if (messages.length) end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [messages.length, busy]);
  const n = connections.filter((c) => c.degree === 1).length;

  return (
    <aside className="flex min-h-[420px] w-full flex-none flex-col overflow-hidden rounded-xl border bg-card lg:w-[360px]">
      <div className="border-b px-4 pb-3 pt-3">
        <ActionSearchBar actions={ACTIONS} onAction={(a) => onAction(a.id)} onSubmit={onAsk} busy={busy || disabled}
          placeholder={disabled ? "Drop your connections first" : `Who do I know at ${(warm.data?.account.name ?? "Ford").replace(/ (Motor Company|Inc\.?|Corporation)$/, "")}?`} footer={n ? `${n.toLocaleString()} people · Enter to ask` : "Enter to ask"} />
        {isStaticAsk && !disabled && <p className="mt-1.5 text-[11px] text-muted-foreground">Static demo: questions are a keyword match. The model&apos;s read needs the live API.</p>}
      </div>
      <div className="flex-1 overflow-y-auto">
        <WarmRoutes {...warm} />
        <div className="space-y-3 px-4 py-3">
          {messages.length === 0 && (
            <div className="rounded-lg bg-muted/60 p-3 text-[12px] text-muted-foreground">
              <div className="mb-1 font-medium text-foreground">Try</div>
              <ul className="space-y-1">
                <li>· Engineering leaders</li>
                <li>· At Devin customers</li>
                <li>· &ldquo;Who works on platform engineering in Detroit?&rdquo;</li>
                <li>· &ldquo;Ex-Google people&rdquo;</li>
              </ul>
            </div>
          )}
          {messages.map((m, i) => m.role === "user" ? (
            <div key={i} className="ml-8 rounded-xl rounded-br-sm bg-brand-soft px-3 py-2 text-[13px] text-brand">{m.text}</div>
          ) : (
            <div key={i} className={cn("mr-4 rounded-xl rounded-bl-sm border px-3 py-2 text-[13px]", m.error ? "border-danger/30 bg-danger-soft text-danger" : "bg-card")}>
              <p className="whitespace-pre-wrap leading-snug">{m.text}</p>
              {m.note && <p className="mt-1 text-[11px] text-muted-foreground">{m.note}</p>}
              {!m.error && m.ids && (
                <>
                  {m.ids.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {m.ids.slice(0, 8).map((id) => by.get(id)).filter((c): c is Connection => !!c).map((c) => (
                        <button key={c.id} type="button" onClick={() => onFocus(c.id)} title={`${currentTitle(c) ?? ""} at ${currentCompany(c) ?? ""}`}
                          className="inline-flex items-center gap-1.5 rounded-full border py-0.5 pl-0.5 pr-2 text-[12px] hover:border-brand hover:bg-muted">
                          <Face c={c} name={c.name} /><span className="max-w-[120px] truncate">{c.name}</span>
                        </button>
                      ))}
                      {m.ids.length > 8 && <span className="self-center text-[12px] text-muted-foreground">+{m.ids.length - 8}</span>}
                    </div>
                  )}
                  <div className="mt-2 flex items-center gap-2 text-[12px]">
                    <span className="num font-medium text-brand">{m.ids.length} of {connections.length}</span>
                    {m.ids.length > 0 && <button type="button" onClick={() => onAdd(m.ids!)} className="text-brand hover:underline">Add to map</button>}
                    {filter?.label === m.label && !filter?.auto ? <button type="button" onClick={onClear} className="text-muted-foreground hover:text-foreground">Clear</button>
                      : m.ids.length > 0 && <button type="button" onClick={() => onShow(m.ids!, m.label ?? "filter")} className="text-brand hover:underline">Only these</button>}
                  </div>
                </>
              )}
            </div>
          ))}
          {busy && <div className="mr-4 flex items-center gap-2 rounded-xl rounded-bl-sm border px-3 py-2 text-[12px] text-muted-foreground"><span className="size-2 animate-pulse rounded-full bg-brand" />Reading your network...</div>}
          <div ref={end} />
        </div>
      </div>
    </aside>
  );
}

export type WarmRoutesProps = {
  accounts: AccountOption[]; domain: string | null; onDomain: (d: string) => void;
  data: WarmPathsPayload | null; loading: boolean; error: string | null;
  byUrl: Map<string, Connection>; onFocus: (id: string | null) => void; onShowWarm: () => void; warmCount: number; showingWarm: boolean; onClear: () => void;
};

/* The headline: the ranked warmest routes into the picked account, each with the copy-ready ask. */
/** "Research another account" at the foot of the account picker: a domain, then the full research run starts and the
 *  run page opens; the account joins this list when the run finishes. */
function AddAccountRow({ onDone }: { onDone: () => void }) {
  const router = useRouter();
  const [adding, setAdding] = useState(false);
  const [domain, setDomain] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    const d = domain.trim().toLowerCase().replace(/^https?:\/\//, "").replace(/^www\./, "").split("/")[0];
    if (!d.includes(".")) { toast("Enter a company domain, like walmart.com", { tone: "warning" }); return; }
    setBusy(true);
    try {
      const r = await api.startRun({ domain: d, mode: "full" });
      toast(`Researching ${d}`);
      onDone();
      router.push(`/runs/${r.run_id}`);
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not start research.", { tone: "warning" });
    } finally {
      setBusy(false);
    }
  };
  if (!adding) {
    return (
      <button type="button" onClick={() => setAdding(true)} className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-[13px] text-brand hover:bg-muted">
        <Plus className="size-4" /> Research another account
      </button>
    );
  }
  return (
    <form onSubmit={(e) => { e.preventDefault(); void submit(); }} className="flex items-center gap-1.5 px-1 py-1">
      <input autoFocus value={domain} onChange={(e) => setDomain(e.target.value)} placeholder="company domain, e.g. target.com" disabled={busy}
        className="h-8 min-w-0 flex-1 rounded-md border bg-background px-2 text-[13px] outline-none focus:ring-2 focus:ring-ring" aria-label="Company domain" />
      <button type="submit" disabled={busy || !domain.trim()} className="inline-flex h-8 items-center gap-1 rounded-md bg-primary px-2.5 text-[12.5px] font-medium text-primary-foreground disabled:opacity-50">
        {busy ? <Loader2 className="size-3.5 animate-spin" /> : null} Research
      </button>
    </form>
  );
}


function WarmRoutes({ accounts, domain, onDomain, data, loading, error, byUrl, onFocus, onShowWarm, warmCount, showingWarm, onClear }: WarmRoutesProps) {
  const [open, setOpen] = useState(true);
  const [pick, setPick] = useState(false);
  const [all, setAll] = useState(false);
  const acct = accounts.find((a) => a.domain === domain);
  const name = data?.account.name ?? acct?.name ?? domain ?? "an account";
  const paths = data?.warm_paths ?? [];
  const contacts = useMemo(() => new Map((data?.contacts ?? []).map((c) => [c.id, c])), [data]);
  const own = paths.filter((p) => byUrl.has(urlKey(p.via_url)));
  const shown = all ? paths : paths.slice(0, 8);
  useEffect(() => { setAll(false); }, [domain]);

  return (
    <div className="border-b">
      <div className="sticky top-0 z-10 flex items-center gap-2 border-b bg-card px-4 py-2.5">
        <button type="button" onClick={() => setOpen((o) => !o)} className="flex items-center gap-2 text-left" aria-expanded={open}>
          <Route className="size-3.5 text-brand" />
          <span className="whitespace-nowrap text-[11px] font-semibold uppercase tracking-[0.08em] text-brand">Warm routes into</span>
        </button>
        <div className="relative ml-auto min-w-0">
          <button type="button" onClick={() => setPick((p) => !p)} className="flex max-w-[160px] items-center gap-1.5 rounded-md border px-1.5 py-1 text-[12px] font-medium hover:bg-muted" aria-haspopup="listbox" aria-expanded={pick}>
            <CompanyLogo domain={domain} name={name} className="size-4 rounded-sm text-[9px] [&>img]:size-3" />
            <span className="truncate">{acct?.name ?? domain ?? "Pick an account"}</span>
            <ChevronDown className="size-3.5 flex-none text-muted-foreground" />
          </button>
          {pick && (
            <ul role="listbox" className="absolute right-0 top-full z-30 mt-1 max-h-72 w-60 overflow-y-auto rounded-md border bg-card p-1 shadow-lg">
              {accounts.map((a) => (
                <li key={a.domain} role="option" aria-selected={a.domain === domain}>
                  <button type="button" onClick={() => { onDomain(a.domain); setPick(false); setOpen(true); }}
                    className={cn("flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-[13px] hover:bg-muted", a.domain === domain && "bg-brand-soft text-brand")}>
                    <CompanyLogo domain={a.domain} name={a.name} />
                    <span className="min-w-0 flex-1 truncate">{a.name}</span>
                    <span className="text-[11px] text-muted-foreground">{a.domain}</span>
                  </button>
                </li>
              ))}
              {!accounts.length && <li className="px-2 py-1.5 text-[12px] text-muted-foreground">No researched accounts yet</li>}
              <li className="mt-1 border-t border-border pt-1">
                <AddAccountRow onDone={() => setPick(false)} />
              </li>
            </ul>
          )}
        </div>
        <button type="button" onClick={() => setOpen((o) => !o)} aria-label={open ? "Collapse" : "Expand"}><ChevronDown className={cn("size-3.5 text-muted-foreground transition-transform", open && "rotate-180")} /></button>
      </div>
      {open && (
        <div className="px-4 py-3">
          {loading && <div className="flex items-center gap-2 text-[12px] text-muted-foreground"><span className="size-2 animate-pulse rounded-full bg-brand" />Ranking routes into {name}...</div>}
          {error && !loading && <div className="rounded-md bg-danger-soft px-3 py-2 text-[12px] text-danger">{error}</div>}
          {!loading && !error && data && (
            <>
              <div className="mb-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-muted-foreground">
                <span><span className="num font-medium text-foreground">{paths.length}</span> routes</span>
                <span>·</span>
                <span><span className="num font-medium text-success">{own.length}</span> through your network</span>
                {warmCount > 0 && (showingWarm
                  ? <button type="button" onClick={onClear} className="ml-auto text-muted-foreground hover:text-foreground">Show everyone</button>
                  : <button type="button" onClick={onShowWarm} className="ml-auto text-brand hover:underline">Show on map</button>)}
              </div>
              {paths.length === 0 && <div className="rounded-lg bg-muted/60 p-3 text-[12px] text-muted-foreground">No direct path into {name} from your connections. Nobody you are connected to works there, used to, or trades posts with the people you need. Cold routes are on the account plan, not here.</div>}
              <ol className="space-y-2">
                {shown.map((p, i) => <RouteCard key={p.id} p={p} rank={i + 1} conn={byUrl.get(urlKey(p.via_url)) ?? null} target={p.target_contact_id ? contacts.get(p.target_contact_id) ?? null : null} onFocus={onFocus} />)}
              </ol>
              {paths.length > 8 && <button type="button" onClick={() => setAll((a) => !a)} className="mt-2 text-[12px] text-brand hover:underline">{all ? "Show the top 8" : `Show all ${paths.length}`}</button>}
              <div className="mt-2 text-[11px] text-muted-foreground">Ranked from {SOURCE[data.source ?? "live"] ?? data.source}</div>
            </>
          )}
          {!loading && !error && !data && <div className="text-[12px] text-muted-foreground">Pick an account to see who can introduce you.</div>}
        </div>
      )}
    </div>
  );
}

/** Who or what the route goes through: the connection's face, a hash for a community, the company's logo for a
 * vendor or partner, and the target's own face when the route is "you have this in common" (no middle person). */
function RouteAvatar({ p, conn, via, target }: { p: NetWarmPath; conn: Connection | null; via: string; target: { name: string; photo_url?: string | null } | null }) {
  if (!conn && p.connector) return <ChipFace name={p.connector.name} src={p.connector.photo_url} size={22} />;
  if (conn) return <Face c={conn} name={via} />;
  if (p.type === "shared_community") {
    return (
      <span className="flex size-[22px] flex-none items-center justify-center rounded-md border border-line bg-white text-purple-ink" aria-hidden="true">
        <Hash className="size-3" />
      </span>
    );
  }
  if (p.type === "profile_similarity" && target) return <ChipFace name={target.name} src={target.photo_url} size={22} />;
  if (p.type === "vendor_cluster" || p.type === "prior_exposure" || p.type === "alumni_bridge") {
    const company = companyInText(p.via) ?? via;
    return <CompanyLogo domain={null} name={company} className="size-[22px] rounded-md text-[10px] [&>img]:size-4" />;
  }
  return <Face c={null} name={via} />;
}

function RouteCard({ p, rank, conn, target, onFocus }: { p: NetWarmPath; rank: number; conn: Connection | null; target: { name: string; title: string | null; photo_url?: string | null } | null; onFocus: (id: string | null) => void }) {
  const [more, setMore] = useState(rank === 1);
  const t = TYPE[p.type] ?? { label: p.type, tone: "bg-muted text-muted-foreground" };
  const via = p.via.replace(/\s*\(.*$/, "");
  const viaMeta = p.via.match(/\((.*)\)\s*$/)?.[1] ?? null;
  return (
    <li className="rounded-lg border bg-card p-2.5" data-route={p.type}>
      <div className="flex items-start gap-2">
        <span className="num mt-0.5 w-4 flex-none text-right text-[11px] text-muted-foreground">{rank}</span>
        <RouteAvatar p={p} conn={conn} via={via} target={target} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            {conn ? <button type="button" onClick={() => onFocus(conn.id)} className="truncate text-[13px] font-medium hover:text-brand hover:underline" title="Show on the map">{via}</button>
              : <span className="truncate text-[13px] font-medium">{via}</span>}
            <span className={cn("flex-none rounded px-1.5 py-0.5 text-[10px] font-medium", t.tone)}>{t.label}</span>
            <span className="num ml-auto flex-none text-[11px] text-muted-foreground" title="Route score">{p.score.toFixed(2)}</span>
          </div>
          {viaMeta && <div className="truncate text-[12px] text-muted-foreground">{viaMeta}</div>}
          {target && <div className="mt-0.5 truncate text-[12px]"><span className="text-muted-foreground">to</span> <span className="font-medium">{target.name}</span>{target.title ? <span className="text-muted-foreground">, {target.title}</span> : null}</div>}
          <RouteChips path={p} className="mt-1" />
          <p className="mt-1 text-[12px] leading-snug text-muted-foreground">{plainRoute(p.route)}</p>
          {p.suggested_ask && (
            <div className="mt-1.5 rounded-md bg-muted/60 px-2.5 py-2">
              <p className={cn("whitespace-pre-wrap text-[12px] leading-snug text-foreground", !more && "line-clamp-3")}>{p.suggested_ask}</p>
              <div className="mt-1.5 flex items-center justify-between gap-2">
                <button type="button" onClick={() => setMore((m) => !m)} className="text-[11px] text-muted-foreground hover:text-foreground">{more ? "Less" : "Full ask"}</button>
                <CopyAsk text={p.suggested_ask} />
              </div>
            </div>
          )}
        </div>
      </div>
    </li>
  );
}
