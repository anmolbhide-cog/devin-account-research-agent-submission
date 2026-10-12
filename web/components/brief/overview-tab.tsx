"use client";

import { useMemo } from "react";
import type { Brief, Fact } from "@/lib/api";
import { fmtDate, fmtNum, hostOf, proseDates, titleCase } from "@/lib/format";
import { ConfidenceChip } from "@/components/confidence-chip";
import { Section, Eyebrow, Guidance } from "@/components/page-header";
import { NotionCallout } from "@/components/notion/notion-callout";
import { EmptyState } from "@/components/empty-state";
import { Tag } from "@/components/badges";
import { CompanyLogo } from "@/components/company-logo";
import { CompanyCardView } from "@/components/company-card";
import { PlanBands, PlanHero } from "@/components/plan";
import { cn } from "@/lib/utils";
import { WhatTheyRun } from "@/components/focus/what-they-run";

/** Structured Sumble facts are drawn by "What they run", not as key-fact rows. */
const STACK_FIELDS = new Set(["company.tech_stack", "company.teams.engineering", "company.hiring.devin_relevant_jobs", "company.sumble.footprint"]);

/** Facts the company card answers; the generic grid below it shows everything else (mirrors ara.company_card.card_fields). */
const CARD_FIELDS = new Set([
  "company.one_liner", "company.hq", "company.industry", "company.business_model", "company.sells_to", "company.revenue", "company.net_income",
  "company.founded", "company.ownership", "company.engineering_locations", "company.headcount.total", "company.headcount.engineering",
  "company.headcount.growth_6m", "company.headcount.growth_12m", "company.funding.last_round", "company.funding.total",
  "company.is_public", "company.ticker", "company.legal_name", "company.headcount.by_country",
  "company.fiscal_year_end", "company.headcount.sec_reported", "company.headcount.series", "company.revenue.prior_year", "company.net_income.prior_year",
]);

function fieldLabel(field: string): string {
  const parts = field.split(".");
  const tail = parts.length > 2 ? parts.slice(1).join(" ") : parts.slice(1).join(" ");
  return titleCase(tail || field).replace(/\b(\d+)([dm])\b/gi, "$1$2").replace(/ (\w)/g, (m) => m.toLowerCase());
}

/** $187.3B style for money units; plain tabular number otherwise. */
function money(v: number, unit: string): string {
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  const cur = unit.toUpperCase() === "USD" ? "$" : "";
  if (abs >= 1e9) return `${sign}${cur}${(abs / 1e9).toFixed(1)}B${cur ? "" : ` ${unit}`}`;
  if (abs >= 1e6) return `${sign}${cur}${(abs / 1e6).toFixed(1)}M${cur ? "" : ` ${unit}`}`;
  return `${sign}${cur}${fmtNum(abs)}${cur ? "" : ` ${unit}`}`;
}

function groupOf(field: string): string {
  const parts = field.split(".");
  return parts.length > 2 ? titleCase(parts[1]) : "Company";
}

function isPrimitive(v: unknown): v is string | number | boolean {
  return typeof v === "string" || typeof v === "number" || typeof v === "boolean";
}

function primitiveText(v: string | number | boolean, unit?: string | null): string {
  let s: string;
  if (typeof v === "number" && unit && /^(usd|eur|gbp)$/i.test(unit)) return money(v, unit);
  if (typeof v === "number") s = Number.isInteger(v) ? fmtNum(v) : fmtNum(v, 2);
  else if (typeof v === "boolean") s = v ? "yes" : "no";
  else s = proseDates(v);
  return unit ? `${s} ${proseDates(unit)}` : s;
}

type Line = { title: string; quote: string | null; meta: string[]; url: string | null };

function objectLine(o: Record<string, unknown>): Line {
  const title = proseDates(String(o.title ?? o.name ?? o.theme ?? o.observation ?? o.claim ?? o.headline ?? o.label ?? o.text ?? o.summary ?? o.role ?? ""));
  const url = typeof o.url === "string" ? o.url : typeof o.linkedin_url === "string" ? o.linkedin_url : null;
  const quote = typeof o.quote === "string" && o.quote !== title ? proseDates(o.quote) : null;
  const meta: string[] = [];
  for (const k of ["title", "company", "publisher", "source", "group", "date", "date_added", "published_at", "at", "location", "kind"]) {
    if (k === "title" && (o.name !== undefined || o.theme !== undefined)) {
      if (typeof o.title === "string" && o.title !== title) meta.push(o.title);
      continue;
    }
    if (k === "title") continue;
    const v = o[k];
    if (typeof v === "string" && v && v !== title) meta.push(/date|_at$|^at$/.test(k) ? fmtDate(v) : proseDates(v));
  }
  if (!title) {
    const pairs = Object.entries(o)
      .filter(([, v]) => isPrimitive(v))
      .map(([k, v]) => `${titleCase(k)}: ${primitiveText(v as string | number | boolean)}`);
    return { title: pairs.join(" · "), quote: null, meta: [], url };
  }
  return { title, quote, meta, url };
}

