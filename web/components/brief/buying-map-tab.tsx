"use client";

import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import { ChevronRight, Copy, ExternalLink } from "lucide-react";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/data-table/data-table";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import type { Brief, Contact, PlanItem, WarmPath } from "@/lib/api";
import { fmtDate, fmtNum, relTime } from "@/lib/format";
import { ConfidenceChip } from "@/components/confidence-chip";
import { RoleBadge, ROLE_LABEL } from "@/components/badges";
import { EmptyState } from "@/components/empty-state";
import { Guidance, Section } from "@/components/page-header";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { WarmRoutes } from "./warm-paths-tab";
import { Face, MutualChip, SimilarityChip } from "./warm-chips";
import { AlreadyInConversation, touchSummary } from "./touch-map-tab";
import { BuyingGraph } from "./buying-graph";
import { PriorityBadge } from "@/components/plan";
import { cn } from "@/lib/utils";
import { writeClipboard } from "@/components/focus/bits";
import { PersonLink, usePerson } from "./person-sheet";
import { OrgChart } from "@/components/orgchart/org-chart";
import { useOrgChart } from "@/components/orgchart/context";
import { ErrorBanner, Loading } from "@/components/empty-state";

type Node = { contact: Contact; children: Node[] };

/** Each contact's plan line (priority + action), keyed by contact id. */
const PlanItems = createContext<Record<string, PlanItem>>({});

function buildTree(contacts: Contact[]): { roots: Node[]; orphans: Contact[] } {
  const byId = new Map(contacts.map((c) => [c.id, c]));
  const kids = new Map<string, Contact[]>();
  const placed = new Set<string>();
  for (const c of contacts) {
    if (c.manager_id && byId.has(c.manager_id) && c.manager_id !== c.id) {
      kids.set(c.manager_id, [...(kids.get(c.manager_id) ?? []), c]);
      placed.add(c.id);
    }
  }
  const byRank = (a: Contact, b: Contact) => b.rank_score - a.rank_score;
  const seen = new Set<string>();
  const toNode = (c: Contact): Node => {
    seen.add(c.id);
    const children = (kids.get(c.id) ?? []).filter((k) => !seen.has(k.id)).sort(byRank).map(toNode);
    return { contact: c, children };
  };
  const roots = contacts.filter((c) => c.is_anchor && !placed.has(c.id)).sort(byRank).map(toNode);
  // Anchors that report to another anchor stay nested; anchors reporting to a non-anchor become roots too.
  for (const c of contacts.filter((x) => x.is_anchor && placed.has(x.id) && !seen.has(x.id)).sort(byRank)) roots.push(toNode(c));
  const orphans = contacts.filter((c) => !seen.has(c.id) && !placed.has(c.id)).sort(byRank);
  return { roots, orphans };
}

function countDesc(n: Node): number {
  return n.children.reduce((s, k) => s + 1 + countDesc(k), 0);
}

type PersonRoutes = Map<string, { mutual?: WarmPath; similar?: WarmPath }>;

/** Per person: the best likely-mutual route and the best shared-background route, for the chips on their row. */
function personRoutes(paths: WarmPath[]): PersonRoutes {
  const out: PersonRoutes = new Map();
  for (const w of paths) {
    if (!w.target_contact_id || (w.type !== "mutual_connection" && w.type !== "profile_similarity")) continue;
    const cur = out.get(w.target_contact_id) ?? {};
    const key = w.type === "mutual_connection" ? "mutual" : "similar";
    if (!cur[key] || w.score > cur[key]!.score) cur[key] = w;
    out.set(w.target_contact_id, cur);
  }
  return out;
}

