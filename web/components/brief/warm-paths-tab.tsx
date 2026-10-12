"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { Building2, Check, Copy, Hash, Repeat } from "lucide-react";
import type { Brief, Contact, RelationshipEdge, WarmPath } from "@/lib/api";
import { fmtDate, plainRoute, titleCase } from "@/lib/format";
import { toast } from "@/lib/toast";
import { ConfidenceChip } from "@/components/confidence-chip";
import { Tag, WarmPathBadge, WARM_LABEL } from "@/components/badges";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/data-table/data-table";
import { EmptyState } from "@/components/empty-state";
import { Face } from "@/components/person-face";
import { ScoreBar } from "@/components/score-bar";
import { CompanyLogo, companyInText } from "@/components/company-logo";
import { RouteChips } from "./warm-chips";
import { useCurrentRep, repHref } from "@/lib/current-rep";
import { cn } from "@/lib/utils";
import { writeClipboard } from "@/components/focus/bits";
import { PersonLink } from "./person-sheet";

/** The company a route goes through, for its logo: the named employer for people, the vendor or partner itself otherwise. */
function routeCompany(w: WarmPath, accountName: string, accountDomain: string): { name: string; domain: string | null } {
  if (w.type === "shared_community") return { name: `#${w.via}`, domain: null };
  if (w.type === "profile_similarity") return { name: accountName, domain: accountDomain };
  const named = companyInText(w.via);
  if (named) return { name: named, domain: null };
  if (w.type === "vendor_cluster") return { name: w.via, domain: null };
  return { name: accountName, domain: accountDomain };
}

/** The person a route goes through, when it is a person. Prefers the enriched name/title; falls back to parsing
    the via string ("Charity Quinn (Applied AI Engineer, Cognition; ex-Capital One)") for older runs. */
function viaPerson(w: WarmPath): { name: string; title: string | null } | null {
  const isPerson = !!w.via_url && /linkedin\.com\/in\//i.test(w.via_url);
  if (!isPerson) return null;
  if (w.via_name) return { name: w.via_name, title: w.via_title ?? null };
  const m = /^\s*([^(]+?)\s*(?:\(([^)]*)\))?\s*(,.*)?$/.exec(w.via);
  if (!m) return { name: w.via, title: null };
  const title = (m[2] ?? "").trim();
  const rest = (m[3] ?? "").replace(/^[,\s]+/, "").trim();
  return { name: m[1].trim(), title: [title, rest].filter(Boolean).join(", ") || null };
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      aria-label={`Copy ${label}`}
      title={`Copy ${label}`}
      onClick={async () => {
        if (await writeClipboard(text)) {
          setDone(true);
          toast(`Copied ${label}`);
          window.setTimeout(() => setDone(false), 1500);
        } else toast("Clipboard unavailable", { tone: "warning" });
      }}
      className="shrink-0 rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
    >
      {done ? <Check className="size-3.5 text-success" /> : <Copy className="size-3.5" />}
    </button>
  );
}

/** Missing data is a single dot, never "Unknown" and never a gap. */
const Nil = () => <span className="text-ink-3">·</span>;

function Kv({ k, children }: { k: string; children?: React.ReactNode }) {
  return (
    <>
      <dt className="pt-px text-muted-foreground">{k}</dt>
      <dd className="m-0 flex min-w-0 items-start gap-1">{children || <Nil />}</dd>
    </>
  );
}

function linkedinLabel(url: string): string {
  return url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
}

function reciprocal(edges: RelationshipEdge[]): Set<string> {
  const pairs = new Set(edges.map((e) => `${e.src_url ?? e.src_name}→${e.dst_url ?? e.dst_name}`));
  const out = new Set<string>();
  for (const e of edges) {
    const a = e.src_url ?? e.src_name;
    const b = e.dst_url ?? e.dst_name;
    if (pairs.has(`${b}→${a}`)) out.add(`${a}→${b}`);
  }
  return out;
}

const EDGE_VERB: Record<string, string> = { reaction: "Reacted to", comment: "Commented on", reply: "Replied to", mention: "Mentioned", coauthor: "Posted with" };

type EdgeRow = RelationshipEdge & { key: string; both: boolean; verb: string };

