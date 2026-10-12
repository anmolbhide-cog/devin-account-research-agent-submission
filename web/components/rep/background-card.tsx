"use client";

/* The rep's LinkedIn background: ProfileCard (21st.dev) next to the summary, schools and a past-companies timeline.
   RepBackgroundCard renders a loaded background; RepBackgroundPanel loads it for a rep id (for the rep page). */

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ProfileCard } from "@/components/ui/info-card";
import { Tag } from "@/components/badges";
import { EmptyState, Loading } from "@/components/empty-state";
import { fetchBackground, initialsAvatar, type RepBackground, type RepJob } from "@/lib/me";
import { cn } from "@/lib/utils";
import { CompanyLogo } from "@/components/company-logo";
import { fmtDate } from "@/lib/format";

function year(s: string | null | undefined): string {
  return s ? s.slice(0, 4) : "";
}

function span(start: string | null, end: string | null, current: boolean): string {
  const a = year(start) || "?";
  const b = current ? "now" : year(end) || "?";
  return `${a} to ${b}`;
}

function Timeline({ jobs }: { jobs: RepJob[] }) {
  if (jobs.length === 0) return <p className="text-[12px] text-muted-foreground">No employment history on the profile.</p>;
  return (
    <ol className="relative ml-2 border-l pl-4">
      {jobs.map((j, i) => (
        <li key={`${j.company}-${i}`} className="relative flex gap-3 pb-3 last:pb-0">
          <span className={cn("absolute -left-[21px] top-2.5 size-2.5 rounded-full border-2 border-background", j.current ? "bg-success" : "bg-muted-foreground/60")} />
          <CompanyLogo domain={j.domain} name={j.company} size="md" />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3">
              <div className="text-[13px] font-medium leading-5">
                {j.company}
                {j.title ? <span className="font-normal text-muted-foreground"> · {j.title}</span> : null}
              </div>
              <div className="text-[11px] tabular-nums text-muted-foreground">{span(j.start, j.end, j.current)}</div>
            </div>
            {j.location || j.industry ? (
              <div className="text-[11px] text-muted-foreground">{[j.industry, j.location].filter(Boolean).join(" · ")}</div>
            ) : null}
          </div>
        </li>
      ))}
    </ol>
  );
}

