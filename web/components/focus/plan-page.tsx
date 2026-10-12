"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ArrowLeft, ArrowRight, CalendarDays, ChevronDown, ExternalLink, FileSearch, Loader2, Mail, MessageSquare, Phone, RefreshCw, Sparkles } from "lucide-react";
import { api, isReadOnlyError, type BreakInPlan, type PlanIn, type PlanTarget, type PriorTouch } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { useCurrentRep } from "@/lib/current-rep";
import { toast } from "@/lib/toast";
import { AccountBrief } from "@/components/brief/account-brief";
import { CompanyLogo } from "@/components/company-logo";
import { Face } from "@/components/person-face";
import { EmptyState, ErrorBanner, Loading } from "@/components/empty-state";
import { Checkbox } from "@/components/ui/checkbox";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { OrgChartSection } from "@/components/orgchart/plan-section";
import { CopyButton, hostName, LinkedinIcon, Pill, SampleNote, SectionHeading, secondaryBtn, shortDate } from "./bits";
import { CompanyCardSection } from "./company-card-section";
import { TrackButton } from "./track-button";
import { WhatTheyRun } from "./what-they-run";
import { SendToHeyReach } from "./send-dialog";
import { PeopleProvider, PersonChip, Prose, usePeople } from "./person-chip";
import { cn } from "@/lib/utils";
import { OutcomeButtons, TeachBox } from "@/components/rep/teach-box";
import { WhyNowFeed } from "./why-now-feed";

/** /accounts/<domain>: the break-in plan by default; the full research brief behind "Full research". Old deep links
 *  (?tab=, ?run_id=) still land on the research view. */
export function AccountView({ domain }: { domain: string }) {
  const sp = useSearchParams();
  const research = sp.get("view") === "research" || sp.has("tab") || sp.has("run_id");
  if (research) {
    return (
      <div className="space-y-4">
        <Link href={`/accounts/${domain}`} className="inline-flex items-center gap-1.5 text-[14px] text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-4" /> Back to the plan
        </Link>
        <AccountBrief domain={domain} />
      </div>
    );
  }
  return <PlanPage domain={domain} />;
}

function PlanPage({ domain }: { domain: string }) {
  const { id: rep } = useCurrentRep();
  const plan = useApi(() => api.plan(domain, rep), [domain, rep]);
  const [regen, setRegen] = useState(false);
  const regenerate = async () => {
    setRegen(true);
    try {
      const p = await api.regeneratePlan(domain, rep);
      plan.setData(p);
      toast("Plan updated.");
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not regenerate the plan.", { tone: "warning" });
    } finally {
      setRegen(false);
    }
  };
  const p = plan.data;
  const name = p?.account.name ?? domain;

  return (
    <div className="mx-auto w-full max-w-[880px] space-y-8">
      <header className="space-y-4">
        <div className="flex flex-wrap items-start gap-4">
          <CompanyLogo domain={domain} name={name} size="xl" />
          <div className="min-w-0 flex-1">
            <h1 className="text-[28px] font-semibold leading-tight tracking-tight">{name}</h1>
            <p className="text-[14px] text-muted-foreground">
              Your break-in plan{p?.generated_at ? `, made ${shortDate(p.generated_at, true)}` : ""}
            </p>
          </div>
          <div className="flex w-full flex-wrap gap-2 sm:w-auto">
            {p ? <SendToHeyReach plan={p} domain={domain} rep={rep} className="basis-full sm:basis-auto" /> : null}
            <TrackButton domain={domain} name={name} className="flex-1 whitespace-nowrap sm:flex-none" />
            <button type="button" onClick={regenerate} disabled={regen} className={cn(secondaryBtn, "flex-1 whitespace-nowrap sm:flex-none")}>
              {regen ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />} Regenerate
            </button>
            <Link href={`/accounts/${domain}?view=research`} className={cn(secondaryBtn, "flex-1 whitespace-nowrap sm:flex-none")}>
              <FileSearch className="size-4" /> Full research
            </Link>
          </div>
        </div>
        {p?.fixture ? <SampleNote>Sample plan built from the saved Ford and Capital One research. The live plan replaces it once the planner is running.</SampleNote> : null}
      </header>

      <CompanyCardSection domain={domain} />

      {plan.loading && !p ? <Loading rows={6} /> : null}
      {plan.error && !p ? (
        plan.error.status === 404 ? (
          <EmptyState
            title="No break-in plan yet"
            description="Make a plan builds one from the research and your network. If this company has not been researched yet, start from the Watchlist or Accounts."
            action={
              <div className="flex flex-wrap justify-center gap-2">
                <button type="button" onClick={regenerate} className={secondaryBtn}>
                  <RefreshCw className="size-4" /> Make a plan
                </button>
                <Link href={`/accounts/${domain}?view=research`} className={secondaryBtn}>
                  Full research
                </Link>
              </div>
            }
          />
        ) : (
          <ErrorBanner error={plan.error} />
        )
      ) : null}

      {p ? <PlanBody plan={p} rep={rep} /> : null}
    </div>
  );
}