function Engagement({ edges }: { edges: RelationshipEdge[] }) {
  const rows = useMemo<EdgeRow[]>(() => {
    const recip = reciprocal(edges);
    return edges.map((e, i) => {
      const key = `${e.src_url ?? e.src_name}→${e.dst_url ?? e.dst_name}`;
      return { ...e, key: `${i}`, both: recip.has(key), verb: EDGE_VERB[e.kind] ?? titleCase(e.kind) };
    });
  }, [edges]);
  const columns = useMemo<ColumnDef<EdgeRow>[]>(
    () => [
      {
        id: "who",
        header: "Who",
        accessorFn: (r) => r.src_name,
        enableHiding: false,
        meta: { grow: true },
        cell: ({ row: { original: e } }) => (
          <span className="flex min-w-0 items-center gap-2">
            <Face name={e.src_name} src={e.src_photo_url} size={28} />
            <span className="min-w-0">
              {e.src_url ? (
                <a href={e.src_url} target="_blank" rel="noreferrer" className="block truncate font-medium hover:underline">
                  {e.src_name}
                </a>
              ) : (
                <span className="block truncate font-medium">{e.src_name}</span>
              )}
              {e.src_company ? <span className="block truncate text-[12px] text-muted-foreground">{e.src_company}</span> : null}
            </span>
          </span>
        ),
      },
      { id: "verb", header: "Did", accessorFn: (r) => r.verb, size: 150, cell: ({ row }) => <span className="text-muted-foreground">{row.original.verb}</span> },
      {
        id: "whom",
        header: "Whom",
        accessorFn: (r) => r.dst_name,
        size: 200,
        cell: ({ row: { original: e } }) => (
          <span className="flex min-w-0 items-center gap-2">
            {e.dst_url?.includes("/in/") ? <Face name={e.dst_name} src={e.dst_photo_url} size={20} /> : null}
            <span className="truncate font-medium">{e.dst_name}</span>
            {e.both ? <Tag className="border-success/40 bg-success-soft text-success">both ways</Tag> : null}
          </span>
        ),
      },
      { id: "at", header: "When", accessorFn: (r) => r.at ?? "", size: 120, cell: ({ row }) => <span className="num whitespace-nowrap text-muted-foreground">{row.original.at ? fmtDate(row.original.at) : ""}</span> },
    ],
    [],
  );
  return (
    <DataTable<EdgeRow>
      data={rows}
      columns={columns}
      getRowId={(r) => r.key}
      label="Who engaged with whom on LinkedIn"
      searchPlaceholder="Filter by person or company..."
      searchText={(r) => `${r.src_name} ${r.src_company ?? ""} ${r.dst_name} ${r.dst_company ?? ""}`}
      facet={{ columnId: "verb", label: "Kind" }}
      initialSorting={[{ id: "at", desc: true }]}
      rowActions={(e) => [
        ...(e.post_url ? [{ label: "Open the post", href: e.post_url, external: true }] : []),
        ...(e.src_url ? [{ label: `Open ${e.src_name.split(" ")[0]}'s profile`, href: e.src_url, external: true }] : []),
        ...(e.dst_url ? [{ label: `Open ${e.dst_name.split(" ")[0]}'s profile`, href: e.dst_url, external: true }] : []),
      ]}
      emptyMessage="Nobody matches. Clear the filter to see every interaction."
    />
  );
}

type RouteRow = WarmPath & { company: { name: string; domain: string | null }; target: Contact | null; kindLabel: string; viaLabel: string };

const FIRST = 8;

