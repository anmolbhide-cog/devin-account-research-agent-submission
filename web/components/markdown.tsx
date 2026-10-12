"use client";

import { createElement, Fragment, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { ColumnDef } from "@tanstack/react-table";
import { cn } from "@/lib/utils";
import { CompanyLogo, domainForName } from "@/components/company-logo";
import { LOCAL_LOGOS } from "@/lib/logos.generated";
import { DataTable } from "@/components/data-table/data-table";
import { proseDates } from "@/lib/format";

/** Minimal hast shape (what react-markdown hands a component as `node`). */
type HNode = { type: string; value?: string; tagName?: string; properties?: Record<string, unknown>; children?: HNode[] };

function hText(n: HNode): string {
  if (n.type === "text") return n.value ?? "";
  return (n.children ?? []).map(hText).join("");
}

const INLINE = new Set(["a", "strong", "em", "code", "del", "br", "span", "sup", "sub"]);

/** Renders a table cell's inline markdown (links, bold, code) back to React. */
function hRender(n: HNode, key: number): ReactNode {
  if (n.type === "text") return n.value ?? "";
  if (n.type !== "element" || !n.tagName) return null;
  const kids = (n.children ?? []).map(hRender);
  if (!INLINE.has(n.tagName)) return createElement(Fragment, { key }, ...kids);
  if (n.tagName === "a") {
    const href = String(n.properties?.href ?? "");
    return createElement("a", { key, href, target: href.startsWith("http") ? "_blank" : undefined, rel: "noreferrer", className: "text-brand hover:underline" }, ...kids);
  }
  if (n.tagName === "br") return createElement("br", { key });
  return createElement(n.tagName, { key }, ...kids);
}

function findAll(n: HNode, tag: string): HNode[] {
  if (n.tagName === tag) return [n];
  return (n.children ?? []).flatMap((c) => findAll(c, tag));
}

type MdRow = { cells: HNode[]; text: string[] };

/** A markdown table drawn with the shared DataTable: sortable headers, a filter box once it is long, paging. */
function MarkdownTable({ node, logoCells }: { node: HNode; logoCells: boolean }) {
  const rows = findAll(node, "tr");
  const headRow = rows.find((r) => (r.children ?? []).some((c) => c.tagName === "th")) ?? null;
  const headers = headRow ? (headRow.children ?? []).filter((c) => c.tagName === "th").map(hText) : [];
  const body: MdRow[] = rows
    .filter((r) => r !== headRow)
    .map((r) => {
      const cells = (r.children ?? []).filter((c) => c.tagName === "td");
      return { cells, text: cells.map(hText) };
    });
  const n = Math.max(headers.length, ...body.map((r) => r.cells.length));
  const columns: ColumnDef<MdRow>[] = Array.from({ length: n }, (_, i) => ({
    id: `c${i}`,
    header: headers[i] || " ",
    accessorFn: (r: MdRow) => {
      const t = r.text[i] ?? "";
      const num = Number(t.replace(/[,%x×$]/g, ""));
      return t.trim() !== "" && Number.isFinite(num) ? num : t;
    },
    size: Math.min(260, Math.max(96, 7.5 * Math.min(48, Math.max((headers[i] ?? "").length + 4, ...body.map((r) => (r.text[i] ?? "").length))))),
    meta: { label: headers[i] || `Column ${i + 1}`, className: "align-top whitespace-normal" },
    cell: ({ row }) => {
      const cell = row.original.cells[i];
      if (!cell) return null;
      const content = (cell.children ?? []).map(hRender);
      const d = logoCells ? cellCompany(row.original.text[i] ?? "") : null;
      return d ? (
        <span className="inline-flex items-center gap-1.5">
          <CompanyLogo domain={d} name={row.original.text[i]} className="size-5 text-[10px] [&>img]:size-3.5" />
          {content}
        </span>
      ) : (
        <>{content}</>
      );
    },
  }));
  return (
    <div className="not-prose not-italic my-3">
      <DataTable
        columns={columns}
        data={body}
        searchText={body.length > 10 ? (r) => r.text.join(" ") : undefined}
        hideViewOptions={n <= 4}
        pageSize={body.length > 25 ? 25 : 50}
      />
    </div>
  );
}

/** The company a table cell names, when it is only a company: a customer slug ("nubank"), a domain, or "ctrl:<domain>". */
function cellCompany(text: string): string | null {
  const t = text.trim().replace(/^ctrl:/, "").toLowerCase();
  if (!t || t.length > 60) return null;
  if (LOCAL_LOGOS[t]) return t;
  return domainForName(t);
}

/** Drops inline evidence citations such as "[24749a683ff91a56]" or "[a1b2..., c3d4...]": ids mean nothing to a rep. */
function stripEvidenceIds(text: string): string {
  return text.replace(/\s?\[(?:[0-9a-f]{12,40}(?:\s*[,;]\s*)?)+\]/g, "");
}

export function Markdown({ children, className, logoCells = false }: { children: string; className?: string; logoCells?: boolean }) {
  return (
    <div className={cn("prose-ara", className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children: c }) => (
            <a href={href} target={href?.startsWith("http") ? "_blank" : undefined} rel="noreferrer">
              {c}
            </a>
          ),
          table: ({ node }) => <MarkdownTable node={node as unknown as HNode} logoCells={logoCells} />,
        }}
      >
        {proseDates(stripEvidenceIds(children))}
      </ReactMarkdown>
    </div>
  );
}
