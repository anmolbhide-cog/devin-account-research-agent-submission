/**
 * The positioning knowledge base as a rep reads it: a fixed page catalog (emoji, human title,
 * what the page is for), and a cleanup pass that turns the research files into prose with no
 * file names, slugs, ISO dates or pipeline notes. Pure functions; no React.
 */

export interface KbPageMeta {
  /** Source file name; never shown. */
  file: string;
  /** URL hash and search key; a readable word, not the file name. */
  id: string;
  icon: string;
  title: string;
  subtitle: string;
}

const CATALOG: Omit<KbPageMeta, "id">[] = [
  { file: "positioning.md", icon: "📌", title: "Our story", subtitle: "What Devin is, in Cognition's own words, and the company facts you can state. Start here." },
  { file: "framing.md", icon: "🗣️", title: "How to frame it", subtitle: "What Devin is great at, where it is not, and how to pitch it to each kind of reader." },
  { file: "products.md", icon: "🧩", title: "Products", subtitle: "Every part of Devin, what it does and when it launched." },
  { file: "use_cases.md", icon: "🎯", title: "Use cases", subtitle: "The jobs Devin does, with the customers who proved each one." },
  { file: "proof.md", icon: "🏆", title: "Customer proof", subtitle: "Customer results you can quote. Always name the customer next to the number." },
  { file: "roi.md", icon: "💵", title: "ROI", subtitle: "The $10M guarantee and the efficiency numbers you may cite." },
  { file: "enterprise.md", icon: "🏢", title: "Enterprise and security", subtitle: "Deployment, identity and compliance answers for security, governance and procurement." },
  { file: "pricing.md", icon: "🏷️", title: "Pricing", subtitle: "Plans and prices. Never quote pricing in outreach unless the prospect asked." },
  { file: "partners.md", icon: "🤝", title: "Partners", subtitle: "Systems integrators and channels that sell and deliver Devin." },
  { file: "competitors.md", icon: "⚔️", title: "Competitors and objections", subtitle: "How competitors pitch themselves, where Devin wins and loses, and how to answer \"we already have one\"." },
  { file: "banned_claims.md", icon: "🚫", title: "Never say", subtitle: "Claims and words that never go in a message to a prospect. Drafts are checked against this page." },
];

const kebab = (s: string) => s.toLowerCase().replace(/&/g, "and").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

/** Catalog pages in reading order, then any file the catalog does not know, titled from its name. */
export function kbPages(files: string[]): KbPageMeta[] {
  const known = CATALOG.filter((c) => files.includes(c.file)).map((c) => ({ ...c, id: kebab(c.title) }));
  const extra = files
    .filter((f) => f.endsWith(".md") && !CATALOG.some((c) => c.file === f))
    .map((f) => {
      const t = f.replace(/\.md$/, "").replace(/[_-]+/g, " ").trim();
      const title = t.charAt(0).toUpperCase() + t.slice(1);
      return { file: f, id: kebab(title), icon: "📄", title, subtitle: "" };
    });
  return [...known, ...extra];
}

export const NEVER_SAY_FILE = "banned_claims.md";
export const PROOF_FILE = "proof.md";

/* ------------------------------------------------------------------ text */

const URL_RE = /https?:\/\/[^\s)<>\]|]+[^\s)<>\]|.,;:'"]/g;

/** Apply fn to the text between URLs only, so dates and arrows inside links stay intact. */
function outsideUrls(text: string, fn: (s: string) => string): string {
  let out = "";
  let last = 0;
  for (const m of text.matchAll(URL_RE)) {
    out += fn(text.slice(last, m.index)) + m[0];
    last = (m.index ?? 0) + m[0].length;
  }
  return out + fn(text.slice(last));
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function humanDate(iso: string): string {
  const m = iso.match(/^(\d{4})-(\d{2})(?:-(\d{2}))?/);
  if (!m) return iso;
  const mon = MONTHS[Number(m[2]) - 1];
  if (!mon) return iso;
  return m[3] ? `${mon} ${Number(m[3])}, ${m[1]}` : `${mon} ${m[1]}`;
}

/** Customer slug -> display name, read from the proof table. */
export type SlugMap = Record<string, string>;

export interface CleanCtx {
  slugs: SlugMap;
  /** file name -> page meta, for in-text page links. */
  pages: Record<string, KbPageMeta>;
}

const INTERNAL = /\bloader\b|\bKB\.|\bchecks\.|context\/|research_notes|\.py\b|proof_for|keyed by slug|\bara\.|\bslug\b/i;

/** Drop sentences that only describe the pipeline ("The loader parses the first table..."). */
function dropInternalSentences(line: string): string {
  if (!INTERNAL.test(line)) return line;
  const parts = line.split(/(?<=[.;])\s+(?=[A-Z])/);
  return parts.filter((p) => !INTERNAL.test(p)).join(" ").trim();
}

function shortName(name: string): string {
  return name.replace(/\s*\([^)]*\)\s*$/, "").replace(/^unnamed\s+/i, "an unnamed ");
}

