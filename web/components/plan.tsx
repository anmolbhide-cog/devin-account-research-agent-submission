"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { ChevronRight } from "lucide-react";
import type { Brief, Plan, PlanItem, Priority } from "@/lib/api";
import { RoleBadge } from "@/components/badges";
import { proseDates } from "@/lib/format";
import { cn } from "@/lib/utils";

/** A plan reason as a rep reads it: dates in words, and engine rule names ("rule 'deliver artifact'") as plain words. */
export function readableWhy(why: string): string {
  return proseDates(why).replace(/\brule '([^']+)'/g, "$1");
}

/**
 * The plan: one priority and one plain action, for the account and for every contact.
 *
 * Laid out like the GTM OS follow-up desk: the work is a timeline in three bands (Now, This week,
 * Later), each a sentence-case heading with a count. A row's left edge carries its band (accent for
 * Now, amber for This week, nothing for Later), so a scan of the list reads as a bar of urgency
 * without a chart. The action sentence is the one loud element on a row; everything else is 12-13px
 * and quiet. "Open" is a borderless accent link, and the hero's button is the only filled one.
 */

export const PRIORITY_LABEL: Record<Priority, string> = { 1: "Now", 2: "This week", 3: "Later" };

const P_CLS: Record<Priority, string> = {
  1: "border-brand bg-brand text-brand-foreground",
  2: "border-warning/60 bg-warning-soft text-foreground",
  3: "border-border bg-muted/60 text-muted-foreground",
};

/** The 2px left edge a row carries for its band. */
export const EDGE_CLS: Record<Priority, string> = {
  1: "border-l-brand",
  2: "border-l-warning",
  3: "border-l-transparent",
};

export function PriorityBadge({ p, withLabel, className }: { p: Priority; withLabel?: boolean; className?: string }) {
  return (
    <span
      className={cn("num inline-flex h-[18px] shrink-0 items-center gap-1 rounded border px-1.5 text-[11px] font-semibold leading-none", P_CLS[p], className)}
      title={`P${p}: ${PRIORITY_LABEL[p]}`}
    >
      P{p}
      {withLabel ? <span className="font-medium">{PRIORITY_LABEL[p]}</span> : null}
    </span>
  );
}

const STATUS_LABEL: Record<PlanItem["status"], string> = {
  ready: "Ready to send",
  coordinate: "Needs an OK",
  fix: "Fix the draft",
  intro: "Warm route",
  draft: "Needs a draft",
  waiting: "Waiting",
  blocked: "Do not contact",
  watch: "Watch",
  call: "From the call",
  wait: "Run in progress",
  run: "Not researched",
};

const STATUS_TONE: Partial<Record<PlanItem["status"], string>> = {
  ready: "bg-success-soft text-success",
  call: "bg-brand-soft text-brand",
  coordinate: "bg-warning-soft text-foreground",
  fix: "bg-warning-soft text-foreground",
  intro: "bg-brand-soft text-brand",
  blocked: "bg-danger-soft text-danger",
};

export function statusLabel(s: PlanItem["status"]): string {
  return STATUS_LABEL[s] ?? s;
}

export function StatusChip({ status, className }: { status: PlanItem["status"]; className?: string }) {
  return (
    <span className={cn("inline-flex h-[18px] shrink-0 items-center rounded px-1.5 text-[11px] font-medium leading-none", STATUS_TONE[status] ?? "bg-muted text-muted-foreground", className)}>
      {statusLabel(status)}
    </span>
  );
}

export function tabHref(domain: string, tab: string | null | undefined, contactId?: string | null): string {
  const q = new URLSearchParams();
  if (tab && tab !== "overview") q.set("tab", tab);
  if (contactId && tab === "messages") q.set("contact", contactId);
  const s = q.toString();
  return `/accounts/${encodeURIComponent(domain)}${s ? `?${s}` : ""}`;
}