const LIST_CAP = 8;

/** Renders a fact value honestly: scalars inline, short string lists as tags, object lists as lines. */
export function FactValue({ value, unit }: { value: unknown; unit?: string | null }) {
  if (value === null || value === undefined) return <span className="text-muted-foreground">not found</span>;
  if (isPrimitive(value)) {
    const text = primitiveText(value, unit);
    return <span className={cn("num", text.length > 80 ? "block text-[12.5px] leading-5 text-text-secondary" : "")}>{text}</span>;
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-muted-foreground">none</span>;
    if (value.every(isPrimitive)) {
      const items = value.map((v) => primitiveText(v as string | number | boolean));
      const short = items.every((s) => s.length <= 28) && items.length <= 12;
      if (short)
        return (
          <span className="flex flex-wrap gap-1">
            {items.map((s, i) => (
              <Tag key={i} className="h-6 text-[12px] text-foreground">
                {/^[a-z0-9-]+(\.[a-z0-9-]+)+$/i.test(s) ? <CompanyLogo domain={s} name={s} className="size-4 rounded-[4px] text-[8px]" /> : null}
                {s}
              </Tag>
            ))}
          </span>
        );
      return (
        <ul className="space-y-1 text-[12.5px] leading-5 text-text-secondary">
          {items.map((s, i) => (
            <li key={i}>{s}</li>
          ))}
        </ul>
      );
    }
    return (
      <ul className="space-y-1.5 text-[12.5px] leading-5">
        {value.slice(0, LIST_CAP).map((v, i) => {
          if (isPrimitive(v)) return <li key={i}>{primitiveText(v)}</li>;
          const line = objectLine((v ?? {}) as Record<string, unknown>);
          return (
            <li key={i}>
              <div className="flex flex-wrap items-baseline gap-x-2">
                {line.url ? (
                  <a href={line.url} target="_blank" rel="noreferrer" className="text-foreground hover:underline">
                    {line.title}
                  </a>
                ) : (
                  <span className="text-foreground">{line.title}</span>
                )}
                {line.meta.length ? <span className="num text-[11px] text-muted-foreground">{line.meta.join(" · ")}</span> : null}
                {line.url ? <span className="num text-[11px] text-muted-foreground">{hostOf(line.url)}</span> : null}
              </div>
              {line.quote ? <p className="line-clamp-2 text-[12px] leading-4 text-muted-foreground">“{line.quote}”</p> : null}
            </li>
          );
        })}
        {value.length > LIST_CAP ? <li className="text-[11px] text-muted-foreground">{value.length - LIST_CAP} more</li> : null}
      </ul>
    );
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    return (
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-[12.5px] leading-5">
        {entries.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-muted-foreground">{titleCase(k)}</dt>
            <dd className="num">{isPrimitive(v) ? primitiveText(v) : Array.isArray(v) ? v.map((x) => (isPrimitive(x) ? primitiveText(x) : objectLine(x as Record<string, unknown>).title)).join(", ") : JSON.stringify(v)}</dd>
          </div>
        ))}
      </dl>
    );
  }
  return <span>{String(value)}</span>;
}

