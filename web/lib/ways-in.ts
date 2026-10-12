/* Who in the rep's LinkedIn network can get them into a company: people who work there now first, then people who
 * used to (from enriched job history). Pure functions over the parsed Connections.csv rows (lib/network.ts). */
import { companyKey, currentCompany, currentTitle, linkedinSlug, type Connection } from "./network";

export interface WayIn {
  person: Connection;
  kind: "current" | "alumni";
  title: string | null;
  /** Plain words: "Works there now" / "Worked there until 2024". */
  detail: string;
}

const cleanDomain = (d: string | null | undefined) => (d ?? "").toLowerCase().replace(/^https?:\/\//, "").replace(/^www\./, "").split("/")[0];

/** Grouping keys for a company: its name and its domain stem ("ford.com" -> "ford"). */
export function companyKeys(name: string | null | undefined, domain: string | null | undefined): string[] {
  const keys = [companyKey(name), companyKey(cleanDomain(domain).split(".")[0])].filter((k) => k.length >= 2);
  return [...new Set(keys)];
}

function sameCompany(k: string, keys: string[]): boolean {
  if (!k) return false;
  return keys.some((x) => k === x || k.startsWith(x + " ") || x.startsWith(k + " "));
}

export function worksAt(c: Connection, keys: string[], domain: string | null | undefined): boolean {
  if (sameCompany(companyKey(currentCompany(c)), keys)) return true;
  const d = cleanDomain(c.enriched?.domain);
  return !!d && d === cleanDomain(domain);
}

export function waysIn(conns: Connection[], name: string | null | undefined, domain: string | null | undefined): WayIn[] {
  const keys = companyKeys(name, domain);
  const dom = cleanDomain(domain);
  if (!keys.length) return [];
  const out: WayIn[] = [];
  for (const c of conns) {
    if (c.degree !== 1) continue;
    if (worksAt(c, keys, domain)) {
      out.push({ person: c, kind: "current", title: currentTitle(c), detail: "Works there now" });
      continue;
    }
    const past = (c.enriched?.jobs ?? []).filter((j) => !j.current && (sameCompany(companyKey(j.company), keys) || (!!dom && cleanDomain(j.domain) === dom)));
    if (past.length) {
      const last = [...past].sort((a, b) => (b.end ?? "").localeCompare(a.end ?? ""))[0];
      out.push({ person: c, kind: "alumni", title: currentTitle(c), detail: last.end ? `Worked there until ${last.end.slice(0, 4)}` : "Used to work there" });
    }
  }
  return out.sort((a, b) => (a.kind === b.kind ? 0 : a.kind === "current" ? -1 : 1) || a.person.name.localeCompare(b.person.name));
}

/** "in/<slug>" style key for matching a plan's via_linkedin to a connection. */
export const personKey = (url: string | null | undefined, name?: string | null) => {
  const s = linkedinSlug(url);
  return s ? `in/${s}` : `nm/${(name ?? "").toLowerCase().replace(/[^a-z]/g, "")}`;
};
