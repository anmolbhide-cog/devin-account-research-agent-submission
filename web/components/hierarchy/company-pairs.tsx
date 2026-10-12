"use client";

import { useMemo } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable, type DataTableRowAction } from "@/components/data-table/data-table";
import { CompanyLogo } from "@/components/company-logo";
import { fmtMonthYear } from "@/lib/format";
import { SignalEmojis } from "./signal-emoji";
import type { CompanyView, PairView } from "./model";

const monthYear = (iso: string | null) => fmtMonthYear(iso);

function Company({ c, href }: { c: CompanyView; href?: string }) {
  const name = href ? (
    <Link href={href} className="truncate font-medium hover:underline">
      {c.name}
    </Link>
  ) : (
    <span className="truncate font-medium">{c.name}</span>
  );
  return (
    <div className="flex min-w-0 items-center gap-2.5">
      <CompanyLogo domain={c.domain} name={c.name} size="md" />
      <div className="min-w-0">
        <div className="flex min-w-0">{name}</div>
        {c.details ? <div className="truncate text-[12px] text-muted-foreground">{c.details}</div> : null}
      </div>
    </div>
  );
}

const storyHref = (p: PairView) => `/customers/${encodeURIComponent(p.customer.slug)}`;

/** Each customer next to the lookalike it was compared with, with the signals each one had. */
export function CompanyPairs({ pairs }: { pairs: PairView[] }) {
  const router = useRouter();
  const columns = useMemo<ColumnDef<PairView>[]>(
    () => [
      {
        id: "customer",
        header: "Customer",
        accessorFn: (r) => r.customer.name,
        enableHiding: false,
        size: 260,
        cell: ({ row: { original: r } }) => <Company c={r.customer} href={storyHref(r)} />,
      },
      {
        id: "date",
        header: "Bought",
        accessorFn: (r) => r.date ?? "",
        size: 100,
        cell: ({ row }) => <span className="num whitespace-nowrap text-muted-foreground">{monthYear(row.original.date)}</span>,
      },
      {
        id: "customerSignals",
        header: "Signals before buying",
        accessorFn: (r) => r.customer.signals.length,
        size: 190,
        cell: ({ row }) => <SignalEmojis signals={row.original.customer.signals} />,
      },
      {
        id: "lookalike",
        header: "Lookalike that did not buy",
        accessorFn: (r) => r.lookalike?.name ?? "",
        size: 260,
        cell: ({ row: { original: r } }) => (r.lookalike ? <Company c={r.lookalike} /> : <span className="text-ink-3">No match found</span>),
      },
      {
        id: "lookalikeSignals",
        header: "Lookalike's signals",
        accessorFn: (r) => r.lookalike?.signals.length ?? 0,
        size: 190,
        cell: ({ row: { original: r } }) => (r.lookalike ? <SignalEmojis signals={r.lookalike.signals} /> : null),
      },
      { id: "industry", header: "Industry", accessorFn: (r) => r.industry, size: 160, cell: ({ row }) => <span className="truncate text-muted-foreground">{row.original.industry}</span> },
    ],
    [],
  );

  return (
    <DataTable<PairView>
      data={pairs}
      columns={columns}
      getRowId={(r) => r.id}
      label="Customers and their lookalikes"
      searchPlaceholder="Filter companies..."
      searchText={(r) => `${r.customer.name} ${r.lookalike?.name ?? ""} ${r.industry} ${r.customer.details} ${r.customer.signals.map((s) => s.title).join(" ")}`}
      facet={{ columnId: "industry", label: "Industry" }}
      initialHidden={{ industry: false }}
      initialSorting={[{ id: "date", desc: true }]}
      pageSize={20}
      onRowClick={(r) => router.push(storyHref(r))}
      rowActions={(r) => {
        const a: DataTableRowAction[] = [{ label: "Open the customer story", href: storyHref(r) }];
        if (r.customer.linkedin) a.push({ label: `${r.customer.name} on LinkedIn`, href: r.customer.linkedin, external: true });
        if (r.lookalike?.linkedin) a.push({ label: `${r.lookalike.name} on LinkedIn`, href: r.lookalike.linkedin, external: true });
        return a;
      }}
      emptyMessage="No company matches. Clear the filter."
    />
  );
}