function mapSlugList(list: string, slugs: SlugMap): string {
  return list
    .split(/(,\s*)/)
    .map((tok) => (slugs[tok.trim()] ? shortName(slugs[tok.trim()]) : tok))
    .join("");
}

/** One line of prose or one table cell, rewritten for a rep. */
export function cleanText(raw: string, ctx: CleanCtx, opts: { links?: boolean } = {}): string {
  const links = opts.links ?? true;
  let s = raw;
  // Placeholder URLs ("https://deepwiki.com/<org>/<repo>") read as code, not as links.
  s = s.replace(/https?:\/\/deepwiki\.com\/<org>\/<repo>/g, "`deepwiki.com/{org}/{repo}`");
  // "(https://a; cite as ...)" -> "(cite as ...) https://a"
  s = s.replace(/\(\s*(https?:\/\/[^\s;)]+)\s*;\s*(?!https?:)([^)]+)\)/g, "($2) $1");
  // "(https://a ; https://b)" -> bare URLs, which render as small citations.
  s = s.replace(/\(\s*((?:https?:\/\/[^\s)]+\s*;?\s*)+)\)/g, (_, urls: string) => " " + urls.split(/\s*;\s*/).join(" ").trim());
  s = s.replace(/\s*\((?:research notes[^)]*|used by the drafter|used by proof_for|quote or paraphrase)\)/gi, "");
  s = s.replace(/\bvendor_cluster\s+/g, "");
  s = outsideUrls(s, (t) => {
    let x = t;
    // "(proof: bilt, citation)" and "see proof.md: mercedes" -> customer names.
    x = x.replace(/(proof(?:\.md)?:\s*)([^()\n]*)/g, (_, lead: string, rest: string) =>
      lead + rest.replace(/\b[a-z][a-z0-9_]*\b/g, (w) => (ctx.slugs[w] ? shortName(ctx.slugs[w]) : w)),
    );
    // File names -> page names (and links between pages).
    x = x.replace(/\b([a-z_]+)\.md\b/g, (m, stem: string) => {
      const p = ctx.pages[`${stem}.md`];
      if (!p) return m;
      return links ? `[${p.title}](#kb-${p.id})` : p.title;
    });
    x = x.replace(/\bthis file\b/g, "this page").replace(/\bThis file\b/g, "This page");
    x = x.replace(/\b(\d{4}-\d{2}-\d{2})\b/g, (d) => humanDate(d));
    x = x.replace(/\b(20\d{2}-(?:0[1-9]|1[0-2]))\b(?!-)/g, (d) => humanDate(d));
    x = x.replace(/\s?<->\s?/g, " ↔ ").replace(/\s?->\s?/g, " → ");
    return x;
  });
  return dropInternalSentences(s).replace(/\s{2,}/g, " ").replace(/\(\s*\)/g, "").trim();
}

/* ---------------------------------------------------------------- blocks */

export interface KbTable {
  headers: string[];
  rows: string[][];
}

export type KbBlock =
  | { kind: "md"; text: string }
  | { kind: "table"; table: KbTable }
  | { kind: "callout"; text: string; tone: "gray" | "red" | "yellow"; icon: string }
  | { kind: "source"; text: string };

export interface KbSection {
  id: string;
  heading: string | null;
  blocks: KbBlock[];
  /** Long sections render as a closed toggle. */
  long: boolean;
  /** "Do not cite" style sections render as a red callout. */
  warn: boolean;
  /** Plain text for search. */
  plain: string;
}

function splitRow(line: string): string[] {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
}

