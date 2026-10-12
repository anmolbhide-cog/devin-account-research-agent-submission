import { ExternalLink } from "lucide-react";
import type { TechStack } from "@/lib/api";
import { fmtNum } from "@/lib/format";
import { cn } from "@/lib/utils";
import { CompanyLogo } from "@/components/company-logo";
import { techDomain } from "@/lib/tech-logos";

/** Groups shown on the plan page, in this order; the research view shows every group. */
const PLAN_GROUPS = ["scm", "ai_coding", "legacy", "ci_cd", "languages", "cloud"];

/** "What they run": the account's tech stack from Sumble job posts, grouped through the Devin lens. Chips carry the
 *  number of job posts confirming use; the ones that matter for Devin (source control it opens PRs in, AI coding
 *  tools already bought, legacy to migrate) are tinted. */
export function WhatTheyRun({ stack, all = false, max = 6 }: { stack: TechStack; all?: boolean; max?: number }) {
  const url = stack.url ?? stack.org?.url ?? null;
  const groups = all
    ? stack.groups
    : PLAN_GROUPS.map((k) => stack.groups.find((g) => g.key === k)).filter((g): g is NonNullable<typeof g> => !!g);
  if (!groups.length) return null;
  return (
    <div className="space-y-3">
      <dl className="space-y-2.5">
        {groups.map((g) => (
          <div key={g.key} className="grid gap-1.5 sm:grid-cols-[150px_1fr] sm:gap-3">
            <dt className="pt-0.5 text-[13px] text-muted-foreground">{g.label}</dt>
            <dd className="flex flex-wrap gap-1.5">
              {g.items.slice(0, max).map((i) => (
                <span
                  key={i.name}
                  title={
                    i.integrates === true
                      ? "Devin opens PRs here natively"
                      : i.integrates === false
                        ? "Not a native Devin integration: plan a mirror"
                        : i.jobs !== null
                          ? `${fmtNum(i.jobs)} job posts confirm use`
                          : undefined
                  }
                  className={cn(
                    "inline-flex h-6 items-center gap-1.5 rounded-full py-0.5 pl-1 pr-2.5 text-[12px] font-medium",
                    i.devin_relevant && g.key !== "languages" && g.key !== "cloud"
                      ? "bg-brand-soft text-brand-ink"
                      : "bg-muted text-muted-foreground",
                  )}
                >
                  <CompanyLogo domain={techDomain(i.name)} name={i.name} size="xs" className="border-0 bg-transparent" />
                  {i.name}
                  {i.jobs !== null && i.jobs !== undefined ? <span className="tabular-nums opacity-70">{fmtNum(i.jobs)}</span> : null}
                </span>
              ))}
            </dd>
          </div>
        ))}
      </dl>
      <p className="text-[12px] text-muted-foreground">
        Counts are job posts confirming use.{" "}
        {url ? (
          <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline decoration-border hover:text-foreground">
            Source: Sumble <ExternalLink className="size-3" />
          </a>
        ) : (
          "Source: Sumble."
        )}
      </p>
    </div>
  );
}
