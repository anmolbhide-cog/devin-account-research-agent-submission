// Downloads a logo for every company domain in the committed sample data into
// public/logos/<domain>.<ext>, and writes lib/logos.generated.ts so the UI knows
// which domains have a local logo (and which were looked up and found nothing).
//
//   node scripts/fetch-logos.mjs            # fetch missing only
//   node scripts/fetch-logos.mjs --force    # refetch everything
//
// Sources, in order: Google's favicon service (128px), then DuckDuckGo. A 404
// from both is recorded as a miss so the UI renders the letter fallback instead
// of a generic globe.

import { readFile, writeFile, readdir, mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const dataDir = path.join(root, "public", "data");
const outDir = path.join(root, "public", "logos");
const generated = path.join(root, "lib", "logos.generated.ts");
const force = process.argv.includes("--force");

async function json(rel) {
  try {
    return JSON.parse(await readFile(path.join(dataDir, rel), "utf8"));
  } catch {
    return null;
  }
}

const norm = (d) =>
  String(d ?? "")
    .trim()
    .toLowerCase()
    .replace(/^https?:\/\//, "")
    .replace(/^www\./, "")
    .split("/")[0];

function hostOf(url) {
  try {
    return norm(new URL(url).hostname);
  } catch {
    return "";
  }
}

const nameKey = (n) => String(n ?? "").trim().toLowerCase();

async function curated() {
  try {
    return JSON.parse(await readFile(path.join(root, "scripts", "company-domains.json"), "utf8")).names ?? {};
  } catch {
    return {};
  }
}

/** Every domain the UI can show (accounts, customers, signal sources, warm-route companies, teammates'
 *  email domains, rep employers) plus a lower-case company-name -> domain map for text that names a company. */
async function collectDomains() {
  const domains = new Set();
  const names = new Map(Object.entries(await curated()).map(([k, v]) => [nameKey(k), norm(v)]));
  for (const d of names.values()) domains.add(d);
  const addName = (n, d) => {
    const k = nameKey(n);
    if (k && d && !names.has(k)) names.set(k, norm(d));
  };

  const accounts = (await json("accounts.json")) ?? [];
  for (const r of Array.isArray(accounts) ? accounts : []) {
    const a = r?.account ?? r;
    const d = norm(a?.domain);
    if (!d) continue;
    domains.add(d);
    addName(a?.name, d);
    for (const al of a?.aliases ?? []) addName(al, d);
  }
  const customers = (await json("customers.json"))?.customers ?? [];
  for (const c of customers) {
    const d = norm(c?.domain);
    if (!d) continue;
    domains.add(d);
    addName(c?.name, d);
    addName(c?.search_name, d);
    addName(c?.slug, d);
  }
  let accountDirs = [];
  try {
    accountDirs = (await readdir(path.join(dataDir, "accounts"))).filter((d) => d.includes("."));
  } catch {}
  for (const dir of accountDirs) {
    domains.add(norm(dir));
    const b = await json(`accounts/${dir}/brief.json`);
    if (!b) continue;
    addName(b.account?.name, dir);
    for (const s of b.signals ?? []) if (s?.url) domains.add(hostOf(s.url));
    // domain-valued facts, e.g. company.competitors: ["forward-bank.com", ...]
    for (const f of b.facts ?? []) {
      const vals = Array.isArray(f?.value) ? f.value : [f?.value];
      for (const v of vals) if (typeof v === "string" && /^[a-z0-9-]+(\.[a-z0-9-]+)+$/i.test(v)) domains.add(norm(v));
    }
    for (const t of b.touches ?? []) if (typeof t?.owner === "string" && t.owner.includes("@")) domains.add(norm(t.owner.split("@")[1]));
    // employers and schools in each contact's career (the person sheet's timeline)
    for (const c of b.contacts ?? []) {
      for (const r of [...(c?.background?.roles ?? []), ...(c?.background?.schools ?? [])]) if (r?.domain) domains.add(norm(r.domain));
    }
  }
  // rep employers and schools (domains resolved by ara/reps/background.py; logos already saved there)
  let reps = [];
  try {
    reps = (await readdir(path.join(dataDir, "reps"), { withFileTypes: true })).filter((e) => e.isDirectory()).map((e) => e.name);
  } catch {}
  for (const r of reps) {
    const bg = await json(`reps/${r}/background.json`);
    for (const j of bg?.jobs ?? []) {
      if (j?.domain) {
        domains.add(norm(j.domain));
        addName(j.company, j.domain);
      }
    }
    for (const s of bg?.schools ?? []) {
      if (s?.domain) {
        domains.add(norm(s.domain));
        addName(s.school, s.domain);
      }
    }
  }
  // backtest companies (customers and their lookalike controls) on "What predicts a deal"
  for (const c of (await json("signals/hierarchy.json"))?.companies ?? []) {
    const d = norm(c?.domain);
    if (!d) continue;
    domains.add(d);
    addName(c?.name, d);
  }
  // companies on each rep's LinkedIn map (cluster pills): the curated name map gives the domain
  for (const r of reps) {
    const net = await json(`reps/${r}/network.json`);
    for (const c of net?.connections ?? []) {
      const d = names.get(nameKey(c?.company));
      if (d) domains.add(d);
    }
  }
  // source sites on "What we say about Devin" (the domain chips in tables and the Sources list)
  const kbHosts = (v) => {
    if (typeof v === "string") {
      for (const m of v.matchAll(/https?:\/\/[^\s)"'\]|>]+/g)) {
        const h = hostOf(m[0]);
        if (h) domains.add(h);
      }
    } else if (Array.isArray(v)) v.forEach(kbHosts);
    else if (v && typeof v === "object") Object.values(v).forEach(kbHosts);
  };
  kbHosts(await json("positioning.json"));
  try {
    for (const f of await readdir(path.join(dataDir, "positioning", "kb"))) if (f.endsWith(".json")) kbHosts(await json(`positioning/kb/${f}`));
  } catch {
    /* no kb export */
  }
  domains.delete("");
  return { domains: [...domains].sort(), names };
}

const SOURCES = [
  (d) => `https://www.google.com/s2/favicons?domain=${encodeURIComponent(d)}&sz=128`,
  (d) => `https://icons.duckduckgo.com/ip3/${encodeURIComponent(d)}.ico`,
];

function extFor(contentType, url) {
  const ct = (contentType || "").split(";")[0].trim();
  if (ct === "image/png") return "png";
  if (ct === "image/jpeg") return "jpg";
  if (ct === "image/svg+xml") return "svg";
  if (ct === "image/webp") return "webp";
  if (ct === "image/gif") return "gif";
  if (ct === "image/x-icon" || ct === "image/vnd.microsoft.icon" || url.endsWith(".ico")) return "ico";
  return null;
}

// Width of a PNG from its IHDR chunk; null for anything else.
function pngWidth(buf) {
  if (buf.length < 24 || buf.toString("latin1", 1, 4) !== "PNG") return null;
  return buf.readUInt32BE(16);
}

async function fetchImage(url) {
  const res = await fetch(url, {
    redirect: "follow",
    signal: AbortSignal.timeout(15000),
    headers: { "user-agent": "Mozilla/5.0 (compatible; cog-logo-fetch)" },
  });
  if (!res.ok) return null; // the icon services answer 404 with a placeholder globe
  const buf = Buffer.from(await res.arrayBuffer());
  const ext = extFor(res.headers.get("content-type"), url);
  if (!ext || buf.length < 100) return null;
  return { buf, ext, source: new URL(url).hostname };
}

const SMALL = 48; // px — below this, try the site's own touch icon for a sharper one

async function aliases() {
  try {
    return JSON.parse(await readFile(path.join(root, "scripts", "company-domains.json"), "utf8")).aliases ?? {};
  } catch {
    return {};
  }
}
const ALIASES = await aliases();

async function fetchLogo(domain) {
  let best = null;
  // A dead domain from the research data is fetched from the company's live site (company-domains.json "aliases").
  const site = ALIASES[domain] ?? domain;
  // Some apex domains don't resolve while the www host does (mizuho-sc.com).
  const hosts = site.startsWith("www.") ? [site] : [site, `www.${site}`];
  outer: for (const host of hosts) {
    for (const src of SOURCES) {
      const url = src(host);
      try {
        const got = await fetchImage(url);
        if (got) {
          best = got;
          break outer;
        }
      } catch (e) {
        console.warn(`  ${domain}: ${url} failed: ${e.message}`);
      }
    }
  }
  const w = best ? pngWidth(best.buf) : null;
  if (!best || (w !== null && w < SMALL)) {
    for (const host of hosts) {
      for (const p of ["apple-touch-icon-precomposed.png", "apple-touch-icon.png"]) {
        try {
          const got = await fetchImage(`https://${host}/${p}`);
          const gw = got ? pngWidth(got.buf) : null;
          if (got && gw !== null && gw >= SMALL) return got;
        } catch {}
      }
    }
  }
  return best;
}

async function main() {
  await mkdir(outDir, { recursive: true });
  const existing = new Map();
  for (const f of await readdir(outDir)) {
    const i = f.lastIndexOf(".");
    if (i > 0) existing.set(f.slice(0, i), f.slice(i + 1));
  }
  const { domains, names } = await collectDomains();
  const have = new Map();
  const missing = [];
  const todo = [];
  for (const d of domains) {
    if (!force && existing.has(d)) have.set(d, existing.get(d));
    else todo.push(d);
  }
  // CONCURRENCY workers share the queue; ~1,500 career and school domains take minutes instead of an hour.
  const CONCURRENCY = Number(process.env.LOGO_CONCURRENCY || 16);
  let next = 0;
  async function worker() {
    while (next < todo.length) {
      const d = todo[next++];
      const got = await fetchLogo(d);
      if (!got) {
        console.log(`  miss  ${d}`);
        missing.push(d);
        continue;
      }
      await writeFile(path.join(outDir, `${d}.${got.ext}`), got.buf);
      have.set(d, got.ext);
      console.log(`  ok    ${d}.${got.ext}  (${got.buf.length}b via ${got.source})`);
    }
  }
  await Promise.all(Array.from({ length: Math.min(CONCURRENCY, todo.length) }, worker));
  missing.sort();
  const lines = [
    "// Generated by scripts/fetch-logos.mjs — do not edit by hand.",
    "// Maps a company domain to the file extension of its logo in public/logos/.",
    "export const LOCAL_LOGOS: Record<string, string> = {",
    ...[...have.entries()].sort().map(([d, ext]) => `  ${JSON.stringify(d)}: ${JSON.stringify(ext)},`),
    "};",
    "",
    "// Domains that were looked up and had no logo at any source; the UI skips",
    "// the network for these and shows the letter fallback.",
    "export const NO_LOGO: ReadonlySet<string> = new Set([",
    ...missing.map((d) => `  ${JSON.stringify(d)},`),
    "]);",
    "",
    "// Lower-case company name -> domain, for places that only have a name (warm routes, employers).",
    "// From scripts/company-domains.json plus every account and customer name.",
    "export const NAME_DOMAINS: Record<string, string> = {",
    ...[...names.entries()].sort().map(([n, d]) => `  ${JSON.stringify(n)}: ${JSON.stringify(d)},`),
    "};",
    "",
  ];
  await writeFile(generated, lines.join("\n"));
  console.log(`\n${have.size} logos, ${missing.length} missing → ${path.relative(root, generated)}`);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
