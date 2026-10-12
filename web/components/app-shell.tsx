"use client";

import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import { ChevronsLeft, FileText, LogOut, Menu, Search, X } from "lucide-react";
import { SkyToggle } from "@/components/ui/sky-toggle";
import { CommandPalette, useGlobalShortcuts } from "./command-palette";
import { ComboKbd } from "@/components/ui/kbd-combo";
import {
  Sidebar,
  SidebarContent,
  SidebarDrawer,
  SidebarFooter,
  SidebarGroup,
  SidebarHeader,
  SidebarMenuItem,
  SidebarProvider,
  useSidebar,
} from "@/components/notion/notion-sidebar";
import { Tree, type TreeNode } from "@/components/notion/notion-tree";
import { CompanyLogo } from "@/components/company-logo";
import { Navbar, NavbarBreadcrumbs, NavbarItem, type NavCrumb } from "@/components/notion/notion-navbar";
import { api, type AccountRow, type CustomerRow, type HealthPayload } from "@/lib/api";
import { useDataMode } from "@/lib/use-api";
import { useCurrentRep } from "@/lib/current-rep";
import { fetchBackground } from "@/lib/me";
import { ADMIN_ID } from "@/lib/session";
import { Face } from "@/components/person-face";
import { navItemFor, navItems, SUBPAGE_EMOJI } from "@/lib/nav";
import { useTracker } from "@/lib/use-tracker";
import { titleCase } from "@/lib/format";
import { cn } from "@/lib/utils";

/** The Cog mark: a "C" on an ink tile, the way Notion shows a workspace icon. Mirrors public/favicon.svg. */
export function CogMark({ className }: { className?: string }) {
  return (
    <span className={cn("flex size-[22px] shrink-0 items-center justify-center rounded-[5px] bg-foreground text-background", className)} aria-hidden="true">
      <svg viewBox="0 0 32 32" className="size-[15px]" fill="none">
        <path d="M21.6 11.2a7 7 0 1 0 0 9.6" stroke="currentColor" strokeWidth="3.6" strokeLinecap="round" />
      </svg>
    </span>
  );
}

/** Small yellow tag shown in the top bar while the client reads from the static export. */
export function ReadOnlyPill(_props: { className?: string }) {
  // The static export is the same research the live console shows, so it carries no label; writes still say
  // "read-only" when attempted.
  return null;
}

/** Accounts and customers, fetched once for the page tree and the breadcrumb names. */
interface Workspace {
  accounts: AccountRow[];
  customers: CustomerRow[];
}
const WorkspaceContext = createContext<Workspace>({ accounts: [], customers: [] });
export const useWorkspace = () => useContext(WorkspaceContext);

function useWorkspaceData(enabled: boolean): Workspace {
  const mode = useDataMode();
  const [accounts, setAccounts] = useState<AccountRow[]>([]);
  const [customers, setCustomers] = useState<CustomerRow[]>([]);
  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    api.accounts().then((a) => alive && setAccounts(a)).catch(() => undefined);
    api.customers().then((c) => alive && setCustomers(c.customers)).catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [enabled, mode]);
  return useMemo(() => ({ accounts, customers }), [accounts, customers]);
}

