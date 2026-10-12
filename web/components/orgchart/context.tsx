"use client";

import { createContext, useContext, type ReactNode } from "react";
import type { ApiError, OrgChart } from "@/lib/api";

/** The account's inferred org chart, loaded once by the brief page and read by the People section and the person
 *  sheet (which lives above the section in the tree, so a context carries it). */
export type OrgChartState = { chart: OrgChart | null; loading: boolean; error: ApiError | null };

const Ctx = createContext<OrgChartState>({ chart: null, loading: false, error: null });

export function OrgChartProvider({ value, children }: { value: OrgChartState; children: ReactNode }) {
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useOrgChart(): OrgChartState {
  return useContext(Ctx);
}
