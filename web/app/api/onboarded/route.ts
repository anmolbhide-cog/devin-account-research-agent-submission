import { NextResponse, type NextRequest } from "next/server";
import { flagCookieOptions, NEEDS_ONBOARDING_COOKIE, ONBOARDED_COOKIE } from "@/lib/session";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** POST /api/onboarded marks onboarding done for this browser ("Looks right"); DELETE resets it. */
export function POST(req: NextRequest) {
  if (!req.headers.get("x-cog-rep")) return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  const secure = process.env.NODE_ENV === "production";
  const res = NextResponse.json({ ok: true }, { headers: { "cache-control": "no-store" } });
  res.cookies.set(ONBOARDED_COOKIE, "1", flagCookieOptions(secure));
  res.cookies.set(NEEDS_ONBOARDING_COOKIE, "", flagCookieOptions(secure, 0));
  return res;
}

export function DELETE(req: NextRequest) {
  if (!req.headers.get("x-cog-rep")) return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  const secure = process.env.NODE_ENV === "production";
  const res = NextResponse.json({ ok: true }, { headers: { "cache-control": "no-store" } });
  res.cookies.set(ONBOARDED_COOKIE, "", flagCookieOptions(secure, 0));
  return res;
}