function FactRow({ fact }: { fact: Fact }) {
  return (
    <div className="group -mx-2 grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-3 rounded-sm border-b border-line px-2 py-2 last:border-b-0 hover:bg-hover sm:grid-cols-[minmax(96px,132px)_minmax(0,1fr)_auto]">
      <dt className="col-span-2 pt-0.5 text-[12px] leading-5 text-muted-foreground sm:col-span-1" title={fact.field}>
        {fieldLabel(fact.field)}
      </dt>
      <dd className="min-w-0 text-[13px] leading-5 [overflow-wrap:anywhere]">
        <FactValue value={fact.value} unit={fact.unit} />
        {fact.as_of || fact.agreement !== "single" ? (
          <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
            {fact.as_of ? <span className="num">as of {fmtDate(fact.as_of)}</span> : null}
            {fact.agreement !== "single" ? <span className={fact.agreement === "conflict" ? "text-danger" : ""}>{titleCase(fact.agreement)}</span> : null}
          </div>
        ) : null}
      </dd>
      <dd className="pt-0.5">
        <ConfidenceChip
          confidence={fact.confidence}
          evidence={fact.evidence}
          extra={[
            { label: "agreement", value: fact.agreement },
            { label: "as of", value: fact.as_of ? fmtDate(fact.as_of) : null },
            { label: "rationale", value: fact.rationale },
            { label: "conflicts", value: fact.conflicts?.length ? `${fact.conflicts.length}` : null },
          ]}
        />
      </dd>
    </div>
  );
}

export function OverviewTab({ brief }: { brief: Brief }) {
  const summary = brief.facts.find((f) => f.field === "company.summary");
  const card = brief.company_card && brief.company_card.answered?.length ? brief.company_card : null;
  const groups = useMemo(() => {
    const m = new Map<string, Fact[]>();
    for (const f of brief.facts) {
      if (f.field === "company.summary" || STACK_FIELDS.has(f.field) || f.field.startsWith("company.stack.")) continue;
      if (f.field === "company.summary") continue;
      if (card && CARD_FIELDS.has(f.field)) continue;
      const g = groupOf(f.field);
      m.set(g, [...(m.get(g) ?? []), f]);
    }
    return [...m.entries()].sort((a, b) => (a[0] === "Company" ? -1 : b[0] === "Company" ? 1 : a[0].localeCompare(b[0])));
  }, [brief.facts, card]);

  const all = groups.flatMap(([, f]) => f);
  const split = Math.ceil(all.length / 2);
  const columns = [all.slice(0, split), all.slice(split)];
  const sources = summary ? summary.evidence.length : 0;

  return (
    <div className="space-y-8">
      {card ? (
        <Section title="Company card" description="The questions a rep asks first, in plain words. Every line links to its source; hover the dot for how sure we are.">
          <div className="card px-4 py-3 sm:px-5">
            <CompanyCardView card={card} />
          </div>
        </Section>
      ) : null}

      {brief.plan ? (
        <section aria-labelledby="plan" className="space-y-4">
          <div>
            <h2 id="plan" className="text-[13px] font-semibold leading-5">
              What to do
            </h2>
            <p className="text-[12px] leading-5 text-muted-foreground">Every contact has a priority and one action. Now first, then this week; later is folded.</p>
          </div>
          <PlanHero plan={brief.plan} domain={brief.domain} />
          <PlanBands plan={brief.plan} domain={brief.domain} />
        </section>
      ) : null}

      <Guidance>Read this first: what the company is doing and the facts behind it. Hover any &ldquo;verified&rdquo; or &ldquo;likely&rdquo; to see where it came from.</Guidance>
      <section aria-labelledby="pov">
        <NotionCallout icon="💡" tone="gray" className="px-4 py-4 sm:px-5 sm:py-5">
        <div className="flex flex-wrap items-center gap-2">
          <Eyebrow>
            <span id="pov">Point of view</span>
          </Eyebrow>
          {summary ? (
            <>
              <ConfidenceChip confidence={summary.confidence} evidence={summary.evidence} extra={[{ label: "rationale", value: summary.rationale }]} />
              <span className="text-[12px] text-muted-foreground">
                {sources ? `${sources} source${sources === 1 ? "" : "s"} · ` : ""}written only from the facts below
              </span>
            </>
          ) : null}
        </div>
        {summary ? (
          <article className="measure mt-2 text-[16px] leading-[1.65] text-foreground">
            {proseDates(String(summary.value))
              .split(/\n{2,}/)
              .map((p, i) => (
                <p key={i} className={i > 0 ? "mt-3" : ""}>
                  {p}
                </p>
              ))}
          </article>
        ) : (
          <EmptyState compact className="mt-3" title="No point of view yet" description="Cog writes one once it has enough sources. Open People or Why now in the meantime." />
        )}
        </NotionCallout>
      </section>

      <Section title={card ? "More facts" : "Key facts"} description={card ? "Stack, hiring, news, leaders and competitors, each with its source one hover away." : "Size, money, hiring and news, each with its source one hover away."}>
        {all.length === 0 ? (
          <EmptyState compact title="No facts yet" description="Run Full research on this account from the Accounts page to collect headcount, revenue, hiring and news." />
        ) : (
          <div className="card grid grid-cols-1 gap-x-10 px-4 py-1 md:grid-cols-2">
            {columns.map((col, i) => (
              <dl key={i} className="min-w-0">
                {col.map((f) => (
                  <FactRow key={f.id} fact={f} />
                ))}
              </dl>
            ))}
          </div>
        )}
      </Section>

      {brief.tech_stack?.groups?.length ? (
        <Section id="what-they-run" title="What they run" description="Tech stack from job posts (Sumble), grouped by what matters for Devin. Tinted chips are the openings.">
          <div className="card space-y-4 px-4 py-4">
            {brief.tech_stack.highlights?.length ? (
              <ul className="space-y-0.5 text-[14px] leading-snug">
                {brief.tech_stack.highlights.map((h) => (
                  <li key={h}>{h}</li>
                ))}
              </ul>
            ) : null}
            <WhatTheyRun stack={brief.tech_stack} all max={10} />
            <StackLists stack={brief.tech_stack} />
          </div>
        </Section>
      ) : null}

      <Section title="What we could not find" description="Cog leaves these blank rather than guess. Check them on your first call.">
        {brief.missing.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">Nothing missing: every fact Cog looks for was found.</p>
        ) : (
          <ul className="grid grid-cols-1 gap-x-10 gap-y-1 sm:grid-cols-2">
            {brief.missing.map((m) => {
              const [field, reason] = m.split(": ");
              return (
                <li key={m} className="flex items-center justify-between gap-3 border-b border-line py-1 text-[13px] text-muted-foreground">
                  <span>{fieldLabel(field)}</span>
                  <span className={cn("shrink-0", reason?.startsWith("low") ? "text-warning" : "")}>{reason?.startsWith("low") ? "not sure enough" : "not found"}</span>
                </li>
              );
            })}
          </ul>
        )}
      </Section>
    </div>
  );
}