/** Only speaks up when something is off: demo data, or the research API not answering. */
function StatusLine() {
  const mode = useDataMode();
  const [health, setHealth] = useState<HealthPayload | null | "down">(null);
  useEffect(() => {
    if (mode === "static") return;
    let alive = true;
    const tick = () =>
      api
        .health()
        .then((h) => alive && setHealth(h))
        .catch(() => alive && setHealth("down"));
    tick();
    const id = setInterval(tick, 30000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [mode]);
  if (mode === "static") return null;
  if (health !== "down") return null;
  return (
    <div className="mx-1 flex h-[27px] items-center gap-2 px-2 text-[12px] text-muted-foreground" title="The research API is not answering. Saved accounts still open.">
      <span className="size-1.5 shrink-0 rounded-full bg-danger" />
      <span className="truncate">Research service offline</span>
    </div>
  );
}

/** The day/night switch (components/ui/sky-toggle): sun for light, moon for dark. It sets an explicit theme, so
 *  the "system" setting is left behind once touched; the row's label says which is on. */
function ThemeItem() {
  const { resolvedTheme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  const dark = mounted && resolvedTheme === "dark";
  return (
    <div className="flex items-center justify-between gap-2 px-2 py-1.5">
      <span className="text-[13px] text-sidebar-foreground/80">{dark ? "Dark" : "Light"} mode</span>
      <SkyToggle checked={dark} onChange={(on) => setTheme(on ? "dark" : "light")} size={11} />
    </div>
  );
}

/** The signed-in rep's LinkedIn photo from their background, or null (no background, admin, or offline). */
function useRepPhoto(id: string | null): string | null {
  const [photo, setPhoto] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    setPhoto(null);
    // The admin login has no background file; asking for one only logs a 404 in the console.
    if (!id || id === ADMIN_ID) return;
    fetchBackground(id)
      .then((bg) => alive && setPhoto(bg && !bg.placeholder ? bg.photo_url : null))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [id]);
  return photo;
}

/** The rep's face and name (opens Your voice), then Sign out. */
function RepFooter() {
  const { id, name } = useCurrentRep();
  const photo = useRepPhoto(id);
  const pathname = usePathname() ?? "/";
  if (!id) return null;
  const href = navItems(id).find((n) => n.label === "Your voice")!.href;
  return (
    <>
      <SidebarMenuItem
        href={href}
        selected={pathname === href}
        title={`Signed in as ${name ?? "you"}`}
        icon={<Face name={name ?? "?"} src={photo} size={20} className="text-[9px]" />}
        label={<span className="text-foreground">{name ?? "Signed in"}</span>}
      />
      <SidebarMenuItem icon={<LogOut strokeWidth={1.75} />} label="Sign out" onClick={() => window.location.assign("/api/logout")} />
    </>
  );
}

function SidebarBody({ onSearch, phone }: { onSearch: () => void; phone?: boolean }) {
  const pathname = usePathname() ?? "/";
  const { id: repId } = useCurrentRep();
  const { accounts } = useWorkspace();
  const { setOpen, setOpenMobile } = useSidebar();
  const { newCount } = useTracker();

  const items = navItems(repId);
  const nodes: TreeNode[] = items
    .filter((p) => p.group === "main")
    .map((p) => {
      const node: TreeNode = { id: p.label, label: p.label, icon: p.emoji, href: p.href, selected: p.href === pathname || (p.match(pathname) && !/^\/(accounts|runs)\/./.test(pathname)) };
      if (p.href === "/" && newCount) {
        node.badge = (
          <span className="num inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-primary px-1.5 text-[11px] font-semibold text-primary-foreground" title={`${newCount} new updates on companies you track`}>
            {newCount}
          </span>
        );
      }
      if (p.href === "/accounts") {
        node.children = accounts.map((a) => ({
          id: a.account.domain,
          label: a.account.name ?? a.account.domain,
          icon: <CompanyLogo domain={a.account.domain} name={a.account.name ?? a.account.domain} size="xs" className="rounded-[4px]" />,
          href: `/accounts/${a.account.domain}`,
          selected: pathname === `/accounts/${a.account.domain}`,
        }));
        node.emptyLabel = "No accounts yet";
      }
      return node;
    });
  /* Reference pages stay reachable but out of the way: one collapsed "More" row. */
  const more: TreeNode = {
    id: "more",
    label: "More",
    icon: "⋯",
    href: "#",
    folder: true,
    children: items
      .filter((p) => p.group === "more")
      .map((p) => ({ id: p.label, label: p.label, icon: p.emoji, href: p.href, selected: p.match(pathname) && !/^\/customers\/./.test(pathname) })),
  };
  return (
    <>
      <SidebarHeader>
        <div className="group/ws mx-1 flex h-[30px] items-center gap-2 rounded-md px-2">
          <Link href="/" prefetch={false} className="flex min-w-0 flex-1 items-center gap-2">
            <CogMark />
            <span className="truncate text-[14px] font-medium text-foreground">Cog</span>
            <span className="truncate text-[12px] text-muted-foreground">Account research</span>
          </Link>
          <button
            type="button"
            aria-label="Close sidebar"
            title={phone ? "Close" : "Close sidebar (Ctrl+\\)"}
            onClick={() => (phone ? setOpenMobile(false) : setOpen(false))}
            className="flex size-6 shrink-0 items-center justify-center rounded-sm text-notion-icon opacity-0 transition-opacity hover:bg-notion-selected focus-visible:opacity-100 group-hover/ws:opacity-100 [@media(hover:none)]:opacity-100"
          >
            {phone ? <X className="size-4" /> : <ChevronsLeft className="size-4" />}
          </button>
        </div>
        <SidebarMenuItem icon={<Search strokeWidth={1.75} />} label="Search" onClick={() => { if (phone) setOpenMobile(false); onSearch(); }} trailing={phone ? null : <ComboKbd size="sm" keys={["⌘", "K"]} className="text-muted-foreground" />} />
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup label="Workspace">
          <Tree nodes={nodes} label="Pages" />
        </SidebarGroup>
        <SidebarGroup className="mt-3">
          <Tree nodes={[more]} label="More pages" />
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter>
        <StatusLine />
        <ThemeItem />
        <RepFooter />
      </SidebarFooter>
    </>
  );
}

function useCrumbs(): NavCrumb[] {
  const pathname = usePathname() ?? "/";
  const { id: repId } = useCurrentRep();
  const { accounts, customers } = useWorkspace();
  if (pathname.startsWith("/onboarding")) return [{ label: "Set up your profile", icon: SUBPAGE_EMOJI.onboarding }];
  const page = navItemFor(pathname, repId);
  if (!page) return [];
  const root: NavCrumb = { label: page.label, href: page.href, icon: page.emoji };
  const seg = pathname.split("/").filter(Boolean);
  if (seg[0] === "accounts" && seg[1]) {
    const domain = decodeURIComponent(seg[1]);
    const a = accounts.find((x) => x.account.domain === domain);
    return [root, { label: a?.account.name ?? domain, icon: <CompanyLogo domain={domain} name={a?.account.name ?? domain} size="xs" className="rounded-[4px]" /> }];
  }
  if (seg[0] === "runs") return [root, { label: "Research run", icon: SUBPAGE_EMOJI.run }];
  if (seg[0] === "customers" && seg[1]) {
    const c = customers.find((x) => x.slug === seg[1]);
    return [root, { label: c?.name ?? titleCase(decodeURIComponent(seg[1]).replace(/[-_]/g, " ")), icon: <FileText strokeWidth={1.75} /> }];
  }
  return [root];
}

function TopBar({ onSearch }: { onSearch: () => void }) {
  const crumbs = useCrumbs();
  const { open, openMobile, toggle } = useSidebar();
  return (
    <header className="sticky top-0 z-30 bg-background">
      <Navbar aria-label="Page">
        <NavbarItem
          hint={openMobile ? "Close menu" : "Open sidebar"}
          aria-expanded={openMobile}
          aria-controls="sidebar-drawer"
          onClick={toggle}
          className={cn("w-7 px-0 text-notion-icon", open && "md:hidden")}
        >
          {openMobile ? <X /> : <Menu />}
        </NavbarItem>
        <NavbarBreadcrumbs crumbs={crumbs} />
        <ReadOnlyPill />
        <NavbarItem hint="Search" onClick={onSearch} className="w-7 px-0 text-notion-icon">
          <Search />
        </NavbarItem>
      </Navbar>
    </header>
  );
}

/** Close the phone drawer whenever the route changes. */
function CloseDrawerOnNavigate() {
  const pathname = usePathname();
  const { setOpenMobile } = useSidebar();
  useEffect(() => setOpenMobile(false), [pathname, setOpenMobile]);
  return null;
}

/** The network map (/reps/<id>/network) keeps the GTM OS look: its own tokens (.gtmos), full width. */
const isNetwork = (p: string) => /^\/reps\/[^/]+\/network(?:\/map)?\/?$/.test(p);

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "/";
  const [paletteOpen, setPaletteOpen] = useState(false);
  const bare = pathname === "/login";
  useGlobalShortcuts({ openPalette: () => setPaletteOpen(true), enabled: !bare });
  const workspace = useWorkspaceData(!bare);

  if (bare) return <>{children}</>;

  const search = () => setPaletteOpen(true);
  const network = isNetwork(pathname);

  return (
    <WorkspaceContext.Provider value={workspace}>
      <SidebarProvider>
        <CloseDrawerOnNavigate />
        <div className="flex min-h-dvh w-full bg-background">
          <Sidebar label="Workspace">
            <SidebarBody onSearch={search} />
          </Sidebar>
          <div className="flex min-w-0 flex-1 flex-col">
            <TopBar onSearch={search} />
            <SidebarDrawer label="Workspace">
              <SidebarBody phone onSearch={search} />
            </SidebarDrawer>
            {network ? (
              <main className="gtmos min-h-[calc(100dvh-44px)] w-full min-w-0 flex-1 px-4 pb-6 pt-6 sm:px-6">
                <div className="mx-auto w-full max-w-[1400px]">{children}</div>
              </main>
            ) : (
              <main className="mx-auto w-full min-w-0 max-w-[1200px] px-4 pb-24 pt-6 sm:px-10 sm:pt-10 xl:px-16">{children}</main>
            )}
          </div>
        </div>
        <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
      </SidebarProvider>
    </WorkspaceContext.Provider>
  );
}
