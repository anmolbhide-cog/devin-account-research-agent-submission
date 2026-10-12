"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { api, type ArchetypeGroup, type ArchetypePattern, type CustomerRow } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { fmtNum, titleCase } from "@/lib/format";
import { PageHeader, Guidance, Section } from "@/components/page-header";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import { ProfileCard } from "@/components/ui/info-card";
import { CompanyLogo } from "@/components/company-logo";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { cn } from "@/lib/utils";
import { signalInfo } from "@/components/hierarchy/model";

/** Industry groups in the order the selector shows them, with the label a rep would use. */
const INDUSTRIES: { key: string; label: string }[] = [
  { key: "financial_services", label: "Financial services" },
  { key: "automotive_and_mobility", label: "Automotive" },
  { key: "insurance", label: "Insurance" },
  { key: "healthcare_and_pharma", label: "Healthcare" },
  { key: "retail_and_consumer", label: "Retail" },
  { key: "software_and_internet", label: "Software" },
  { key: "it_services_and_consulting", label: "IT services" },
  { key: "industrial_and_aerospace", label: "Industrial" },
  { key: "logistics_and_transport", label: "Logistics" },
  { key: "telecom_and_media", label: "Telecom" },
];

type RoleKey = "champion" | "technical_evaluator" | "adjacent" | "blocker" | "economic_buyer";

const ROLES: { key: RoleKey; label: string; fallback: number }[] = [
  { key: "champion", label: "Champion", fallback: -3 },
  { key: "technical_evaluator", label: "Evaluates", fallback: -2 },
  { key: "adjacent", label: "Adjacent buyer", fallback: -1 },
  { key: "blocker", label: "Can block", fallback: 100 },
  { key: "economic_buyer", label: "Signs the deal", fallback: 101 },
];

const BASIS: Record<string, { status: "online" | "away" | "offline"; label: string; tip: string }> = {
  evidence: { status: "online", label: "Real deals", tip: "Seen at real Devin customers" },
  "evidence+seed": { status: "away", label: "Real + seed deals", tip: "Real customers plus labelled seed deals" },
  seed: { status: "offline", label: "Seed deals only", tip: "Only in labelled seed deals; treat as a hint" },
};

function isGroup(v: unknown): v is ArchetypeGroup {
  return Boolean(v) && typeof v === "object" && !("error" in (v as object));
}

function hasData(g: ArchetypeGroup): boolean {
  return (g.n_customers ?? 0) > 0 || ROLES.some((r) => ((g[r.key] as ArchetypePattern[] | undefined)?.length ?? 0) > 0);
}

