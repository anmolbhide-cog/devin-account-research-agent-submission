"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { fetchBackground, useMe } from "@/lib/me";
import { NetworkView } from "@/components/network/view";

/* /reps/<id>/network. The rep is the signed-in rep (useMe); the route param is the fallback, and `/reps/me/network`
 * always means the signed-in rep. Another rep's id in the route shows that rep's map (a manager looking at a rep). */
export function NetworkPage({ routeRep }: { routeRep: string }) {
  const { me, loading } = useMe();
  const rep = routeRep === "me" ? me?.id ?? null : routeRep || me?.id || null;
  const mine = !!me && me.id === rep;
  const [repName, setRepName] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    setRepName(null);
    if (!rep || mine) return;
    fetchBackground(rep)
      .then((bg) => alive && setRepName(bg?.name ?? null))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [rep, mine]);
  if (!rep) return loading ? <div className="h-[70dvh] animate-pulse rounded-xl border bg-card" /> : <div className="text-[13px] text-muted-foreground">Sign in to see your network.</div>;
  return (
    <div className="space-y-3">
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <div className="min-w-0">
          <h1 className="text-[18px] font-semibold tracking-tight">{mine ? "My network" : repName ? `${repName}'s network` : "Their network"}</h1>
          <p className="text-[12px] text-muted-foreground">LinkedIn connections around the orb, and the warmest route into the account you are working.</p>
        </div>
        <Link href={`/reps/${encodeURIComponent(rep)}/network/ways-in`} className="text-[12px] font-medium text-brand hover:underline">
          Your ways in, account by account →
        </Link>
      </header>
      <NetworkView key={rep} rep={rep} owner={mine ? me!.name : null} />
    </div>
  );
}
