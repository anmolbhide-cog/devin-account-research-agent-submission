"use client";

import { useMemo } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ColumnDef } from "@tanstack/react-table";
import { api, type CustomerRow } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { fmtDate, fmtNum, titleCase } from "@/lib/format";
import { PageHeader } from "@/components/page-header";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import { DataTable } from "@/components/data-table/data-table";
import { Badge } from "@/components/ui/badge";
import { CompanyLogo } from "@/components/company-logo";

const GROUP_LABEL: Record<string, string> = {
  financial_services: "Financial services",
  automotive_and_mobility: "Automotive",
  insurance: "Insurance",
  healthcare_and_pharma: "Healthcare",
  retail_and_consumer: "Retail",
  software_and_internet: "Software",
  it_services_and_consulting: "IT services",
  industrial_and_aerospace: "Industrial",
  logistics_and_transport: "Logistics",
  telecom_and_media: "Telecom",
  government_and_defense: "Government",
  energy_and_utilities: "Energy",
  other: "Other",
};

export const groupLabel = (g: string) => GROUP_LABEL[g] ?? titleCase(g);

type Row = CustomerRow & { groupName: string };

const COLUMNS: ColumnDef<Row>[] = [
  {
    id: "name",
    header: "Customer",
    accessorFn: (r) => r.name,
    enableHiding: false,
    meta: { grow: true },
    cell: ({ row: { original: c } }) => (
      <Link href={`/customers/${encodeURIComponent(c.slug)}`} className="flex min-w-0 items-center gap-2.5 hover:underline">
        <CompanyLogo domain={c.domain} name={c.name} size="md" />
        <span className="min-w-0">
          <span className="block truncate font-medium">{c.name}</span>
          {c.industry ? <span className="block truncate text-[12px] capitalize text-muted-foreground">{c.industry.replace(/_/g, " ")}</span> : null}
        </span>
      </Link>
    ),
  },
  { id: "group", header: "Industry", accessorFn: (r) => r.groupName, size: 160, meta: { type: "select" }, cell: ({ row }) => <span className="text-muted-foreground">{row.original.groupName}</span> },
  {
    id: "since",
    header: "Customer since",
    accessorFn: (r) => r.conversion_date_proxy ?? "",
    size: 150,
    meta: { type: "date" },
    cell: ({ row: { original: c } }) => (
      <span className="num whitespace-nowrap text-muted-foreground" title={c.date_basis ? `Based on the ${c.date_basis}` : undefined}>
        {c.conversion_date_proxy ? fmtDate(c.conversion_date_proxy) : "Unknown"}
      </span>
    ),
  },
  {
    id: "signals",
    header: "Signals before buying",
    accessorFn: (r) => (r.dossier ? (r.n_events ?? 0) : -1),
    size: 180,
    meta: { type: "number" },
    cell: ({ row: { original: c } }) =>
      c.dossier ? (
        <span className="num font-medium text-foreground">{fmtNum(c.n_events ?? 0)}</span>
      ) : (
        <Badge variant="outline" className="text-muted-foreground">
          Story not built yet
        </Badge>
      ),
  },
];

export function CustomersPage() {
  const router = useRouter();
  const { data, error, loading } = useApi(() => api.customers(), []);
  const rows = useMemo<Row[]>(() => (data?.customers ?? []).map((c) => ({ ...c, groupName: groupLabel(c.group) })), [data]);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Customers"
        description="Companies that publicly use Devin. Open one to read what happened in the year before they bought; Cog learns who to call and why from these."
      />
      <ErrorBanner error={error} />
      {loading && !data ? (
        <Loading rows={6} />
      ) : rows.length === 0 ? (
        <EmptyState title="No customers yet" description="The customer list is empty." />
      ) : (
        <DataTable<Row>
          data={rows}
          columns={COLUMNS}
          getRowId={(r) => r.slug}
          label="Customers"
          searchPlaceholder="Filter by name or industry..."
          searchText={(r) => `${r.name} ${r.domain} ${r.industry ?? ""} ${r.groupName}`}
          facet={{ columnId: "group", label: "Industry" }}
          initialSorting={[{ id: "since", desc: true }]}
          pageSize={25}
          onRowClick={(r) => router.push(`/customers/${encodeURIComponent(r.slug)}`)}
          rowActions={(c) => [
            { label: "Open the story", href: `/customers/${encodeURIComponent(c.slug)}` },
            ...(c.source_url ? [{ label: "Read the public case study", href: c.source_url, external: true }] : []),
          ]}
          emptyMessage="No customer matches. Clear the filter or pick another industry."
        />
      )}
    </div>
  );
}