/** One warm route as a card: the face of who to ask, what to ask them, and how to reach them (email, phone, LinkedIn). */
function RouteCard({ w, rank }: { w: RouteRow; rank: number }) {
  const person = viaPerson(w);
  const connector = !person && w.type === "mutual_connection" ? (w.connector ?? null) : null;
  const name = person ? person.name : connector ? connector.name : w.viaLabel;
  const sub = person?.title ?? (connector ? connector.headline || "Likely mutual connection" : w.type === "profile_similarity" ? "You, directly" : w.kindLabel);
  const photo = w.via_photo_url ?? w.connector?.photo_url ?? null;
  const href = w.via_url ?? connector?.url ?? null;
  return (
    <li className="card min-w-0 p-3.5">
      <div className="flex items-start gap-2.5">
        {person ? (
          <Face name={person.name} src={photo} srcs={[w.connector?.photo_url]} size={32} title={person.name} />
        ) : connector ? (
          <Face name={connector.name} src={connector.photo_url} size={32} title={connector.name} />
        ) : w.type === "profile_similarity" && w.target ? (
          <Face name={w.target.name} src={w.target.photo_url} size={32} title={w.target.name} />
        ) : w.type === "shared_community" ? (
          <span className="inline-grid size-8 shrink-0 place-items-center rounded-full bg-muted text-muted-foreground" aria-hidden>
            <Hash className="size-3.5" />
          </span>
        ) : w.company.domain || w.type === "vendor_cluster" ? (
          <CompanyLogo domain={w.company.domain} name={w.company.name} size="md" />
        ) : (
          <span className="inline-grid size-8 shrink-0 place-items-center rounded-full bg-muted text-muted-foreground" aria-hidden>
            <Building2 className="size-3.5" />
          </span>
        )}
        <div className="min-w-0 flex-1">
          {href ? (
            <a href={href} target="_blank" rel="noreferrer" className="block truncate text-[14px] font-semibold hover:underline">
              {name}
            </a>
          ) : (
            <b className="block truncate text-[14px] font-semibold">{name}</b>
          )}
          <small className="block truncate text-[12px] text-muted-foreground">{sub}</small>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1">
          <span className="num text-[11px] text-ink-3">#{rank}</span>
          <ScoreBar value={w.score} width={48} />
        </div>
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <WarmPathBadge type={w.type} />
        {w.reciprocity ? (
          <Tag className="border-success/40 bg-success-soft text-success">
            <Repeat className="size-3" /> both ways
          </Tag>
        ) : null}
        <ConfidenceChip confidence={w.score} evidence={w.evidence} />
      </div>
      <RouteChips path={w} className="mt-1.5" />

      <p className="mt-2 text-[13px] leading-5 text-text-secondary">{plainRoute(w.route)}</p>

      {w.suggested_ask ? (
        <div className="mt-3">
          <div className="mb-1 flex items-center gap-1.5 text-[12px] font-medium text-purple-ink">
            What to ask
            <CopyButton text={w.suggested_ask} label="ask" />
          </div>
          <p className="rounded-md bg-purple-tint/60 px-2.5 py-1.5 text-[13px] leading-5">{w.suggested_ask}</p>
        </div>
      ) : null}

      {person || w.target ? (
        <dl className="mt-3 grid grid-cols-[72px_1fr] gap-x-2.5 gap-y-1.5 text-[12.5px] sm:grid-cols-[88px_1fr]">
          {person ? (
            <>
              <Kv k="Email">
                {w.via_email ? (
                  <>
                    <a href={`mailto:${w.via_email}`} className="truncate text-purple hover:underline">{w.via_email}</a>
                    <CopyButton text={w.via_email} label="email" />
                  </>
                ) : null}
              </Kv>
              <Kv k="Phone">
                {w.via_phone ? (
                  <>
                    <a href={`tel:${w.via_phone.replace(/[^+\d]/g, "")}`} className="num truncate text-purple hover:underline">{w.via_phone}</a>
                    <CopyButton text={w.via_phone} label="phone" />
                  </>
                ) : null}
              </Kv>
              <Kv k="LinkedIn">
                {w.via_url ? (
                  <a href={w.via_url} target="_blank" rel="noreferrer" className="truncate text-purple hover:underline">
                    {linkedinLabel(w.via_url)}
                  </a>
                ) : null}
              </Kv>
            </>
          ) : null}
          {w.target ? (
            <Kv k="Reaches">
              <span className="flex min-w-0 items-center gap-1.5">
                <Face name={w.target.name} src={w.target.photo_url} size={20} />
                <span className="truncate">
                  <PersonLink id={w.target.id} className="font-medium">{w.target.name}</PersonLink>
                  {w.target.title ? <span className="text-muted-foreground"> · {w.target.title}</span> : null}
                </span>
              </span>
            </Kv>
          ) : null}
        </dl>
      ) : null}
    </li>
  );
}