function goLabel(plan: Pick<Plan, "tab" | "kind">): string {
  if (plan.kind === "call") return "Open the call";
  if (plan.tab === "messages") return "Open the draft";
  if (plan.tab === "warm-paths") return "Open the route";
  if (plan.tab === "touch-map") return "Open the touch map";
  if (plan.tab === "signals") return "Open signals";
  if (plan.tab === "buying-map") return "Open the buying map";
  return "Open";
}

/** One-line tally of the bands, no middle-dot chains. */
export function BandCounts({ counts, className }: { counts: Plan["counts"]; className?: string }) {
  return (
    <span className={cn("num flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-muted-foreground", className)}>
      <span>
        <span className="font-semibold text-foreground">{counts.p1}</span> now
      </span>
      <span>
        <span className="font-semibold text-foreground">{counts.p2}</span> this week
      </span>
      <span>
        <span className="font-semibold text-foreground">{counts.p3}</span> later
      </span>
      {counts.blocked ? (
        <span className="text-danger">
          <span className="font-semibold">{counts.blocked}</span> do not contact
        </span>
      ) : null}
    </span>
  );
}

/** The one thing to do on this account: the action, the reason, and a link to where it happens. */
export function PlanHero({ plan, domain, className }: { plan: Plan; domain: string; className?: string }) {
  const p = plan.priority;
  return (
    <section aria-label="What to do first" className={cn("rounded-md border border-l-2 bg-card px-4 py-3", EDGE_CLS[p], className)}>
      <div className="flex flex-wrap items-center gap-2">
        <PriorityBadge p={p} withLabel />
        <StatusChip status={plan.status} />
        {plan.contact_name ? <span className="text-[12px] text-muted-foreground">{plan.contact_name}</span> : null}
      </div>
      <p className="measure mt-2 text-[17px] font-semibold leading-6 tracking-tight">{plan.do}</p>
      {plan.why ? <p className="measure mt-1 text-[12px] leading-5 text-text-secondary">{readableWhy(plan.why)}</p> : null}
      {plan.note ? <p className="mt-1 text-[11px] text-warning">{plan.note}</p> : null}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
        <Link
          href={tabHref(domain, plan.tab, plan.contact_id)}
          className="inline-flex h-7 items-center rounded-md bg-brand px-3 text-[12px] font-medium text-brand-foreground hover:opacity-90"
        >
          {goLabel(plan)}
        </Link>
        {plan.counts ? <BandCounts counts={plan.counts} /> : null}
      </div>
    </section>
  );
}

/** A band heading: sentence case, 13px semibold, with its count. */
function BandHeading({ p, count, children }: { p: Priority; count: number; children?: ReactNode }) {
  return (
    <div className="flex items-baseline gap-2 px-1">
      <h3 className="text-[13px] font-semibold">{PRIORITY_LABEL[p]}</h3>
      <span className="num text-[12px] text-muted-foreground">{count}</span>
      {children}
    </div>
  );
}

/** A generic row on the desk: who on the left, the action sentence in the middle, the chip and Open at the right. */
export function DeskRow({
  p,
  href,
  who,
  sub,
  lead,
  action,
  why,
  status,
  open = "Open",
}: {
  p: Priority;
  href: string;
  who: ReactNode;
  sub?: ReactNode;
  lead?: ReactNode;
  action: string;
  why?: string | null;
  status: PlanItem["status"];
  open?: string;
}) {
  return (
    <li className={cn("border-l-2", EDGE_CLS[p])}>
      <Link
        href={href}
        className="grid grid-cols-[minmax(0,1fr)_104px] items-start gap-x-4 gap-y-1 px-3 py-2.5 hover:bg-muted/50 md:grid-cols-[minmax(0,210px)_minmax(0,1fr)_auto]"
      >
        <span className="col-start-1 row-start-1 flex min-w-0 items-start gap-2">
          {lead}
          <span className="min-w-0">
            <span className="block truncate text-[13px] font-medium">{who}</span>
            {sub ? <span className="block truncate text-[12px] text-muted-foreground">{sub}</span> : null}
          </span>
        </span>
        <span className="col-span-2 col-start-1 row-start-2 min-w-0 md:col-span-1 md:col-start-2 md:row-start-1">
          <span className={cn("block text-[15px] leading-5", p === 3 ? "text-text-secondary" : "text-foreground")}>{action}</span>
          {why ? (
            <span className="mt-0.5 block truncate text-[12px] text-muted-foreground" title={readableWhy(why)}>
              {readableWhy(why)}
            </span>
          ) : null}
        </span>
        <span className="col-start-2 row-start-1 flex shrink-0 flex-col items-end gap-1 md:col-start-3">
          <StatusChip status={status} />
          <span className="text-[12px] font-medium text-brand">{open}</span>
        </span>
      </Link>
    </li>
  );
}

