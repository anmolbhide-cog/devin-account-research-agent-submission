/**
 * Same-origin relay to the Python API: /api/ara/<path> -> ARA_API_URL/<path>. The middleware has already checked
 * the rep's session (every /api/* route except login/logout needs one), so the API itself is never reachable from
 * the open internet without a login; this handler adds the shared X-ARA-Key and the signed-in rep id.
 *
 * Set NEXT_PUBLIC_API_URL=/api/ara in a deployment so the browser client (lib/api.ts) goes through here.
 * Bodies and responses are streamed, so uploads and the run console's server-sent events pass through unchanged.
 */
import { NextRequest } from "next/server";
import { ARA_API_URL, araHeaders } from "@/lib/ara-server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const maxDuration = 300;

const HOP = ["host", "connection", "content-length", "cookie", "authorization", "x-ara-key", "accept-encoding"];

async function relay(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }): Promise<Response> {
  const { path } = await params;
  const target = `${ARA_API_URL}/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;
  const headers = araHeaders();
  req.headers.forEach((v, k) => { if (!HOP.includes(k.toLowerCase())) headers.set(k, v); });
  const rep = req.headers.get("x-cog-rep");
  if (rep) headers.set("x-cog-rep", rep);
  const hasBody = req.method !== "GET" && req.method !== "HEAD";
  let res: Response;
  try {
    res = await fetch(target, {
      method: req.method, headers, cache: "no-store", redirect: "manual",
      ...(hasBody ? { body: req.body, duplex: "half" } : {}),
    } as RequestInit);
  } catch (e) {
    return Response.json({ detail: `API unreachable (${(e as Error).message})` }, { status: 502 });
  }
  const out = new Headers(res.headers);
  out.delete("content-encoding");
  out.delete("content-length");
  out.set("cache-control", "no-store");
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers: out });
}

export { relay as GET, relay as POST, relay as PUT, relay as PATCH, relay as DELETE };
