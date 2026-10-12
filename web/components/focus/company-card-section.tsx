"use client";

import Link from "next/link";
import { api } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { CompanyCardView } from "@/components/company-card";
import { SectionHeading } from "./bits";

/** The company card at the top of the plan page, the first thing a rep reads: HQ, industry, who they sell to, revenue,
 *  employees and growth in plain words, each with its source, then employee count over time as a chart. Loads on its
 *  own (GET /accounts/{domain}/company-card) so the plan is never held up; shows nothing when the account has no
 *  research yet. */
export function CompanyCardSection({ domain }: { domain: string }) {
  const card = useApi(() => api.companyCard(domain), [domain]);
  const c = card.data;
  if (!c || !c.answered?.length) return null;
  return (
    <section aria-labelledby="company-card" className="space-y-3">
      <SectionHeading
        id="company-card"
        title={`About ${c.name ?? domain}`}
        aside={
          <Link href={`/accounts/${encodeURIComponent(domain)}?view=research`} className="hover:text-foreground">
            All facts and sources
          </Link>
        }
      />
      <div className="rounded-xl border border-border bg-card px-4 py-3 sm:px-5 sm:py-4">
        <CompanyCardView card={c} compact />
      </div>
    </section>
  );
}