function ContactDeskRow({ it, domain }: { it: PlanItem; domain: string }) {
  return (
    <DeskRow
      p={it.priority}
      href={tabHref(domain, it.tab, it.contact_id)}
      who={
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="truncate">{it.name ?? it.contact_id}</span>
          <RoleBadge role={it.buying_role} short />
        </span>
      }
      sub={it.title}
      action={it.do}
      why={it.why}
      status={it.status}
    />
  );
}

/**
 * Every contact, banded Now / This week / Later. Now and This week are listed in full; Later is
 * folded behind its heading (it is usually most of the list) and opens in pages of 25.
 */
export function PlanBands({ plan, domain, className }: { plan: Plan; domain: string; className?: string }) {
  const all = Object.values(plan.contacts ?? {}).sort((a, b) => a.rank - b.rank);
  const band = (p: Priority) => all.filter((it) => it.priority === p);
  const [laterOpen, setLaterOpen] = useState(false);
  const [laterShown, setLaterShown] = useState(25);
  const later = band(3);

  if (all.length === 0) {
    return <p className={cn("px-1 text-[12px] text-muted-foreground", className)}>No contacts mapped yet. Run research to fill the plan.</p>;
  }

  return (
    <div className={cn("space-y-5", className)}>
      {([1, 2] as const).map((p) => {
        const rows = band(p);
        return (
          <div key={p} className="space-y-2">
            <BandHeading p={p} count={rows.length} />
            {rows.length ? (
              <ol className="divide-y overflow-hidden rounded-md border bg-card">
                {rows.map((it) => (
                  <ContactDeskRow key={it.contact_id} it={it} domain={domain} />
                ))}
              </ol>
            ) : (
              <p className="px-1 text-[12px] text-muted-foreground">{p === 1 ? "Nothing is due now." : "Nothing this week."}</p>
            )}
          </div>
        );
      })}
      <div className="space-y-2">
        <BandHeading p={3} count={later.length}>
          {later.length ? (
            <button
              type="button"
              onClick={() => setLaterOpen((v) => !v)}
              aria-expanded={laterOpen}
              className="ml-1 inline-flex items-center gap-0.5 text-[12px] text-muted-foreground hover:text-foreground"
            >
              <ChevronRight className={cn("size-3.5 transition-transform", laterOpen && "rotate-90")} />
              {laterOpen ? "Hide" : "Show"}
            </button>
          ) : null}
        </BandHeading>
        {laterOpen && later.length ? (
          <>
            <ol className="divide-y overflow-hidden rounded-md border bg-card">
              {later.slice(0, laterShown).map((it) => (
                <ContactDeskRow key={it.contact_id} it={it} domain={domain} />
              ))}
            </ol>
            {later.length > laterShown ? (
              <button
                type="button"
                onClick={() => setLaterShown((n) => n + 25)}
                className="h-7 rounded-md border px-2.5 text-[12px] text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                Show 25 more of {later.length - laterShown}
              </button>
            ) : null}
          </>
        ) : null}
      </div>
    </div>
  );
}

export function planOf(brief: Brief | null | undefined): Plan | null {
  return brief?.plan ?? null;
}
