"use client";

/**
 * A table from a positioning page, on the shared DataTable: plain column names, no slug column,
 * the source column as domain citations, the customer column with its logo, dates spelled out.
 */

import { useMemo } from "react";
import { DataTable, type DataTableColumn } from "@/components/data-table/data-table";
import { CompanyLogo, domainForName } from "@/components/company-logo";
import { cleanCell, humanDate, type CleanCtx, type KbTable as KbTableData } from "./kb";
import { Citation, KbInline } from "./kb-prose";

type Row = { id: string; cells: string[] };

const DATE_CELL = /^\d{4}-\d{2}(-\d{2})?$/;

function headerLabel(h: string): string {
  const k = h.trim().toLowerCase();
  if (k === "url" || k === "urls" || k === "source") return "Source";
  if (/proof slugs?/.test(k)) return "Proof customers";
  const t = k.replace(/[_]+/g, " ").replace(/\s*\/\s*/g, " or ").replace(/\bslugs?\b/g, "customers");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

export function KbTable({ table, ctx, label }: { table: KbTableData; ctx: CleanCtx; label: string }) {
  const { columns, rows, facet, searchable } = useMemo(() => {
    const keep = table.headers.map((h, i) => ({ h, i })).filter(({ h }) => h.trim().toLowerCase() !== "slug");
    const rows: Row[] = table.rows.map((r, n) => ({ id: String(n), cells: r.map((c) => c.trim()) }));
    const cols: DataTableColumn<Row>[] = keep.map(({ h, i }, pos) => {
      const name = headerLabel(h);
      const lower = h.trim().toLowerCase();
      const isSource = name === "Source";
      const isCustomer = lower === "customer" || lower === "competitor" || lower === "partner";
      const values = rows.map((r) => r.cells[i] ?? "").filter((v) => v && v !== "-");
      const isDate = values.length > 0 && values.every((v) => DATE_CELL.test(v));
      const longest = Math.max(name.length, ...rows.map((r) => (r.cells[i] ?? "").length));
      const size = isSource ? 130 : isDate ? 120 : isCustomer || pos === 0 ? 190 : longest < 22 ? 140 : 0;
      return {
        id: `c${i}`,
        header: name,
        accessorFn: (r: Row) => {
          const v = r.cells[i] ?? "";
          return v === "-" ? "" : isSource ? v : isDate ? v : cleanCell(h, v, ctx, { links: false });
        },
        size: size || 200,
        enableSorting: !isSource,
        meta: { label: name, grow: size === 0, className: "whitespace-normal align-top leading-[1.5] text-[13.5px] [overflow-wrap:anywhere]" },
        cell: ({ row }) => {
          const v = row.original.cells[i] ?? "";
          if (!v || v === "-") return <span className="text-muted-foreground/60">—</span>;
          if (isSource) {
            const urls = v.match(/https?:\/\/[^\s;]+/g) ?? [];
            return urls.length ? (
              <span className="flex flex-wrap gap-1">
                {urls.map((u) => (
                  <Citation key={u} href={u} className="mx-0" />
                ))}
              </span>
            ) : (
              <span className="text-muted-foreground/60">—</span>
            );
          }
          if (isDate) return <span className="whitespace-nowrap">{humanDate(v)}</span>;
          const text = cleanCell(h, v, ctx);
          if (isCustomer) {
            const plain = text.replace(/\s*\(.*$/, "");
            return (
              <span className="flex items-start gap-2 font-medium">
                <CompanyLogo domain={domainForName(plain)} name={plain} className="mt-px size-5 rounded-[4px] text-[10px] [&>img]:size-3.5" />
                <span className="min-w-0">
                  <KbInline>{text}</KbInline>
                </span>
              </span>
            );
          }
          return <KbInline>{text}</KbInline>;
        },
      } satisfies DataTableColumn<Row>;
    });
    const industry = keep.find(({ h }) => h.trim().toLowerCase() === "industry");
    if (industry) {
      // Facet values read as words, not lowercase keys.
      for (const r of rows) {
        const v = r.cells[industry.i];
        if (v) r.cells[industry.i] = v.charAt(0).toUpperCase() + v.slice(1);
      }
    }
    return {
      columns: cols,
      rows,
      facet: industry ? { columnId: `c${industry.i}`, label: "Industry" } : undefined,
      searchable: rows.length > 8,
    };
  }, [table, ctx]);

  return (
    <DataTable
      columns={columns}
      data={rows}
      getRowId={(r) => r.id}
      label={label}
      searchText={searchable ? (r) => r.cells.join(" ") : undefined}
      searchPlaceholder="Filter this table..."
      facet={facet}
      hideViewOptions
      pageSize={rows.length > 50 ? 25 : 50}
    />
  );
}
