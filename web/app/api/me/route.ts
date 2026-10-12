import { NextResponse, type NextRequest } from "next/server";
import { ADMIN_ID, ONBOARDED_COOKIE, parseRegistry } from "@/lib/session";
import repsIndex from "@/public/data/reps/index.json";

import { araFetch } from "@/lib/ara-server";
export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const STATIC = process.env.NEXT_PUBLIC_DATA_MODE === "static";

type IndexRow = { id: string; name?: string | null; has_background?: boolean; placeholder?: boolean };

export interface MePayload {
  id: string;
  name: string;
  /** true/false when known; null when the live API could not be reached. */
  has_background: boolean | null;
  placeholder: boolean;
  onboarded: boolean;
  mode: "static" | "live";
}

/** GET /api/me: the signed-in rep (from the x-cog-rep header the middleware sets). */
export async function GET(req: NextRequest) {
  const id = req.headers.get("x-cog-rep");
  if (!id) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: { "cache-control": "no-store" } });

  const rows = (repsIndex as { reps?: IndexRow[] }).reps ?? [];
  const indexRow = rows.find((r) => r.id === id);
  const registryRow = parseRegistry(process.env.COG_REPS).find((r) => r.id === id);
  let name = registryRow?.name || indexRow?.name || (id === ADMIN_ID ? "Admin" : id);
  let has_background: boolean | null = indexRow ? !!indexRow.has_background : false;
  let placeholder = !!indexRow?.placeholder;

  if (!STATIC) {
    try {
      const ctrl = new AbortController();
      const t = setTimeout(() => ctrl.abort(), 2500);
      const res = await araFetch(`/reps/${encodeURIComponent(id)}/background`, { signal: ctrl.signal });
      clearTimeout(t);
      if (res.status === 404) {
        has_background = false;
        placeholder = false;
      } else if (res.ok) {
        const body = (await res.json()) as { name?: string | null; placeholder?: boolean };
        placeholder = !!body.placeholder;
        has_background = !placeholder;
        if (!registryRow?.name && body.name) name = body.name;
      } else {
        has_background = null;
      }
    } catch {
      has_background = null;
    }
  }

  const payload: MePayload = {
    id,
    name,
    has_background: id === ADMIN_ID ? false : has_background,
    placeholder,
    onboarded: req.cookies.get(ONBOARDED_COOKIE)?.value === "1",
    mode: STATIC ? "static" : "live",
  };
  return NextResponse.json(payload, { headers: { "cache-control": "no-store" } });
}
