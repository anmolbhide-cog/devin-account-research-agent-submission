"use client";

/**
 * Notion-style prose for the positioning pages: 16px body, quiet headings, bullets, and source
 * URLs as small domain citations (the full link shows on hover). Links between pages navigate
 * inside the page through KbNavContext instead of following a hash.
 */

import { createContext, use, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { hostOf } from "@/lib/format";
import { cn } from "@/lib/utils";

export const KbNavContext = createContext<(id: string) => void>(() => {});

function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  return "";
}

/** A source link shown as its domain only; hover shows the full page. */
export function Citation({ href, className }: { href: string; className?: string }) {
  const host = hostOf(href);
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      title={href}
      className={cn(
        "group/cite mx-0.5 inline-flex max-w-full items-center whitespace-nowrap rounded-[4px] bg-foreground/[0.05] px-1.5 align-[1px] text-[11.5px] font-normal leading-[18px] text-muted-foreground no-underline transition-colors hover:bg-foreground/[0.09] hover:text-foreground",
        className,
      )}
    >
      <span className="truncate group-hover/cite:underline group-hover/cite:decoration-foreground/40 group-hover/cite:underline-offset-2">{host}</span>
    </a>
  );
}

function KbLink({ href, children }: { href?: string; children?: ReactNode }) {
  const navigate = use(KbNavContext);
  if (href?.startsWith("#kb-")) {
    const id = href.slice(4);
    return (
      <a
        href={`#${id}`}
        onClick={(e) => {
          e.preventDefault();
          navigate(id);
        }}
        className="font-medium text-foreground underline decoration-foreground/25 underline-offset-[3px] hover:decoration-foreground/60"
      >
        {children}
      </a>
    );
  }
  if (href && /^https?:\/\//.test(href)) {
    const label = textOf(children).trim();
    if (!label || label === href || label.replace(/\/$/, "") === href.replace(/\/$/, "") || /^https?:\/\//.test(label)) return <Citation href={href} />;
  }
  return (
    <a href={href} target="_blank" rel="noreferrer" className="underline decoration-foreground/25 underline-offset-[3px] hover:decoration-foreground/60">
      {children}
    </a>
  );
}

const BLOCK: Components = {
  a: ({ href, children }) => <KbLink href={href}>{children}</KbLink>,
  p: ({ children }) => <p className="my-1.5 leading-[1.65]">{children}</p>,
  ul: ({ children }) => <ul className="my-1.5 list-disc space-y-1 pl-6 marker:text-foreground/70">{children}</ul>,
  ol: ({ children }) => <ol className="my-1.5 list-decimal space-y-1 pl-6">{children}</ol>,
  li: ({ children }) => <li className="pl-1 leading-[1.65]">{children}</li>,
  h3: ({ children }) => <h3 className="mb-1 mt-5 text-[18px] font-semibold leading-snug">{children}</h3>,
  h4: ({ children }) => <h4 className="mb-1 mt-4 text-[16px] font-semibold">{children}</h4>,
  strong: ({ children }) => <strong className="font-semibold">{children}</strong>,
  code: ({ children }) => <code className="rounded-[4px] bg-foreground/[0.06] px-1 py-px font-mono text-[0.85em] text-[#eb5757] dark:text-[#ff7369]">{children}</code>,
  blockquote: ({ children }) => <blockquote className="my-2 border-l-[3px] border-foreground pl-4">{children}</blockquote>,
  table: () => null,
};

const INLINE: Components = { ...BLOCK, p: ({ children }) => <>{children}</> };

/** Body text: paragraphs and lists. */
export function KbProse({ children, className }: { children: string; className?: string }) {
  return (
    <div className={cn("text-[16px] text-foreground [overflow-wrap:anywhere]", className)}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={BLOCK}>
        {children}
      </ReactMarkdown>
    </div>
  );
}

/** One line of text (a table cell, a heading, a callout) with links and emphasis but no paragraph box. */
export function KbInline({ children }: { children: string }) {
  return (
    <ReactMarkdown remarkPlugins={[remarkGfm]} components={INLINE}>
      {children}
    </ReactMarkdown>
  );
}
