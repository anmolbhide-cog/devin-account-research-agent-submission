"use client";

import { useMemo } from "react";
import Link from "next/link";
import { ArrowLeft, ArrowRight, ExternalLink } from "lucide-react";
import { api, type CustomerRow } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { fmtDate, fmtNum, titleCase } from "@/lib/format";
import { PageHeader } from "@/components/page-header";
import { Markdown } from "@/components/markdown";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import { Tag } from "@/components/badges";
import { CompanyLogo } from "@/components/company-logo";
import { groupLabel } from "@/components/pages/customers-page";
import { signalInfo } from "@/components/hierarchy/model";
import { Timeline, type TimelineItem } from "@/components/ui/timeline";

const SOURCE_WORDS: Record<string, string> = {
  posts: "LinkedIn post",
  jobs: "Job post",
  hires: "New hire",
  headcount: "Headcount",
  news: "News",
  filings: "Filing",
  funding: "Funding",
  case_study: "Case study",
  devin_mention: "Devin mention",
};
const ROLE_WORDS: Record<string, string> = {
  champion: "Champion",
  economic_buyer: "Signs the deal",
  blocker: "Could block",
  technical_evaluator: "Evaluates",
  adjacent: "Adjacent",
  user: "Uses it",
};
const HEADER_WORDS: Record<string, string> = { class: "Signal", role: "Role", fit: "Fit" };

function humanize(k: string): string {
  const t = k.replace(/_/g, " ").trim();
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : t;
}

/** The dossier's markdown in a rep's words: signal titles instead of class keys, plain sources and roles, no run bookkeeping. */
export function readableDossier(md: string): string {
  let cols: string[] | null = null;
  return md
    .split("\n")
    .map((line) => {
      if (/^\s*\|/.test(line)) {
        const cells = line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        if (cols === null) {
          cols = cells.map((c) => c.toLowerCase());
          return `| ${cells.map((c) => HEADER_WORDS[c.toLowerCase()] ?? c).join(" | ")} |`;
        }
        if (/^[\s|:-]+$/.test(line)) return line;
        const out = cells.map((c, i) => {
          const h = cols![i];
          if (h === "class" && /^[a-z_]+$/.test(c)) return signalInfo(c).title;
          if (h === "source") return SOURCE_WORDS[c] ?? humanize(c);
          if (h === "role" && /^[a-z_]+$/.test(c)) return ROLE_WORDS[c] ?? humanize(c);
          return c.replace(/ \(\)/g, "").replace(/ -> /g, " → ").replace(/(\d)->(\d)/g, "$1 → $2");
        });
        return `| ${out.join(" | ")} |`;
      }
      cols = null;
      return line
        .replace(/;\s*credits [\d.]+/i, "")
        .replace(/conversion proxy/gi, "bought around")
        .replace(/window from/gi, "signals tracked from")
        .replace(/first public Devin mention none found/i, "no public Devin mention before buying")
        .replace(/\(days before conversion\)/i, "(days before they bought)")
        .replace(/\(persona fit\)/i, "")
        .replace(/ -> /g, " → ")
        .replace(/(\d)->(\d)/g, "$1 → $2");
    })
    .join("\n");
}

export interface DossierSignal {
  daysBefore: number;
  cls: string;
  source: string;
  event: string;
  quote: string;
  url: string | null;
}

