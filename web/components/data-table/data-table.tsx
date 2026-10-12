"use client";

/**
 * The one table every page uses. TanStack Table drawn as a Notion database view (look ported from notion-kit,
 * https://github.com/steeeee0223/notion-kit packages/table-view, MIT; see components/notion/LICENSE.notion-kit):
 * no card, a rule above and below the header row, property names in the secondary ink with an optional
 * property-type icon, 1px cell lines, default/5 row hover, and a quiet toolbar of ghost buttons above.
 * Features: filter input, faceted filter popover, column view toggle, sortable headers, optional selection
 * and row actions menu, rows-per-page select and first/prev/next/last paging.
 */

import { useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import {
  flexRender,
  getCoreRowModel,
  getFacetedUniqueValues,
  getFilteredRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type ColumnFiltersState,
  type FilterFn,
  type PaginationState,
  type Row,
  type RowData,
  type SortingState,
  type VisibilityState,
} from "@tanstack/react-table";
import {
  ChevronDown,
  ChevronFirst,
  ChevronLast,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  AlignLeft,
  CaseSensitive,
  CircleChevronDown,
  CircleX,
  Clock,
  Hash,
  Columns3,
  Ellipsis,
  Filter,
  ListFilter,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Pagination, PaginationContent, PaginationItem } from "@/components/ui/pagination";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

declare module "@tanstack/react-table" {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface ColumnMeta<TData extends RowData, TValue> {
    /** Human name in the View menu and the facet button. Defaults to a string header. */
    label?: string;
    /** Extra classes on every body cell of this column. */
    className?: string;
    /** Extra classes on the header cell. */
    headerClassName?: string;
    /** Take the leftover width instead of a fixed size. */
    grow?: boolean;
    /** Notion property type: draws its small icon before the column name. */
    type?: DataTablePropType;
  }
}

export type DataTableColumn<T> = ColumnDef<T>;

export type DataTablePropType = "title" | "text" | "number" | "select" | "date";

const PROP_ICON = { title: CaseSensitive, text: AlignLeft, number: Hash, select: CircleChevronDown, date: Clock } as const;

/** The property-type icon Notion puts before a column name. */
function PropIcon({ type }: { type: DataTablePropType }) {
  const Icon = PROP_ICON[type];
  return <Icon aria-hidden className="size-3.5 shrink-0 text-notion-icon" strokeWidth={1.75} />;
}

/** Notion's toolbar button: borderless, secondary ink, default/5 on hover. */
const TOOL = "h-7 gap-1.5 rounded-[4px] border-0 bg-transparent px-2 text-[14px] font-normal text-muted-foreground shadow-none hover:bg-notion-hover hover:text-foreground data-[state=open]:bg-notion-hover";

export interface DataTableRowAction {
  label: string;
  onSelect?: () => void;
  href?: string;
  /** Opens in a new tab. */
  external?: boolean;
  destructive?: boolean;
  disabled?: boolean;
  /** Draw a separator above this item. */
  separated?: boolean;
}

export interface DataTableFacet {
  /** Column whose (string) value the checkbox list filters on. */
  columnId: string;
  /** Button text, e.g. "Status". */
  label: string;
  /** Fixed option order; defaults to the values present, most common first. */
  order?: string[];
}

export interface DataTableProps<T> {
  columns: ColumnDef<T>[];
  data: readonly T[];
  getRowId?: (row: T, index: number) => string;
  /** Text one filter box matches against. Turns the filter input on. */
  searchText?: (row: T) => string;
  /** "Filter by name or title..." */
  searchPlaceholder?: string;
  facet?: DataTableFacet;
  /** Checkbox column and a bulk action slot that shows while rows are selected. */
  selectable?: boolean;
  bulkActions?: (rows: T[], clear: () => void) => ReactNode;
  /** Ellipsis menu at the end of each row. */
  rowActions?: (row: T) => DataTableRowAction[];
  onRowClick?: (row: T) => void;
  /** Shown when nothing matches; tells the rep what to do next. */
  emptyMessage?: ReactNode;
  pageSize?: number;
  initialSorting?: SortingState;
  initialHidden?: VisibilityState;
  /** Hide the View menu (for two- or three-column tables). */
  hideViewOptions?: boolean;
  /** Extra controls at the end of the toolbar. */
  toolbar?: ReactNode;
  /** Accessible table name. */
  label?: string;
  className?: string;
}

const PAGE_SIZES = [5, 10, 25, 50];

const facetFilter: FilterFn<unknown> = (row, columnId, value: string[]) => !value?.length || value.includes(String(row.getValue(columnId) ?? ""));

function columnLabel<T>(col: { id: string; columnDef: ColumnDef<T> }): string {
  if (col.columnDef.meta?.label) return col.columnDef.meta.label;
  if (typeof col.columnDef.header === "string") return col.columnDef.header;
  return col.id;
}

function isInteractive(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && !!target.closest("a,button,input,label,[role=checkbox],[role=menuitem],[data-no-row-click]");
}

function RowActions({ actions }: { actions: DataTableRowAction[] }) {
  if (!actions.length) return null;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <div className="flex justify-end">
          <Button size="icon" variant="ghost" className="shadow-none" aria-label="Row actions">
            <Ellipsis size={16} strokeWidth={2} aria-hidden="true" />
          </Button>
        </div>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-auto min-w-44">
        <DropdownMenuGroup>
          {actions.map((a, i) => (
            <div key={a.label}>
              {a.separated && i > 0 ? <DropdownMenuSeparator /> : null}
              {a.href ? (
                <DropdownMenuItem asChild disabled={a.disabled} variant={a.destructive ? "destructive" : "default"}>
                  <a href={a.href} target={a.external ? "_blank" : undefined} rel={a.external ? "noreferrer" : undefined}>
                    {a.label}
                  </a>
                </DropdownMenuItem>
              ) : (
                <DropdownMenuItem disabled={a.disabled} onSelect={a.onSelect} variant={a.destructive ? "destructive" : "default"}>
                  {a.label}
                </DropdownMenuItem>
              )}
            </div>
          ))}
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function DataTable<T>({
  columns,
  data,
  getRowId,
  searchText,
  searchPlaceholder = "Filter...",
  facet,
  selectable = false,
  bulkActions,
  rowActions,
  onRowClick,
  emptyMessage = "No results.",
  pageSize = 10,
  initialSorting = [],
  initialHidden = {},
  hideViewOptions = false,
  toolbar,
  label,
  className,
}: DataTableProps<T>) {
  const id = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [sorting, setSorting] = useState<SortingState>(initialSorting);
  const [columnFilters, setColumnFilters] = useState<ColumnFiltersState>([]);
  const [columnVisibility, setColumnVisibility] = useState<VisibilityState>(initialHidden);
  const [rowSelection, setRowSelection] = useState({});
  const [pagination, setPagination] = useState<PaginationState>({ pageIndex: 0, pageSize });

  const searched = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || !searchText) return data as T[];
    const terms = q.split(/\s+/);
    return (data as T[]).filter((r) => {
      const hay = searchText(r).toLowerCase();
      return terms.every((t) => hay.includes(t));
    });
  }, [data, query, searchText]);

  const allColumns = useMemo<ColumnDef<T>[]>(() => {
    const cols: ColumnDef<T>[] = columns.map((c) => (facet && (c.id === facet.columnId || ("accessorKey" in c && c.accessorKey === facet.columnId)) ? { ...c, filterFn: facetFilter as FilterFn<T> } : c));
    if (selectable) {
      cols.unshift({
        id: "select",
        header: ({ table }) => (
          <Checkbox
            checked={table.getIsAllPageRowsSelected() || (table.getIsSomePageRowsSelected() && "indeterminate")}
            onCheckedChange={(v) => table.toggleAllPageRowsSelected(!!v)}
            aria-label="Select all rows on this page"
          />
        ),
        cell: ({ row }) => <Checkbox checked={row.getIsSelected()} onCheckedChange={(v) => row.toggleSelected(!!v)} aria-label="Select row" />,
        size: 36,
        enableSorting: false,
        enableHiding: false,
      });
    }
    if (rowActions) {
      cols.push({
        id: "actions",
        header: () => <span className="sr-only">Actions</span>,
        cell: ({ row }) => <RowActions actions={rowActions(row.original)} />,
        size: 56,
        enableSorting: false,
        enableHiding: false,
        meta: { className: "py-1" },
      });
    }
    return cols;
  }, [columns, facet, selectable, rowActions]);

  const table = useReactTable<T>({
    data: searched,
    columns: allColumns,
    getRowId: getRowId ? (r, i) => getRowId(r, i) : undefined,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    getFacetedUniqueValues: getFacetedUniqueValues(),
    onSortingChange: setSorting,
    onColumnFiltersChange: setColumnFilters,
    onColumnVisibilityChange: setColumnVisibility,
    onRowSelectionChange: setRowSelection,
    onPaginationChange: setPagination,
    enableRowSelection: selectable,
    enableSortingRemoval: false,
    state: { sorting, columnFilters, columnVisibility, rowSelection, pagination },
  });

  const facetColumn = facet ? table.getColumn(facet.columnId) : undefined;
  const facetCounts = facetColumn?.getFacetedUniqueValues();
  const facetOptions = useMemo(() => {
    if (!facetCounts) return [] as string[];
    const present = [...facetCounts.keys()].map(String).filter(Boolean);
    if (facet?.order) return [...facet.order.filter((o) => present.includes(o)), ...present.filter((p) => !facet.order!.includes(p))];
    return present.sort((a, b) => (facetCounts.get(b) ?? 0) - (facetCounts.get(a) ?? 0) || a.localeCompare(b));
  }, [facetCounts, facet]);
  const facetSelected = (facetColumn?.getFilterValue() as string[] | undefined) ?? [];
  const toggleFacet = (value: string, checked: boolean) => {
    const next = checked ? [...facetSelected, value] : facetSelected.filter((v) => v !== value);
    facetColumn?.setFilterValue(next.length ? next : undefined);
  };

  const filteredCount = table.getFilteredRowModel().rows.length;
  const { pageIndex, pageSize: size } = table.getState().pagination;
  const from = filteredCount === 0 ? 0 : pageIndex * size + 1;
  const to = Math.min(filteredCount, (pageIndex + 1) * size);
  const showPager = filteredCount > Math.min(pageSize, size);
  const selected = table.getSelectedRowModel().rows;
  const hideable = table.getAllColumns().filter((c) => c.getCanHide());
  const showView = !hideViewOptions && hideable.length > 1;
  const showToolbar = !!searchText || !!facet || showView || !!toolbar || (selectable && selected.length > 0);
  const total = table.getVisibleLeafColumns().reduce((s, c) => s + (c.columnDef.meta?.grow ? Math.max(c.getSize(), 220) : c.getSize()), 0);

  const sortKey = (e: KeyboardEvent, toggle: ((e: unknown) => void) | undefined) => {
    if (toggle && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      toggle(e);
    }
  };

  return (
    <div className={cn("min-w-0 space-y-3", className)}>
      {showToolbar ? (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1">
            {searchText ? (
              <div className="relative w-full sm:w-64">
                <Input
                  id={`${id}-filter`}
                  ref={inputRef}
                  className={cn("peer h-7 rounded-[4px] border-transparent bg-notion-hover ps-8 text-[14px] shadow-none placeholder:text-muted-foreground/80 focus-visible:border-transparent focus-visible:bg-background focus-visible:ring-2 focus-visible:ring-ring/40", query && "pe-8")}
                  value={query}
                  onChange={(e) => {
                    setQuery(e.target.value);
                    table.setPageIndex(0);
                  }}
                  placeholder={searchPlaceholder}
                  type="text"
                  aria-label={searchPlaceholder.replace(/\.+$/, "")}
                />
                <div className="pointer-events-none absolute inset-y-0 start-0 flex items-center justify-center ps-2.5 text-muted-foreground/80 peer-disabled:opacity-50">
                  <ListFilter size={15} strokeWidth={2} aria-hidden="true" />
                </div>
                {query ? (
                  <button
                    type="button"
                    className="absolute inset-y-0 end-0 flex h-full w-8 items-center justify-center rounded-e-lg text-muted-foreground/80 outline-offset-2 transition-colors hover:text-foreground focus-visible:outline focus-visible:outline-2 focus-visible:outline-ring/70"
                    aria-label="Clear filter"
                    onClick={() => {
                      setQuery("");
                      inputRef.current?.focus();
                    }}
                  >
                    <CircleX size={15} strokeWidth={2} aria-hidden="true" />
                  </button>
                ) : null}
              </div>
            ) : null}
            {facet && facetColumn && facetOptions.length > 1 ? (
              <Popover>
                <PopoverTrigger asChild>
                  <Button variant="ghost" className={TOOL}>
                    <Filter className="-ms-0.5 opacity-60" size={15} strokeWidth={2} aria-hidden="true" />
                    {facet.label}
                    {facetSelected.length > 0 ? (
                      <span className="-me-1 ms-1 inline-flex h-[18px] max-h-full items-center rounded-[3px] bg-tag-blue px-1 font-[inherit] text-[11px] font-medium text-tag-blue-foreground">
                        {facetSelected.length}
                      </span>
                    ) : null}
                  </Button>
                </PopoverTrigger>
                <PopoverContent className="w-auto min-w-44 p-3" align="start">
                  <div className="space-y-3">
                    <div className="text-xs font-medium text-muted-foreground">{facet.label}</div>
                    <div className="space-y-3">
                      {facetOptions.map((value, i) => (
                        <div key={value} className="flex items-center gap-2">
                          <Checkbox id={`${id}-facet-${i}`} checked={facetSelected.includes(value)} onCheckedChange={(c) => toggleFacet(value, c === true)} />
                          <Label htmlFor={`${id}-facet-${i}`} className="flex grow justify-between gap-3 text-[13px] font-normal">
                            {value} <span className="num ms-2 text-xs text-muted-foreground">{facetCounts?.get(value)}</span>
                          </Label>
                        </div>
                      ))}
                    </div>
                    {facetSelected.length ? (
                      <Button variant="ghost" size="sm" className="w-full" onClick={() => facetColumn.setFilterValue(undefined)}>
                        Show all
                      </Button>
                    ) : null}
                  </div>
                </PopoverContent>
              </Popover>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {selectable && selected.length > 0 && bulkActions ? (
              <div className="flex items-center gap-2">
                <span className="num text-[12.5px] text-muted-foreground">{selected.length} selected</span>
                {bulkActions(
                  selected.map((r) => r.original),
                  () => table.resetRowSelection(),
                )}
              </div>
            ) : null}
            {toolbar}
            {showView ? (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" className={TOOL}>
                    <Columns3 className="-ms-0.5 opacity-60" size={15} strokeWidth={2} aria-hidden="true" />
                    View
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-auto min-w-40">
                  <DropdownMenuLabel className="text-xs text-muted-foreground">Show columns</DropdownMenuLabel>
                  {hideable.map((c) => (
                    <DropdownMenuCheckboxItem key={c.id} checked={c.getIsVisible()} onCheckedChange={(v) => c.toggleVisibility(!!v)} onSelect={(e) => e.preventDefault()}>
                      {columnLabel(c)}
                    </DropdownMenuCheckboxItem>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
            ) : null}
          </div>
        </div>
      ) : null}

      <div className="bg-background">
        <Table className="dt table-fixed text-[14px]" style={{ minWidth: total }} aria-label={label}>
          <TableHeader>
            {table.getHeaderGroups().map((hg) => (
              <TableRow key={hg.id} className="border-y border-border hover:bg-transparent">
                {hg.headers.map((header, hi) => {
                  const meta = header.column.columnDef.meta;
                  // Every Notion property shows its type icon: the explicit one, else Aa for the first column and a text icon after.
                  const firstData = hg.headers.findIndex((h) => typeof h.column.columnDef.header === "string");
                  const propType: DataTablePropType | undefined =
                    meta?.type ?? (typeof header.column.columnDef.header === "string" ? (hi === firstData ? "title" : "text") : undefined);
                  const canSort = header.column.getCanSort();
                  const dir = header.column.getIsSorted();
                  return (
                    <TableHead
                      key={header.id}
                      style={meta?.grow ? undefined : { width: `${header.getSize()}px` }}
                      className={cn("h-[34px] border-border px-2 text-[13px] font-normal text-muted-foreground [&:not(:first-child)]:border-s", meta?.headerClassName)}
                      aria-sort={dir === "asc" ? "ascending" : dir === "desc" ? "descending" : canSort ? "none" : undefined}
                    >
                      {header.isPlaceholder ? null : canSort ? (
                        <div
                          className="flex h-full cursor-pointer select-none items-center justify-between gap-2"
                          onClick={header.column.getToggleSortingHandler()}
                          onKeyDown={(e) => sortKey(e, header.column.getToggleSortingHandler())}
                          tabIndex={0}
                          role="button"
                        >
                          <span className="flex min-w-0 items-center gap-1.5">
                            {propType ? <PropIcon type={propType} /> : null}
                            <span className="truncate">{flexRender(header.column.columnDef.header, header.getContext())}</span>
                          </span>
                          {dir === "asc" ? (
                            <ChevronUp className="shrink-0 opacity-60" size={16} strokeWidth={2} aria-hidden="true" />
                          ) : dir === "desc" ? (
                            <ChevronDown className="shrink-0 opacity-60" size={16} strokeWidth={2} aria-hidden="true" />
                          ) : null}
                        </div>
                      ) : (
                        <span className="flex min-w-0 items-center gap-1.5">
                          {propType ? <PropIcon type={propType} /> : null}
                          {flexRender(header.column.columnDef.header, header.getContext())}
                        </span>
                      )}
                    </TableHead>
                  );
                })}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody className="[&_tr:last-child]:border-b">
            {table.getRowModel().rows.length ? (
              table.getRowModel().rows.map((row: Row<T>) => (
                <TableRow
                  key={row.id}
                  data-state={row.getIsSelected() ? "selected" : undefined}
                  className={cn("border-b border-border hover:bg-notion-hover data-[state=selected]:bg-brand-soft", onRowClick && "cursor-pointer")}
                  onClick={onRowClick ? (e) => !isInteractive(e.target) && onRowClick(row.original) : undefined}
                >
                  {row.getVisibleCells().map((cell) => (
                    <TableCell key={cell.id} className={cn("border-border px-2 py-2 [&:not(:first-child)]:border-s", cell.column.columnDef.meta?.className)}>
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </TableCell>
                  ))}
                </TableRow>
              ))
            ) : (
              <TableRow className="border-b border-border hover:bg-transparent">
                <TableCell colSpan={table.getVisibleLeafColumns().length} className="h-24 text-center text-muted-foreground">
                  {emptyMessage}
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>

      {showPager ? (
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
          <div className="flex items-center gap-2">
            <Label htmlFor={`${id}-size`} className="whitespace-nowrap text-[12.5px] font-normal text-muted-foreground max-sm:sr-only">
              Rows per page
            </Label>
            <Select value={String(size)} onValueChange={(v) => table.setPageSize(Number(v))}>
              <SelectTrigger id={`${id}-size`} size="sm" className="h-7 w-fit whitespace-nowrap border-transparent bg-transparent text-[13px] shadow-none hover:bg-notion-hover">
                <SelectValue placeholder="Rows" />
              </SelectTrigger>
              <SelectContent className="[&_*[role=option]>span]:end-2 [&_*[role=option]>span]:start-auto [&_*[role=option]]:pe-8 [&_*[role=option]]:ps-2">
                {PAGE_SIZES.map((n) => (
                  <SelectItem key={n} value={String(n)}>
                    {n}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="flex grow justify-end whitespace-nowrap text-[12.5px] text-muted-foreground">
            <p className="num whitespace-nowrap" aria-live="polite">
              <span className="text-foreground">
                {from}-{to}
              </span>{" "}
              of <span className="text-foreground">{filteredCount}</span>
            </p>
          </div>
          <Pagination className="mx-0 w-auto">
            <PaginationContent>
              <PaginationItem>
                <Button size="icon" variant="ghost" className="size-7 rounded-[4px] text-muted-foreground hover:bg-notion-hover disabled:pointer-events-none disabled:opacity-40" onClick={() => table.firstPage()} disabled={!table.getCanPreviousPage()} aria-label="Go to first page">
                  <ChevronFirst size={16} strokeWidth={2} aria-hidden="true" />
                </Button>
              </PaginationItem>
              <PaginationItem>
                <Button size="icon" variant="ghost" className="size-7 rounded-[4px] text-muted-foreground hover:bg-notion-hover disabled:pointer-events-none disabled:opacity-40" onClick={() => table.previousPage()} disabled={!table.getCanPreviousPage()} aria-label="Go to previous page">
                  <ChevronLeft size={16} strokeWidth={2} aria-hidden="true" />
                </Button>
              </PaginationItem>
              <PaginationItem>
                <Button size="icon" variant="ghost" className="size-7 rounded-[4px] text-muted-foreground hover:bg-notion-hover disabled:pointer-events-none disabled:opacity-40" onClick={() => table.nextPage()} disabled={!table.getCanNextPage()} aria-label="Go to next page">
                  <ChevronRight size={16} strokeWidth={2} aria-hidden="true" />
                </Button>
              </PaginationItem>
              <PaginationItem>
                <Button size="icon" variant="ghost" className="size-7 rounded-[4px] text-muted-foreground hover:bg-notion-hover disabled:pointer-events-none disabled:opacity-40" onClick={() => table.lastPage()} disabled={!table.getCanNextPage()} aria-label="Go to last page">
                  <ChevronLast size={16} strokeWidth={2} aria-hidden="true" />
                </Button>
              </PaginationItem>
            </PaginationContent>
          </Pagination>
        </div>
      ) : null}
    </div>
  );
}

export default DataTable;