function parseTable(lines: string[]): KbTable {
  const headers = splitRow(lines[0]);
  const rows = lines.slice(1).filter((l) => !/^\s*\|?\s*:?-{2,}/.test(l)).map(splitRow);
  return { headers, rows };
}

const RULE = /^(never|do not|don't|always)\b/i;
const HINT = /^(use these|numbers come only|lead with)\b/i;
const SOURCE = /^(source of truth|source index|sources|source)\b\s*:?/i;

/** Read a KB file into sections of blocks, already cleaned for a rep. */
export function parseKb(md: string, ctx: CleanCtx): KbSection[] {
  const lines = md.replace(/\r/g, "").split("\n");
  const sections: KbSection[] = [];
  let cur: KbSection = { id: "intro", heading: null, blocks: [], long: false, warn: false, plain: "" };
  let buf: string[] = [];
  let table: string[] = [];
  const used = new Set<string>();

  const flushMd = () => {
    const text = buf.join("\n").trim();
    buf = [];
    if (text) cur.blocks.push({ kind: "md", text });
  };
  const flushTable = () => {
    if (!table.length) return;
    const t = parseTable(table);
    table = [];
    cur.blocks.push({ kind: "table", table: t });
  };
  const close = () => {
    flushMd();
    flushTable();
    const textLen = cur.blocks.reduce((n, b) => n + (b.kind === "table" ? 0 : b.text.length), 0);
    const items = cur.blocks.reduce((n, b) => n + (b.kind === "md" ? (b.text.match(/^\s*[-*] /gm) ?? []).length : 0), 0);
    const hasTable = cur.blocks.some((b) => b.kind === "table");
    cur.long = !!cur.heading && !hasTable && (items > 8 || textLen > 1100);
    cur.plain = [cur.heading ?? "", ...cur.blocks.map((b) => (b.kind === "table" ? [b.table.headers.join(" "), ...b.table.rows.map((r) => r.join(" "))].join(" ") : b.text))]
      .join(" ")
      .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
      .replace(/https?:\/\/\S+/g, "")
      .replace(/[`*_]/g, "");
    if (cur.blocks.length || cur.heading) sections.push(cur);
  };

  for (const raw of lines) {
    if (/^#\s/.test(raw)) continue; // the page title comes from the catalog
    const h = raw.match(/^##\s+(.*)$/);
    if (h) {
      close();
      const heading = cleanText(h[1], ctx, { links: false });
      let id = heading.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "section";
      while (used.has(id)) id += "-";
      used.add(id);
      cur = { id, heading, blocks: [], long: false, warn: /^(do not|never|what may not)\b/i.test(heading), plain: "" };
      continue;
    }
    if (/^\s*\|/.test(raw)) {
      flushMd();
      table.push(raw);
      continue;
    }
    flushTable();
    const line = cleanText(raw, ctx);
    if (raw.trim() && !line) continue; // the whole line was pipeline notes
    // Loose rule lines at the top of a page become callouts; source notes become one muted line.
    if (!cur.heading && line && !/^\s*[-*]\s/.test(raw)) {
      if (SOURCE.test(line)) {
        flushMd();
        cur.blocks.push({ kind: "source", text: `Sources: ${line.replace(SOURCE, "").trim()}` });
        continue;
      }
      if (RULE.test(line)) {
        flushMd();
        cur.blocks.push({ kind: "callout", text: line, tone: "red", icon: "⚠️" });
        continue;
      }
      if (HINT.test(line)) {
        flushMd();
        cur.blocks.push({ kind: "callout", text: line, tone: "gray", icon: "💡" });
        continue;
      }
    }
    buf.push(line);
  }
  close();
  return sections;
}

/** Customer slug -> name from the first table of the proof page. */
export function slugMapFrom(proofMd: string | undefined): SlugMap {
  const out: SlugMap = {};
  if (!proofMd) return out;
  const tableLines = proofMd.split("\n").filter((l) => /^\s*\|/.test(l));
  if (tableLines.length < 2) return out;
  const head = splitRow(tableLines[0]).map((h) => h.toLowerCase());
  const si = head.indexOf("slug");
  const ni = head.findIndex((h) => h === "customer" || h === "name");
  if (si < 0 || ni < 0) return out;
  for (const l of tableLines.slice(1)) {
    if (/^\s*\|?\s*:?-{2,}/.test(l)) continue;
    const r = splitRow(l);
    if (r[si] && r[ni]) out[r[si]] = r[ni];
  }
  return out;
}

/* ------------------------------------------------------------- never say */

export interface BannedClaim {
  claim: string;
  reason: string;
}

const CLAIM_REASONS: [RegExp, string][] = [
  [/per-ACU|1 ACU/i, "Not on any official Cognition page."],
  [/acquisition price/i, "Never disclosed publicly."],
  [/headcount/i, "Not public, and it changes fast."],
  [/ROI number/i, "Every number needs a named customer and the page it came from."],
  [/competitor/i, "Save comparisons for objection handling, after they reply."],
  [/pricing quoted/i, "Point them to devin.ai/pricing instead."],
];

export function bannedClaims(md: string | undefined, ctx: CleanCtx): BannedClaim[] {
  if (!md) return [];
  return md
    .split("\n")
    .filter((l) => /^\s*[-*]\s+/.test(l))
    .map((l) => {
      const text = cleanText(l.replace(/^\s*[-*]\s+/, ""), ctx, { links: false });
      const m = text.match(/^(.*?)\s*\(([^()]*)\)\s*$/);
      let claim = m ? m[1] : text;
      let reason = m ? m[2] : "";
      if (/^it is /i.test(reason)) reason = `It is ${reason.slice(6)} now.`;
      else if (/^reporting lines are inferred/i.test(reason)) reason = "Reporting lines are inferred, never confirmed.";
      else if (reason) reason = reason.charAt(0).toUpperCase() + reason.slice(1) + (/[.!?]$/.test(reason) ? "" : ".");
      if (!reason) reason = CLAIM_REASONS.find(([re]) => re.test(claim))?.[1] ?? "";
      claim = claim.charAt(0).toUpperCase() + claim.slice(1);
      return { claim, reason };
    });
}

export interface BannedGroup {
  title: string;
  reason: string;
  color: "red" | "orange" | "yellow" | "purple" | "gray";
  words: string[];
}

const GROUPS: { title: string; reason: string; color: BannedGroup["color"]; test: RegExp }[] = [
  {
    title: "AI hype",
    reason: "Say what Devin does instead. \"AI\" is fine only inside a product name, like the AI Productivity Guarantee.",
    color: "purple",
    test: /^ai-|next.generation|state.of.the.art|cutting.edge|game.changing|revolution|disrupt|transformative|paradigm|innovative/,
  },
  {
    title: "Cold-email cliches",
    reason: "Openers and sign-offs that read like spam and get a message ignored. Start with what you noticed about them.",
    color: "red",
    test: /hope |reach out|quick question|touch|circl|follow|earliest|hesitate|as you may know|i understand|per my last|revert|thank you|appreciate|came across|i noticed/,
  },
  {
    title: "Stiff transitions",
    reason: "These make a short note read like an essay. Cut them; the next sentence still works.",
    color: "yellow",
    test: /^(furthermore|moreover|to that end|in conclusion|in today's|fast.paced|delve|utilize)$/,
  },
  {
    title: "Marketing filler",
    reason: "Vague words every vendor uses. Replace each one with the concrete thing Devin did and a number from Customer proof.",
    color: "orange",
    test: /./,
  },
];

/** Banned words grouped for chips. Spelling variants ("game-changing" / "game changing") show once. */
export function bannedGroups(words: string[]): BannedGroup[] {
  const seen = new Set<string>();
  const clean = words
    .map((w) => w.trim())
    .filter((w) => w && !w.startsWith("#"))
    .filter((w) => {
      const k = w.toLowerCase().replace(/[-\s]+/g, " ");
      if (seen.has(k)) return false;
      seen.add(k);
      return true;
    });
  const out: BannedGroup[] = GROUPS.map((g) => ({ title: g.title, reason: g.reason, color: g.color, words: [] }));
  for (const w of clean) {
    const i = GROUPS.findIndex((g) => g.test.test(w.toLowerCase()));
    out[i].words.push(w.replace(/^i /, "I ").replace(/ i /g, " I "));
  }
  return out.filter((g) => g.words.length);
}

/* --------------------------------------------------------------- refresh */

export interface RefreshUpdate {
  url: string;
  page: string | null;
  changed: string | null;
  note: string;
  check: string[];
}

export interface RefreshStatus {
  checkedAt: string | null;
  updates: RefreshUpdate[];
}

export function parseRefresh(diff: string | null | undefined, ctx: CleanCtx): RefreshStatus | null {
  if (!diff) return null;
  const at = diff.match(/\((\d{4}-\d{2}-\d{2}T[^)]*)\)/)?.[1] ?? null;
  const updates: RefreshUpdate[] = [];
  let section: string | null = null;
  for (const l of diff.split("\n")) {
    const h = l.match(/^##\s+(.*)$/);
    if (h) {
      section = h[1].trim();
      continue;
    }
    const m = l.match(/^-\s+(https?:\/\/\S+)\s+\(lastmod ([^,]*),[^)]*\):\s*(.*?)(?:\s+\[check:\s*(.*)\])?\s*$/);
    if (!m) continue;
    const page = section ? ctx.pages[`${section}.md`]?.title ?? null : null;
    const note = m[3] && m[3] !== "(not summarized)" ? cleanText(m[3], ctx, { links: false }) : "This page changed. Nobody has summarized it yet.";
    updates.push({
      url: m[1],
      page,
      changed: m[2] && m[2] !== "n/a" ? m[2] : null,
      note,
      check: m[4] ? m[4].split(/,\s*/).filter(Boolean) : [],
    });
  }
  return { checkedAt: at, updates };
}

/* --------------------------------------------------------------- sources */

export interface SourceGroup {
  host: string;
  pages: { url: string; label: string }[];
}

function pathLabel(url: URL): string {
  const segs = url.pathname
    .split("/")
    .filter(Boolean)
    .filter((s) => !/^(posting-api|job-board)$/.test(s))
    .map((s) => decodeURIComponent(s));
  if (!segs.length) return "Home";
  const last = segs[segs.length - 1];
  if (last === "llms.txt") return "Docs index";
  if (last === "sitemap.xml") return "Site map";
  return segs
    .map((s) => {
      const t = s.replace(/\.(md|txt|xml|html?)$/, "").replace(/^\d{4}-\d{2}-\d{2}-/, "").replace(/[-_]+/g, " ").trim();
      return t.charAt(0).toUpperCase() + t.slice(1);
    })
    .join(" › ");
}

/** Manifest sources, deduped and grouped by site, biggest group first. */
export function sourceGroups(sources: unknown): SourceGroup[] {
  if (!Array.isArray(sources)) return [];
  const byHost = new Map<string, SourceGroup>();
  const seen = new Set<string>();
  for (const s of sources) {
    const raw = String(s).trim().replace(/[:;,]+$/, "");
    if (!/^https?:\/\//.test(raw) || raw.includes("<")) continue;
    let u: URL;
    try {
      u = new URL(raw);
    } catch {
      continue;
    }
    const key = u.host + u.pathname.replace(/\/$/, "");
    if (seen.has(key)) continue;
    seen.add(key);
    const host = u.hostname.replace(/^www\./, "");
    const g = byHost.get(host) ?? { host, pages: [] };
    g.pages.push({ url: raw, label: pathLabel(u) });
    byHost.set(host, g);
  }
  return [...byHost.values()].sort((a, b) => b.pages.length - a.pages.length || a.host.localeCompare(b.host));
}

/** "74" -> "70+", "9" -> "9". */
export function roughCount(n: number): string {
  return n >= 20 ? `${Math.floor(n / 10) * 10}+` : String(n);
}

/** A table cell as a rep reads it ("bilt, mercedes" under a slug column becomes "Bilt, Mercedes-Benz"). */
export function cleanCell(header: string, value: string, ctx: CleanCtx, opts: { links?: boolean } = {}): string {
  const v = value.trim();
  if (!v || v === "-") return "";
  if (/slugs?\b/i.test(header)) return mapSlugList(v, ctx.slugs);
  if (/^\d{4}-\d{2}(-\d{2})?$/.test(v)) return humanDate(v);
  return cleanText(v, ctx, opts);
}

/** Rows of a table as plain text, without the slug column or source links (for search). */
export function tableSearchRows(t: KbTable, ctx: CleanCtx): string[] {
  const keep = t.headers.map((h, i) => ({ h, i })).filter(({ h }) => !/^(slug|url|urls|source)$/i.test(h.trim()));
  return t.rows.map((r) => keep.map(({ h, i }) => cleanCell(h, r[i] ?? "", ctx, { links: false })).filter(Boolean).join(" · "));
}
