"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, Loader2, Search, X } from "lucide-react";
import { api, isReadOnlyError, type BreakInPlan, type PlanMention, type PlanPerson, type WatchTier } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { useMe } from "@/lib/me";
import { toast } from "@/lib/toast";
import { clearLocal, importNetwork } from "@/lib/network-api";
import { companyKey, currentCompany, currentTitle, type Connection } from "@/lib/network";
import { personKey, waysIn, type WayIn } from "@/lib/ways-in";
import { CompanyLogo } from "@/components/company-logo";
import { Face } from "@/components/person-face";
import { EmptyState, Loading } from "@/components/empty-state";
import { CsvDropzone } from "./csv-dropzone";
import { LinkedinIcon, Pill, primaryBtn, SectionHeading, TierBadge } from "./bits";
import { useRepNetwork } from "./use-network";
import { TrackButton } from "./track-button";
import { PersonChip, personFromConnection, withPeople } from "./person-chip";
import { repHref } from "@/lib/current-rep";
import { cn } from "@/lib/utils";

interface Target {
  domain: string;
  name: string;
  researched: boolean;
  tier: WatchTier | null;
  ways: WayIn[];
}

/** Screen 3: My network. Upload Connections.csv, then see who can get you into each account. No graph. */
export function NetworkHome({ routeRep }: { routeRep: string }) {
  const { me, loading } = useMe();
  const rep = routeRep === "me" ? (me?.id ?? null) : routeRep || me?.id || null;
  const mine = !!me && me.id === rep;
  const { payload, setPayload, error: loadErr } = useRepNetwork(rep);
  const [reading, setReading] = useState<string | null>(null);
  const [uploadErr, setUploadErr] = useState<string | null>(null);

  const onFile = async (file: File) => {
    if (!rep) return;
    setUploadErr(null);
    setReading(file.name);
    try {
      const p = await importNetwork(rep, file, mine ? me!.name : null);
      setPayload(p);
      toast(`Loaded ${p.stats.connections.toLocaleString()} connections from ${file.name}.`);
    } catch (e) {
      setUploadErr(e instanceof Error ? e.message : "Could not read that file.");
    } finally {
      setReading(null);
    }
  };
  const [confirmClear, setConfirmClear] = useState(false);
  const removeUpload = () => {
    if (!rep) return;
    clearLocal(rep);
    setConfirmClear(false);
    setPayload(null);
    window.location.reload();
  };

  const conns = useMemo(() => (payload?.connections ?? []).filter((c) => c.degree === 1), [payload]);
  const has = conns.length > 0;

  if (!rep) return loading ? <Loading rows={4} /> : <p className="text-[15px] text-muted-foreground">Sign in to see your network.</p>;
  return (
    <div className="mx-auto w-full max-w-[880px] space-y-8">
      <header className="space-y-2">
        <h1 className="text-[28px] font-semibold leading-tight tracking-tight sm:text-[32px]">{mine || routeRep === "me" ? "My network" : `${rep}'s network`}</h1>
        <p className="max-w-[60ch] text-[16px] leading-relaxed text-muted-foreground">Who you already know who can get you into your accounts.</p>
      </header>

      <section className="space-y-3">
        <CsvDropzone onFile={onFile} busy={reading} compact={has} error={uploadErr ?? loadErr} />
        {payload && has ? (
          <p className="flex flex-wrap items-center gap-x-2 text-[15px]">
            <span className="num font-semibold">{payload.stats.connections.toLocaleString()} connections</span>
            <span className="text-muted-foreground">at</span>
            <span className="num font-semibold">{payload.stats.companies.toLocaleString()} companies</span>
            <span className="text-[13px] text-muted-foreground">
              {payload.file ? `· from ${payload.file}` : ""}
              {payload.source === "local" ? " · saved in this browser" : payload.source === "export" ? " · sample network" : ""}
            </span>
            {payload.source === "local" ? (
              confirmClear ? (
                <span className="inline-flex items-center gap-2 text-[13px]">
                  Remove it from this browser?
                  <button type="button" onClick={removeUpload} className="font-medium text-danger hover:underline">
                    Remove
                  </button>
                  <button type="button" onClick={() => setConfirmClear(false)} className="text-muted-foreground hover:underline">
                    Keep
                  </button>
                </span>
              ) : (
                <button type="button" onClick={() => setConfirmClear(true)} className="text-[13px] text-muted-foreground underline decoration-border hover:text-foreground">
                  Remove upload
                </button>
              )
            ) : null}
          </p>
        ) : null}
      </section>

      {!payload ? <Loading rows={4} /> : has ? <WaysIn conns={conns} rep={rep} /> : null}
      {payload && has ? <ConnectionList conns={conns} /> : null}

      <p className="text-[12px] text-muted-foreground">
        Prefer the picture?{" "}
        <Link href={repHref(rep, "/network")} className="underline decoration-border hover:text-foreground">
          Back to the network map
        </Link>
        .
      </p>
    </div>
  );
}