/** Teams, job posts and people behind the stack, as short linked lists. */
function StackLists({ stack }: { stack: NonNullable<Brief["tech_stack"]> }) {
  const teams = stack.teams ?? [];
  const jobs = stack.jobs ?? [];
  const people = stack.people ?? [];
  if (!teams.length && !jobs.length && !people.length) return null;
  return (
    <div className="grid gap-4 border-t border-line pt-3 text-[13px] md:grid-cols-3">
      {teams.length ? (
        <div>
          <h4 className="mb-1 font-medium text-muted-foreground">Engineering teams hiring</h4>
          <ul className="space-y-1">
            {teams.map((t) => (
              <li key={t.name}>
                <a href={t.url ?? undefined} target="_blank" rel="noreferrer" className="hover:underline">
                  {t.name}
                </a>
                <span className="text-muted-foreground"> · {fmtNum(t.jobs ?? 0)} posts{t.technologies.length ? ` · ${t.technologies.slice(0, 3).join(", ")}` : ""}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {jobs.length ? (
        <div>
          <h4 className="mb-1 font-medium text-muted-foreground">Recent posts naming Devin-relevant tools</h4>
          <ul className="space-y-1">
            {jobs.map((j, i) => (
              <li key={`${j.url}-${i}`}>
                <a href={j.url ?? undefined} target="_blank" rel="noreferrer" className="hover:underline">
                  {j.title ?? "Job post"}
                </a>
                <span className="text-muted-foreground">
                  {j.posted ? ` · ${fmtDate(j.posted)}` : ""}
                  {j.matched.length ? ` · ${j.matched.join(", ")}` : ""}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {people.length ? (
        <div>
          <h4 className="mb-1 font-medium text-muted-foreground">Engineering leaders on Sumble</h4>
          <ul className="space-y-1">
            {people.map((p, i) => (
              <li key={`${p.name}-${i}`}>
                {p.linkedin_url ? (
                  <a href={p.linkedin_url} target="_blank" rel="noreferrer" className="hover:underline">
                    {p.name}
                  </a>
                ) : (
                  p.name
                )}
                <span className="text-muted-foreground">
                  {p.title ? ` · ${p.title}` : ""}
                  {p.contact_id ? " · on the buying map" : " · new"}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
