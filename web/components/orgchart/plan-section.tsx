"use client";

import { api } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { ErrorBanner, Loading } from "@/components/empty-state";
import { SectionHeading } from "@/components/focus/bits";
import { OrgChart } from "./org-chart";

/** "Who reports to whom" on the account plan: the inferred org chart around the people in the plan. */
export function OrgChartSection({ domain }: { domain: string }) {
  const chart = useApi(() => api.orgChart(domain), [domain]);
  if (chart.error?.status === 404 && !chart.data) return null;
  return (
    <section className="space-y-3">
      <SectionHeading
        title="Who reports to whom"
        subtitle="The chain of command around your targets, inferred from titles, teams, start dates and who engages with whose posts. Dashed lines are inferred reporting lines with a confidence; the darker the solid line, the more the two people interact on LinkedIn. Click a face for the proof."
      />
      {chart.loading && !chart.data ? <Loading rows={4} /> : null}
      {chart.error && !chart.data ? <ErrorBanner error={chart.error} /> : null}
      {chart.data ? <OrgChart chart={chart.data} height="min(70vh, 640px)" /> : null}
    </section>
  );
}
