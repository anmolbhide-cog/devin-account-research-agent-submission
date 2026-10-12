import { NextResponse, type NextRequest } from "next/server";
import { ADMIN_ID, NEEDS_ONBOARDING_COOKIE, ONBOARDED_COOKIE, sessionRep, SESSION_COOKIE } from "@/lib/session";
import repsIndex from "./public/data/reps/index.json";

/**
 * Rep login gate. Every route (pages, /data/* exports, API routes) needs a valid `cog_session` cookie, except
 * the login page, the login/logout endpoints, Next's own assets and the favicon. The cookie carries the rep id and
 * an HMAC; the middleware verifies it (Web Crypto, edge runtime) and forwards the rep id as the `x-cog-rep` header.
 *
 * Config: COG_REPS (the registry, checked by /api/login), COG_PASSWORD (fallback "admin" login) and
 * COG_SESSION_SECRET (signs the cookie). In production the secret is required: without it the gate fails closed
 * with a 503. In development, leaving all three unset disables the gate so `npm run dev` keeps working.
 *
 * Onboarding: a rep without a background is sent to /onboarding once. In static mode the exported
 * public/data/reps/index.json (bundled at build time) says who has one; in live mode /api/login sets the
 * `cog_onboard` cookie after asking the API. "Looks right" on /onboarding sets `cog_onboarded` and ends it.
 */

const PUBLIC_PREFIXES = ["/login", "/api/login", "/api/logout", "/_next/"];
const STATIC = process.env.NEXT_PUBLIC_DATA_MODE === "static";

type RepIndexRow = { id: string; name?: string | null; has_background?: boolean; placeholder?: boolean };
const REP_INDEX: RepIndexRow[] = Array.isArray((repsIndex as { reps?: RepIndexRow[] }).reps) ? (repsIndex as { reps: RepIndexRow[] }).reps : [];

function isPublic(pathname: string): boolean {
  if (pathname.startsWith("/favicon")) return true;
  return PUBLIC_PREFIXES.some((p) => pathname === p || pathname.startsWith(p.endsWith("/") ? p : `${p}/`));
}

function wantsJson(req: NextRequest, pathname: string): boolean {
  if (pathname.startsWith("/data/") || pathname.startsWith("/api/")) return true;
  const accept = req.headers.get("accept") ?? "";
  return accept.includes("application/json") && !accept.includes("text/html");
}

function needsOnboarding(req: NextRequest, repId: string): boolean {
  if (repId === ADMIN_ID) return false;
  if (req.cookies.get(ONBOARDED_COOKIE)?.value === "1") return false;
  if (req.cookies.get(NEEDS_ONBOARDING_COOKIE)?.value === "1") return true;
  if (STATIC) {
    const row = REP_INDEX.find((r) => r.id === repId);
    return !row || !row.has_background;
  }
  return false;
}

export async function middleware(req: NextRequest) {
  const { pathname, search } = req.nextUrl;
  if (isPublic(pathname)) return NextResponse.next();

  const secret = process.env.COG_SESSION_SECRET;
  const configured = !!(process.env.COG_PASSWORD || process.env.COG_REPS);
  if (!secret) {
    if (process.env.NODE_ENV !== "production" && !configured) {
      // local dev, gate off: pages still get a rep id so /api/me and onboarding work.
      const headers = new Headers(req.headers);
      headers.set("x-cog-rep", process.env.COG_DEV_REP ?? ADMIN_ID);
      return NextResponse.next({ request: { headers } });
    }
    return new NextResponse("Cog is not configured: set COG_SESSION_SECRET and COG_REPS (or COG_PASSWORD).", {
      status: 503,
      headers: { "content-type": "text/plain; charset=utf-8" },
    });
  }

  const repId = await sessionRep(req.cookies.get(SESSION_COOKIE)?.value, secret);
  if (repId) {
    const isPage = !wantsJson(req, pathname) && req.method === "GET";
    if (isPage && pathname !== "/onboarding" && needsOnboarding(req, repId)) {
      const to = req.nextUrl.clone();
      to.pathname = "/onboarding";
      to.search = "";
      const res = NextResponse.redirect(to);
      res.headers.set("cache-control", "no-store");
      return res;
    }
    const headers = new Headers(req.headers);
    headers.set("x-cog-rep", repId);
    const res = NextResponse.next({ request: { headers } });
    res.headers.set("x-cog-rep", repId);
    return res;
  }

  if (wantsJson(req, pathname)) {
    return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: { "cache-control": "no-store" } });
  }
  const login = req.nextUrl.clone();
  login.pathname = "/login";
  login.search = "";
  const next = `${pathname}${search}`;
  if (next !== "/") login.searchParams.set("next", next);
  const res = NextResponse.redirect(login);
  res.headers.set("cache-control", "no-store");
  return res;
}

export const config = {
  // Everything except Next's build assets and image optimizer. /data/* is deliberately included.
  matcher: ["/((?!_next/static|_next/image).*)"],
};
