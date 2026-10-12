import { Building2, Users, Network, Activity, BookOpen, UserRound, Waypoints, Radar, History, Send, KeyRound, type LucideIcon } from "lucide-react";
import { repHref } from "./current-rep";

export interface NavItem {
  href: string;
  label: string;
  /** Full page name, used in the palette and page titles. */
  title: string;
  icon: LucideIcon;
  /** Notion page icon: shown in the sidebar tree, the breadcrumb and above the page title. */
  emoji: string;
  /** "G then <key>" in the palette and as a global shortcut. */
  keys: [string, string];
  match: (p: string) => boolean;
  /** "main" is the three-screen rep nav; "more" sits behind the small More menu. */
  group: "main" | "more";
}

/** Navigation. A rep lives in the three "main" screens; reference pages sit under "More". */
export function navItems(repId: string | null): NavItem[] {
  const rep = repHref(repId);
  return [
    { group: "main", href: "/", label: "Watchlist", title: "Watchlist: who to go after this week", icon: Radar, emoji: "🎯", keys: ["G", "W"], match: (p) => p === "/" || p.startsWith("/watchlist") },
    { group: "main", href: "/accounts", label: "Accounts", title: "Accounts and break-in plans", icon: Building2, emoji: "🏢", keys: ["G", "A"], match: (p) => p.startsWith("/accounts") || p.startsWith("/runs") },
    { group: "main", href: repId ? repHref(repId, "/network") : "/reps/me/network", label: "My network", title: "My network: your ways in", icon: Waypoints, emoji: "🤝", keys: ["G", "N"], match: (p) => /^\/reps\/[^/]+\/network/.test(p) },
    { group: "main", href: "/outreach", label: "Outreach", title: "Outreach: what went to HeyReach and who replied", icon: Send, emoji: "📨", keys: ["G", "O"], match: (p) => p.startsWith("/outreach") },
    { group: "more", href: "/research", label: "All research runs", title: "All research runs", icon: History, emoji: "🗂️", keys: ["G", "H"], match: (p) => p.startsWith("/research") },
    { group: "more", href: "/customers", label: "Customers", title: "Customers", icon: Users, emoji: "🏆", keys: ["G", "C"], match: (p) => p.startsWith("/customers") },
    { group: "more", href: "/archetypes", label: "How industries buy", title: "How different industries buy", icon: Network, emoji: "🧭", keys: ["G", "T"], match: (p) => p.startsWith("/archetypes") },
    { group: "more", href: "/signals", label: "What predicts a deal", title: "What predicts a deal", icon: Activity, emoji: "📶", keys: ["G", "S"], match: (p) => p.startsWith("/signals") },
    { group: "more", href: "/positioning", label: "What we say about Devin", title: "What we say about Devin", icon: BookOpen, emoji: "📚", keys: ["G", "P"], match: (p) => p.startsWith("/positioning") },
    { group: "more", href: rep, label: "Your voice", title: "Your voice and learning", icon: UserRound, emoji: "🎙️", keys: ["G", "R"], match: (p) => /^\/reps\/[^/]+\/?$/.test(p) },
    { group: "more", href: "/settings", label: "Settings", title: "Settings: API keys and the send switch", icon: KeyRound, emoji: "🔑", keys: ["G", "K"], match: (p) => p.startsWith("/settings") },
  ];
}

/** The page a path belongs to. */
export function navItemFor(pathname: string, repId: string | null): NavItem | undefined {
  return navItems(repId).find((n) => n.match(pathname));
}

/** Emoji for pages below the top level. */
export const SUBPAGE_EMOJI = { account: "🏢", customer: "🏆", run: "⚙️", onboarding: "👋" } as const;