/** Initials-in-a-circle avatar on a Notion grey tile; no stock photos. */
function roleAvatar(title: string): string {
  const initials =
    title
      .replace(/[^A-Za-z0-9 /]/g, " ")
      .split(/[\s/]+/)
      .filter((w) => w && !/^(of|and|the|on|as|a)$/i.test(w))
      .slice(0, 2)
      .map((w) => w[0]!.toUpperCase())
      .join("") || "?";
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144">` +
    `<rect width="144" height="144" fill="#f1f1ef"/>` +
    `<text x="72" y="72" dy=".35em" text-anchor="middle" font-family="ui-sans-serif, -apple-system, Segoe UI, Helvetica, Arial, sans-serif" font-size="52" font-weight="600" fill="#5f5e5b">${initials}</text></svg>`;
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

function stepIndex(pattern: string | undefined, steps: string[]): number | null {
  if (!pattern) return null;
  let re: RegExp;
  try {
    re = new RegExp(pattern, "i");
  } catch {
    return null;
  }
  const i = steps.findIndex((s) => re.test(s));
  return i >= 0 ? i : null;
}

type Card = { role: (typeof ROLES)[number]; top: ArchetypePattern; all: ArchetypePattern[]; order: number };

function cardsFor(g: ArchetypeGroup): Card[] {
  const steps = Array.isArray(g.approach_order) ? (g.approach_order as string[]) : [];
  const out: Card[] = [];
  for (const role of ROLES) {
    const all = (g[role.key] as ArchetypePattern[] | undefined) ?? [];
    if (!all.length) continue;
    const top = [...all].sort((a, b) => (b.weight ?? 0) - (a.weight ?? 0))[0]!;
    const idx = stepIndex(top.pattern, steps);
    out.push({ role, top, all, order: idx ?? (role.fallback < 0 ? role.fallback : steps.length + role.fallback) });
  }
  return out.sort((a, b) => a.order - b.order);
}

type Open = { role: RoleKey; kind: "examples" | "patterns" } | null;

function Examples({ card, customers }: { card: Card; customers: Map<string, CustomerRow> }) {
  const slugs = [...new Set(card.all.flatMap((p) => p.examples ?? []))];
  const real = slugs.filter((s) => !s.startsWith("synthetic:"));
  const seeds = slugs.filter((s) => s.startsWith("synthetic:"));
  return (
    <div className="space-y-3">
      <p className="text-[13px] text-muted-foreground">Customers where a {card.role.label.toLowerCase()} like this showed up. Open one to read how the deal happened.</p>
      {real.length ? (
        <ul className="flex flex-wrap gap-2">
          {real.map((slug) => {
            const c = customers.get(slug);
            return (
              <li key={slug}>
                <Link href={`/customers/${encodeURIComponent(slug)}`} className="inline-flex h-9 items-center gap-2 rounded-lg border border-line bg-card px-2.5 text-[13px] hover:bg-hover">
                  <CompanyLogo domain={c?.domain} name={c?.name ?? titleCase(slug)} />
                  {c?.name ?? titleCase(slug)}
                </Link>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-[13px] text-muted-foreground">No real customer yet; this role comes from seed deals only.</p>
      )}
      {seeds.length ? <p className="text-[12px] text-ink-3">Also in {seeds.length} labelled seed deal{seeds.length === 1 ? "" : "s"}.</p> : null}
    </div>
  );
}

function Patterns({ card }: { card: Card }) {
  return (
    <div className="space-y-2">
      <p className="text-[13px] text-muted-foreground">Job titles Cog treats as a {card.role.label.toLowerCase()} in this industry, strongest first. These are the patterns it matches against LinkedIn titles.</p>
      <ul className="divide-y divide-line rounded-lg border border-line">
        {card.all.map((p, i) => (
          <li key={`${p.title}-${i}`} className="flex flex-col gap-1 px-3 py-2 sm:flex-row sm:items-center sm:gap-3">
            <span className="min-w-0 flex-1 text-[13px] font-medium">{p.title}</span>
            <code className="max-w-full truncate rounded bg-inset px-1.5 py-0.5 font-mono text-[11.5px] text-muted-foreground sm:max-w-[50%]" title={p.pattern}>
              {p.pattern}
            </code>
            <span className="num shrink-0 text-[12px] text-ink-3">{fmtNum(p.n_real ?? 0)} real</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ArchetypesPage() {
  const { data, error, loading } = useApi(() => api.archetypes(), []);
  const customersApi = useApi(() => api.customers(), []);
  const customers = useMemo(() => new Map((customersApi.data?.customers ?? []).map((c) => [c.slug, c])), [customersApi.data]);
  const groups = useMemo(() => {
    const raw = data?.groups ?? {};
    return INDUSTRIES.flatMap((i) => {
      const g = raw[i.key];
      return isGroup(g) && hasData(g) ? [{ ...i, g }] : [];
    });
  }, [data]);
  const [selected, setSelected] = useState<string | null>(null);
  const [open, setOpen] = useState<Open>(null);
  useEffect(() => {
    if (!selected && groups.length) setSelected(groups[0].key);
  }, [groups, selected]);
  useEffect(() => setOpen(null), [selected]);
  const current = groups.find((x) => x.key === selected) ?? null;
  const cards = useMemo(() => (current ? cardsFor(current.g) : []), [current]);
  const steps = current && Array.isArray(current.g.approach_order) ? (current.g.approach_order as string[]) : [];
  const leads = current && Array.isArray(current.g.lead_signals) ? (current.g.lead_signals as { cls: string; n_real?: number; share_of_customers?: number }[]) : [];
  const openCard = open ? cards.find((c) => c.role.key === open.role) ?? null : null;

  return (
    <div className="space-y-6">
      <PageHeader title="How different industries buy" description="Who champions Devin, who signs and who can block, learned from real customers in each industry." />
      <ErrorBanner error={error} />
      {loading && !data ? <Loading rows={6} /> : null}
      {data && groups.length === 0 ? <EmptyState title="Nothing learned yet" description="Industry patterns appear once customer stories have been collected." /> : null}
      {current ? (
        <>
          <div role="tablist" aria-label="Industry" className="no-scrollbar -mx-4 flex gap-1.5 overflow-x-auto px-4 sm:mx-0 sm:flex-wrap sm:px-0">
            {groups.map((x) => (
              <button
                key={x.key}
                type="button"
                role="tab"
                aria-selected={x.key === selected}
                onClick={() => setSelected(x.key)}
                className={cn(
                  "inline-flex h-7 flex-none items-center gap-1.5 whitespace-nowrap rounded-[4px] px-2 text-[14px] transition-colors",
                  x.key === selected ? "bg-notion-selected font-medium text-foreground" : "text-muted-foreground hover:bg-notion-hover hover:text-foreground",
                )}
              >
                {x.label}
                <span className={cn("num text-[11.5px]", x.key === selected ? "text-foreground" : "text-ink-3")}>{fmtNum(x.g.n_customers ?? 0)}</span>
              </button>
            ))}
          </div>

          <Guidance>
            Meet these people left to right. A green dot means real customers back it; amber mixes in seed deals; grey is seed deals only.
            {current.g.description ? <span className="mt-1 block text-foreground/80">{current.g.description}</span> : null}
          </Guidance>

          {cards.length ? (
            <div className="grid grid-cols-1 justify-items-center gap-4 sm:grid-cols-2 sm:justify-items-stretch lg:grid-cols-3 xl:grid-cols-4">
              {cards.map((c, i) => {
                const basis = BASIS[c.top.basis ?? ""] ?? BASIS.seed;
                return (
                  <div key={c.role.key} className="relative w-full max-w-[20rem] sm:max-w-none">
                    <span className="num absolute -left-1.5 -top-1.5 z-10 inline-flex size-6 items-center justify-center rounded-full bg-purple text-[12px] font-semibold text-white">{i + 1}</span>
                    <ProfileCard
                      className="h-full max-w-none"
                      name={c.top.title}
                      role={c.role.label}
                      status={basis.status}
                      statusLabel={basis.tip}
                      avatar={roleAvatar(c.top.title)}
                      tags={[basis.label, `${fmtNum(c.top.n_real ?? 0)} customers`]}
                      isVerified={current.g.confidence === "high"}
                      followers={c.top.n_real ?? 0}
                      followersLabel="customers"
                      primaryTitle="See customers"
                      secondaryTitle="Title patterns"
                      onPrimary={() => setOpen((o) => (o?.role === c.role.key && o.kind === "examples" ? null : { role: c.role.key, kind: "examples" }))}
                      onSecondary={() => setOpen((o) => (o?.role === c.role.key && o.kind === "patterns" ? null : { role: c.role.key, kind: "patterns" }))}
                    />
                  </div>
                );
              })}
            </div>
          ) : (
            <EmptyState compact title="No roles learned for this industry" description="Cog needs at least one customer story here first." />
          )}

          {openCard && open ? (
            <section className="card space-y-3 p-4">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-[14px] font-semibold tracking-tight">
                  {openCard.role.label}: {open.kind === "examples" ? "customers" : "title patterns"}
                </h2>
                <button type="button" onClick={() => setOpen(null)} className="text-[12.5px] text-muted-foreground hover:text-foreground">
                  Close
                </button>
              </div>
              {open.kind === "examples" ? <Examples card={openCard} customers={customers} /> : <Patterns card={openCard} />}
            </section>
          ) : null}

          {steps.length ? (
            <Section title="Approach order" description="The order these deals usually went, across real and seed deals.">
              <ol className="flex flex-wrap gap-2">
                {steps.map((s, i) => (
                  <li key={s} className="inline-flex items-center gap-2 rounded-lg border border-line bg-card py-1.5 pl-1.5 pr-3 text-[13px]">
                    <span className="num inline-flex size-6 items-center justify-center rounded-full bg-purple-tint text-[12px] font-semibold text-purple-ink">{i + 1}</span>
                    {s}
                  </li>
                ))}
              </ol>
            </Section>
          ) : null}

          {leads.length ? (
            <Section title="What tipped these deals" description="Reasons to reach out that showed up before these customers bought.">
              <div className="flex flex-wrap gap-1.5">
                {leads.map((l) => (
                  <span key={l.cls} className="inline-flex h-7 items-center gap-1.5 rounded-md bg-inset px-2.5 text-[13px]">
                    {signalInfo(l.cls).title}
                    {typeof l.share_of_customers === "number" ? <span className="num text-[12px] text-muted-foreground">{Math.round(l.share_of_customers * 100)}%</span> : null}
                  </span>
                ))}
              </div>
            </Section>
          ) : null}

          {data?.markdown ? (
            <Collapsible>
              <CollapsibleTrigger className="inline-flex w-auto text-[13px] font-normal text-muted-foreground hover:text-foreground">How this is learned</CollapsibleTrigger>
              <CollapsibleContent>
                <div className="card mt-2 max-w-[720px] space-y-2 p-4 text-[13.5px] leading-relaxed text-text-secondary sm:p-5">
                  <p>{learnedFrom(data.markdown)}</p>
                  <p>
                    For each industry, Cog looks at who championed, who signed and who slowed things down in those deals, then
                    suggests the same order for a lookalike account.
                  </p>
                  <p>How sure: Low when fewer than 3 deals back it, Medium for 3 to 5, High for more than 5.</p>
                </div>
              </CollapsibleContent>
            </Collapsible>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

/** "Cog learned this from 46 customer stories and 12 practice deals", read from the backend write-up (never shown raw). */
function learnedFrom(markdown: string): string {
  const real = markdown.match(/from (\d+) customer dossiers/i)?.[1];
  const synth = markdown.match(/(\d+) synthetic seed deals/i)?.[1];
  if (real && synth) {
    return `Cog learned this from ${real} customer stories and ${synth} practice deals. Practice deals count half as much and are always marked.`;
  }
  return real ? `Cog learned this from ${real} customer stories.` : "Cog learned this from past customer stories.";
}