/** Ranked warm routes in, each with the face of who to ask, the exact ask to copy and how to reach them. Lives inside the People section. */
export function WarmRoutes({ brief }: { brief: Brief }) {
  const [edgesOpen, setEdgesOpen] = useState(false);
  const [all, setAll] = useState(false);
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<string>("");
  const { id: repId } = useCurrentRep();
  const rows = useMemo<RouteRow[]>(() => {
    const byId = new Map(brief.contacts.map((c) => [c.id, c]));
    const accountName = brief.account?.name ?? brief.domain;
    return [...brief.warm_paths]
      .sort((a, b) => b.score - a.score)
      .map((w) => ({
        ...w,
        company: routeCompany(w, accountName, brief.domain),
        target: (w.target_contact_id ? byId.get(w.target_contact_id) : null) ?? null,
        kindLabel: WARM_LABEL[w.type] ?? titleCase(w.type),
        viaLabel: w.type === "shared_community" ? `#${w.via}` : w.via,
      }));
  }, [brief]);
  const kinds = useMemo(() => {
    const n = new Map<string, number>();
    for (const r of rows) n.set(r.kindLabel, (n.get(r.kindLabel) ?? 0) + 1);
    return [...n.entries()].sort((a, b) => b[1] - a[1]);
  }, [rows]);
  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const ofKind = kind ? rows.filter((r) => r.kindLabel === kind) : rows;
    if (!needle) return ofKind;
    return ofKind.filter((r) =>
      `${r.viaLabel} ${r.via_name ?? ""} ${r.company.name} ${r.target?.name ?? ""} ${r.target?.title ?? ""} ${r.route} ${r.kindLabel} ${r.connector?.name ?? ""} ${(r.reasons ?? []).join(" ")}`
        .toLowerCase()
        .includes(needle),
    );
  }, [rows, q, kind]);
  const narrowed = !!q || !!kind;
  const shown = all || narrowed ? filtered : filtered.slice(0, FIRST);

  return (
    <div className="space-y-4">
      <p className="text-[13px] text-muted-foreground">
        Best first. Each route says who to ask, gives you the message to send them and how to reach them.{" "}
        <Link href={repId ? repHref(repId, "/network") : "/reps/me/network"} className="text-purple hover:underline">
          Find more through your own LinkedIn connections
        </Link>
        .
      </p>
      {rows.length === 0 ? (
        <EmptyState compact title="No warm route found" description="Nobody Cog can see links you to this account yet. Reaching out cold is fine; the drafted messages are written for that." />
      ) : (
        <>
          {rows.length > 1 ? (
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="search"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Filter by person, company or route..."
                aria-label="Filter warm routes"
                className="h-8 w-full min-w-0 max-w-[360px] flex-1 rounded-md border border-line bg-card px-2.5 text-[13px] outline-none focus-visible:ring-2 focus-visible:ring-ring"
              />
              {kinds.length > 1 ? (
                <select
                  value={kind}
                  onChange={(e) => setKind(e.target.value)}
                  aria-label="Filter warm routes by kind"
                  className="h-8 max-w-full rounded-md border border-line bg-card px-2 text-[13px] outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <option value="">All kinds ({rows.length})</option>
                  {kinds.map(([k, n]) => (
                    <option key={k} value={k}>
                      {k} ({n})
                    </option>
                  ))}
                </select>
              ) : null}
            </div>
          ) : null}
          <ol className="grid grid-cols-1 gap-2 lg:grid-cols-2" aria-label="Warm routes in">
            {shown.map((w) => (
              <RouteCard key={w.id} w={w} rank={rows.indexOf(w) + 1} />
            ))}
          </ol>
          {filtered.length === 0 ? <p className="text-[13px] text-muted-foreground">No route matches. Clear the filter to see every route.</p> : null}
          {!narrowed && filtered.length > FIRST ? (
            <button type="button" onClick={() => setAll((v) => !v)} className="text-[13px] text-purple hover:underline">
              {all ? "Show the top routes only" : `Show all ${filtered.length} routes`}
            </button>
          ) : null}
        </>
      )}
      {brief.relationships.length ? (
        <div>
          <button type="button" onClick={() => setEdgesOpen((v) => !v)} aria-expanded={edgesOpen} className={cn("text-[13px] text-muted-foreground hover:text-foreground", edgesOpen && "mb-2")}>
            {edgesOpen ? "Hide" : "See"} who engaged with whom on LinkedIn ({brief.relationships.length})
          </button>
          {edgesOpen ? <Engagement edges={brief.relationships} /> : null}
        </div>
      ) : null}
    </div>
  );
}
