"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, dataMode, subscribeDataMode, type DataMode } from "./api";

export interface AsyncState<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
  setData: (updater: T | ((prev: T | null) => T | null)) => void;
}

/** Minimal data hook: runs the loader on mount (and when `deps` change), exposes reload and optimistic setData. */
export function useApi<T>(loader: () => Promise<T>, deps: unknown[] = [], opts: { enabled?: boolean } = {}): AsyncState<T> {
  const enabled = opts.enabled ?? true;
  const [data, setDataState] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(enabled);
  const [tick, setTick] = useState(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    setLoading(true);
    loaderRef
      .current()
      .then((d) => {
        if (!alive) return;
        setDataState(d);
        setError(null);
      })
      .catch((e: unknown) => {
        if (!alive) return;
        setError(e instanceof ApiError ? e : new ApiError(0, (e as Error).message));
      })
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tick, enabled, ...deps]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const setData = useCallback((updater: T | ((prev: T | null) => T | null)) => {
    setDataState((prev) => (typeof updater === "function" ? (updater as (p: T | null) => T | null)(prev) : updater));
  }, []);
  return { data, error, loading, reload, setData };
}

/** "live" or "static"; re-renders when the client falls back to the static export after a network error. */
export function useDataMode(): DataMode {
  const [mode, setMode] = useState<DataMode>(() => dataMode());
  useEffect(() => {
    setMode(dataMode());
    return subscribeDataMode(setMode);
  }, []);
  return mode;
}