function PlanBody({ plan, rep }: { plan: BreakInPlan; rep: string | null }) {
  const byId = useMemo(() => new Map(plan.targets.map((t) => [t.contact_id, t])), [plan.targets]);
  return (
    <PeopleProvider people={plan.people} mentions={plan.mentions} domain={plan.domain} rep={rep}>
      <section className="space-y-4">
        <p className="text-[17px] leading-relaxed">
          <Prose text={plan.summary} />
        </p>
        {plan.why_now.length ? (
          <div className="space-y-3">
            <SectionHeading title="Why now" subtitle="What changed at this account, and how often the same thing preceded a Cognition deal." />
            <WhyNowFeed items={plan.why_now} />
          </div>
        ) : null}
      </section>

      {plan.stack?.groups?.length ? (
        <section aria-labelledby="stack" className="space-y-3">
          <SectionHeading id="stack" title="What they run" subtitle="Their tech stack from job posts, read through the Devin lens." />
          {plan.stack.highlights?.length ? (
            <ul className="space-y-0.5 text-[14px] leading-snug">
              {plan.stack.highlights.slice(0, 3).map((h) => (
                <li key={h}>{h}</li>
              ))}
            </ul>
          ) : null}
          <div className="rounded-xl border border-border bg-card p-4">
            <WhatTheyRun stack={plan.stack} max={5} />
          </div>
        </section>
      ) : null}

      <Fold id="reach" title="Who to reach and how" subtitle="Warm intros first. Every message is written in your voice; copy it and send it yourself."
            count={`${plan.targets.length} ${plan.targets.length === 1 ? "person" : "people"}`}>
        <div className="space-y-4">
          {plan.targets.map((t) => (
            <TargetCard key={t.contact_id} t={t} rep={rep} domain={plan.domain} />
          ))}
        </div>
        <TeamIns ins={plan.ins ?? []} account={plan.account.name ?? plan.domain} />
      </Fold>

      <OrgChartSection domain={plan.domain} />

      {plan.steps.length ? <Steps plan={plan} rep={rep} byId={byId} /> : null}

      <p className="text-[12px] text-muted-foreground">
        {plan.hubspot?.connected
          ? `Past touches come from HubSpot${plan.hubspot.source ? ` (${plan.hubspot.source})` : ""}.`
          : plan.hubspot?.error
            ? `HubSpot did not answer (${plan.hubspot.error}); past touches may be missing.`
            : `HubSpot is not connected; past touches come from the ${plan.hubspot?.source ?? "CRM export"}.`}
      </p>
    </PeopleProvider>
  );
}

/* ---------------------------------------------------------------- who at Cognition knows someone there */