/* ---------------------------------------------------------------- your ways in */

function WaysIn({ conns, rep }: { conns: Connection[]; rep: string }) {
  const accounts = useApi(() => api.accounts(), []);
  const wl = useApi(() => api.watchlist({ limit: 50 }), []);
  const researchedRows = useMemo(() => (accounts.data ?? []).filter((a) => a.latest_run || a.run_count > 0), [accounts.data]);
  const domainsKey = researchedRows.map((a) => a.account.domain).join(",");

  /* Who each connector can introduce the rep to, from the break-in plans of researched accounts, and each plan's
   * people cards (hover a name for who they are and why they matter there). */
  const [intros, setIntros] = useState<Map<string, string[]>>(() => new Map());
  const [peopleByDomain, setPeopleByDomain] = useState<Map<string, PlanPeople>>(() => new Map());
  useEffect(() => {
    let alive = true;
    const domains = domainsKey ? domainsKey.split(",") : [];
    Promise.all(domains.map((d) => api.plan(d, rep).catch(() => null))).then((plans) => {
      if (!alive) return;
      const m = new Map<string, string[]>();
      const pp = new Map<string, PlanPeople>();
      for (const p of plans.filter((x): x is BreakInPlan => !!x)) {
        if (p.people && p.mentions) pp.set(p.domain, { people: p.people, mentions: p.mentions });
        for (const t of p.targets)
          if (t.route.type === "warm" && t.route.via_name) {
            const k = `${p.domain}|${personKey(t.route.via_linkedin, t.route.via_name)}`;
            m.set(k, [...(m.get(k) ?? []), t.name]);
          }
      }
      setIntros(m);
      setPeopleByDomain(pp);
    });
    return () => {
      alive = false;
    };
  }, [domainsKey, rep]);

  const targets = useMemo(() => {
    const out = new Map<string, Target>();
    for (const a of researchedRows) out.set(a.account.domain, { domain: a.account.domain, name: a.account.name ?? a.account.domain, researched: true, tier: null, ways: [] });
    for (const c of wl.data?.companies ?? []) {
      const prev = out.get(c.domain);
      out.set(c.domain, { domain: c.domain, name: prev?.name ?? c.name, researched: !!prev || c.researched, tier: c.tier, ways: [] });
    }
    const list = [...out.values()].map((t) => ({ ...t, ways: waysIn(conns, t.name, t.domain) }));
    return list.sort(
      (a, b) =>
        Number(b.ways.length > 0) - Number(a.ways.length > 0) ||
        Number(b.researched) - Number(a.researched) ||
        b.ways.filter((w) => w.kind === "current").length - a.ways.filter((w) => w.kind === "current").length ||
        b.ways.length - a.ways.length,
    );
  }, [researchedRows, wl.data, conns]);

  const withWays = targets.filter((t) => t.ways.length);
  const without = targets.filter((t) => !t.ways.length);
  if ((accounts.loading || wl.loading) && !targets.length) return <Loading rows={3} />;
  return (
    <section className="space-y-4">
      <SectionHeading title="Your ways in" subtitle="For your accounts and this week's watchlist: people who work there now first, then people who used to." />
      {withWays.length ? (
        <div className="space-y-4">
          {withWays.map((t) => (
            <WayInCard key={t.domain} t={t} rep={rep} intros={intros} planPeople={peopleByDomain.get(t.domain)} />
          ))}
        </div>
      ) : (
        <EmptyState title="No one in your network at these companies yet" description="Upload a fresh Connections.csv, or open an account plan for cold routes." />
      )}
      {without.length ? (
        <p className="text-[13px] leading-relaxed text-muted-foreground">
          No one yet at {without.map((t) => t.name).join(", ")}.
        </p>
      ) : null}
    </section>
  );
}

