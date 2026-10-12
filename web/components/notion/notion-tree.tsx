"use client";

/**
 * Tree, ported from notion-kit (https://github.com/steeeee0223/notion-kit), packages/ui/src/tree
 * (core/tree.tsx, presets/tree.tsx) and the sidebar doc-list preset. MIT License; see LICENSE.notion-kit.
 *
 * Notion's page tree: each row is a page icon and a title, indented 12px per level. A page that has
 * children swaps its icon for a disclosure chevron under the pointer (always tappable on touch screens);
 * an expanded page with nothing inside says so in muted text.
 */
import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { NotionPageIcon } from "./notion-page-icon";
import { SIDEBAR_ROW } from "./notion-sidebar";
import { cn } from "@/lib/utils";

export interface TreeNode {
  id: string;
  label: string;
  icon: ReactNode;
  href: string;
  selected?: boolean;
  /** Present (even empty) when the page can hold child pages. */
  children?: TreeNode[];
  /** Shown when the node is expanded and has no children. */
  emptyLabel?: string;
  /** A folder row (like "More"): the label toggles the children instead of opening a page. */
  folder?: boolean;
  /** Small trailing marker, e.g. a count of new updates. */
  badge?: ReactNode;
}

function hasSelected(node: TreeNode): boolean {
  return !!node.selected || !!node.children?.some(hasSelected);
}

export function TreeItem({ node, level = 0 }: { node: TreeNode; level?: number }) {
  const expandable = node.children !== undefined;
  const childSelected = !!node.children?.some(hasSelected);
  const [open, setOpen] = useState(childSelected);
  // Children arrive after mount (fetched); open when the current page turns out to be inside.
  useEffect(() => {
    if (childSelected) setOpen(true);
  }, [childSelected]);
  const indent = 8 + level * 12;
  return (
    <div role="treeitem" aria-level={level + 1} aria-expanded={expandable ? open : undefined} aria-selected={node.selected || undefined}>
      {/* the row lights up when the link or toggle inside it has keyboard focus, like the pointer hover does */}
      <div className={cn(SIDEBAR_ROW, "group/tree-row relative gap-1.5 p-0 has-[:focus-visible]:bg-notion-selected has-[:focus-visible]:text-foreground", node.selected && "bg-notion-selected text-foreground")} style={{ paddingLeft: indent }}>
        {expandable ? (
          <button
            type="button"
            aria-label={open ? `Collapse ${node.label}` : `Expand ${node.label}`}
            onClick={() => setOpen((o) => !o)}
            className="relative flex size-5 shrink-0 items-center justify-center rounded-sm hover:bg-notion-selected"
          >
            <NotionPageIcon icon={node.icon} className="transition-opacity group-hover/tree-row:opacity-0 [@media(hover:none)]:opacity-0" />
            <ChevronRight
              aria-hidden
              className={cn(
                "absolute size-4 text-notion-icon opacity-0 transition-[opacity,transform] group-hover/tree-row:opacity-100 [@media(hover:none)]:opacity-100",
                open && "rotate-90",
              )}
            />
          </button>
        ) : (
          <NotionPageIcon icon={node.icon} />
        )}
        {node.folder ? (
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            className="flex min-h-[27px] min-w-0 flex-1 items-center truncate pr-2 text-left outline-none focus-visible:underline max-md:min-h-[36px]"
          >
            <span className="truncate">{node.label}</span>
          </button>
        ) : (
          <Link
            href={node.href}
            prefetch={false}
            aria-current={node.selected ? "page" : undefined}
            className="flex min-h-[27px] min-w-0 flex-1 items-center truncate pr-2 outline-none focus-visible:underline max-md:min-h-[36px]"
            title={node.label}
          >
            <span className="truncate">{node.label}</span>
            {node.badge ? <span className="ml-auto pl-2">{node.badge}</span> : null}
          </Link>
        )}
      </div>
      {expandable && open ? (
        <div role="group">
          {node.children!.length ? (
            node.children!.map((c) => <TreeItem key={c.id} node={c} level={level + 1} />)
          ) : (
            <div className="mx-1 flex h-[27px] items-center text-[13px] text-muted-foreground" style={{ paddingLeft: indent + 26 }}>
              {node.emptyLabel ?? "No pages inside"}
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}

export function Tree({ nodes, label }: { nodes: TreeNode[]; label: string }) {
  return (
    <div role="tree" aria-label={label} className="flex flex-col gap-px">
      {nodes.map((n) => (
        <TreeItem key={n.id} node={n} />
      ))}
    </div>
  );
}
