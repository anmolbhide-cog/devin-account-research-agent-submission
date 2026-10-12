"use client";

import { Face as PersonFace } from "@/components/person-face";
import * as React from "react";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ArrowLeft, Building2, ExternalLink, GraduationCap, Link2, Mail, MapPin, MessageSquare, X } from "lucide-react";
import type { Brief, Contact, PersonRole } from "@/lib/api";
import { fmtDate, relTime, titleCase } from "@/lib/format";
import { Dialog as DrawerPrimitive } from "radix-ui";
import { ROLE_LABEL, RoleBadge, SignalClassBadge, Tag, TouchBadge, WarmPathBadge } from "@/components/badges";
import { ConfidenceChip } from "@/components/confidence-chip";
import { EvidenceRow } from "@/components/evidence-popover";
import { ScoreBar } from "@/components/score-bar";
import { CompanyLogo } from "@/components/company-logo";
import { KIND_EMOJI, ROLE_COLOR, actionOf, buildGraph, tieCounts, tieLabel, type TieLink } from "@/lib/buying-graph";
import { split } from "@/lib/relationship-map";
import { useOrgChart } from "@/components/orgchart/context";
import { RelationshipEvidence, edgesOf } from "@/components/orgchart/evidence";
import { cn } from "@/lib/utils";

/**
 * One person panel for the whole brief. Any name in any tab is a PersonLink; clicking it slides this sheet in with
 * the person's background (career history and schools from the profile, tier 2), their place in the buying center
 * (role, fit, inferred reporting line), what they post about, and everything in this brief that points at them.
 * Nothing here is model text: the history is raw profile data; reporting lines are labelled inferred.
 * Side sheet on desktop, bottom sheet at phone width. The buying-map graph opens it when a face is clicked.
 */

