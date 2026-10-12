"use client";

/* One shared list of the rep's tracked companies, so every Track button, the Tracking tab and the nav badge agree
 * without each fetching on its own. Mutations update the list optimistically and roll back on error. */
import { useCallback, useEffect, useSyncExternalStore } from "react";
import { isReadOnlyError } from "./api";
import { tracker, type TrackedCompany } from "./screener";
import { useCurrentRep } from "./current-rep";
import { toast } from "./toast";

interface State {
  rep: string | null;
  companies: TrackedCompany[] | null;
  error: string | null;
}

let state: State = { rep: null, companies: null, error: null };
let inflight: Promise<void> | null = null;
const listeners = new Set<() => void>();
const set = (next: Partial<State>) => {
  state = { ...state, ...next };
  for (const l of listeners) l();
};
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
};
const snapshot = () => state;
const EMPTY: State = { rep: null, companies: null, error: null };

export function refreshTracker(rep: string | null): Promise<void> {
  if (!rep) return Promise.resolve();
  if (state.rep !== rep) set({ rep, companies: null, error: null });
  const p = tracker
    .companies(rep)
    .then((companies) => {
      if (state.rep === rep) set({ companies, error: null });
    })
    .catch((e: unknown) => {
      if (state.rep === rep) set({ error: e instanceof Error ? e.message : "Could not load tracked companies." });
    })
    .finally(() => {
      if (inflight === p) inflight = null;
    });
  inflight = p;
  return p;
}

export function useTracker() {
  const { id: rep } = useCurrentRep();
  const s = useSyncExternalStore(subscribe, snapshot, () => EMPTY);
  useEffect(() => {
    if (rep && (state.rep !== rep || (state.companies === null && !inflight))) void refreshTracker(rep);
  }, [rep]);

  const companies = s.rep === rep ? s.companies : null;
  const isTracked = useCallback((domain: string) => !!companies?.some((c) => c.domain === domain), [companies]);

  const toggle = useCallback(
    async (domain: string, name?: string | null): Promise<boolean> => {
      if (!rep) return false;
      const before = state.companies ?? [];
      const was = before.some((c) => c.domain === domain);
      set({
        companies: was
          ? before.filter((c) => c.domain !== domain)
          : [{ domain, name: name ?? domain, tracked_at: new Date().toISOString(), last_checked: null, new_updates: 0, top_update: null }, ...before],
      });
      try {
        if (was) await tracker.untrack(rep, domain);
        else await tracker.track(rep, domain, name);
        void refreshTracker(rep);
        toast(was ? `Stopped tracking ${name ?? domain}.` : `Tracking ${name ?? domain}. Updates show up under Watchlist, Tracking.`);
        return !was;
      } catch (e) {
        set({ companies: before });
        if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not change tracking.", { tone: "warning" });
        return was;
      }
    },
    [rep],
  );

  const newCount = (companies ?? []).reduce((n, c) => n + (c.new_updates || 0), 0);
  return { rep, companies, error: s.rep === rep ? s.error : null, loading: companies === null, isTracked, toggle, newCount, refresh: () => refreshTracker(rep) };
}