/** Splits the dossier's "Signal timeline" table out of the markdown so it can be drawn as a timeline. */
export function splitSignalTimeline(md: string): { before: string; signals: DossierSignal[]; after: string } {
  const start = md.search(/^## Signal timeline.*$/m);
  if (start < 0) return { before: md, signals: [], after: "" };
  const rest = md.slice(start);
  const nextHeading = rest.slice(3).search(/^## /m);
  const section = nextHeading < 0 ? rest : rest.slice(0, nextHeading + 3);
  const after = nextHeading < 0 ? "" : rest.slice(nextHeading + 3);
  const signals: DossierSignal[] = [];
  for (const line of section.split("\n")) {
    if (!/^\s*\|/.test(line) || /^[\s|:-]+$/.test(line)) continue;
    const cells = line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
    const days = Number(cells[0]);
    if (cells.length < 6 || !Number.isFinite(days)) continue;
    const link = cells[cells.length - 1];
    signals.push({
      daysBefore: days,
      cls: cells[1],
      source: cells[2],
      event: cells[3],
      quote: cells.slice(4, -1).join("|").trim(),
      url: link.match(/\((https?:[^)]+)\)/)?.[1] ?? null,
    });
  }
  return { before: md.slice(0, start), signals, after };
}

/** One table cell in a rep's words: arrows instead of "->", no empty "()", sentence case. */
function tidy(text: string): string {
  const t = text.replace(/ \(\)/g, "").replace(/\s*->\s*/g, " → ").trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
}

function signalItems(signals: DossierSignal[], boughtOn: string | null | undefined): TimelineItem[] {
  const bought = boughtOn ? new Date(`${boughtOn.slice(0, 10)}T00:00:00`) : null;
  const at = (days: number) => (bought ? new Date(bought.getTime() - days * 86_400_000) : undefined);
  const items: TimelineItem[] = [...signals]
    .sort((a, b) => b.daysBefore - a.daysBefore)
    .map((s, i) => {
      const info = signalInfo(s.cls);
      return {
        id: `${i}-${s.daysBefore}`,
        title: tidy(s.event),
        description: s.quote && s.quote !== s.event ? s.quote : undefined,
        timestamp: at(s.daysBefore),
        icon: <span className="text-[12px] leading-none">{info.emoji}</span>,
        content: (
          <div className="-mt-2 flex flex-wrap items-center gap-1.5 text-[12px] text-muted-foreground">
            <Tag>{info.title}</Tag>
            <Tag>{SOURCE_WORDS[s.source] ?? humanize(s.source)}</Tag>
            <span>{s.daysBefore === 0 ? "The day they bought" : s.daysBefore === 1 ? "1 day before they bought" : `${s.daysBefore} days before they bought`}</span>
            {s.url ? (
              <a href={s.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 hover:text-foreground">
                open <ExternalLink className="size-3" />
              </a>
            ) : null}
          </div>
        ),
      };
    });
  items.push({ id: "bought", title: "Bought Devin", timestamp: bought ?? undefined, status: "completed" });
  return items;
}

const ACTION = "inline-flex h-8 items-center gap-1.5 rounded-md border border-line bg-card px-2.5 text-[13px] text-muted-foreground hover:bg-muted hover:text-foreground";

export function CustomerDossierPage({ slug }: { slug: string }) {
  const graph = useApi(() => api.customerGraph(), []);
  const list = useApi(() => api.customers(), []);
  const raw = graph.data?.customers?.[slug] ?? null;
  const parts = useMemo(() => (raw ? splitSignalTimeline(raw) : null), [raw]);
  const markdown = useMemo(() => (parts ? readableDossier(parts.before) : null), [parts]);
  const afterMarkdown = useMemo(() => (parts?.after ? readableDossier(parts.after) : null), [parts]);
  const rows = useMemo(() => list.data?.customers ?? [], [list.data]);
  const meta: CustomerRow | undefined = rows.find((c) => c.slug === slug);
  const timeline = useMemo(
    () => (parts?.signals.length ? signalItems(parts.signals, meta?.conversion_date_proxy) : null),
    [parts, meta?.conversion_date_proxy],
  );
  const idx = rows.findIndex((c) => c.slug === slug);
  const prev = idx > 0 ? rows[idx - 1] : null;
  const next = idx >= 0 && idx < rows.length - 1 ? rows[idx + 1] : null;
  const loading = (graph.loading && !graph.data) || (list.loading && !list.data);

  return (
    <div className="space-y-5">
      <PageHeader
        crumbs={[{ label: "Customers", href: "/customers" }, { label: meta?.name ?? slug }]}
        title={
          <span className="flex items-center gap-3">
            <CompanyLogo domain={meta?.domain} name={meta?.name ?? titleCase(slug)} size="lg" />
            {meta?.name ?? titleCase(slug)}
          </span>
        }
        description={
          meta ? (
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
              {meta.industry ? <span>{meta.industry}</span> : <span>{groupLabel(meta.group)}</span>}
              <span>· {meta.domain}</span>
            </span>
          ) : undefined
        }
        meta={
          meta ? (
            <>
              <Tag title={meta.date_basis ?? undefined}>customer since {fmtDate(meta.conversion_date_proxy)}</Tag>
              <Tag>{fmtNum(meta.n_events ?? 0)} signals before buying</Tag>
              {meta.source_url ? (
                <a href={meta.source_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[11.5px] text-muted-foreground hover:text-foreground">
                  source <ExternalLink className="size-3" />
                </a>
              ) : null}
            </>
          ) : null
        }
        actions={
          <>
            {prev ? (
              <Link href={`/customers/${prev.slug}`} className={ACTION} title={prev.name}>
                <ArrowLeft className="size-3" /> Prev
              </Link>
            ) : null}
            {next ? (
              <Link href={`/customers/${next.slug}`} className={ACTION} title={next.name}>
                Next <ArrowRight className="size-3" />
              </Link>
            ) : null}
          </>
        }
      />
      <ErrorBanner error={graph.error ?? list.error} />
      {loading ? <Loading rows={8} /> : null}
      {!loading && graph.data && !markdown ? (
        <EmptyState title="This customer's story is not built yet" description="Cog has not collected the year before this customer bought. It is added the next time customer stories are refreshed." />
      ) : null}
      {markdown ? (
        <div className="card p-4 sm:p-6">
          <Markdown className="max-w-none">{markdown}</Markdown>
        </div>
      ) : null}
      {timeline ? (
        <div className="card p-4 sm:p-6">
          <h2 className="mb-1 text-lg font-semibold">Signal timeline</h2>
          <p className="mb-5 text-sm text-muted-foreground">
            {fmtNum(timeline.length - 1)} signals in the year before they bought, oldest first.
          </p>
          <Timeline items={timeline} showTime={false} />
        </div>
      ) : null}
      {afterMarkdown ? (
        <div className="card p-4 sm:p-6">
          <Markdown className="max-w-none">{afterMarkdown}</Markdown>
        </div>
      ) : null}
    </div>
  );
}
