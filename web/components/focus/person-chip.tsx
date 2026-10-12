"use client";

import { createContext, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { ExternalLink, UserRound } from "lucide-react";
import type { PlanMention, PlanPerson } from "@/lib/api";
import type { Connection } from "@/lib/network";
import { currentCompany, currentTitle } from "@/lib/network";
import { fmtMonthYear } from "@/lib/format";
import { Face } from "@/components/person-face";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { LinkedinIcon, shortDate } from "./bits";
import { cn } from "@/lib/utils";

/**
 * A person's name in plan prose, in a translucent box. Hover (or tap on a phone, or Enter on the keyboard) opens a card
 * that says who they are, how you know them, why they matter for this account, how they relate to the other people
 * in the plan, and the evidence behind it. Everything shown comes from plan.people (built in code, server side).
 *
 * `withPeople(text, people, mentions)` renders any prose string with chips in place of the names the plan lists in
 * `mentions` (exact strings, longest first, word boundaries), so copy buttons keep the plain string and nothing is
 * fuzzy-matched in the browser.
 */

/* ---------------------------------------------------------------- context */

export interface PeopleCtx {
  people: Record<string, PlanPerson>;
  mentions: PlanMention[];
  /** The account the plan is for: "Open profile" links into its Full research view. */
  domain: string | null;
  /** The signed-in rep, so "known by you" reads as "you". */
  rep: string | null;
}

const Ctx = createContext<PeopleCtx>({ people: {}, mentions: [], domain: null, rep: null });

export function PeopleProvider({ people, mentions, domain, rep, children }: Partial<Omit<PeopleCtx, "rep">> & { rep?: string | null; children: ReactNode }) {
  const value = useMemo<PeopleCtx>(() => ({ people: people ?? {}, mentions: mentions ?? [], domain: domain ?? null, rep: rep ?? null }), [people, mentions, domain, rep]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function usePeople(): PeopleCtx {
  return useContext(Ctx);
}

/* ---------------------------------------------------------------- prose with chips */

const escapeRx = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const isWord = (ch: string | undefined) => !!ch && /[\p{L}\p{N}]/u.test(ch);

/** Split `text` into plain strings and chips for every mention it contains. Pure; safe to call during render. */
export function withPeople(text: string | null | undefined, people: Record<string, PlanPerson>, mentions: PlanMention[], opts?: { domain?: string | null; rep?: string | null }): ReactNode[] {
  if (!text) return [];
  const usable = mentions.filter((m) => m.text.length >= 2 && people[m.key]);
  if (!usable.length) return [text];
  const sorted = [...usable].sort((a, b) => b.text.length - a.text.length);
  const byText = new Map(sorted.map((m) => [m.text, m.key]));
  const rx = new RegExp(sorted.map((m) => escapeRx(m.text)).join("|"), "g");
  const out: ReactNode[] = [];
  let last = 0;
  let n = 0;
  for (const m of text.matchAll(rx)) {
    const start = m.index ?? 0;
    const end = start + m[0].length;
    // whole words only: "Sam" must not light up inside "Samsung", nor "Uma" inside "Umar"
    if (isWord(text[start - 1]) || isWord(text[end])) continue;
    const key = byText.get(m[0]);
    const person = key ? people[key] : undefined;
    if (!person || !key) continue;
    if (start > last) out.push(text.slice(last, start));
    out.push(
      <PersonChip key={`${key}-${n++}`} person={person} personKey={key} domain={opts?.domain} rep={opts?.rep}>
        {m[0]}
      </PersonChip>,
    );
    last = end;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** `withPeople` over the nearest PeopleProvider. Renders inline, so it drops into any <p> or <span>. */
export function Prose({ text, className }: { text: string | null | undefined; className?: string }) {
  const ctx = usePeople();
  const nodes = useMemo(() => withPeople(text, ctx.people, ctx.mentions, ctx), [text, ctx]);
  if (!text) return null;
  return className ? <span className={className}>{nodes}</span> : <>{nodes}</>;
}

/* ---------------------------------------------------------------- the chip */

const chipClass =
  "inline-block max-w-full cursor-pointer rounded-[5px] border border-primary/25 bg-primary/[0.09] px-[0.3em] py-0 align-baseline font-[inherit] text-[length:inherit] leading-[inherit] text-inherit transition-colors hover:bg-primary/[0.16] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring data-[state=open]:bg-primary/[0.16] dark:border-primary/35 dark:bg-primary/[0.14] dark:hover:bg-primary/[0.22] dark:data-[state=open]:bg-primary/[0.22]";

export function PersonChip({ person, personKey, children, domain, className }: { person: PlanPerson; personKey?: string; children?: ReactNode; domain?: string | null; rep?: string | null; className?: string }) {
  const ctx = usePeople();
  const [open, setOpen] = useState(false);
  const timer = useRef<number | null>(null);
  const clear = () => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
  };
  const later = (fn: () => void, ms: number) => {
    clear();
    timer.current = window.setTimeout(fn, ms);
  };
  const hoverIn = (e: React.PointerEvent) => {
    if (e.pointerType !== "mouse") return; // touch and pen open on tap
    later(() => setOpen(true), 140);
  };
  const hoverOut = (e: React.PointerEvent) => {
    if (e.pointerType !== "mouse") return;
    later(() => setOpen(false), 220);
  };
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          onPointerEnter={hoverIn}
          onPointerLeave={hoverOut}
          onClick={(e) => {
            // preventDefault keeps a chip inside a step's <label> from toggling its checkbox; Radix skips its own
            // toggle on a prevented event, so the click (tap on a phone, Enter on the keyboard) toggles here instead.
            e.preventDefault();
            clear();
            setOpen((o) => !o);
          }}
          aria-label={`${person.name}: who they are and why they matter here`}
          className={cn(chipClass, className)}
        >
          {children ?? person.name}
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        sideOffset={6}
        collisionPadding={12}
        onOpenAutoFocus={(e) => e.preventDefault()}
        onPointerEnter={clear}
        onPointerLeave={(e) => hoverOut(e)}
        className="w-[min(92vw,360px)] gap-0 p-0 text-[13px] leading-snug"
      >
        <PersonCard person={person} personKey={personKey} domain={domain ?? ctx.domain} />
      </PopoverContent>
    </Popover>
  );
}

/* ---------------------------------------------------------------- the card */

const KIND_LABEL: Record<PlanPerson["kind"], string> = { target: "Target", connector: "Can introduce you", colleague: "Cognition", bridge: "Bridge", other: "" };

const monthYear = fmtMonthYear;

function PersonCard({ person, personKey, domain }: { person: PlanPerson; personKey?: string; domain: string | null }) {
  const where = [person.title, person.company].filter(Boolean).join(" at ");
  const profileHref = person.contact_id && domain ? `/accounts/${domain}?view=research&person=${encodeURIComponent(person.contact_id)}` : null;
  return (
    <div className="max-h-[70vh] overflow-y-auto scrollbar-thin">
      <div className="flex items-start gap-3 px-3.5 pt-3.5">
        <Face name={person.name} src={person.photo} size={44} className="shrink-0" />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
            <p className="text-[15px] font-semibold leading-tight">{person.name}</p>
            {KIND_LABEL[person.kind] ? <span className="rounded-full bg-muted px-2 py-px text-[11px] font-medium text-muted-foreground">{KIND_LABEL[person.kind]}</span> : null}
          </div>
          {where ? <p className="text-muted-foreground">{where}</p> : null}
        </div>
      </div>

      <dl className="space-y-2.5 px-3.5 pt-3">
        <div>
          <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">How you know them</dt>
          <dd className="mt-0.5">{person.how_known}</dd>
        </div>
        <div>
          <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Why they matter here</dt>
          <dd className="mt-0.5">{person.why_relevant}</dd>
        </div>
        {person.relations.length ? (
          <div>
            <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Relations</dt>
            <dd className="mt-0.5">
              <ul className="space-y-0.5">
                {person.relations.slice(0, 8).map((r, i) => (
                  <li key={i} className="flex gap-1.5">
                    <span className="mt-[7px] size-1 shrink-0 rounded-full bg-muted-foreground/60" aria-hidden />
                    <span>{r.text}</span>
                  </li>
                ))}
              </ul>
            </dd>
          </div>
        ) : null}
        {person.evidence.length ? (
          <div>
            <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Evidence</dt>
            <dd className="mt-0.5">
              <ul className="space-y-0.5">
                {person.evidence.slice(0, 5).map((e, i) => (
                  <li key={i} className="text-[12px] leading-snug text-muted-foreground">
                    {e.url ? (
                      <a href={e.url} target="_blank" rel="noreferrer" className="inline hover:text-foreground hover:underline">
                        {e.text}
                        <ExternalLink className="ml-1 inline size-3 align-[-2px]" />
                      </a>
                    ) : (
                      e.text
                    )}
                    {e.date ? <span className="num"> · {shortDate(e.date, true)}</span> : null}
                  </li>
                ))}
              </ul>
            </dd>
          </div>
        ) : null}
      </dl>

      <div className="mt-3 flex flex-wrap gap-x-3 gap-y-1 border-t border-border px-3.5 py-2.5 text-[13px]">
        {person.linkedin ? (
          <a href={person.linkedin} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground">
            <LinkedinIcon className="size-3.5" /> LinkedIn
          </a>
        ) : null}
        {profileHref ? (
          <Link href={profileHref} className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground">
            <UserRound className="size-3.5" /> Open profile
          </Link>
        ) : null}
        {!person.linkedin && !profileHref && personKey ? <span className="text-muted-foreground">No profile link on file.</span> : null}
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------- a card from a bare connection row */

/** A PlanPerson for one of the rep's own connections when no plan names them yet (the ways-in list): the CSV row
 *  only, worded the same way the server words its cards. */
export function personFromConnection(c: Connection, opts: { rep: string; ownerName?: string | null; accountName?: string | null; detail?: string | null }): PlanPerson {
  const title = currentTitle(c);
  const company = currentCompany(c);
  const first = c.first || c.name.split(" ")[0];
  const since = connectedYm(c.connected_on);
  const where = title && company ? `${title} at ${company}` : title || (company ? `at ${company}` : "");
  const how = since ? `You have been connected on LinkedIn since ${monthYear(since)}${where ? `; ${first} is ${where}.` : "."}` : `${c.name} is one of your LinkedIn connections${where ? `; ${first} is ${where}.` : "."}`;
  const why = opts.accountName
    ? opts.detail && /until|used to/i.test(opts.detail)
      ? `${first} used to work at ${opts.accountName} and may still know who runs engineering there; no plan names them yet.`
      : `${first} works at ${opts.accountName}${title ? ` as ${title}` : ""}; open the account plan to see who they can introduce you to.`
    : `${first} is in your network; no plan names them yet.`;
  return {
    name: c.name,
    title,
    company,
    linkedin: c.url,
    photo: c.enriched?.pic ?? null,
    kind: "other",
    contact_id: null,
    known_by: { rep: opts.rep, name: opts.ownerName ?? "you" },
    connected_since: since,
    how_known: how,
    why_relevant: why,
    relations: [],
    evidence: [{ text: `In your LinkedIn connections: ${title ?? "title unknown"} at ${company ?? "company unknown"}, connected ${c.connected_on ?? "date unknown"}`, url: c.url, date: since, source: `rep_network:${opts.rep}` }],
  };
}

/** LinkedIn writes "17 Jun 2026"; ISO is accepted too. -> "2026-06" */
function connectedYm(s: string | null | undefined): string | null {
  if (!s) return null;
  const iso = /^\d{4}-\d{2}/.exec(s);
  if (iso) return s.slice(0, 7);
  const d = new Date(`${s} 12:00:00 UTC`);
  if (Number.isNaN(d.getTime())) return null;
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}
