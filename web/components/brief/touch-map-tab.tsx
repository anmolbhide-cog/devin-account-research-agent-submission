"use client";

import { useMemo } from "react";
import type { Brief, Touch, TouchStatus } from "@/lib/api";
import { fmtDate, proseDates } from "@/lib/format";

/** Touch reasons name teammates by work email and dates in ISO: "Ask sam.patel@cognition.com" -> "Ask Sam Patel". */
function plainReason(text: string): string {
  return proseDates(text).replace(/\b([a-z0-9]+(?:[._-][a-z0-9]+)*)@[a-z0-9.-]+\.[a-z]{2,}\b/gi, (_, local: string) =>
    local
      .split(/[._-]+/)
      .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
      .join(" "),
  );
}
import { TouchBadge, TOUCH_LABEL } from "@/components/badges";
import { EmptyState } from "@/components/empty-state";
import { CompanyLogo } from "@/components/company-logo";
import { Face } from "@/components/person-face";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable, type DataTableRowAction } from "@/components/data-table/data-table";
import { PersonLink } from "./person-sheet";

const ORDER: TouchStatus[] = ["blocked", "suppressed", "owner_review", "align_to_campaign", "clear"];

type Row = Touch & { key: string; contactName: string; contactTitle: string | null; contactPhoto?: string | null; isPerson: boolean; untouched?: boolean };

const SOURCE_LABEL: Record<string, string> = { crm: "CRM", sequencer: "Sequence", marketing: "Marketing", product: "Product", none: "No record" };

/** Counts for the panel header: how many people need a look before outreach, and how many are clear. */
export function touchSummary(brief: Brief): { total: number; needsLook: number; clear: number } {
  const worst = new Map<string, TouchStatus>();
  for (const t of brief.touches) {
    const k = t.contact_id ?? "__account";
    const prev = worst.get(k);
    if (!prev || ORDER.indexOf(t.status) < ORDER.indexOf(prev)) worst.set(k, t.status);
  }
  let needsLook = 0;
  /* people only: the account-level row (an open opportunity) is not a person, it is why everyone else needs a look */
  for (const [k, v] of worst) if (k !== "__account" && v !== "clear") needsLook += 1;
  const touched = new Set(brief.touches.map((t) => t.contact_id).filter(Boolean));
  const clear = brief.contacts.filter((c) => !touched.has(c.id) || worst.get(c.id) === "clear").length;
  return { total: brief.touches.length, needsLook, clear };
}

