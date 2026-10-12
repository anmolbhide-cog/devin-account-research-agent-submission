/**
 * Who is signed in, and their LinkedIn background.
 *
 *   useMe()                client hook over GET /api/me -> { id, name, has_background, placeholder, onboarded, mode }
 *   getRep()               server helper: the rep id the middleware forwarded as `x-cog-rep` (null when unauthenticated)
 *   fetchBackground(id)    GET /reps/<id>/background (live) or /data/reps/<id>/background.json (static); null when absent
 *   submitLinkedIn(id,url) POST /reps/<id>/linkedin (live only; ReadOnlyError in static mode)
 *   markOnboarded()        POST /api/onboarded (sets the cog_onboarded cookie)
 */
"use client";

import { useCallback, useEffect, useSyncExternalStore } from "react";
import { API_URL, ApiError, isStatic, ReadOnlyError } from "./api";

export interface Me {
  id: string;
  name: string;
  has_background: boolean | null;
  placeholder: boolean;
  onboarded: boolean;
  mode: "static" | "live";
}

export interface RepSchool {
  school: string;
  degree: string | null;
  field: string | null;
  start: string | null;
  end: string | null;
  domain?: string | null;
  logo?: string | null;
  location?: string | null;
}

export interface RepJob {
  company: string;
  title: string | null;
  domain: string | null;
  company_id: number | null;
  start: string | null;
  end: string | null;
  current: boolean;
  logo?: string | null;
  location?: string | null;
  description?: string | null;
  industry?: string | null;
}

export interface RepPost {
  url: string | null;
  date: string | null;
  text: string;
  reactions: number | null;
  comments: number | null;
}

/** Mirrors ara/reps/background.py RepBackground. */
export interface RepBackground {
  rep_id: string;
  linkedin_url: string;
  crustdata_person_id: number | null;
  name: string | null;
  headline: string | null;
  current_title: string | null;
  company: string | null;
  location: string | null;
  photo_url: string | null;
  summary_llm: string;
  schools: RepSchool[];
  jobs: RepJob[];
  skills: string[];
  posting_themes: string[];
  recent_posts: RepPost[];
  connections: number | null;
  followers: number | null;
  connected_sources: string[];
  credits_spent: number;
  placeholder: boolean;
  built_at: string;
  pronoun?: string | null;
  about?: string | null;
  years_of_experience?: string | null;
}

/* One shared answer for the whole page: every component that asks who is signed in (nav, Track buttons, person
 * chips, plan cards) reads the same store, so /api/me is fetched once per page, not once per component. */
interface MeState {
  me: Me | null;
  loading: boolean;
  error: string | null;
}
let meState: MeState = { me: null, loading: true, error: null };
let meInflight: Promise<void> | null = null;
let meFetched = false;
const meListeners = new Set<() => void>();
const setMeState = (next: Partial<MeState>) => {
  meState = { ...meState, ...next };
  for (const l of meListeners) l();
};
const subscribeMe = (l: () => void) => {
  meListeners.add(l);
  return () => {
    meListeners.delete(l);
  };
};
const meSnapshot = () => meState;
const ME_SERVER: MeState = { me: null, loading: true, error: null };

/** Fetch /api/me (once; concurrent callers share the request). `force` refetches. */
export function loadMe(force = false): Promise<void> {
  if (meInflight) return meInflight;
  if (meFetched && !force) return Promise.resolve();
  meFetched = true;
  setMeState({ loading: true });
  const p = fetch("/api/me", { cache: "no-store" })
    .then(async (res) => {
      if (res.status === 401) {
        setMeState({ me: null, error: "Not signed in" });
        return;
      }
      if (!res.ok) throw new Error(`/api/me ${res.status}`);
      setMeState({ me: (await res.json()) as Me, error: null });
    })
    .catch((e: unknown) => setMeState({ error: (e as Error).message }))
    .finally(() => {
      if (meInflight === p) meInflight = null;
      setMeState({ loading: false });
    });
  meInflight = p;
  return p;
}

export function useMe(): { me: Me | null; loading: boolean; error: string | null; reload: () => void } {
  const s = useSyncExternalStore(subscribeMe, meSnapshot, () => ME_SERVER);
  useEffect(() => {
    void loadMe();
  }, []);
  const reload = useCallback(() => {
    void loadMe(true);
  }, []);
  return { me: s.me, loading: s.loading, error: s.error, reload };
}

/** Server components and route handlers: the rep id from the `x-cog-rep` request header (set by middleware). */
export async function getRep(): Promise<string | null> {
  const mod = (await import("next/headers")) as { headers: () => Promise<{ get(name: string): string | null }> };
  const h = await mod.headers();
  return h.get("x-cog-rep");
}

const enc = encodeURIComponent;

async function liveBackground(repId: string): Promise<RepBackground | null> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/reps/${enc(repId)}/background`, { cache: "no-store" });
  } catch (e) {
    throw new ApiError(0, `API unreachable at ${API_URL} (${(e as Error).message})`);
  }
  if (res.status === 404) return null;
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  return (await res.json()) as RepBackground;
}

async function staticBackground(repId: string): Promise<RepBackground | null> {
  const res = await fetch(`/data/reps/${enc(repId)}/background.json`, { cache: "no-store" });
  if (res.status === 404) return null;
  if (res.status === 401) throw new ApiError(401, "Session expired: sign in again");
  if (!res.ok) throw new ApiError(res.status, `no static background for ${repId}`);
  return (await res.json()) as RepBackground;
}

/** The rep's background, or null when none has been built. Live first, static export as fallback. */
export async function fetchBackground(repId: string): Promise<RepBackground | null> {
  if (isStatic()) return staticBackground(repId);
  try {
    return await liveBackground(repId);
  } catch (e) {
    if (e instanceof ApiError && e.status === 0) return staticBackground(repId);
    throw e;
  }
}

/** Builds the background from a LinkedIn URL (about 11 Crustdata credits). Live API only. */
export async function submitLinkedIn(repId: string, url: string): Promise<RepBackground> {
  if (isStatic()) throw new ReadOnlyError();
  let res: Response;
  try {
    res = await fetch(`${API_URL}/reps/${enc(repId)}/linkedin`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
      cache: "no-store",
    });
  } catch (e) {
    throw new ApiError(0, `API unreachable at ${API_URL} (${(e as Error).message})`);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* keep statusText */
    }
    throw new ApiError(res.status, detail);
  }
  const body = (await res.json()) as { background: RepBackground };
  return body.background;
}

export async function markOnboarded(): Promise<void> {
  await fetch("/api/onboarded", { method: "POST", cache: "no-store" });
}

export async function resetOnboarding(): Promise<void> {
  await fetch("/api/onboarded", { method: "DELETE", cache: "no-store" });
}

/** SVG data URI with the person's initials, for reps without a profile photo. */
export function initialsAvatar(name: string | null | undefined): string {
  const initials =
    (name ?? "")
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((w) => w[0]!.toUpperCase())
      .join("") || "?";
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160" viewBox="0 0 160 160">` +
    `<rect width="160" height="160" rx="80" fill="#1f2937"/>` +
    `<text x="80" y="80" dy=".35em" text-anchor="middle" font-family="ui-sans-serif, system-ui, sans-serif" font-size="64" font-weight="600" fill="#f9fafb">${initials}</text></svg>`;
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}