type PlanPeople = { people: Record<string, PlanPerson>; mentions: PlanMention[] };

function WayInCard({ t, rep, intros, planPeople }: { t: Target; rep: string; intros: Map<string, string[]>; planPeople?: PlanPeople }) {
  const router = useRouter();
  const people = planPeople?.people ?? {};
  const mentions = planPeople?.mentions ?? [];
  /** The plan's card for this connection when a plan names them, else a card from the CSV row alone. */
  const cardFor = (w: WayIn) => {
    const key = mentions.find((m) => m.text === w.person.name)?.key;
    return key && people[key] ? { key, person: people[key] } : { key: undefined, person: personFromConnection(w.person, { rep, accountName: t.name, detail: w.detail }) };
  };
  const [busy, setBusy] = useState(false);
  const research = async () => {
    setBusy(true);
    try {
      const r = await api.startRun({ domain: t.domain, mode: "full", rep_id: rep });
      router.push(`/runs/${r.run_id}`);
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not start research.", { tone: "warning" });
    } finally {
      setBusy(false);
    }
  };
  return (
    <article className="rounded-xl border border-border bg-card p-4 sm:p-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <CompanyLogo domain={t.domain} name={t.name} size="lg" />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-[18px] font-semibold leading-tight">{t.name}</h3>
              {t.researched ? <Pill>Researched</Pill> : null}
              {t.tier ? <TierBadge tier={t.tier} /> : null}
            </div>
            <p className="text-[13px] text-muted-foreground">
              {[
                [t.ways.filter((w) => w.kind === "current").length, "work there now", "works there now"],
                [t.ways.filter((w) => w.kind === "alumni").length, "used to work there", "used to work there"],
              ]
                .filter(([n]) => (n as number) > 0)
                .map(([n, many, one]) => `${n} ${n === 1 ? one : many}`)
                .join(" · ")}
            </p>
          </div>
        </div>
        <div className="flex gap-2">
          {t.researched ? (
            <Link href={`/accounts/${t.domain}`} className={cn(primaryBtn, "flex-1 sm:flex-none")}>
              Open plan <ArrowRight className="size-4" />
            </Link>
          ) : (
            <button type="button" onClick={research} disabled={busy} className={cn(primaryBtn, "flex-1 bg-foreground text-background hover:bg-foreground/85 sm:flex-none")}>
              {busy ? <Loader2 className="size-4 animate-spin" /> : <Search className="size-4" />} Research
            </button>
          )}
          <TrackButton domain={t.domain} name={t.name} />
        </div>
      </div>
      <ul className="mt-3 divide-y divide-border">
        {[...t.ways]
          .sort((a, b) => Number(intros.has(`${t.domain}|${personKey(b.person.url, b.person.name)}`)) - Number(intros.has(`${t.domain}|${personKey(a.person.url, a.person.name)}`)))
          .map((w) => {
          const can = intros.get(`${t.domain}|${personKey(w.person.url, w.person.name)}`);
          const card = cardFor(w);
          return (
            <li key={w.person.id} className="flex items-center gap-3 py-2.5">
              <Face name={w.person.name} src={w.person.enriched?.pic ?? card.person.photo} size={36} />
              <div className="min-w-0 flex-1">
                <p className="truncate text-[15px] font-medium">
                  <PersonChip person={card.person} personKey={card.key} domain={t.domain} rep={rep}>
                    {w.person.name}
                  </PersonChip>
                </p>
                <p className="truncate text-[13px] text-muted-foreground">{w.title ?? currentCompany(w.person) ?? ""}</p>
                {can?.length ? (
                  <p className="text-[13px] font-medium text-success">Can intro you to {withPeople(can.join(" and "), people, mentions, { domain: t.domain, rep })}</p>
                ) : null}
              </div>
              <span className={cn("hidden shrink-0 rounded-full px-2.5 py-0.5 text-[12px] font-medium sm:inline", w.kind === "current" ? "bg-success-soft text-success" : "bg-muted text-muted-foreground")}>
                {w.detail}
              </span>
              {w.person.url ? (
                <a href={w.person.url} target="_blank" rel="noreferrer" aria-label={`${w.person.name} on LinkedIn`} className="shrink-0 rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground">
                  <LinkedinIcon className="size-4" />
                </a>
              ) : null}
            </li>
          );
        })}
      </ul>
    </article>
  );
}

