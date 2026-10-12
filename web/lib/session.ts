/**
 * Session cookie helpers shared by the edge middleware and the login/logout/me routes.
 * Web Crypto only (no node:crypto), so the same code runs on the edge runtime.
 *
 * cog_session = `<rep_id>.<hex(HMAC-SHA256(COG_SESSION_SECRET, rep_id + "|cog-v2"))>`
 * Possession of the cookie proves the rep's password was entered once; rotating COG_SESSION_SECRET signs everyone out.
 *
 * Rep registry: COG_REPS, a JSON array of {id, name, email?, salt, hash} where hash = scrypt(password, salt) hex
 * (N=16384, r=8, p=1, keylen=32; salt is hex). Written by `ara reps add` / `ara reps env` / `ara reps vercel-sync`.
 * COG_PASSWORD remains a fallback "admin" login so the original single-password deploy keeps working.
 */

export const SESSION_COOKIE = "cog_session";
export const ONBOARDED_COOKIE = "cog_onboarded"; // set once the rep confirmed their background ("Looks right")
export const NEEDS_ONBOARDING_COOKIE = "cog_onboard"; // set by /api/login in live mode when the API has no background
export const SESSION_VERSION = "cog-v2";
export const SESSION_MAX_AGE = 60 * 60 * 24 * 30; // 30 days
export const ADMIN_ID = "admin";
export const REP_ID_RE = /^[a-z0-9][a-z0-9_.-]{0,39}$/;

export interface RepEntry {
  id: string;
  name: string;
  email?: string | null;
  salt: string;
  hash: string;
}

function toHex(buf: ArrayBuffer): string {
  return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
}

export async function hmacHex(secret: string, payload: string): Promise<string> {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return toHex(await crypto.subtle.sign("HMAC", key, enc.encode(payload)));
}

export async function sha256Hex(value: string): Promise<string> {
  return toHex(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value)));
}

/** Constant-time string equality: always walks the longer input, never short-circuits. */
export function timingSafeEqual(a: string, b: string): boolean {
  const ea = new TextEncoder().encode(a);
  const eb = new TextEncoder().encode(b);
  const n = Math.max(ea.length, eb.length);
  let diff = ea.length ^ eb.length;
  for (let i = 0; i < n; i++) diff |= (ea[i] ?? 0) ^ (eb[i] ?? 0);
  return diff === 0;
}

export function sessionPayload(repId: string): string {
  return `${repId}|${SESSION_VERSION}`;
}

/** The cookie value for a rep: `<rep_id>.<hmac>`. */
export async function sessionValue(secret: string, repId: string): Promise<string> {
  return `${repId}.${await hmacHex(secret, sessionPayload(repId))}`;
}

/** Verifies the cookie and returns the rep id, or null. */
export async function sessionRep(cookieValue: string | undefined, secret: string): Promise<string | null> {
  if (!cookieValue) return null;
  const dot = cookieValue.indexOf(".");
  if (dot <= 0) return null;
  const repId = cookieValue.slice(0, dot);
  if (!REP_ID_RE.test(repId)) return null;
  const sig = cookieValue.slice(dot + 1);
  const expected = await hmacHex(secret, sessionPayload(repId));
  return timingSafeEqual(sig, expected) ? repId : null;
}

/** Parses COG_REPS; malformed input yields an empty registry (and the admin fallback still works). */
export function parseRegistry(raw: string | undefined): RepEntry[] {
  if (!raw) return [];
  try {
    const data = JSON.parse(raw) as unknown;
    const rows = Array.isArray(data) ? data : (data as { reps?: unknown })?.reps;
    if (!Array.isArray(rows)) return [];
    return rows.filter(
      (r): r is RepEntry =>
        !!r && typeof r === "object" && typeof (r as RepEntry).id === "string" && REP_ID_RE.test((r as RepEntry).id) &&
        typeof (r as RepEntry).salt === "string" && typeof (r as RepEntry).hash === "string",
    );
  } catch {
    return [];
  }
}

/** Looks a rep up by id or email (case-insensitive). */
export function findRep(reps: RepEntry[], identifier: string): RepEntry | undefined {
  const key = identifier.trim().toLowerCase();
  if (!key) return undefined;
  return reps.find((r) => r.id.toLowerCase() === key || (r.email ?? "").toLowerCase() === key);
}

export function sessionCookieOptions(secure: boolean) {
  return { httpOnly: true, secure, sameSite: "lax" as const, path: "/", maxAge: SESSION_MAX_AGE };
}

export function flagCookieOptions(secure: boolean, maxAge = 60 * 60 * 24 * 365) {
  return { httpOnly: true, secure, sameSite: "lax" as const, path: "/", maxAge };
}