export function RepBackgroundCard({ background, className, compact = false }: { background: RepBackground; className?: string; compact?: boolean }) {
  const router = useRouter();
  const bg = background;
  const name = bg.name ?? bg.rep_id;
  const role = bg.headline ?? bg.current_title ?? (bg.company ? `at ${bg.company}` : "Rep");
  const tags = bg.posting_themes.slice(0, 3);
  const past = bg.jobs.filter((j) => !j.current);
  const current = bg.jobs.filter((j) => j.current);

  return (
    <div className={cn("grid gap-6 md:grid-cols-[auto_1fr]", className)}>
      <div className="flex justify-center md:justify-start">
        <ProfileCard
          name={name}
          role={role}
          status="online"
          avatar={bg.photo_url || initialsAvatar(name)}
          tags={tags}
          isVerified={!bg.placeholder}
          followers={bg.connections ?? undefined}
          followersLabel="connections"
          primaryTitle="Open LinkedIn"
          secondaryTitle="Rebuild from LinkedIn"
          onPrimary={() => {
            if (bg.linkedin_url) window.open(bg.linkedin_url, "_blank", "noopener,noreferrer");
          }}
          onSecondary={() => router.push("/onboarding?rebuild=1")}
        />
      </div>
      <div className="min-w-0 space-y-5">
        {bg.placeholder ? (
          <div className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-[12px] leading-5">
            Placeholder background. Paste a LinkedIn URL on the onboarding page with the live API running to build the real one.
          </div>
        ) : null}
        <section>
          <h3 className="text-[13px] font-semibold leading-5">Who they are</h3>
          <p className="mt-1 text-[13px] leading-6">{bg.summary_llm || "No summary yet."}</p>
          {bg.about ? (
            <details className="mt-1 text-[12px] leading-5 text-muted-foreground">
              <summary className="cursor-pointer select-none">About, in their words</summary>
              <p className="mt-1 whitespace-pre-line">{bg.about}</p>
            </details>
          ) : null}
          <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
            {bg.location ? <span>{bg.location}</span> : null}
            {bg.company ? <span>{current[0]?.title ? `${current[0].title}, ` : ""}{bg.company}</span> : null}
            {bg.followers != null ? <span>{bg.followers.toLocaleString()} followers</span> : null}
            {bg.years_of_experience ? <span>{bg.years_of_experience} experience</span> : null}
            {bg.pronoun ? <span>{bg.pronoun}</span> : null}
          </div>
        </section>
        {bg.posting_themes.length ? (
          <section>
            <h3 className="text-[13px] font-semibold leading-5">Posts about</h3>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {bg.posting_themes.map((t) => (
                <Tag key={t}>{t}</Tag>
              ))}
            </div>
          </section>
        ) : null}
        <div className={cn("grid gap-5", compact ? "" : "lg:grid-cols-2")}>
          <section>
            <h3 className="text-[13px] font-semibold leading-5">Career</h3>
            <div className="mt-2">
              <Timeline jobs={[...current, ...past]} />
            </div>
          </section>
          <section>
            <h3 className="text-[13px] font-semibold leading-5">Schools</h3>
            {bg.schools.length === 0 ? (
              <p className="mt-2 text-[12px] text-muted-foreground">No education on the profile.</p>
            ) : (
              <ul className="mt-2 space-y-2">
                {bg.schools.map((s, i) => (
                  <li key={`${s.school}-${i}`} className="flex gap-3 text-[13px] leading-5">
                    <CompanyLogo domain={s.domain} name={s.school} size="md" />
                    <div className="min-w-0">
                      <div className="font-medium">{s.school}</div>
                      <div className="text-[11px] text-muted-foreground">
                        {[s.degree, s.field].filter(Boolean).join(", ")}
                        {s.start || s.end ? ` · ${s.start ?? "?"} to ${s.end ?? "?"}` : ""}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {bg.skills.length ? (
              <div className="mt-3">
                <div className="text-[11px] font-medium text-muted-foreground">Skills</div>
                <div className="mt-1 flex flex-wrap gap-1">
                  {bg.skills.slice(0, 12).map((s) => (
                    <Tag key={s}>{s}</Tag>
                  ))}
                </div>
              </div>
            ) : null}
          </section>
        </div>
        {!compact && bg.recent_posts.length ? (
          <section>
            <h3 className="text-[13px] font-semibold leading-5">Recent posts</h3>
            <ul className="mt-2 space-y-2">
              {bg.recent_posts.slice(0, 5).map((p, i) => (
                <li key={p.url ?? i} className="rounded-md border px-3 py-2 text-[12px] leading-5">
                  <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
                    <span>{p.date ? fmtDate(p.date) : ""}</span>
                    <span>
                      {p.reactions != null ? `${p.reactions} reactions` : ""}
                      {p.comments != null ? ` · ${p.comments} comments` : ""}
                    </span>
                  </div>
                  <p className="mt-0.5">{p.text}</p>
                  {p.url ? (
                    <a href={p.url} target="_blank" rel="noreferrer" className="text-[11px] text-brand hover:underline">
                      open post
                    </a>
                  ) : null}
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </div>
    </div>
  );
}

/** Self-loading variant for the rep page: `<RepBackgroundPanel repId="anmol" />`. */
export function RepBackgroundPanel({ repId, className, compact }: { repId: string; className?: string; compact?: boolean }) {
  const [bg, setBg] = useState<RepBackground | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    setBg(undefined);
    fetchBackground(repId)
      .then((b) => alive && setBg(b))
      .catch((e: unknown) => alive && (setError((e as Error).message), setBg(null)));
    return () => {
      alive = false;
    };
  }, [repId]);
  if (bg === undefined) return <Loading rows={4} className={className} />;
  if (bg === null) {
    return (
      <EmptyState
        title="No LinkedIn background yet"
        description={error ?? "Paste the rep's LinkedIn URL on the onboarding page and Cog builds it from Crustdata."}
        action={
          <Link href="/onboarding" className="text-[12px] text-brand hover:underline">
            Open onboarding
          </Link>
        }
      />
    );
  }
  return <RepBackgroundCard background={bg} className={className} compact={compact} />;
}