/** Who at Cognition is already in touch with this account, so a rep does not step on a teammate or a campaign. */
export function AlreadyInConversation({ brief }: { brief: Brief }) {
  const byId = useMemo(() => new Map(brief.contacts.map((c) => [c.id, c])), [brief.contacts]);
  const rows = useMemo<Row[]>(() => {
    const touched = brief.touches.map((t, i) => {
      const c = t.contact_id ? byId.get(t.contact_id) : null;
      return { ...t, reason: plainReason(t.reason ?? ""), key: `t-${i}`, contactName: c?.name ?? (t.contact_id ? "A person not in this brief" : "The whole account"), contactTitle: c?.title ?? null, contactPhoto: c?.photo_url ?? null, isPerson: !!t.contact_id };
    });
    const touchedIds = new Set(brief.touches.map((t) => t.contact_id).filter(Boolean));
    const untouched = brief.contacts
      .filter((c) => !touchedIds.has(c.id))
      .map<Row>((c) => ({
        contact_id: c.id,
        account_domain: brief.domain,
        source: "none",
        kind: "no_record",
        owner: null,
        at: null,
        status: "clear",
        reason: "No record anywhere at Cognition. Safe to contact.",
        detail: {},
        key: `u-${c.id}`,
        contactName: c.name,
        contactTitle: c.title,
        contactPhoto: c.photo_url ?? null,
        isPerson: true,
        untouched: true,
      }));
    return [...touched, ...untouched];
  }, [brief.touches, brief.contacts, brief.domain, byId]);
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const r of rows) c[r.status] = (c[r.status] ?? 0) + 1;
    return c;
  }, [rows]);

  const columns = useMemo<ColumnDef<Row>[]>(
    () => [
      {
        id: "contact",
        header: "Person",
        accessorFn: (r) => r.contactName,
        enableHiding: false,
        meta: { grow: true },
        cell: ({ row: { original: r } }) => (
          <div className="flex min-w-0 items-center gap-2">
            {r.isPerson ? <Face name={r.contactName} src={r.contactPhoto} size={28} /> : <CompanyLogo domain={brief.domain} name={brief.account?.name ?? brief.domain} size="md" />}
            <div className="min-w-0">
              <div className="truncate font-medium">{r.contact_id && !r.contactName.startsWith("A person not") ? <PersonLink id={r.contact_id}>{r.contactName}</PersonLink> : r.contactName}</div>
              {r.contactTitle ? <div className="truncate text-[12px] text-muted-foreground">{r.contactTitle}</div> : null}
            </div>
          </div>
        ),
      },
      {
        id: "status",
        header: "Status",
        accessorFn: (r) => TOUCH_LABEL[r.status] ?? r.status,
        sortingFn: (a, b) => ORDER.indexOf(a.original.status) - ORDER.indexOf(b.original.status),
        size: 200,
        cell: ({ row: { original: r } }) => <TouchBadge status={r.status} />,
      },
      {
        id: "owner",
        header: "Who",
        accessorFn: (r) => r.owner ?? "",
        size: 190,
        cell: ({ row: { original: r } }) =>
          r.owner ? (
            <span className="flex min-w-0 items-center gap-2">
              <CompanyLogo domain={r.owner.includes("@") ? r.owner.split("@")[1] : null} name={r.owner} />
              <span className="truncate capitalize text-muted-foreground">{r.owner.split("@")[0].replace(/\./g, " ")}</span>
            </span>
          ) : (
            <span className="text-ink-3">{SOURCE_LABEL[r.source] ?? "No record"}</span>
          ),
      },
      {
        id: "at",
        header: "Since",
        accessorFn: (r) => r.at ?? "",
        size: 120,
        cell: ({ row: { original: r } }) => <span className="num whitespace-nowrap text-muted-foreground">{r.at ? fmtDate(r.at) : ""}</span>,
      },
      {
        id: "reason",
        header: "Why",
        accessorFn: (r) => r.reason,
        enableSorting: false,
        size: 320,
        cell: ({ row: { original: r } }) => (
          <span className="block truncate text-muted-foreground" title={r.reason}>
            {SOURCE_LABEL[r.source] && !r.untouched ? `${SOURCE_LABEL[r.source]} · ` : ""}
            {r.reason}
          </span>
        ),
      },
    ],
    [brief.domain, brief.account?.name],
  );

  return (
    <div className="space-y-3">
      <p className="text-[13px] text-muted-foreground">Checked against the CRM, sequences, marketing campaigns and product sign-ups. Anyone not listed as clear needs a word with the owner first.</p>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12.5px]">
        {ORDER.map((st) => (
          <span key={st} className="inline-flex items-center gap-1.5 text-muted-foreground">
            <span className="num font-semibold text-foreground">{counts[st] ?? 0}</span> {TOUCH_LABEL[st].toLowerCase()}
          </span>
        ))}
      </div>
      {rows.length === 0 ? (
        <EmptyState compact title="Nothing recorded" description="No one at Cognition has touched this account in the CRM, sequences or campaigns. You are clear to reach out." />
      ) : (
        <DataTable<Row>
          data={rows}
          columns={columns}
          getRowId={(r) => r.key}
          label="Who is already talking to them"
          searchPlaceholder="Filter by person, owner or reason..."
          searchText={(r) => `${r.contactName} ${r.contactTitle ?? ""} ${r.owner ?? ""} ${r.reason} ${SOURCE_LABEL[r.source] ?? ""}`}
          facet={{ columnId: "status", label: "Status", order: ORDER.map((o) => TOUCH_LABEL[o]) }}
          initialSorting={[{ id: "status", desc: false }]}
          rowActions={(r) => {
            const acts: DataTableRowAction[] = [];
            if (r.owner?.includes("@")) acts.push({ label: "Email the owner", href: `mailto:${r.owner}` });
            acts.push({ label: "Copy name", onSelect: () => void navigator.clipboard?.writeText(r.contactName).catch(() => undefined) });
            return acts;
          }}
          emptyMessage="Nobody matches. Clear the filter to see everyone."
        />
      )}
    </div>
  );
}
