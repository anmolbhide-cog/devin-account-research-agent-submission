"use client";

import { useEffect, useState } from "react";
import { useMe } from "./me";

const KEY = "cog.me";

/**
 * The signed-in rep for links and defaults (rep-scoped nav, "Write in the voice of", feedback attribution).
 * Wraps useMe() and remembers the last answer in localStorage so links render with the right id before
 * /api/me returns. `id` is null only on a first visit before /api/me answers.
 */
export function useCurrentRep(): { id: string | null; name: string | null; loading: boolean } {
  const { me, loading } = useMe();
  const [cached, setCached] = useState<{ id: string; name: string } | null>(null);
  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(KEY);
      if (raw) setCached(JSON.parse(raw) as { id: string; name: string });
    } catch {
      /* private window or blocked storage: fall through to /api/me */
    }
  }, []);
  useEffect(() => {
    if (!me) return;
    try {
      window.localStorage.setItem(KEY, JSON.stringify({ id: me.id, name: me.name }));
    } catch {
      /* ignore */
    }
  }, [me]);
  const id = me?.id ?? cached?.id ?? null;
  const name = me?.name ?? cached?.name ?? null;
  return { id, name, loading: loading && !id };
}

/** Rep-scoped routes. */
export const repHref = (id: string | null | undefined, sub = "") => `/reps/${encodeURIComponent(id || "default")}${sub}`;
