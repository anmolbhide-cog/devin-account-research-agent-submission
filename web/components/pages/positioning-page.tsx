"use client";

/**
 * "What we say about Devin": the positioning knowledge base as a small Notion workspace.
 * A page tree on the left (a dropdown on phones), one document on the right, a status pill for
 * the latest source check, search across every page, and the sources behind a toggle at the end.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { ChevronDown, Search } from "lucide-react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { fmtDate } from "@/lib/format";
import { cn } from "@/lib/utils";
import { ErrorBanner, Loading } from "@/components/empty-state";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { NotionIconBlock } from "@/components/notion/notion-icon-block";
import { NotionPageHeading } from "@/components/notion/notion-page-heading";
import { NotionPageTree, NotionSidebarItem } from "@/components/notion/notion-page-tree";
import {
  bannedClaims,
  bannedGroups,
  kbPages,
  NEVER_SAY_FILE,
  parseKb,
  parseRefresh,
  PROOF_FILE,
  roughCount,
  slugMapFrom,
  sourceGroups,
  type CleanCtx,
  type KbPageMeta,
  type KbSection,
} from "@/components/positioning/kb";
import { KbDocument, sectionAnchor } from "@/components/positioning/kb-document";
import { KbNavContext } from "@/components/positioning/kb-prose";
import { KbSearch, type KbSearchHit } from "@/components/positioning/kb-search";
import { KbSources } from "@/components/positioning/kb-sources";
import { NeverSay } from "@/components/positioning/never-say";
import { RefreshStatus } from "@/components/positioning/refresh-status";

const WORKSPACE = "What we say about Devin";

function isTyping(t: EventTarget | null) {
  return t instanceof HTMLElement && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));
}

export function PositioningPage() {
  const { data, error, loading } = useApi(() => api.positioning(), []);
  const [contents, setContents] = useState<Record<string, string>>({});
  const [failed, setFailed] = useState<Record<string, true>>({});
  const [selected, setSelected] = useState<string | null>(null);
  const [openToggles, setOpenToggles] = useState<Record<string, Set<string>>>({});
  const [searchOpen, setSearchOpen] = useState(false);
  const [scrollTo, setScrollTo] = useState<string | null>(null);

  const pages = useMemo(() => kbPages((data?.files ?? []).map((f) => f.name)), [data]);
  const byFile = useMemo(() => Object.fromEntries(pages.map((p) => [p.file, p])) as Record<string, KbPageMeta>, [pages]);
  const page = pages.find((p) => p.id === selected) ?? null;

  // Every page is small (about 30 KB in all), so load them all once: switching is instant and search sees everything.
  useEffect(() => {
    if (!pages.length) return;
    let alive = true;
    for (const p of pages) {
      api
        .positioningFile(p.file)
        .then((f) => alive && setContents((c) => ({ ...c, [p.file]: f.content })))
        .catch(() => alive && setFailed((x) => ({ ...x, [p.file]: true })));
    }
    return () => {
      alive = false;
    };
  }, [pages]);

  // Open the page in the URL hash, else Our story.
  useEffect(() => {
    if (selected || !pages.length) return;
    const fromHash = typeof window !== "undefined" ? window.location.hash.replace(/^#/, "") : "";
    setSelected(pages.some((p) => p.id === fromHash) ? fromHash : pages[0].id);
  }, [pages, selected]);

  const go = useCallback(
    (id: string, sectionId: string | null = null) => {
      if (!pages.some((p) => p.id === id)) return;
      setSelected(id);
      try {
        window.history.replaceState(null, "", `#${id}`);
      } catch {
        /* ignore */
      }
      if (sectionId) {
        setOpenToggles((o) => ({ ...o, [id]: new Set([...(o[id] ?? []), sectionId]) }));
        setScrollTo(sectionAnchor(id, sectionId));
      } else {
        window.scrollTo({ top: 0 });
      }
    },
    [pages],
  );

  useEffect(() => {
    if (!scrollTo) return;
    const t = window.setTimeout(() => {
      document.getElementById(scrollTo)?.scrollIntoView({ block: "start", behavior: "smooth" });
      setScrollTo(null);
    }, 60);
    return () => window.clearTimeout(t);
  }, [scrollTo, selected]);

  // "/" searches these pages (⌘K stays the app-wide palette).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || isTyping(e.target)) return;
      e.preventDefault();
      setSearchOpen(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const ctx: CleanCtx = useMemo(() => ({ slugs: slugMapFrom(contents[PROOF_FILE]), pages: byFile }), [contents, byFile]);
  const claims = useMemo(() => bannedClaims(contents[NEVER_SAY_FILE], ctx), [contents, ctx]);
  const groups = useMemo(() => bannedGroups(data?.banned_words ?? []), [data]);

  const sections = useMemo(() => {
    const out: Record<string, KbSection[]> = {};
    for (const p of pages) {
      const md = contents[p.file];
      if (md !== undefined && p.file !== NEVER_SAY_FILE) out[p.id] = parseKb(md, ctx);
    }
    // The Never say page is drawn by its own component; give search the same claims and words.
    const never = pages.find((p) => p.file === NEVER_SAY_FILE);
    if (never) {
      const md = (lines: string[]) => [{ kind: "md" as const, text: lines.join("\n") }];
      out[never.id] = [
        { id: "claims", heading: "Claims we never make", blocks: md(claims.map((c) => `- ${c.claim}. ${c.reason}`)), long: false, warn: false, plain: "" },
        ...groups.map((g) => ({ id: "words", heading: `Words we never use: ${g.title}`, blocks: md([`- ${g.words.join(", ")}`]), long: false, warn: false, plain: "" })),
      ];
    }
    return out;
  }, [pages, contents, ctx, claims, groups]);
  const refresh = useMemo(() => parseRefresh(data?.proposed_diff, ctx), [data, ctx]);
  const sources = useMemo(() => sourceGroups(data?.manifest?.sources), [data]);
  const sourceCount = sources.reduce((n, g) => n + g.pages.length, 0);
  const updatedAt = data?.manifest ? String(data.manifest.generated_at ?? data.manifest.updated_at ?? data.manifest.date ?? "") : "";

  const updatedLine = [
    updatedAt || sourceCount ? `Updated${updatedAt ? ` ${fmtDate(updatedAt)}` : ""}${sourceCount ? ` from ${roughCount(sourceCount)} public sources` : ""}.` : null,
    "Drafts only say what is written here.",
  ]
    .filter(Boolean)
    .join(" ");

  const neverSayPage = page?.file === NEVER_SAY_FILE;
  const content = page ? contents[page.file] : undefined;
  const pageFailed = page ? failed[page.file] : false;

  return (
    <KbNavContext value={go}>
      <ErrorBanner error={error} />
      {loading && !data ? <Loading rows={6} /> : null}
      {data && !pages.length ? (
        <div className="mx-auto max-w-[720px] py-16 text-center">
          <div className="text-[40px]" aria-hidden="true">
            📭
          </div>
          <h1 className="mt-3 text-[22px] font-semibold">Nothing written yet</h1>
          <p className="mt-1 text-[15px] text-muted-foreground">The positioning pages have not been written yet. Drafts will stay generic until they are.</p>
        </div>
      ) : null}
      {data && pages.length ? (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[248px_minmax(0,1fr)] lg:gap-10">
          {/* Sidebar (desktop) */}
          <aside className="hidden lg:block">
            <div className="sticky top-6 space-y-3 rounded-[10px] bg-foreground/[0.025] p-2 dark:bg-white/[0.03]">
              <div className="flex items-center gap-2 px-2 pb-1 pt-1.5 text-[14px] font-semibold">
                <NotionIconBlock emoji="📚" />
                <span className="truncate">{WORKSPACE}</span>
              </div>
              <NotionSidebarItem
                icon={<Search className="size-4" />}
                label="Search"
                hint={<kbd className="rounded-[4px] border border-border px-1 font-sans text-[11px]">/</kbd>}
                onClick={() => setSearchOpen(true)}
              />
              <div>
                <div className="px-2 pb-1 text-[12px] font-medium text-muted-foreground">Pages</div>
                <NotionPageTree pages={pages} selected={selected} onSelect={(id) => go(id)} label="Positioning pages" />
              </div>
            </div>
          </aside>

          <div className="min-w-0">
            {/* Top bar: breadcrumb or page picker, status pill */}
            <div className="mb-8 flex items-center gap-2">
              <div className="min-w-0 flex-1">
                <div className="hidden items-center gap-1.5 text-[14px] text-muted-foreground lg:flex">
                  <span className="truncate">{WORKSPACE}</span>
                  <span aria-hidden="true">/</span>
                  {page ? (
                    <span className="flex min-w-0 items-center gap-1 text-foreground">
                      <NotionIconBlock emoji={page.icon} />
                      <span className="truncate">{page.title}</span>
                    </span>
                  ) : null}
                </div>
                <div className="flex items-center gap-1 lg:hidden">
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <button
                        type="button"
                        className="flex h-8 min-w-0 items-center gap-1.5 rounded-[6px] px-2 text-[14px] font-medium transition-colors hover:bg-foreground/[0.05]"
                        aria-label="Choose a page"
                      >
                        {page ? <NotionIconBlock emoji={page.icon} /> : null}
                        <span className="truncate">{page?.title ?? "Pages"}</span>
                        <ChevronDown className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                      </button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="start" className="w-[min(88vw,300px)]">
                      {pages.map((p) => (
                        <DropdownMenuItem key={p.id} onSelect={() => go(p.id)} className={cn("gap-2 text-[14px]", p.id === selected && "bg-foreground/[0.06] font-medium")}>
                          <NotionIconBlock emoji={p.icon} />
                          {p.title}
                        </DropdownMenuItem>
                      ))}
                    </DropdownMenuContent>
                  </DropdownMenu>
                  <button
                    type="button"
                    onClick={() => setSearchOpen(true)}
                    className="flex size-8 shrink-0 items-center justify-center rounded-[6px] text-muted-foreground transition-colors hover:bg-foreground/[0.05] hover:text-foreground"
                    aria-label="Search these pages"
                  >
                    <Search className="size-4" />
                  </button>
                </div>
              </div>
              <RefreshStatus status={refresh} />
            </div>

            <p className="mb-6 max-w-[720px] text-[13px] leading-[1.5] text-muted-foreground">{updatedLine}</p>

            {page ? (
              <article className="min-w-0 pb-6" aria-labelledby="kb-page-title">
                <div id="kb-page-title">
                  <NotionPageHeading icon={page.icon} title={page.title} subtitle={page.subtitle || undefined} className="mb-8 max-w-[720px]" />
                </div>
                {pageFailed ? (
                  <p className="max-w-[720px] text-[15px] text-muted-foreground">This page could not be loaded. Refresh to try again.</p>
                ) : content === undefined ? (
                  <Loading rows={6} className="max-w-[720px]" />
                ) : neverSayPage ? (
                  <NeverSay claims={claims} groups={groups} anchor={(sid) => sectionAnchor(page.id, sid)} />
                ) : (
                  <KbDocument
                    pageId={page.id}
                    pageTitle={page.title}
                    sections={sections[page.id] ?? []}
                    ctx={ctx}
                    open={openToggles[page.id] ?? new Set()}
                    onToggle={(sid, v) =>
                      setOpenToggles((o) => {
                        const next = new Set(o[page.id] ?? []);
                        if (v) next.add(sid);
                        else next.delete(sid);
                        return { ...o, [page.id]: next };
                      })
                    }
                  />
                )}
              </article>
            ) : null}

            <div className="mt-10 border-t border-border pt-4">
              <KbSources groups={sources} />
            </div>
          </div>
        </div>
      ) : null}
      <KbSearch
        open={searchOpen}
        onOpenChange={setSearchOpen}
        pages={pages}
        sections={sections}
        ctx={ctx}
        onPick={(h: KbSearchHit) => go(h.pageId, h.sectionId)}
      />
    </KbNavContext>
  );
}