/** Every uploaded network against the account: yours first, then each colleague's. A person the rule lets vouch
 *  for a target is marked; the rest are still listed, with the reason, because an associate can tell you who owns
 *  what even when they cannot be the intro. */
function TeamIns({ ins, account }: { ins: PlanIn[]; account: string }) {
  if (!ins.length) {
    return (
      <p className="rounded-xl border border-dashed border-border px-4 py-3 text-[13px] text-muted-foreground">
        Nobody at Cognition is connected to anyone who works or worked at {account}. Upload a connections export on My network and this fills in.
      </p>
    );
  }
  return (
    <div className="space-y-3">
      <SectionHeading title={`Who at Cognition knows someone at ${account}`} />
      {ins.map((g) => (
        <div key={g.rep} className="rounded-xl border border-border bg-card p-4">
          <p className="text-[14px]">
            <span className="font-semibold">{g.yours ? "You" : g.name}</span>{" "}
            {g.yours ? "know" : "knows"} <span className="num">{g.connections.length}</span> {g.connections.length === 1 ? "person" : "people"} there
            {g.can_vouch ? (
              <span className="text-muted-foreground">, {g.can_vouch} who can vouch for you to a target</span>
            ) : (
              <span className="text-muted-foreground">, none senior enough yet to be the intro</span>
            )}
          </p>
          <ul className="mt-3 grid gap-2 sm:grid-cols-2">
            {g.connections.map((c) => (
              <li key={c.linkedin ?? c.name} className="flex items-start gap-2.5 rounded-lg border border-border/70 px-3 py-2">
                <Face src={c.photo} name={c.name} size={28} />
                <div className="min-w-0 flex-1">
                  <p className="flex flex-wrap items-center gap-x-2 text-[13.5px]">
                    {c.linkedin ? (
                      <a href={c.linkedin} target="_blank" rel="noreferrer" className="font-medium hover:underline">{c.name}</a>
                    ) : (
                      <span className="font-medium">{c.name}</span>
                    )}
                    {c.can_vouch ? <Pill className="bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">can vouch{c.vouch_for ? ` to ${c.vouch_for.name.split(" ")[0]}` : ""}</Pill> : null}
                    {c.former ? <Pill>used to work there</Pill> : null}
                  </p>
                  <p className="truncate text-[12.5px] text-muted-foreground">{c.title ?? "title unknown"}{c.former && c.left ? ` · left ${c.left}` : ""}{c.connected_since ? ` · connected ${c.connected_since}` : ""}</p>
                  {!c.can_vouch ? <p className="text-[12px] text-muted-foreground">{c.vouch_reason}</p> : null}
                </div>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

/* ---------------------------------------------------------------- collapsible section */

/** A plan section the rep can fold away. The heading stays; the state is remembered per section in this browser. */
function Fold({ id, title, subtitle, count, children }: { id: string; title: string; subtitle?: string; count?: string; children: React.ReactNode }) {
  const key = `ara.plan.fold.${id}`;
  const [open, setOpen] = useState(true);
  useEffect(() => {
    try { if (window.localStorage.getItem(key) === "closed") setOpen(false); } catch { /* ignore */ }
  }, [key]);
  const toggle = () => setOpen((o) => { try { window.localStorage.setItem(key, o ? "closed" : "open"); } catch { /* ignore */ } return !o; });
  return (
    <section className="space-y-4">
      <button type="button" onClick={toggle} aria-expanded={open} className="group flex w-full items-start justify-between gap-3 text-left">
        <div className="min-w-0">
          <h2 className="text-[22px] font-semibold tracking-tight">{title}</h2>
          {subtitle && open ? <p className="text-[14px] text-muted-foreground">{subtitle}</p> : null}
        </div>
        <span className="mt-2 inline-flex shrink-0 items-center gap-2 text-[13px] text-muted-foreground">
          {count ? <span className="num">{count}</span> : null}
          <ChevronDown className={cn("size-4 transition-transform group-hover:text-foreground", !open && "-rotate-90")} aria-hidden="true" />
        </span>
      </button>
      {open ? children : null}
    </section>
  );
}

/* ---------------------------------------------------------------- one person */

function TargetCard({ t, rep, domain }: { t: PlanTarget; rep?: string | null; domain?: string }) {
  const warm = t.route.type === "warm" && !!t.route.via_name;
  const first = (t.route.via_name ?? "").split(" ")[0];
  const { people, mentions } = usePeople();
  const viaKey = t.route.via_name ? mentions.find((m) => m.text === t.route.via_name)?.key : undefined;
  const via = viaKey ? people[viaKey] : undefined;
  return (
    <article id={`t-${t.contact_id}`} className="scroll-mt-20 rounded-xl border border-border bg-card p-4 sm:p-5">
      <div className="flex gap-3.5">
        <Face name={t.name} src={t.photo} size={56} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-[18px] font-semibold leading-tight">{t.name}</h3>
            {t.role ? <Pill>{t.role}</Pill> : null}
          </div>
          <p className="text-[14px] leading-snug text-muted-foreground">{t.title}</p>
          {t.evidence ? <p className="mt-0.5 text-[12px] leading-snug text-muted-foreground">{t.evidence}</p> : null}
          <div className="mt-1 flex flex-wrap gap-x-3 text-[13px]">
            {t.linkedin ? (
              <a href={t.linkedin} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground">
                <LinkedinIcon className="size-3.5" /> LinkedIn
              </a>
            ) : null}
            {t.email ? (
              <span className="inline-flex items-center gap-1 text-muted-foreground">
                <Mail className="size-3.5" /> {t.email}
              </span>
            ) : null}
          </div>
        </div>
      </div>

      <div className={cn("mt-4 rounded-lg px-3.5 py-3", warm ? "bg-success-soft" : "bg-muted")}>
        {warm ? (
          <>
            <p className="text-[15px] leading-snug">
              <span className="font-semibold text-success">Warm</span> via{" "}
              {via && viaKey ? (
                <PersonChip person={via} personKey={viaKey} className="font-semibold">
                  {t.route.via_name}
                </PersonChip>
              ) : t.route.via_linkedin ? (
                <a href={t.route.via_linkedin} target="_blank" rel="noreferrer" className="font-semibold underline decoration-success/40 hover:decoration-current">
                  {t.route.via_name}
                </a>
              ) : (
                <span className="font-semibold">{t.route.via_name}</span>
              )}
              {t.route.via_title || t.route.via_company ? <span className="text-muted-foreground"> · {[t.route.via_title, t.route.via_company].filter(Boolean).join(", ")}</span> : null}
            </p>
            {t.route.relationship ? (
              <p className="mt-0.5 text-[14px] text-muted-foreground">
                <Prose text={t.route.relationship} />
              </p>
            ) : null}
            {t.route.ask ? (
              <div className="mt-3 space-y-2">
                <p className="text-[13px] font-medium">What to ask {first}</p>
                <div className="rounded-md bg-card px-3 py-2"><p className="draft-body text-[14px]">{t.route.ask}</p></div>
                <CopyButton text={t.route.ask} label={`Copy ask for ${first}`} primary />
              </div>
            ) : null}
          </>
        ) : (
          <p className="text-[15px] leading-snug">
            <span className="font-semibold">Cold</span>
            {t.route.relationship ? (
              <span className="text-muted-foreground">
                {" · "}
                <Prose text={t.route.relationship} />
              </span>
            ) : null}
          </p>
        )}
      </div>

            {t.followers?.length ? (
        <div className="mt-4 rounded-lg border border-border bg-muted/40 px-3.5 py-3">
          <h4 className="text-[13px] font-medium text-muted-foreground">People you know who follow {t.name.split(" ")[0]}</h4>
          <p className="mb-2 text-[12px] text-muted-foreground">They react to {t.name.split(" ")[0]}&apos;s posts; none of them works there, so the only ask is whether they know {t.name.split(" ")[0]}. Most engaged first.</p>
          <ul className="divide-y divide-border">
            {t.followers.map((f) => (
              <li key={f.linkedin ?? f.name} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                <span className="min-w-0 flex-1">
                  {f.linkedin ? (
                    <a href={f.linkedin} target="_blank" rel="noreferrer" className="text-[14px] font-medium hover:underline">{f.name}</a>
                  ) : (
                    <span className="text-[14px] font-medium">{f.name}</span>
                  )}
                  <span className="ml-1.5 text-[12.5px] text-muted-foreground">{f.title ? `${f.title}, ` : ""}{f.company ?? ""}</span>
                </span>
                <span className="num text-[12.5px] text-muted-foreground" title={`${f.reactions} reactions, ${f.comments} comments${f.last_at ? `, latest ${shortDate(f.last_at, true)}` : ""}`}>
                  {f.total} {f.total === 1 ? "interaction" : "interactions"}{f.comments ? ` (${f.comments} comments)` : ""}
                </span>
                <CopyButton text={f.ask} label="Copy ask" />
              </li>
            ))}
          </ul>
        </div>
      ) : null}
<div className="mt-4 grid gap-4 sm:grid-cols-2">
        <div>
          <h4 className="mb-1 text-[13px] font-medium text-muted-foreground">Past touches</h4>
          <Touches touches={t.prior_touches} />
        </div>
        {t.next_step ? (
          <div>
            <h4 className="mb-1 text-[13px] font-medium text-muted-foreground">Next step</h4>
            <p className="flex gap-1.5 text-[15px] leading-snug">
              <ArrowRight className="mt-0.5 size-4 shrink-0 text-primary" />
              <span>
                <Prose text={t.next_step} />
              </span>
            </p>
          </div>
        ) : null}
      </div>

      <Drafts t={t} warm={warm} rep={rep} domain={domain} />
    </article>
  );
}

const CHANNEL_ICON: Record<string, typeof Mail> = { email: Mail, call: Phone, meeting: CalendarDays, linkedin: MessageSquare };

/** "Emailed 2x in Oct, no reply · 1 call" plus a compact dated list. */
export function touchSummary(touches: PriorTouch[]): string {
  if (!touches.length) return "";
  const emails = touches.filter((x) => x.channel === "email" && x.direction !== "inbound");
  const calls = touches.filter((x) => x.channel === "call" || x.channel === "meeting");
  const replies = touches.filter((x) => x.direction === "inbound" || /\breplied\b/i.test(x.summary ?? ""));
  const parts: string[] = [];
  if (emails.length) {
    const months = [...new Set(emails.map((e) => (e.date ? new Date(`${e.date.slice(0, 10)}T12:00:00Z`).toLocaleDateString("en-US", { month: "short", timeZone: "UTC" }) : "")).filter(Boolean))];
    parts.push(`Emailed ${emails.length}x${months.length ? ` in ${months.join(" and ")}` : ""}${replies.length ? "" : ", no reply"}`);
  }
  if (calls.length) parts.push(`${calls.length} call${calls.length > 1 ? "s" : ""}`);
  const other = touches.length - emails.length - calls.length;
  if (other > 0 && !parts.length) parts.push(`${other} touch${other > 1 ? "es" : ""}`);
  return parts.join(" · ");
}

function Touches({ touches }: { touches: PriorTouch[] }) {
  if (!touches.length) return <p className="text-[15px] leading-snug">Nobody at Cognition has reached out yet.</p>;
  const sorted = [...touches].sort((a, b) => (b.date ?? "").localeCompare(a.date ?? ""));
  return (
    <div className="space-y-2">
      <p className="text-[15px] font-medium leading-snug">{touchSummary(touches)}</p>
      <ol className="space-y-1.5 border-l border-border pl-3">
        {sorted.map((x, i) => {
          const Icon = CHANNEL_ICON[x.channel] ?? MessageSquare;
          return (
            <li key={i} className="text-[13px] leading-snug">
              <span className="flex items-center gap-1.5 text-muted-foreground">
                <Icon className="size-3.5" />
                <span className="num">{shortDate(x.date)}</span>
                {x.owner ? <span>· {x.owner}</span> : null}
                {x.url ? (
                  <a href={x.url} target="_blank" rel="noreferrer" className="inline-flex items-center hover:text-foreground" aria-label="Open source">
                    <ExternalLink className="size-3" />
                  </a>
                ) : null}
              </span>
              <span className="block">{x.summary ?? x.subject}</span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

function Drafts({ t, warm, rep, domain }: { t: PlanTarget; warm: boolean; rep?: string | null; domain?: string }) {
  const d = t.drafts;
  const options = [
    ...(d.intro_request && (!warm || d.intro_request.body.trim() !== (t.route.ask ?? "").trim()) ? [{ value: "intro", label: "Intro request" }] : []),
    ...(d.email ? [{ value: "email", label: "Email" }] : []),
    ...(d.linkedin ? [{ value: "linkedin", label: "LinkedIn" }] : []),
  ];
  const [tab, setTab] = useState(options[0]?.value ?? "");
  const [edited, setEdited] = useState<Record<string, string>>({});
  const [teach, setTeach] = useState(false);
  const [sentId, setSentId] = useState<Record<string, string>>({});
  const [recorded, setRecorded] = useState<Record<string, Set<string>>>({});
  const [busy, setBusy] = useState(false);
  if (!options.length) return null;
  const body = edited[tab] ?? (tab === "intro" ? d.intro_request?.body : tab === "email" ? d.email?.body : d.linkedin?.body);
  const subject = tab === "email" ? d.email?.subject : null;
  const text = subject ? `Subject: ${subject}\n\n${body ?? ""}` : (body ?? "");
  const channel: "email" | "linkedin" = tab === "linkedin" ? "linkedin" : "email";
  // Mark sent creates a sent draft row (so replies and meetings can be learned from); Replied / Meeting record outcomes on it.
  const record = async (kind: "sent" | "replied" | "meeting") => {
    if (!rep || !domain || !body || tab === "intro") return;
    setBusy(true);
    try {
      const r = await api.outcome(rep, { kind, draft_id: sentId[tab] ?? null, contact_id: t.contact_id, domain, channel, subject, body, source: "plan" });
      if (r.draft) {
        const id = r.draft.id;
        setSentId((s) => ({ ...s, [tab]: id }));
      }
      setRecorded((m) => ({ ...m, [tab]: new Set([...(m[tab] ?? []), kind]) }));
      toast(kind === "sent" ? "Marked sent." : kind === "replied" ? "Reply recorded." : "Meeting recorded.");
    } catch (e) {
      if (!isReadOnlyError(e)) toast(e instanceof Error ? e.message : "Could not record that.", { tone: "warning" });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mt-5 border-t border-border pt-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-[15px] font-semibold">
          {warm && tab === "intro"
            ? `Step 1: ask ${(t.route.via_name ?? "").split(" ")[0]} for the intro`
            : warm
              ? `Step 2: if ${(t.route.via_name ?? "").split(" ")[0]} does not reply in a few days, or the intro lands, message ${t.name.split(" ")[0]} yourself`
              : `Message ${t.name.split(" ")[0]} directly`}
        </h4>
        {options.length > 1 ? <SegmentedControl label="Draft" options={options} value={tab} onValueChange={setTab} className="min-w-[200px]" /> : null}
      </div>
      {subject ? (
        <p className="mb-1 text-[14px]">
          <span className="text-muted-foreground">Subject: </span>
          {subject}
        </p>
      ) : null}
      <div className="rounded-lg bg-muted px-3.5 py-3"><p className="draft-body text-[15px]">{body}</p></div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <CopyButton text={text} label={tab === "email" ? "Copy email" : tab === "linkedin" ? "Copy LinkedIn message" : "Copy intro request"} />
        {d.voiced_by ? (
          <span className="inline-flex items-center gap-1 text-[13px] text-muted-foreground">
            <Sparkles className="size-3.5" /> In your voice ({d.voiced_by})
          </span>
        ) : null}
        {rep && tab !== "intro" ? (
          <span className="ml-auto flex flex-wrap items-center gap-1.5">
            <button type="button" disabled={busy || recorded[tab]?.has("sent")} onClick={() => record("sent")} className="inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11.5px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50">
              {recorded[tab]?.has("sent") ? "Sent" : "Mark sent"}
            </button>
            <OutcomeButtons sent={Boolean(recorded[tab]?.has("sent"))} recorded={recorded[tab] ?? new Set()} busy={busy} onRecord={record} />
            <button type="button" onClick={() => setTeach((v) => !v)} aria-pressed={teach} className="inline-flex h-7 items-center gap-1 rounded-md border px-2 text-[11.5px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground">
              Teach
            </button>
          </span>
        ) : null}
      </div>
      {teach && rep ? (
        <div className="mt-3">
          <TeachBox rep={rep} draftText={body} format={tab === "linkedin" ? "linkedin_message" : "email"} onApply={(after) => setEdited((e) => ({ ...e, [tab]: after }))} compact />
        </div>
      ) : null}
    </div>
  );
}

/* ---------------------------------------------------------------- day by day */

function Steps({ plan, rep, byId }: { plan: BreakInPlan; rep: string | null; byId: Map<string, PlanTarget> }) {
  const key = `cog.plan.done.${plan.domain}.${rep ?? "me"}`;
  const [done, setDone] = useState<Set<number>>(() => new Set());
  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(key);
      setDone(new Set(raw ? (JSON.parse(raw) as number[]) : []));
    } catch {
      /* private window */
    }
  }, [key]);
  const toggle = (n: number) =>
    setDone((prev) => {
      const next = new Set(prev);
      if (next.has(n)) next.delete(n);
      else next.add(n);
      try {
        window.localStorage.setItem(key, JSON.stringify([...next]));
      } catch {
        /* ignore */
      }
      return next;
    });
  const steps = [...plan.steps].sort((a, b) => a.order - b.order);
  return (
    <section className="space-y-3">
      <SectionHeading
        title="Day by day"
        subtitle="The order to work the plan in. Tick a step off and it stays ticked in this browser."
        aside={
          <span className="num">
            {done.size} of {steps.length} done
          </span>
        }
      />
      <ol className="divide-y divide-border rounded-xl border border-border bg-card">
        {steps.map((s) => {
          const t = s.target_contact_id ? byId.get(s.target_contact_id) : undefined;
          const checked = done.has(s.order);
          return (
            <li key={s.order} className="flex items-start gap-3 px-4 py-3">
              <Checkbox id={`step-${s.order}`} checked={checked} onCheckedChange={() => toggle(s.order)} className="mt-1 size-5 data-[state=checked]:border-primary data-[state=checked]:bg-primary data-[state=checked]:text-primary-foreground" />
              <label htmlFor={`step-${s.order}`} className="min-w-0 flex-1 cursor-pointer">
                <span className="block text-[12px] font-medium uppercase tracking-wide text-muted-foreground">{s.when}</span>
                <span className={cn("block text-[15px] leading-snug", checked && "text-muted-foreground line-through")}>
                  <Prose text={s.action} />
                </span>
              </label>
              {t ? (
                <a href={`#t-${t.contact_id}`} className="hidden shrink-0 items-center gap-1.5 rounded-full py-0.5 pl-0.5 pr-2 text-[13px] text-muted-foreground hover:bg-muted hover:text-foreground sm:inline-flex">
                  <Face name={t.name} src={t.photo} size={22} /> {t.name.split(" ")[0]}
                </a>
              ) : null}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