function ContactRow({ c, byId, open, onToggle, descendants, routes }: { c: Contact; byId: Map<string, Contact>; open: boolean; onToggle?: () => void; descendants: number; routes?: PersonRoutes }) {
  const r = routes?.get(c.id);
  const manager = c.manager_id ? byId.get(c.manager_id) : null;
  const item = useContext(PlanItems)[c.id];
  return (
    <div
      className="org-row relative flex h-8 min-w-0 items-center gap-2 rounded-md pr-2 hover:bg-hover"
      title={manager ? `Probably reports to ${manager.name} (Cog's best guess from titles, ${c.manager_confidence.toFixed(2)})` : undefined}
    >
      {onToggle ? (
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          aria-label={`${open ? "Collapse" : "Expand"} ${c.name}, ${descendants} report${descendants === 1 ? "" : "s"}`}
          className="flex size-5 shrink-0 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          <ChevronRight className={cn("size-3.5 transition-transform", open && "rotate-90")} />
        </button>
      ) : (
        <span className="size-5 shrink-0" />
      )}
      {item ? <PriorityBadge p={item.priority} className="shrink-0" /> : null}
      <Face name={c.name} src={c.photo_url} size={22} />
      <PersonLink id={c.id} className={cn("max-w-[180px] shrink-0 truncate text-left text-[13px] hover:underline", c.is_anchor ? "font-semibold" : "font-medium")} title={`Open ${c.name}`}>
        {c.name}
      </PersonLink>
      {c.linkedin_url ? (
        <a href={c.linkedin_url} target="_blank" rel="noreferrer" className="shrink-0 text-muted-foreground hover:text-foreground" aria-label={`${c.name} on LinkedIn`}>
          <ExternalLink className="size-3" />
        </a>
      ) : null}
      <span className="hidden min-w-0 flex-1 truncate text-[12px] text-muted-foreground sm:inline" title={item ? `${item.do}. ${c.title ?? ""}` : c.title ?? undefined}>
        {item && item.priority < 3 ? <span className="text-foreground">{item.do}</span> : c.title}
      </span>
      {r ? (
        <span className="hidden min-w-0 max-w-[340px] shrink items-center gap-1 overflow-hidden md:flex">
          {r.mutual ? <MutualChip path={r.mutual} compact /> : null}
          {r.similar ? <SimilarityChip path={r.similar} /> : null}
        </span>
      ) : null}
      <span className="ml-auto flex shrink-0 items-center gap-2">
        {onToggle && !open && descendants ? <span className="num text-[12px] text-ink-3">+{descendants}</span> : null}
        <RoleBadge role={c.buying_role} short />
        {c.start_date ? (
          <span className="num hidden w-[104px] whitespace-nowrap text-right text-[12px] text-muted-foreground lg:inline" title={`in role since ${fmtDate(c.start_date)}`}>
            since {fmtDate(c.start_date).replace(/ \d+,/, "")}
          </span>
        ) : (
          <span className="hidden w-[104px] lg:inline" />
        )}
        <ConfidenceChip
          confidence={c.confidence}
          evidence={c.evidence}
          extra={[
            { label: "persona fit", value: c.persona_fit.toFixed(2) },
            { label: "seniority", value: c.seniority },
            { label: "department", value: [c.department, c.sub_department].filter(Boolean).join(" / ") },
            { label: "location", value: c.location },
            { label: "themes", value: c.posting_themes?.length ? c.posting_themes.join(", ") : null },
            { label: "last post", value: c.last_post_at ? relTime(c.last_post_at) : null },
            { label: "engagement", value: c.engagement_summary },
          ]}
        />
      </span>
    </div>
  );
}

function Branch({ nodes, byId, open, toggle, inferred, routes }: { nodes: Node[]; byId: Map<string, Contact>; open: Set<string>; toggle: (id: string) => void; inferred: boolean; routes?: PersonRoutes }) {
  return (
    <ul className="org-children">
      {nodes.map((n) => {
        const isOpen = open.has(n.contact.id);
        const d = countDesc(n);
        return (
          <li key={n.contact.id} className="org-node" data-inferred={inferred}>
            <ContactRow c={n.contact} byId={byId} open={isOpen} descendants={d} routes={routes} onToggle={n.children.length ? () => toggle(n.contact.id) : undefined} />
            {n.children.length && isOpen ? <Branch nodes={n.children} byId={byId} open={open} toggle={toggle} inferred routes={routes} /> : null}
          </li>
        );
      })}
    </ul>
  );
}