function usePhone(): boolean {
  const [phone, setPhone] = useState(false);
  useEffect(() => {
    const m = window.matchMedia("(max-width: 639px)");
    const on = () => setPhone(m.matches);
    on();
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return phone;
}

/** `clear`: no tint or blur behind the sheet, so the map's focus mode stays readable around it. */
type PersonCtx = { open: (id: string, opts?: { clear?: boolean }) => void };
const Ctx = createContext<PersonCtx | null>(null);

/* Side drawer on the radix Dialog primitive (main has no ui/sheet; same behaviour: right on desktop, bottom on phones). */
const Sheet = DrawerPrimitive.Root;
const SheetClose = DrawerPrimitive.Close;
function SheetContent({ className, children, side = "right", clear = false, ...props }: React.ComponentProps<typeof DrawerPrimitive.Content> & { side?: "right" | "bottom"; showCloseButton?: boolean; clear?: boolean }) {
  const { showCloseButton: _ignored, ...rest } = props as typeof props & { showCloseButton?: boolean };
  void _ignored;
  return (
    <DrawerPrimitive.Portal>
      <DrawerPrimitive.Overlay className={cn("fixed inset-0 z-50 data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0", clear ? "bg-transparent" : "bg-black/10 supports-backdrop-filter:backdrop-blur-xs")} />
      <DrawerPrimitive.Content
        data-side={side}
        className={cn(
          "fixed z-50 flex flex-col bg-popover text-sm text-popover-foreground shadow-lg transition duration-200 ease-in-out data-[side=bottom]:inset-x-0 data-[side=bottom]:bottom-0 data-[side=bottom]:border-t data-[side=right]:inset-y-0 data-[side=right]:right-0 data-[side=right]:h-full data-[side=right]:border-l data-open:animate-in data-open:fade-in-0 data-[side=bottom]:data-open:slide-in-from-bottom-10 data-[side=right]:data-open:slide-in-from-right-10 data-closed:animate-out data-closed:fade-out-0",
          className,
        )}
        {...rest}
      >
        {children}
      </DrawerPrimitive.Content>
    </DrawerPrimitive.Portal>
  );
}
function SheetHeader({ className, ...props }: React.ComponentProps<"div">) {
  return <div className={cn("flex flex-col gap-0.5 p-4", className)} {...props} />;
}
const SheetTitle = DrawerPrimitive.Title;
const SheetDescription = DrawerPrimitive.Description;

export function usePerson(): PersonCtx {
  const ctx = useContext(Ctx);
  return ctx ?? { open: () => {} };
}

export function PersonLink({ id, children, className, title, stop }: { id: string; children: ReactNode; className?: string; title?: string; stop?: boolean }) {
  const { open } = usePerson();
  return (
    <button
      type="button"
      title={title}
      onClick={(e) => {
        if (stop) e.stopPropagation();
        open(id);
      }}
      className={cn("inline cursor-pointer rounded-sm text-left underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring", className)}
    >
      {children}
    </button>
  );
}

export function PersonProvider({ brief, children }: { brief: Brief; children: ReactNode }) {
  const [stack, setStack] = useState<string[]>([]);
  const [clear, setClear] = useState(false);
  const open = useCallback((id: string, opts?: { clear?: boolean }) => {
    setClear(!!opts?.clear);
    setStack((s) => (s[s.length - 1] === id ? s : [...s, id]));
  }, []);
  const ctx = useMemo(() => ({ open }), [open]);
  /* ?person=<contact id> deep link (the plan page's person cards): open that sheet once the brief is here. */
  useEffect(() => {
    try {
      const id = new URLSearchParams(window.location.search).get("person");
      if (id && brief.contacts.some((c) => c.id === id)) open(id);
    } catch {
      /* no window */
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [brief.domain]);
  const current = stack[stack.length - 1] ?? null;
  const contact = current ? brief.contacts.find((c) => c.id === current) ?? null : null;
  const phone = usePhone();
  return (
    <Ctx.Provider value={ctx}>
      {children}
      <Sheet open={!!contact} onOpenChange={(o) => !o && setStack([])}>
        <SheetContent side={phone ? "bottom" : "right"} clear={clear} className="w-full gap-0 overflow-y-auto p-0 shadow-notion scrollbar-thin data-[side=bottom]:max-h-[88dvh] data-[side=bottom]:rounded-t-2xl data-[side=right]:w-full data-[side=right]:sm:max-w-[480px]" showCloseButton={false}>
          {contact ? <PersonPanel contact={contact} brief={brief} onBack={stack.length > 1 ? () => setStack((s) => s.slice(0, -1)) : undefined} /> : null}
        </SheetContent>
      </Sheet>
    </Ctx.Provider>
  );
}

// ---------------------------------------------------------------------------------------------------------------
// helpers
// ---------------------------------------------------------------------------------------------------------------
function fmtMonth(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 7);
  return d.toLocaleDateString("en-US", { year: "numeric", month: "short" });
}

function months(start: string | null, end: string | null): number | null {
  if (!start) return null;
  const a = new Date(start);
  const b = end ? new Date(end) : new Date();
  if (Number.isNaN(a.getTime()) || Number.isNaN(b.getTime())) return null;
  return Math.max(0, (b.getFullYear() - a.getFullYear()) * 12 + (b.getMonth() - a.getMonth()));
}

function fmtMonths(m: number | null): string {
  if (m === null) return "";
  const y = Math.floor(m / 12);
  const r = m % 12;
  if (y === 0) return `${Math.max(r, 1)} mo`;
  return r ? `${y} yr ${r} mo` : `${y} yr`;
}

function atAccount(r: PersonRole, brief: Brief): boolean {
  const cid = brief.account.crustdata_company_id;
  return (cid !== null && cid !== undefined && r.company_id === cid) || (!!r.domain && r.domain === brief.domain);
}

type RoleGroup = { company: string; url: string | null; roles: PersonRole[]; start: string | null; end: string | null; current: boolean };

function sameCompany(g: RoleGroup, r: PersonRole): boolean {
  const id = g.roles[0].company_id;
  return id ? id === r.company_id : g.company.toLowerCase() === r.company.toLowerCase();
}

/** Group a person's roles at one employer so a six-promotion career reads as one employer with steps. A role joins an
 *  earlier group at the same company when it is contiguous with it (ends within ~3 months of the group's start), even
 *  if a concurrent side role (advisor, lecturer) sorts between them; a return years later stays a separate stint. */
function groupRoles(roles: PersonRole[]): RoleGroup[] {
  const out: RoleGroup[] = [];
  const DAY = 864e5;
  for (const r of roles) {
    const last = out[out.length - 1];
    let g = last && sameCompany(last, r) ? last : undefined;
    if (!g && r.end) {
      const end = Date.parse(r.end);
      g = out.find((x) => sameCompany(x, r) && x.start && Math.abs(Date.parse(x.start) - end) <= 92 * DAY);
    }
    if (g) {
      g.roles.push(r);
      if (r.start && (!g.start || r.start < g.start)) g.start = r.start;
      if (r.current) g.current = true;
      if (!g.current && r.end && (!g.end || r.end > g.end)) g.end = r.end;
    } else {
      out.push({ company: r.company, url: r.company_url, roles: [r], start: r.start, end: r.current ? null : r.end, current: r.current });
    }
  }
  return out;
}

// ---------------------------------------------------------------------------------------------------------------
// panel: laid out like the GTM OS lead drawer (sticky identity header with face and contact chips, small
// section labels, a company card, a dotted timeline), in this app's tokens.
// ---------------------------------------------------------------------------------------------------------------
const LABEL = "text-[12px] font-medium text-muted-foreground";
const CHIP = "inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[12px] text-text-secondary transition-colors hover:border-brand hover:text-brand";

/** The shared face (local /faces file, then photo URL, then initials on the buying-role colour). */
function Face({ src, srcs, name, size = 44, color }: { src: string | null; srcs?: (string | null | undefined)[]; name: string; size?: number; color?: string }) {
  return <PersonFace name={name} src={src} srcs={srcs} size={size} fill={color ?? "var(--brand)"} className="ring-0" />;
}

function CompanyMark({ name, here, domain }: { name: string; here?: boolean; domain?: string | null }) {
  if (domain) return <CompanyLogo domain={domain} name={name} size="sm" className={cn("size-5 rounded-[5px]", here && "border-brand/40")} />;
  return (
    <span className={cn("inline-flex size-5 flex-none items-center justify-center rounded-[5px] border text-[10px] font-semibold", here ? "border-brand/40 bg-brand-soft text-brand" : "bg-background text-muted-foreground")} aria-hidden>
      {name.replace(/[^A-Za-z0-9]/g, "").slice(0, 1).toUpperCase() || "?"}
    </span>
  );
}

function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section>
      <div className="flex items-baseline justify-between gap-2">
        <div className={LABEL}>{title}</div>
        {hint ? <span className="text-[11px] text-muted-foreground">{hint}</span> : null}
      </div>
      <div className="mt-2">{children}</div>
    </section>
  );
}

function Stat({ label, children, title }: { label: string; children: ReactNode; title?: string }) {
  return (
    <div className="min-w-0" title={title}>
      <div className={LABEL}>{label}</div>
      <div className="mt-1 flex h-6 items-center text-[13px] font-medium">{children}</div>
    </div>
  );
}

/** The posts behind this person's ties when the org chart has not been loaded: from the brief's relationship rows. */
function TieEvidenceFallback({ ties, graph, self }: { ties: TieLink[]; graph: ReturnType<typeof buildGraph>; self: string }) {
  const { open } = usePerson();
  const shown = ties.filter((t) => t.engaged).slice(0, 6);
  if (!shown.length) return <p className="text-muted-foreground">No likes, comments or replies with anyone on the map in the last year.</p>;
  return (
    <ul className="space-y-2">
      {shown.map((t) => {
        const { a, b, ab, ba } = split(t, graph);
        const o = a.id === self ? b : a;
        const rows = [...ab, ...ba].sort((x, y) => (y.at ?? "").localeCompare(x.at ?? "")).slice(0, 6);
        return (
          <li key={t.id} className="rounded-lg border px-2.5 py-2">
            <div className="mb-1.5 flex items-center gap-2">
              <Face src={o.photo} name={o.name} size={22} color={ROLE_COLOR[o.role]} />
              {o.contact ? <PersonLink id={o.id} className="min-w-0 truncate font-medium text-brand">{o.name}</PersonLink> : <span className="min-w-0 truncate font-medium">{o.name}</span>}
              <span className="ml-auto flex-none text-[11px]">{tieLabel(t)}</span>
            </div>
            <ol className="space-y-1.5">
              {rows.map((e, i) => (
                <li key={i} className="text-[12px] leading-4">
                  <span className="mr-1">{KIND_EMOJI[e.kind]}</span>
                  <span className="font-medium">{e.src_name.split(" ")[0]}</span> <span className="text-muted-foreground">{actionOf(e)}</span> <span className="font-medium">{e.dst_name.split(" ")[0]}</span>
                  {e.at ? <span className="num text-muted-foreground"> · {fmtDate(e.at)}</span> : null}
                  {e.post_url ? <a href={e.post_url} target="_blank" rel="noreferrer" className="ml-1 text-brand hover:underline" onClick={(ev) => ev.stopPropagation()}>open <ExternalLink className="inline size-3" /></a> : null}
                  {e.text ? <span className="line-clamp-2 text-muted-foreground">{e.text}</span> : null}
                </li>
              ))}
            </ol>
            <button type="button" onClick={() => open(o.id)} className="sr-only">Open {o.name}</button>
          </li>
        );
      })}
    </ul>
  );
}

function PersonPanel({ contact: c, brief, onBack }: { contact: Contact; brief: Brief; onBack?: () => void }) {
  const [allRoles, setAllRoles] = useState(false);
  const { open: openPerson } = usePerson();
  const byId = useMemo(() => new Map(brief.contacts.map((x) => [x.id, x])), [brief.contacts]);
  const bg = c.background ?? { roles: [], schools: [], years_at_company: null, photo_url: null, retrieved_at: null };
  // the org chart (when loaded) carries the freshest inferred line; the brief's own fields are the fallback
  const { chart } = useOrgChart();
  const chartNode = useMemo(() => chart?.nodes.find((n) => n.id === c.id) ?? null, [chart, c.id]);
  const chartById = useMemo(() => new Map((chart?.nodes ?? []).map((n) => [n.id, n])), [chart]);
  const line = chartNode?.manager_id && chartById.has(chartNode.manager_id)
    ? { id: chartNode.manager_id, name: chartById.get(chartNode.manager_id)!.name, title: chartById.get(chartNode.manager_id)!.title, confidence: chartNode.manager_confidence, rationale: chartNode.manager_rationale }
    : c.manager_id && byId.has(c.manager_id)
      ? { id: c.manager_id, name: byId.get(c.manager_id)!.name, title: byId.get(c.manager_id)!.title, confidence: c.manager_confidence, rationale: c.manager_rationale }
      : null;
  const manager = line;
  const reports = useMemo(() => {
    if (chartNode) return chartNode.reports.map((r) => chartById.get(r)).filter((x): x is NonNullable<typeof x> => !!x).map((r) => ({ id: r.id, name: r.name, title: r.title }));
    return brief.contacts.filter((x) => x.manager_id === c.id).sort((a, b) => b.rank_score - a.rank_score).map((r) => ({ id: r.id, name: r.name, title: r.title }));
  }, [brief.contacts, c.id, chartNode, chartById]);
  const chartEdges = chart ? edgesOf(chart, c.id).length : 0;
  const signals = brief.signals.filter((s) => s.contact_id === c.id);
  const paths = brief.warm_paths.filter((w) => w.target_contact_id === c.id).sort((a, b) => b.score - a.score);
  const touches = brief.touches.filter((t) => t.contact_id === c.id);
  const drafts = brief.drafts.filter((d) => d.contact_id === c.id);
  const posts = c.evidence.filter((e) => e.source.includes("social_post") && e.url).slice(0, 5);
  const profileEvidence = c.evidence.filter((e) => !e.source.includes("social_post"));

  const accountName = brief.account.name ?? brief.domain;
  const groups = useMemo(() => groupRoles(bg.roles), [bg.roles]);
  const shownGroups = allRoles ? groups : groups.slice(0, 6);
  const hereRoles = bg.roles.filter((r) => atAccount(r, brief));
  const accountMonths = hereRoles.reduce((s, r) => s + (months(r.start, r.current ? null : r.end) ?? 0), 0);
  const priorEmployers = [...new Set(bg.roles.filter((r) => !atAccount(r, brief)).map((r) => r.company))];
  const firstStart = bg.roles.map((r) => r.start).filter(Boolean).sort()[0] ?? null;
  const careerMonths = firstStart ? months(firstStart, null) : null;
  const firstHere = hereRoles.map((r) => r.start).filter(Boolean).sort()[0] ?? c.start_date ?? null;
  const tenure = accountMonths ? fmtMonths(accountMonths) : c.start_date ? fmtMonths(months(c.start_date, null)) : null;
  const graph = useMemo(() => buildGraph(brief.contacts, brief.relationships ?? [], accountName), [brief.contacts, brief.relationships, accountName]);
  const ties = useMemo(() => graph.ties.filter((t) => t.a === c.id || t.b === c.id), [graph, c.id]);
  const strongTies = ties.filter((t) => t.strong).length;
  const twoWay = ties.filter((t) => t.reciprocal).length;
  const why = [
    `${ROLE_LABEL[c.buying_role] ?? titleCase(c.buying_role)} by the persona model (fit ${c.persona_fit.toFixed(2)}${c.persona_fit >= 0.6 ? ", ICP" : ""})`,
    c.is_anchor ? "an anchor of the buying map" : manager ? `in ${manager.name}'s team (inferred)` : null,
    reports.length ? `${reports.length} inferred report${reports.length === 1 ? "" : "s"}` : null,
    signals.length ? `${signals.length} signal${signals.length === 1 ? "" : "s"} point at them` : null,
    ties.length ? `${ties.length} tie${ties.length === 1 ? "" : "s"} on the map (${strongTies} strong, ${twoWay} two-way)` : null,
  ].filter(Boolean);

  return (
    <div className="flex min-h-full flex-col text-[13px]">
      {/* identity */}
      <SheetHeader className="sticky top-0 z-10 flex-row items-start gap-3 space-y-0 border-b bg-background/95 px-5 py-4 backdrop-blur">
        <Face src={c.photo_url ?? null} srcs={[bg.photo_url]} name={c.name} color={ROLE_COLOR[c.buying_role]} />
        <div className="min-w-0 flex-1">
          {onBack ? (
            <button type="button" onClick={onBack} className="mb-1 inline-flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground">
              <ArrowLeft className="size-3" /> back
            </button>
          ) : null}
          <SheetTitle className="truncate text-[15px] font-semibold tracking-tight">{c.name}</SheetTitle>
          <SheetDescription className="truncate text-[13px] text-muted-foreground">{[c.title, accountName].filter(Boolean).join(" · ") || "—"}</SheetDescription>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {c.linkedin_url ? (
              <a href={c.linkedin_url} target="_blank" rel="noreferrer" className={CHIP}>
                <Link2 className="size-3" />LinkedIn
              </a>
            ) : null}
            {c.email ? (
              <a href={`mailto:${c.email}`} className={CHIP}>
                <Mail className="size-3" />{c.email}
              </a>
            ) : null}
            {c.location ? (
              <span className="inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[12px] text-muted-foreground">
                <MapPin className="size-3" />{c.location}
              </span>
            ) : null}
          </div>
        </div>
        <SheetClose className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="Close">
          <X className="size-4" />
        </SheetClose>
      </SheetHeader>

      <div className="space-y-5 px-5 py-4">
        {c.headline && c.headline !== c.title ? <p className="leading-relaxed text-text-secondary">{c.headline}</p> : null}

        {/* place in the buying center */}
        <section className="grid grid-cols-3 gap-3">
          <Stat label="Role">
            <RoleBadge role={c.buying_role} />
          </Stat>
          <Stat label="Persona fit">
            <ScoreBar value={c.persona_fit} width={48} />
          </Stat>
          <Stat label="Rank">
            <span className="num">{c.rank_score.toFixed(2)}</span>
          </Stat>
          <div className="col-span-3 flex flex-wrap items-center gap-1.5">
            {c.is_anchor ? <Tag>anchor</Tag> : null}
            {c.seniority ? <Tag>{c.seniority}</Tag> : null}
            {c.department ? <Tag title={c.sub_department ?? undefined}>{c.sub_department ?? c.department}</Tag> : null}
            <span className="ml-auto">
              <ConfidenceChip confidence={c.confidence} evidence={c.evidence} />
            </span>
          </div>
        </section>

        <Section title="Why they matter in this deal">
          <p className="leading-5 text-text-secondary">{why.join("; ")}.</p>
        </Section>

        {/* company card */}
        <section className="rounded-xl border p-3">
          <div className="flex items-center gap-2 font-medium">
            <Building2 className="size-4 text-brand" />
            {accountName}
            <span className="text-[12px] font-normal text-muted-foreground">{brief.domain}</span>
          </div>
          <div className="mt-1 text-[12px] text-muted-foreground">
            {[
              tenure ? `${tenure} here` : null,
              firstHere ? `since ${fmtMonth(firstHere)}` : null,
              hereRoles.length > 1 ? `${hereRoles.length} roles` : null,
            ]
              .filter(Boolean)
              .join(" · ") || "Tenure unknown"}
          </div>
        </section>

        {/* career */}
        <Section
          title="Career"
          hint={careerMonths ? `${fmtMonths(careerMonths)}${priorEmployers.length ? ` · ${priorEmployers.length} prior employer${priorEmployers.length === 1 ? "" : "s"}` : ""}` : undefined}
        >
          {groups.length === 0 ? (
            <p className="text-muted-foreground">
              No career history yet. Run <code className="rounded bg-muted px-1 text-[11px]">ara contacts-background {brief.domain}</code> (0.03 credits per contact) to fetch it.
            </p>
          ) : (
            <ol className="space-y-3 border-l pl-3">
              {shownGroups.map((g, i) => {
                const here = g.roles.some((r) => atAccount(r, brief));
                const span = months(g.start, g.current ? null : g.end);
                return (
                  <li key={`${g.company}-${i}`} className="relative">
                    <span className={cn("absolute -left-3 top-1.5 size-2.5 -translate-x-[calc(50%+0.5px)] rounded-full border-2 border-background", here ? "bg-brand" : g.current ? "bg-foreground" : "bg-border-strong")} />
                    <div className="flex items-center gap-2">
                      <CompanyMark name={g.company} here={here} domain={g.roles.find((r) => r.domain)?.domain ?? (here ? brief.domain : null)} />
                      {g.url ? (
                        <a href={g.url} target="_blank" rel="noreferrer" className={cn("min-w-0 truncate font-medium hover:underline", here && "text-brand")}>
                          {g.company}
                        </a>
                      ) : (
                        <span className={cn("min-w-0 truncate font-medium", here && "text-brand")}>{g.company}</span>
                      )}
                      <span className="num ml-auto flex-none text-[11px] text-muted-foreground">
                        {fmtMonth(g.start) || "?"} – {g.current ? "now" : fmtMonth(g.end) || "?"}
                        {span !== null ? ` · ${fmtMonths(span)}` : ""}
                      </span>
                    </div>
                    <ul className="mt-0.5 space-y-0.5 pl-7">
                      {g.roles.map((r, j) => (
                        <li key={j} className="flex items-baseline justify-between gap-3 leading-5">
                          <span className={cn("min-w-0", r.current ? "text-foreground" : "text-text-secondary")}>{r.title ?? "—"}</span>
                          {g.roles.length > 1 ? <span className="num flex-none text-[11px] text-muted-foreground">{fmtMonth(r.start)}</span> : null}
                        </li>
                      ))}
                    </ul>
                  </li>
                );
              })}
            </ol>
          )}
          {groups.length > 6 ? (
            <button type="button" onClick={() => setAllRoles((v) => !v)} className="mt-2 text-[12px] font-medium text-brand hover:underline">
              {allRoles ? "Show fewer" : `Show all ${groups.length} employers`}
            </button>
          ) : null}
        </Section>

        {bg.schools.length ? (
          <Section title="Education">
            <ul className="space-y-2">
              {bg.schools.map((s, i) => (
                <li key={i} className="flex items-start gap-2">
                  <span className="inline-flex size-5 flex-none items-center justify-center rounded-[5px] border text-muted-foreground" aria-hidden>
                    <GraduationCap className="size-3" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="font-medium">{s.school}</span>
                      {s.start_year || s.end_year ? (
                        <span className="num flex-none text-[11px] text-muted-foreground">
                          {s.start_year ?? ""}{s.start_year && s.end_year ? "–" : ""}{s.end_year ?? ""}
                        </span>
                      ) : null}
                    </div>
                    {s.degree ? <div className="text-[12px] text-text-secondary">{s.degree}</div> : null}
                  </div>
                </li>
              ))}
            </ul>
          </Section>
        ) : null}

        <Section title="Reporting line" hint="inferred from titles">
          <dl className="grid grid-cols-[88px_1fr] gap-x-2.5 gap-y-1.5 text-[12px]">
            <dt className="text-muted-foreground">Reports to</dt>
            <dd className="min-w-0">
              {manager ? (
                <span className="flex flex-wrap items-baseline gap-x-2">
                  {byId.has(manager.id) ? <PersonLink id={manager.id} className="font-medium text-brand">{manager.name}</PersonLink> : <span className="font-medium">{manager.name}</span>}
                  <span className="text-muted-foreground">{manager.title}</span>
                  <span className="num rounded border border-dashed px-1 text-[10.5px] text-muted-foreground" title={manager.rationale || undefined}>
                    inferred {Math.round(manager.confidence * 100)}%
                  </span>
                </span>
              ) : (
                <span className="text-muted-foreground">{c.is_anchor ? "Anchor; no inferred manager among the mapped contacts." : "Not inferred."}</span>
              )}
            </dd>
            {manager?.rationale ? (
              <>
                <dt className="text-muted-foreground">Why</dt>
                <dd className="leading-5 text-text-secondary">{manager.rationale}</dd>
              </>
            ) : null}
            <dt className="text-muted-foreground">Reports</dt>
            <dd className="min-w-0">
              {reports.length ? (
                <ul className="space-y-0.5">
                  {reports.map((r) => (
                    <li key={r.id} className="flex min-w-0 items-baseline gap-x-2">
                      {byId.has(r.id) ? <PersonLink id={r.id} className="flex-none font-medium text-brand">{r.name}</PersonLink> : <span className="flex-none font-medium">{r.name}</span>}
                      <span className="truncate text-muted-foreground">{r.title}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <span className="text-muted-foreground">None inferred.</span>
              )}
            </dd>
          </dl>
        </Section>

        <Section title="Relationship evidence" hint={chartEdges ? `${chartEdges} on the org chart · both directions` : undefined}>
          <p className="mb-2 text-[11.5px] leading-4 text-muted-foreground">The actual posts, comments and reactions between {c.name.split(" ")[0]} and the people they are linked to, with dates and links, so you can see how close they are.</p>
          {chart && chartEdges ? (
            <RelationshipEvidence chart={chart} id={c.id} onPerson={(id) => (byId.has(id) ? openPerson(id) : undefined)} />
          ) : (
            <TieEvidenceFallback ties={ties} graph={graph} self={c.id} />
          )}
        </Section>

        <Section title="Ties on the map" hint={ties.length ? `${ties.length} · strongest first` : undefined}>
          {ties.length ? (
            <ul className="space-y-1.5">
              {ties.slice(0, 12).map((t) => {
                const o = graph.byId.get(t.a === c.id ? t.b : t.a)!;
                return (
                  <li key={t.id} className="rounded-lg border px-2.5 py-1.5">
                    <div className="flex items-center gap-2">
                      <Face src={o.photo} name={o.name} size={22} color={ROLE_COLOR[o.role]} />
                      {o.contact ? <PersonLink id={o.id} className="min-w-0 truncate font-medium text-brand">{o.name}</PersonLink> : <span className="min-w-0 truncate font-medium">{o.name}</span>}
                      <span className="ml-auto flex-none text-[11px]">{tieLabel(t)}</span>
                    </div>
                    <div className="mt-0.5 text-[11.5px] leading-4 text-muted-foreground">
                      {tieCounts(t).join(" · ")}
                      {t.strength ? <span className="num"> · strength {t.strength.toFixed(2)}</span> : null}
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="text-muted-foreground">No reactions, comments or shared history with anyone on the map yet. {KIND_EMOJI.reports} Reporting lines are under Reporting line.</p>
          )}
        </Section>

        <Section title="What they post about" hint={c.last_post_at ? `last post ${relTime(c.last_post_at)}` : undefined}>
          {c.posting_themes.length || posts.length ? (
            <div className="space-y-2">
              {c.posting_themes.length ? (
                <div className="flex flex-wrap gap-1">
                  {c.posting_themes.map((t) => (
                    <Tag key={t}>{t}</Tag>
                  ))}
                </div>
              ) : null}
              {c.engagement_summary ? (
                <div className="rounded-xl bg-brand-soft/60 p-3 text-[12.5px] leading-relaxed">
                  <div className="mb-1 flex items-center gap-1.5 text-[12px] font-medium text-brand">
                    <MessageSquare className="size-3" />
                    Engagement
                  </div>
                  {c.engagement_summary}
                </div>
              ) : null}
              {posts.length ? (
                <ol className="space-y-2 border-l pl-3">
                  {posts.map((p, i) => (
                    <li key={i} className="relative">
                      <span className="absolute -left-3 top-1.5 size-2.5 -translate-x-[calc(50%+0.5px)] rounded-full border-2 border-background bg-brand" />
                      <p className="line-clamp-3 leading-5 text-text-secondary">{p.quote}</p>
                      <div className="num mt-0.5 flex items-center gap-2 text-[11px] text-muted-foreground">
                        {p.observed_at ? <span>{fmtDate(p.observed_at)}</span> : null}
                        <a href={p.url!} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-brand hover:underline">
                          open post <ExternalLink className="size-3" />
                        </a>
                      </div>
                    </li>
                  ))}
                </ol>
              ) : null}
            </div>
          ) : (
            <p className="text-muted-foreground">{c.is_anchor ? "No recent posts found." : "Posts are pulled for anchors only."}</p>
          )}
        </Section>

        <Section title="In this brief">
          <dl className="grid grid-cols-[88px_1fr] gap-x-2.5 gap-y-2 text-[12px]">
            <dt className="text-muted-foreground">Touch</dt>
            <dd className="flex min-w-0 flex-wrap items-center gap-1.5">
              {touches.length ? (
                touches.map((t, i) => (
                  <span key={i} className="inline-flex items-center gap-1.5">
                    <TouchBadge status={t.status} />
                    <span className="text-muted-foreground">{t.source} · {titleCase(t.kind)}</span>
                  </span>
                ))
              ) : (
                <span className="text-muted-foreground">No record; clear to contact.</span>
              )}
            </dd>
            <dt className="text-muted-foreground">Signals</dt>
            <dd className="min-w-0">
              {signals.length ? (
                <ul className="space-y-1">
                  {signals.map((s) => (
                    <li key={s.id} className="flex items-start gap-1.5">
                      <SignalClassBadge cls={s.cls} />
                      <a href={s.url} target="_blank" rel="noreferrer" className="leading-5 hover:underline">
                        {s.claim}
                      </a>
                    </li>
                  ))}
                </ul>
              ) : (
                <span className="text-muted-foreground">None attributed to them.</span>
              )}
            </dd>
            <dt className="text-muted-foreground">Warm paths</dt>
            <dd className="min-w-0">
              {paths.length ? (
                <ul className="space-y-1">
                  {paths.map((w) => (
                    <li key={w.id} className="space-y-0.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <WarmPathBadge type={w.type} />
                        {w.reciprocity ? <span className="text-[11px]" title="two-way tie">🤝 two-way</span> : null}
                        <span className="min-w-0">via {w.via}</span>
                        <ScoreBar value={w.score} width={40} />
                      </div>
                      <p className="line-clamp-2 leading-4 text-muted-foreground">{w.route}</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <span className="text-muted-foreground">None; cold is fine, the drafts say so.</span>
              )}
            </dd>
            <dt className="text-muted-foreground">Drafts</dt>
            <dd className="text-muted-foreground">{drafts.length ? `${drafts.length} draft${drafts.length === 1 ? "" : "s"} in Messages` : "None yet."}</dd>
          </dl>
        </Section>

        <Section title="Sources" hint={bg.retrieved_at ? `profile read ${relTime(bg.retrieved_at)}` : undefined}>
          <ul className="divide-y rounded-xl border text-[12px]">
            {profileEvidence.length ? profileEvidence.map((ev, i) => <EvidenceRow key={i} ev={ev} />) : <li className="px-3 py-2 text-muted-foreground">No evidence attached.</li>}
          </ul>
          <p className="mt-2 text-[11px] leading-4 text-muted-foreground">
            Career and education are the person&apos;s own profile fields (tier 2, structured third party). Buying role and fit are computed from the persona model; the reporting line is inferred.
          </p>
        </Section>
      </div>
    </div>
  );
}