/* ---------------------------------------------------------------- everyone, by company */

const PAGE = 25;

function ConnectionList({ conns }: { conns: Connection[] }) {
  const [q, setQ] = useState("");
  const [shown, setShown] = useState(PAGE);
  const groups = useMemo(() => {
    const terms = q.toLowerCase().split(/\s+/).filter(Boolean);
    const hits = terms.length
      ? conns.filter((c) => {
          const line = `${c.name} ${currentTitle(c) ?? ""} ${currentCompany(c) ?? ""}`.toLowerCase();
          return terms.every((t) => line.includes(t));
        })
      : conns;
    const m = new Map<string, { label: string; people: Connection[] }>();
    for (const c of hits) {
      const label = currentCompany(c) ?? "No company listed";
      const k = companyKey(label) || "~";
      const g = m.get(k) ?? { label, people: [] };
      g.people.push(c);
      m.set(k, g);
    }
    return [...m.values()].sort((a, b) => b.people.length - a.people.length || a.label.localeCompare(b.label));
  }, [conns, q]);
  const total = groups.reduce((n, g) => n + g.people.length, 0);
  return (
    <section className="space-y-3">
      <SectionHeading title="Everyone, by company" subtitle={<>Search by name, title or company, like &ldquo;platform&rdquo; or &ldquo;Capital One&rdquo;.</>} />
      <div className="relative">
        <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
        <input
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setShown(PAGE);
          }}
          placeholder="Search your network"
          aria-label="Search your network"
          className="h-11 w-full rounded-xl border border-border bg-card pl-9 pr-9 text-[15px] outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/40"
        />
        {q ? (
          <button type="button" onClick={() => setQ("")} aria-label="Clear search" className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1.5 text-muted-foreground hover:bg-muted">
            <X className="size-4" />
          </button>
        ) : null}
      </div>
      <p className="num text-[13px] text-muted-foreground">
        {total.toLocaleString()} {total === 1 ? "person" : "people"} at {groups.length.toLocaleString()} {groups.length === 1 ? "company" : "companies"}
      </p>
      <div className="divide-y divide-border rounded-xl border border-border bg-card">
        {groups.slice(0, shown).map((g) => (
          <div key={g.label} className="px-4 py-3">
            <div className="mb-1.5 flex items-center gap-2">
              <CompanyLogo domain={g.people.find((p) => p.enriched?.domain)?.enriched?.domain ?? null} name={g.label} size="sm" />
              <span className="text-[15px] font-semibold">{g.label}</span>
              <span className="num text-[13px] text-muted-foreground">{g.people.length}</span>
            </div>
            <ul className="space-y-1 pl-8">
              {g.people.slice(0, 12).map((p) => (
                <li key={p.id} className="flex items-baseline gap-2 text-[14px]">
                  {p.url ? (
                    <a href={p.url} target="_blank" rel="noreferrer" className="shrink-0 font-medium hover:underline">
                      {p.name}
                    </a>
                  ) : (
                    <span className="shrink-0 font-medium">{p.name}</span>
                  )}
                  <span className="truncate text-muted-foreground">{currentTitle(p) ?? ""}</span>
                </li>
              ))}
              {g.people.length > 12 ? <li className="text-[13px] text-muted-foreground">and {g.people.length - 12} more (search to narrow)</li> : null}
            </ul>
          </div>
        ))}
        {!groups.length ? <p className="px-4 py-6 text-[14px] text-muted-foreground">Nobody matches &ldquo;{q}&rdquo;.</p> : null}
      </div>
      {groups.length > shown ? (
        <button type="button" onClick={() => setShown((s) => s + PAGE * 2)} className="text-[14px] font-medium text-primary hover:underline">
          Show more companies ({groups.length - shown} left)
        </button>
      ) : null}
    </section>
  );
}
