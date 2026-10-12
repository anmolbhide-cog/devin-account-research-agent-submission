import type { BuyingRole, DraftStatus, RoleClass, TouchStatus, WarmPathType } from "@/lib/api";
import { titleCase } from "@/lib/format";
import { cn } from "@/lib/utils";

/**
 * One chip system, drawn as Notion select tags: a soft colour fill with dark ink, 3px corners, 12px text.
 * The colour is fixed per meaning (role, touch status, draft status, warm route, stage): blue for the
 * economic buyer, "researching" and "sent", green for good, yellow for caution, red for stop, grey otherwise.
 */
const base = "inline-flex h-5 shrink-0 items-center gap-1.5 rounded-[3px] px-1.5 text-[12px] font-normal leading-none whitespace-nowrap";

export type DotTone = "brand" | "success" | "warning" | "danger" | "neutral" | "strong" | "none";

const DOT: Record<DotTone, string> = {
  brand: "bg-brand",
  success: "bg-success",
  warning: "bg-warning",
  danger: "bg-danger",
  neutral: "bg-border-strong",
  strong: "bg-foreground/70",
  none: "",
};

export function Dot({ tone, pulse, className }: { tone: DotTone; pulse?: boolean; className?: string }) {
  if (tone === "none") return null;
  return <span aria-hidden className={cn("inline-block size-1.5 shrink-0 rounded-full", DOT[tone], pulse && "animate-pulse", className)} />;
}

/** Notion option colours per tone. */
const TAG: Record<DotTone, string> = {
  brand: "bg-tag-blue text-tag-blue-foreground",
  success: "bg-tag-green text-tag-green-foreground",
  warning: "bg-tag-yellow text-tag-yellow-foreground",
  danger: "bg-tag-red text-tag-red-foreground",
  neutral: "bg-tag-gray text-tag-gray-foreground",
  strong: "bg-tag-gray text-tag-gray-foreground",
  none: "bg-notion-selected text-foreground",
};

export function Chip({ children, tone = "none", className, title, pulse, mono }: { children: React.ReactNode; tone?: DotTone; className?: string; title?: string; pulse?: boolean; mono?: boolean }) {
  return (
    <span title={title} className={cn(base, TAG[tone], mono && "font-mono text-[11px]", className)}>
      {pulse ? <Dot tone={tone} pulse /> : null}
      {children}
    </span>
  );
}

/** Plain neutral tag (no dot), for free text like posting themes or sources. */
export function Tag({ children, className, title }: { children: React.ReactNode; className?: string; title?: string }) {
  return (
    <span title={title} className={cn(base, "bg-notion-selected text-foreground/80", className)}>
      {children}
    </span>
  );
}

export function TierBadge({ tier }: { tier: number }) {
  const label = ["", "on the record", "structured 3rd party", "reporting", "unverified"][tier] ?? "";
  return (
    <span className={cn(base, "num bg-notion-selected text-muted-foreground")} title={label}>
      T{tier}
      <span className="hidden sm:inline">{label}</span>
    </span>
  );
}

export const ROLE_TONE: Record<BuyingRole, DotTone> = {
  economic_buyer: "brand",
  champion: "success",
  technical_evaluator: "strong",
  blocker: "danger",
  adjacent: "neutral",
  wider_net: "neutral",
  unknown: "none",
};

/** Buying roles in the words a rep uses. */
export const ROLE_LABEL: Record<BuyingRole, string> = {
  economic_buyer: "Signs the deal",
  champion: "Champion",
  technical_evaluator: "Evaluates",
  blocker: "Can block",
  adjacent: "Adjacent buyer",
  wider_net: "Wider net",
  unknown: "Role unclear",
};

const ROLE_SHORT: Record<BuyingRole, string> = {
  economic_buyer: "Signs",
  champion: "Champion",
  technical_evaluator: "Evaluates",
  blocker: "Can block",
  adjacent: "Adjacent",
  wider_net: "Wider net",
  unknown: "Unclear",
};

export function RoleBadge({ role, short }: { role: BuyingRole; short?: boolean }) {
  const label = ROLE_LABEL[role] ?? titleCase(role);
  return (
    <Chip tone={ROLE_TONE[role] ?? "none"} className={role === "unknown" ? "bg-transparent text-muted-foreground ring-1 ring-inset ring-border" : ""} title={label}>
      {short ? ROLE_SHORT[role] ?? label : label}
    </Chip>
  );
}