function Panel({ title, summary, children, defaultOpen = false }: { title: string; summary: ReactNode; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <Collapsible variant="card" open={open} onOpenChange={setOpen} className="border-line">
      <CollapsibleTrigger className="px-4 py-3">
        <span className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
          <span className="text-[14px] font-semibold tracking-tight">{title}</span>
          <span className="text-[13px] font-normal text-muted-foreground">{summary}</span>
        </span>
      </CollapsibleTrigger>
      <CollapsibleContent>{open ? children : null}</CollapsibleContent>
    </Collapsible>
  );
}

type PersonRow = Contact & { roleLabel: string; managerName: string | null; plan: PlanItem | null };

const ROLE_ORDER = ["economic_buyer", "champion", "technical_evaluator", "blocker", "adjacent", "wider_net", "unknown"] as const;

function copy(text: string) {
  void writeClipboard(text);
}

/** The same people as the tree, flat: sortable, filterable, selectable. */
function PeopleTable({ contacts, byId }: { contacts: Contact[]; byId: Map<string, Contact> }) {
  const planItems = useContext(PlanItems);
  const hasPlan = Object.keys(planItems).length > 0;
  const rows = useMemo<PersonRow[]>(
    () => contacts.map((c) => ({ ...c, roleLabel: ROLE_LABEL[c.buying_role] ?? "Role unclear", managerName: c.manager_id ? (byId.get(c.manager_id)?.name ?? null) : null, plan: planItems[c.id] ?? null })),
    [contacts, byId, planItems],
  );
  const columns = useMemo<ColumnDef<PersonRow>[]>(
    () => [
      {
        id: "priority",
        header: "P",
        accessorFn: (r) => r.plan?.rank ?? 99_999,
        size: 56,
        cell: ({ row: { original: c } }) => (c.plan ? <PriorityBadge p={c.plan.priority} /> : null),
      },
      {
        id: "name",
        header: "Person",
        accessorFn: (r) => r.name,
        enableHiding: false,
        size: 220,
        cell: ({ row: { original: c } }) => (
          <span className="flex min-w-0 items-center gap-1.5">
            <Face name={c.name} src={c.photo_url} size={22} className="mr-0.5" />
            <PersonLink id={c.id} className={cn("truncate", c.is_anchor ? "font-semibold" : "font-medium")} title={`Open ${c.name}`}>{c.name}</PersonLink>
            {c.linkedin_url ? (
              <a href={c.linkedin_url} target="_blank" rel="noreferrer" className="shrink-0 text-muted-foreground hover:text-foreground" aria-label={`${c.name} on LinkedIn`}>
                <ExternalLink className="size-3" />
              </a>
            ) : null}
          </span>
        ),
      },
      { id: "title", header: "Title", accessorFn: (r) => r.title ?? "", meta: { grow: true }, cell: ({ row }) => <span className="block truncate text-muted-foreground" title={row.original.title ?? undefined}>{row.original.title}</span> },
      { id: "do", header: "Do", accessorFn: (r) => r.plan?.do ?? "", size: 260, cell: ({ row: { original: c } }) => <span className="block truncate" title={c.plan?.why}>{c.plan?.do}</span> },
      {
        id: "role",
        header: "Role",
        accessorFn: (r) => r.roleLabel,
        sortingFn: (a, b) => ROLE_ORDER.indexOf(a.original.buying_role) - ROLE_ORDER.indexOf(b.original.buying_role),
        size: 150,
        cell: ({ row }) => <RoleBadge role={row.original.buying_role} />,
      },
      { id: "manager", header: "Probably reports to", accessorFn: (r) => r.managerName ?? "", size: 180, cell: ({ row }) => <span className="block truncate text-muted-foreground">{row.original.managerName ?? ""}</span> },
      { id: "since", header: "In role since", accessorFn: (r) => r.start_date ?? "", size: 130, cell: ({ row }) => <span className="num whitespace-nowrap text-muted-foreground">{row.original.start_date ? fmtDate(row.original.start_date) : ""}</span> },
      {
        id: "confidence",
        header: "Confidence",
        accessorFn: (r) => r.confidence,
        size: 120,
        cell: ({ row: { original: c } }) => <ConfidenceChip confidence={c.confidence} evidence={c.evidence} />,
      },
    ],
    [],
  );
  return (
    <DataTable<PersonRow>
      data={rows}
      columns={columns}
      getRowId={(r) => r.id}
      label="Who to talk to"
      searchPlaceholder="Filter by name or title..."
      searchText={(r) => `${r.name} ${r.title ?? ""} ${r.department ?? ""} ${r.location ?? ""} ${r.roleLabel}`}
      facet={{ columnId: "role", label: "Role", order: ROLE_ORDER.map((r) => ROLE_LABEL[r]) }}
      initialSorting={hasPlan ? [{ id: "priority", desc: false }] : [{ id: "role", desc: false }]}
      initialHidden={hasPlan ? { manager: false } : { manager: false, priority: false, do: false }}
      selectable
      bulkActions={(sel, clear) => (
        <Button
          variant="outline"
          className="h-8 text-[13px]"
          onClick={() => {
            copy(sel.map((c) => [c.name, c.title].filter(Boolean).join(", ")).join("\n"));
            clear();
          }}
        >
          <Copy className="-ms-0.5 opacity-60" size={15} aria-hidden="true" />
          Copy names
        </Button>
      )}
      rowActions={(c) => [
        ...(c.linkedin_url ? [{ label: "Open LinkedIn", href: c.linkedin_url, external: true }] : []),
        { label: "Copy name and title", onSelect: () => copy([c.name, c.title].filter(Boolean).join(", ")) },
      ]}
      emptyMessage="Nobody matches. Clear the filter or pick another role."
    />
  );
}

