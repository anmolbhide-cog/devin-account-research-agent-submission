"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import { Play, SunMoon, BookMarked, LogOut } from "lucide-react";
import { CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList, CommandSeparator } from "@/components/ui/command";
import { SequenceKbd, ComboKbd } from "@/components/ui/kbd-combo";
import { api, API_URL, type AccountRow, type CustomerRow } from "@/lib/api";
import { useDataMode } from "@/lib/use-api";
import { CompanyLogo } from "@/components/company-logo";
import { useCurrentRep } from "@/lib/current-rep";
import { navItems } from "@/lib/nav";

function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
}

/**
 * Global keyboard shortcuts: ⌘K / Ctrl+K opens the palette, "G then A/N/C/T/S/P/R" jumps between pages,
 * "T" cycles the theme. Sequences expire after 900ms. Nothing fires while typing in a field.
 */
export function useGlobalShortcuts({ openPalette, enabled = true }: { openPalette: () => void; enabled?: boolean }) {
  const router = useRouter();
  const { theme, setTheme } = useTheme();
  const { id: repId } = useCurrentRep();
  const pending = useRef<{ key: string; at: number } | null>(null);
  useEffect(() => {
    if (!enabled) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        openPalette();
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey || isTyping(e.target)) return;
      const k = e.key.toLowerCase();
      const now = Date.now();
      if (pending.current && now - pending.current.at < 900 && pending.current.key === "g") {
        pending.current = null;
        const page = navItems(repId).find((p) => p.keys[1].toLowerCase() === k);
        if (page) {
          e.preventDefault();
          router.push(page.href);
        }
        return;
      }
      if (k === "g") {
        pending.current = { key: "g", at: now };
        return;
      }
      if (k === "t") {
        e.preventDefault();
        setTheme(theme === "dark" ? "light" : "dark");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [openPalette, router, setTheme, theme, enabled, repId]);
}

export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const router = useRouter();
  const { theme, setTheme } = useTheme();
  const mode = useDataMode();
  const { id: repId } = useCurrentRep();
  const [accounts, setAccounts] = useState<AccountRow[]>([]);
  const [customers, setCustomers] = useState<CustomerRow[]>([]);
  const [query, setQuery] = useState("");

  useEffect(() => {
    if (!open) return;
    api.accounts().then(setAccounts).catch(() => setAccounts([]));
    api
      .customers()
      .then((c) => setCustomers(c.customers))
      .catch(() => setCustomers([]));
  }, [open]);

  const go = (href: string) => {
    onOpenChange(false);
    router.push(href);
  };

  const looksLikeDomain = /^[a-z0-9.-]+\.[a-z]{2,}$/i.test(query.trim());
  const q = query.trim().toLowerCase();
  const matchedCustomers = q.length >= 2 ? customers.filter((c) => `${c.name} ${c.domain} ${c.slug} ${c.industry ?? ""}`.toLowerCase().includes(q)).slice(0, 8) : [];

  return (
    <CommandDialog open={open} onOpenChange={onOpenChange} title="Search" description="Jump to an account, customer or page">
      <CommandInput placeholder="Find an account, customer or page, or type a domain to research" value={query} onValueChange={setQuery} />
      <CommandList>
        <CommandEmpty>No matches.</CommandEmpty>
        {looksLikeDomain && mode !== "static" ? (
          <CommandGroup heading="Research">
            <CommandItem value={`research ${query}`} onSelect={() => go(`/research?domain=${encodeURIComponent(query.trim().toLowerCase())}`)}>
              <Play className="size-4" />
              Research {query.trim().toLowerCase()}
              <ComboKbd size="sm" keys={["↵"]} className="ml-auto text-muted-foreground" />
            </CommandItem>
          </CommandGroup>
        ) : null}
        {accounts.length ? (
          <CommandGroup heading="Accounts">
            {accounts.map((a) => (
              <CommandItem key={a.account.domain} value={`${a.account.name ?? ""} ${a.account.domain}`} onSelect={() => go(`/accounts/${a.account.domain}`)}>
                <CompanyLogo domain={a.account.domain} name={a.account.name} className="size-5 text-[9px]" />
                <span className="truncate">{a.account.name ?? a.account.domain}</span>
                <span className="ml-auto font-mono text-[11px] text-muted-foreground">{a.account.domain}</span>
              </CommandItem>
            ))}
          </CommandGroup>
        ) : null}
        {matchedCustomers.length ? (
          <CommandGroup heading="Customers">
            {matchedCustomers.map((c) => (
              <CommandItem key={c.slug} value={`customer ${c.name} ${c.domain} ${c.slug}`} onSelect={() => go(`/customers/${c.slug}`)}>
                <CompanyLogo domain={c.domain} name={c.name} className="size-5 text-[9px]" />
                <span className="truncate">{c.name}</span>
                <span className="ml-auto font-mono text-[11px] text-muted-foreground">{c.domain}</span>
              </CommandItem>
            ))}
          </CommandGroup>
        ) : null}
        <CommandSeparator />
        <CommandGroup heading="Pages">
          {navItems(repId).map((p) => (
            <CommandItem key={p.label} value={`page ${p.title} ${p.label}`} onSelect={() => go(p.href)}>
              <p.icon className="size-4" />
              {p.title}
              <SequenceKbd size="sm" keys={p.keys} className="ml-auto text-muted-foreground" />
            </CommandItem>
          ))}
        </CommandGroup>
        <CommandSeparator />
        <CommandGroup heading="Actions">
          <CommandItem
            value="toggle theme dark light"
            onSelect={() => {
              setTheme(theme === "dark" ? "light" : "dark");
              onOpenChange(false);
            }}
          >
            <SunMoon className="size-4" />
            Toggle theme
            <ComboKbd size="sm" keys={["T"]} className="ml-auto text-muted-foreground" />
          </CommandItem>
          {mode !== "static" ? (
            <CommandItem
              value="api reference docs"
              onSelect={() => {
                window.open(`${API_URL}/docs`, "_blank", "noreferrer");
                onOpenChange(false);
              }}
            >
              <BookMarked className="size-4" />
              API reference
            </CommandItem>
          ) : null}
          <CommandItem
            value="sign out logout"
            onSelect={() => {
              onOpenChange(false);
              window.location.assign("/api/logout");
            }}
          >
            <LogOut className="size-4" />
            Sign out
          </CommandItem>
        </CommandGroup>
      </CommandList>
    </CommandDialog>
  );
}
