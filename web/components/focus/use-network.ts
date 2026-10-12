"use client";

import { useCallback, useEffect, useState } from "react";
import { fetchNetwork, type NetworkPayload } from "@/lib/network-api";
import { useDataMode } from "@/lib/use-api";

/** The rep's LinkedIn connections (live API, a dropped file in this browser, or the export). Null while loading. */
export function useRepNetwork(rep: string | null) {
  const mode = useDataMode();
  const [payload, setPayload] = useState<NetworkPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!rep) return;
    let alive = true;
    setError(null);
    fetchNetwork(rep)
      .then((p) => alive && setPayload(p))
      .catch((e: unknown) => alive && setError(e instanceof Error ? e.message : "Could not load your network."));
    return () => {
      alive = false;
    };
  }, [rep, mode, tick]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { payload, setPayload, error, reload };
}