/** The org chart (GET /accounts/<domain>/org-chart, loaded by the brief page); a face opens the person sheet. */
function OrgChartView({ plan }: { plan: Record<string, PlanItem> }) {
  const { chart, loading, error } = useOrgChart();
  const person = usePerson();
  if (!chart) {
    if (loading) return <Loading rows={5} />;
    if (error) return <ErrorBanner error={error} hint="The org chart is computed from the stored research: run `ara hierarchy <domain>` or open the Network view." />;
    return null;
  }
  return <OrgChart chart={chart} plan={plan} onOpenPerson={(id) => person.open(id, { clear: true })} />;
}

/** Who to talk to: the buying-center tree, then warm routes and existing conversations as two panels. */
export function PeopleSection({ brief }: { brief: Brief }) {
  const contacts = brief.contacts;
  const byId = useMemo(() => new Map(contacts.map((c) => [c.id, c])), [contacts]);
  const { roots, orphans } = useMemo(() => buildTree(contacts), [contacts]);
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const [wider, setWider] = useState(false);
  const [view, setView] = useState<"chart" | "map" | "tree" | "table">("chart");
  const toggle = (id: string) =>
    setOpen((prev) => {
      const n = new Set(prev);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  const allIds = useMemo(() => {
    const ids: string[] = [];
    const walk = (n: Node) => {
      if (n.children.length) ids.push(n.contact.id);
      n.children.forEach(walk);
    };
    roots.forEach(walk);
    return ids;
  }, [roots]);
  const touch = useMemo(() => touchSummary(brief), [brief]);
  const routes = brief.warm_paths.length;
  const perPerson = useMemo(() => personRoutes(brief.warm_paths), [brief.warm_paths]);

  const planItems = useMemo(() => brief.plan?.contacts ?? {}, [brief.plan]);

  return (
    <PlanItems.Provider value={planItems}>
    <div className="space-y-6">
      <Guidance>Start with the champion, then the person who signs. The chart reads top-down: the most senior person at the top, their reports below. Dashed lines are reporting lines Cog inferred (hover for the confidence); solid lines show who likes or comments on whose LinkedIn posts, darker the more it goes both ways. Click a face for the proof.</Guidance>
      <Section
        title="Who to talk to"
        description={contacts.length ? `The people who matter most for this deal and how they are connected. ${fmtNum(contacts.length)} people in total.` : undefined}
        actions={
          <span className="flex flex-wrap items-center gap-2">
            {contacts.length ? (
              <SegmentedControl
                label="Show people as"
                options={[
                  { value: "chart", label: "Org chart" },
                  { value: "map", label: "Network view" },
                  { value: "tree", label: "Team tree" },
                  { value: "table", label: "Table" },
                ]}
                value={view}
                onValueChange={(v) => setView(v === "table" ? "table" : v === "tree" ? "tree" : v === "map" ? "map" : "chart")}
                className="w-[360px] max-w-full"
              />
            ) : null}
            {view === "tree" && allIds.length ? (
            <button
              type="button"
              onClick={() => setOpen((o) => (o.size ? new Set() : new Set(allIds)))}
              className="h-7 rounded-md border border-line bg-card px-2.5 text-[12.5px] text-muted-foreground hover:bg-muted hover:text-foreground"
            >
              {open.size ? "Collapse all" : "Expand all"}
            </button>
            ) : null}
          </span>
        }
      >
        {contacts.length === 0 ? (
          <EmptyState title="No people found yet" description="Run Full research on this account. Cog finds the champion, the person who signs and anyone who can block, then their teams." />
        ) : view === "chart" ? (
          <OrgChartView plan={planItems} />
        ) : view === "map" ? (
          <BuyingGraph contacts={contacts} relationships={brief.relationships ?? []} account={brief.account.name ?? brief.domain} plan={planItems} />
        ) : view === "table" ? (
          <PeopleTable contacts={contacts} byId={byId} />
        ) : (
          <div className="card overflow-x-auto p-2">
            <div className="org-tree min-w-[560px]" aria-label="Who to talk to">
              <Branch nodes={roots} byId={byId} open={open} toggle={toggle} inferred={false} routes={perPerson} />
              {orphans.length ? (
                <div className="mt-2 border-t border-line pt-2">
                  <button type="button" onClick={() => setWider((v) => !v)} aria-expanded={wider} className="flex h-8 w-full items-center gap-2 rounded-md text-left hover:bg-hover">
                    <span className="flex size-5 shrink-0 items-center justify-center text-muted-foreground">
                      <ChevronRight className={cn("size-3.5 transition-transform", wider && "rotate-90")} />
                    </span>
                    <span className="text-[13px] font-medium">Others at the company</span>
                    <span className="num text-[12px] text-muted-foreground">{orphans.length} people Cog could not place in a team</span>
                  </button>
                  {wider ? <Branch nodes={orphans.map((c) => ({ contact: c, children: [] }))} byId={byId} open={open} toggle={toggle} inferred={false} routes={perPerson} /> : null}
                </div>
              ) : null}
            </div>
          </div>
        )}
      </Section>

      <div className="space-y-3">
        <Panel title="Warm routes in" summary={routes ? `${fmtNum(routes)} ways to get introduced instead of cold outreach` : "none found yet"}>
          <WarmRoutes brief={brief} />
        </Panel>
        <Panel
          title="Who is already talking to them"
          summary={touch.total ? `${fmtNum(touch.needsLook)} need a look before you reach out · ${fmtNum(touch.clear)} clear` : "no one at Cognition is in touch yet"}
        >
          <AlreadyInConversation brief={brief} />
        </Panel>
      </div>
    </div>
    </PlanItems.Provider>
  );
}
