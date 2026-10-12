import { scryptSync, timingSafeEqual as nodeTimingSafeEqual } from "node:crypto";
import { NextResponse, type NextRequest } from "next/server";
import {
  ADMIN_ID,
  findRep,
  flagCookieOptions,
  NEEDS_ONBOARDING_COOKIE,
  ONBOARDED_COOKIE,
  parseRegistry,
  sessionCookieOptions,
  sessionValue,
  sha256Hex,
  SESSION_COOKIE,
  timingSafeEqual,
} from "@/lib/session";
import repsIndex from "@/public/data/reps/index.json";

import { araFetch } from "@/lib/ara-server";
export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** scrypt parameters shared with ara/reps/accounts.py. */
const SCRYPT = { N: 16384, r: 8, p: 1, maxmem: 64 * 1024 * 1024 };
const KEYLEN = 32;
const STATIC = process.env.NEXT_PUBLIC_DATA_MODE === "static";

/** Light in-memory rate limit: 5 attempts per minute per IP (per server instance). */
const WINDOW_MS = 60_000;
const MAX_ATTEMPTS = 5;
const attempts = new Map<string, number[]>();

function clientIp(req: NextRequest): string {
  const xff = req.headers.get("x-forwarded-for");
  if (xff) return xff.split(",")[0].trim();
  return req.headers.get("x-real-ip") ?? "unknown";
}

function limited(ip: string): boolean {
  const now = Date.now();
  const recent = (attempts.get(ip) ?? []).filter((t) => now - t < WINDOW_MS);
  if (recent.length >= MAX_ATTEMPTS) {
    attempts.set(ip, recent);
    return true;
  }
  recent.push(now);
  attempts.set(ip, recent);
  if (attempts.size > 5000) {
    for (const [k, v] of attempts) if (!v.some((t) => now - t < WINDOW_MS)) attempts.delete(k);
  }
  return false;
}

function scryptHex(password: string, saltHex: string): string | null {
  try {
    return scryptSync(password, Buffer.from(saltHex, "hex"), KEYLEN, SCRYPT).toString("hex");
  } catch {
    return null;
  }
}

function hashesMatch(a: string, b: string): boolean {
  const ba = Buffer.from(a, "hex");
  const bb = Buffer.from(b, "hex");
  if (ba.length !== bb.length || ba.length === 0) return false;
  return nodeTimingSafeEqual(ba, bb);
}

/** Does this rep need onboarding? Static: the exported index. Live: ask the API (null = unknown, no redirect). */
async function needsOnboarding(repId: string): Promise<boolean | null> {
  if (repId === ADMIN_ID) return false;
  if (STATIC) {
    const rows = (repsIndex as { reps?: { id: string; has_background?: boolean }[] }).reps ?? [];
    const row = rows.find((r) => r.id === repId);
    return !row || !row.has_background;
  }
  try {
    const ctrl = new AbortController();
    const t = setTimeout(() => ctrl.abort(), 3000);
    const res = await araFetch(`/reps/${encodeURIComponent(repId)}/background`, { signal: ctrl.signal });
    clearTimeout(t);
    if (res.status === 404) return true;
    if (!res.ok) return null;
    const body = (await res.json()) as { placeholder?: boolean };
    return !!body.placeholder;
  } catch {
    return null;
  }
}

const GENERIC = { error: "Invalid rep id or password" };

export async function POST(req: NextRequest) {
  const secret = process.env.COG_SESSION_SECRET;
  const reps = parseRegistry(process.env.COG_REPS);
  const adminPassword = process.env.COG_PASSWORD;
  if (!secret || (reps.length === 0 && !adminPassword)) {
    return NextResponse.json({ error: "Login is not configured" }, { status: 503 });
  }
  if (limited(clientIp(req))) {
    return NextResponse.json({ error: "Too many attempts; try again in a minute" }, { status: 429, headers: { "retry-after": "60" } });
  }

  let identifier = "";
  let submitted = "";
  const ct = req.headers.get("content-type") ?? "";
  try {
    if (ct.includes("application/json")) {
      const body = (await req.json()) as { id?: unknown; identifier?: unknown; password?: unknown };
      const id = body.id ?? body.identifier;
      identifier = typeof id === "string" ? id : "";
      submitted = typeof body.password === "string" ? body.password : "";
    } else {
      const form = await req.formData();
      const id = form.get("id") ?? form.get("identifier");
      const v = form.get("password");
      identifier = typeof id === "string" ? id : "";
      submitted = typeof v === "string" ? v : "";
    }
  } catch {
    submitted = "";
  }
  identifier = identifier.trim();

  let repId: string | null = null;
  let name = "";
  const rep = findRep(reps, identifier);
  if (rep) {
    const digest = scryptHex(submitted, rep.salt);
    if (digest && hashesMatch(digest, rep.hash)) {
      repId = rep.id;
      name = rep.name || rep.id;
    }
  } else if (adminPassword && (identifier === "" || identifier.toLowerCase() === ADMIN_ID)) {
    // Fallback: the original shared password signs in as "admin".
    if (timingSafeEqual(await sha256Hex(submitted), await sha256Hex(adminPassword))) {
      repId = ADMIN_ID;
      name = "Admin";
    }
  } else {
    // Unknown identifier: still burn comparable time so the registry cannot be enumerated by timing.
    scryptHex(submitted, "00000000000000000000000000000000");
  }
  if (!repId) return NextResponse.json(GENERIC, { status: 401, headers: { "cache-control": "no-store" } });

  const onboard = await needsOnboarding(repId);
  const secure = process.env.NODE_ENV === "production";
  const res = NextResponse.json({ ok: true, id: repId, name, onboarding: onboard === true }, { headers: { "cache-control": "no-store" } });
  res.cookies.set(SESSION_COOKIE, await sessionValue(secret, repId), sessionCookieOptions(secure));
  if (onboard === true && req.cookies.get(ONBOARDED_COOKIE)?.value !== "1") {
    res.cookies.set(NEEDS_ONBOARDING_COOKIE, "1", flagCookieOptions(secure, 60 * 60 * 24));
  } else {
    res.cookies.set(NEEDS_ONBOARDING_COOKIE, "", flagCookieOptions(secure, 0));
  }
  return res;
}
