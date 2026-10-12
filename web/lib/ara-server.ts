/**
 * Server-side access to the Python API. Route handlers use this, never the browser: in a deployment the browser
 * talks to /api/ara/* (app/api/ara/[...path]/route.ts), which sits behind the rep login and adds the shared key.
 *
 *   ARA_API_URL  absolute base of the Python API (falls back to NEXT_PUBLIC_API_URL, then http://localhost:8787)
 *   ARA_API_KEY  shared secret the API checks in the X-ARA-Key header (unset locally: the API then accepts anything)
 */
function absolute(u: string | undefined): string | null {
  return u && /^https?:\/\//.test(u) ? u.replace(/\/$/, "") : null;
}

export const ARA_API_URL = absolute(process.env.ARA_API_URL) ?? absolute(process.env.NEXT_PUBLIC_API_URL) ?? "http://127.0.0.1:8787";

export function araHeaders(init?: HeadersInit): Headers {
  const h = new Headers(init);
  const key = process.env.ARA_API_KEY;
  if (key) h.set("x-ara-key", key);
  return h;
}

export function araFetch(path: string, init?: RequestInit): Promise<Response> {
  return fetch(`${ARA_API_URL}${path}`, { cache: "no-store", ...init, headers: araHeaders(init?.headers) });
}
