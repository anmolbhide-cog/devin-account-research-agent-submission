export function fmtDate(iso: string | null | undefined, opts: { time?: boolean } = {}): string {
  if (!iso) return "";
  // A bare date ("2026-10-09") is a calendar day, not UTC midnight: read it as local so it does not slip a day.
  const d = new Date(/^\d{4}-\d{2}-\d{2}$/.test(iso) ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  const date = d.toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" });
  if (!opts.time) return date;
  return `${date} ${d.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit" })}`;
}

export function relTime(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return "";
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return iso;
  const s = Math.max(0, Math.round((now - t) / 1000));
  if (s < 60) return `${s}s ago`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.round(m / 60);
  if (h < 48) return `${h}h ago`;
  const d = Math.round(h / 24);
  if (d < 60) return `${d}d ago`;
  return fmtDate(iso);
}

export function fmtNum(n: number | null | undefined, digits = 0): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "";
  return n.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function fmtUsd(n: number | null | undefined): string {
  if (n === null || n === undefined) return "";
  return `$${n.toLocaleString("en-US", { maximumFractionDigits: 2, minimumFractionDigits: 2 })}`;
}

export function fmtValue(v: unknown, unit?: string | null): string {
  if (v === null || v === undefined) return "not found";
  let s: string;
  if (typeof v === "number") s = Number.isInteger(v) ? fmtNum(v) : fmtNum(v, 2);
  else if (typeof v === "boolean") s = v ? "yes" : "no";
  else if (Array.isArray(v)) s = v.map((x) => (typeof x === "object" ? JSON.stringify(x) : String(x))).join(", ");
  else if (typeof v === "object") s = JSON.stringify(v);
  else s = String(v);
  return unit ? `${s} ${unit}` : s;
}

export function titleCase(s: string | null | undefined): string {
  if (!s) return "";
  return s.replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/** "Sep 2026" from "2026-09", "2026-09-14" or a full timestamp; the input when it does not parse. */
export function fmtMonthYear(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(`${iso.slice(0, 7)}-15T12:00:00Z`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-US", { month: "short", year: "numeric", timeZone: "UTC" });
}

/** First name for addressing someone: drops a title ("Dr."), a parenthetical and a trailing comma. */
export function firstName(name: string): string {
  const w = name.replace(/\(.*?\)/g, " ").replace(/^(dr|mr|ms|mrs)\.?\s+/i, "").trim().split(/\s+/)[0] ?? name;
  return w.replace(/,$/, "");
}

export function hostOf(url: string | null | undefined): string {
  if (!url) return "";
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

export function pct(n: number | null | undefined): string {
  if (n === null || n === undefined) return "";
  return `${Math.round(n * 100)}%`;
}

export function duration(start: string | null | undefined, end: string | null | undefined, now = Date.now()): string {
  if (!start) return "";
  const a = new Date(start).getTime();
  const b = end ? new Date(end).getTime() : now;
  const s = Math.max(0, Math.round((b - a) / 1000));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  return `${m}m ${s - m * 60}s`;
}

/** Spells out ISO dates inside free text written by the pipeline: "as of 2026-09-11" -> "as of Sep 11, 2026". */
export function proseDates(text: string): string {
  // Not inside URLs or ids: no slash, word char or dash on either side.
  return text.replace(/(?<![/\w.-])(\d{4}-\d{2}-\d{2})(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?(?![/\w-])/g, (_, d: string) => fmtDate(d));
}

const ROLE_WORDS: Record<string, string> = { eng_leader: "engineering leader", practitioner: "engineer", seller: "sales" };

/** Route text written by older runs: role keys in parentheses ("Raj Grover (eng_leader)") read as words. */
export function plainRoute(text: string): string {
  return proseDates(text).replace(/\(([a-z]+(?:_[a-z]+)+|practitioner|seller)\)/g, (m, k: string) => `(${ROLE_WORDS[k] ?? k.replace(/_/g, " ")})`);
}