const TOUCH_TONE: Record<TouchStatus, DotTone> = {
  clear: "success",
  suppressed: "danger",
  owner_review: "warning",
  align_to_campaign: "brand",
  blocked: "strong",
};

export const TOUCH_LABEL: Record<TouchStatus, string> = {
  clear: "Clear to contact",
  suppressed: "Paused: in a sequence",
  owner_review: "Teammate owns this",
  align_to_campaign: "In a marketing campaign",
  blocked: "Blocked: opted out",
};

export function TouchBadge({ status }: { status: TouchStatus }) {
  return <Chip tone={TOUCH_TONE[status] ?? "strong"}>{TOUCH_LABEL[status] ?? status}</Chip>;
}

const STATUS_TONE: Record<DraftStatus, DotTone> = {
  draft: "neutral",
  approved: "success",
  sent: "brand",
  skipped: "neutral",
  rejected: "danger",
};

const STATUS_LABEL: Record<DraftStatus, string> = { draft: "Draft", approved: "Approved", sent: "Sent", skipped: "Skipped", rejected: "Rejected" };

export function DraftStatusBadge({ status }: { status: DraftStatus }) {
  return <Chip tone={STATUS_TONE[status] ?? "neutral"}>{STATUS_LABEL[status] ?? titleCase(status)}</Chip>;
}

const WARM_TONE: Record<string, DotTone> = {
  first_degree: "brand",
  direct_engagement: "brand",
  connection_alumni: "success",
  connection_bridge: "success",
  alumni_bridge: "success",
  prior_exposure: "success",
  second_degree: "strong",
  shared_background: "strong",
  vendor_cluster: "neutral",
  shared_community: "neutral",
  mutual_connection: "success",
  profile_similarity: "strong",
  colleague_bridge: "strong",
};

/** Warm route kinds in plain words. */
export const WARM_LABEL: Record<string, string> = {
  first_degree: "You know them",
  connection_alumni: "Your connection worked there",
  connection_bridge: "A connection can introduce you",
  second_degree: "Friend of a friend",
  shared_background: "Shared background",
  direct_engagement: "Already engaging with us",
  prior_exposure: "Used Devin before",
  alumni_bridge: "Former colleague",
  vendor_cluster: "Shared vendor or partner",
  shared_community: "Same community or event",
  mutual_connection: "Likely mutual connection",
  profile_similarity: "You have things in common",
  colleague_bridge: "Their colleague can introduce you",
};

export function WarmPathBadge({ type }: { type: WarmPathType | string }) {
  return <Chip tone={WARM_TONE[type] ?? "neutral"}>{WARM_LABEL[type] ?? titleCase(type)}</Chip>;
}

export function RoleClassBadge({ cls }: { cls: RoleClass }) {
  return <Tag>{titleCase(cls)}</Tag>;
}

export function SignalClassBadge({ cls }: { cls: string }) {
  return <Chip tone="strong">{titleCase(cls)}</Chip>;
}

export const TERMINAL_STAGES = new Set(["done", "failed", "aborted"]);

export function StageBadge({ stage }: { stage: string }) {
  const tone: DotTone = stage === "done" ? "success" : stage === "failed" || stage === "aborted" ? "danger" : stage === "queued" || stage === "created" ? "neutral" : "brand";
  const live = tone === "brand";
  const label = stage === "done" ? "Ready" : stage === "failed" ? "Failed" : stage === "aborted" ? "Stopped" : stage === "queued" || stage === "created" ? "Queued" : "Researching";
  return (
    <Chip tone={tone} pulse={live} title={titleCase(stage)}>
      {label}
    </Chip>
  );
}

export function ModeBadge({ mode }: { mode: string }) {
  const label = mode === "full" ? "Full research" : mode === "watch" ? "Quick scan" : mode === "ae" ? "Account plan" : mode;
  return <Tag>{label}</Tag>;
}

export function IdChip({ id, prefix }: { id: string; prefix?: string }) {
  return (
    <span className="num inline-flex h-[18px] items-center rounded-[3px] bg-notion-selected px-1 font-mono text-[11px] text-muted-foreground" title={id}>
      {prefix ? <span className="mr-0.5 opacity-70">{prefix}</span> : null}
      {id.length > 10 ? `${id.slice(0, 8)}…` : id}
    </span>
  );
}
