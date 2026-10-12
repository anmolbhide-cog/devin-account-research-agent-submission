import { NextResponse, type NextRequest } from "next/server";
import { NEEDS_ONBOARDING_COOKIE, SESSION_COOKIE } from "@/lib/session";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

function clear(res: NextResponse) {
  const base = { httpOnly: true, secure: process.env.NODE_ENV === "production", sameSite: "lax" as const, path: "/", maxAge: 0 };
  res.cookies.set(SESSION_COOKIE, "", base);
  res.cookies.set(NEEDS_ONBOARDING_COOKIE, "", base);
  // cog_onboarded is kept on purpose: onboarding runs once per browser, not once per sign-in.
  res.headers.set("cache-control", "no-store");
  return res;
}

/** GET /api/logout clears the session and lands on /login (used by the sidebar link). */
export function GET(req: NextRequest) {
  const url = req.nextUrl.clone();
  url.pathname = "/login";
  url.search = "";
  return clear(NextResponse.redirect(url, { status: 303 }));
}

/** POST /api/logout clears the session and returns JSON (for fetch callers). */
export function POST() {
  return clear(NextResponse.json({ ok: true }));
}
