/**
 * Typed client for the Cog FastAPI backend (ara/api.py). Types mirror ara/schemas.py one to one.
 * Base URL: NEXT_PUBLIC_API_URL (default http://localhost:8787).
 *
 * Data source: live API by default. With NEXT_PUBLIC_DATA_MODE=static, or when the live API is unreachable
 * (network error), reads come from the JSON files under /public/data written by `ara.export_static`, and
 * mutations become no-ops that show a toast.
 */

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8787").replace(/\/$/, "");

/* ---------------------------------------------------------------- schema types */

export type Tier = 1 | 2 | 3 | 4;

export interface Evidence {
  source: string;
  tier: Tier | number;
  url: string | null;
  quote: string | null;
  observed_at: string | null;
  retrieved_at: string;
  extractor: string | null;
}

export type Agreement = "single" | "agree" | "agree_within_tolerance" | "conflict";

export interface Fact {
  id: string;
  entity_id: string;
  field: string;
  value: unknown;
  unit: string | null;
  as_of: string | null;
  evidence: Evidence[];
  agreement: Agreement;
  confidence: number;
  rationale: string;
  conflicts: unknown[];
}

export interface Account {
  domain: string;
  name: string | null;
  crustdata_company_id: number | null;
  linkedin_url: string | null;
  linkedin_id: string | null;
  cik: string | null;
  ticker: string | null;
  is_public: boolean | null;
  github_org: string | null;
  hq: string | null;
  industries: string[];
  employee_range: string | null;
  description: string | null;
  resolution_confidence: number;
  resolution_rationale: string;
  aliases: string[];
}

export type BuyingRole =
  | "economic_buyer"
  | "champion"
  | "technical_evaluator"
  | "blocker"
  | "adjacent"
  | "wider_net"
  | "unknown";

export interface PersonRole {
  company: string;
  title: string | null;
  company_id: number | null;
  company_url: string | null;
  domain: string | null;
  seniority: string | null;
  location: string | null;
  start: string | null;
  end: string | null;
  current: boolean;
}

export interface PersonSchool {
  school: string;
  degree: string | null;
  start_year: number | null;
  end_year: number | null;
}

/** Career history behind a contact: raw profile fields (tier 2), never model text. Empty lists when not yet fetched. */
export interface PersonBackground {
  roles: PersonRole[];
  schools: PersonSchool[];
  years_at_company: number | null;
  photo_url: string | null;
  retrieved_at: string | null;
}

export interface Contact {
  id: string;
  account_domain: string;
  name: string;
  title: string | null;
  headline?: string | null;
  email?: string | null;
  linkedin_url: string | null;
  /** /faces/<hash>.jpg when Crustdata has a photo (ara.people_photos), else the Crustdata permalink, else null. */
  photo_url?: string | null;
  summary: string | null;
  followers: number | null;
  connections: number | null;
  seniority: string | null;
  department: string | null;
  sub_department: string | null;
  function_category: string | null;
  start_date: string | null;
  location: string | null;
  buying_role: BuyingRole;
  persona_fit: number;
  rank_score: number;
  manager_id: string | null;
  manager_confidence: number;
  manager_rationale: string;
  /** People in the inferred org chart whose manager_id is this contact (ara.researchers.hierarchy). */
  reports_count?: number;
  /** other_contact_id -> {strength, reciprocal, engagements, last_at} for the engagement lines the org chart draws. */
  closeness?: Record<string, { strength: number; reciprocal: boolean; engagements: number; last_at: string | null }>;
  is_anchor: boolean;
  posting_themes: string[];
  last_post_at: string | null;
  engagement_summary: string | null;
  background?: PersonBackground;
  evidence: Evidence[];
  confidence: number;
}

/** One dated, cited event from a past customer's dossier, of the same signal class. */
export interface DealExample {
  customer: string;
  event_date: string | null;
  days_before_buy: number | null;
  title: string;
  url: string | null;
  quote?: string | null;
}

/** How this signal class behaved in past Cognition deals (computed in code from the dossiers and the backtest). */
export interface DealEvidence {
  cls: string;
  seen_in: number;
  of: number;
  lift: number | null;
  median_lead_days: number | null;
  label?: string | null;
  examples: DealExample[];
}

export interface Signal {
  id: string;
  account_domain: string;
  cls: string;
  claim: string;
  quote: string;
  url: string;
  published_at: string | null;
  contact_id: string | null;
  devin_use_case: string | null;
  proof_point: string | null;
  strength: number;
  confidence: number;
  evidence: Evidence[];
  quote_verified: boolean;
  deal_evidence?: DealEvidence | null;
  deal_weight?: number;
  rank_score?: number;
}

export type WarmPathType =
  | "direct_engagement"
  | "prior_exposure"
  | "alumni_bridge"
  | "vendor_cluster"
  | "shared_community"
  | "first_degree"
  | "connection_alumni"
  | "connection_bridge"
  | "second_degree"
  | "shared_background"
  | "mutual_connection"
  | "profile_similarity"
  | "colleague_bridge";

/** The person in the middle of a likely-mutual route. Inferred from engagement or shared employers, never a confirmed LinkedIn connection. */
export interface Connector {
  name: string;
  url: string | null;
  photo_url: string | null;
  headline: string | null;
  basis: "engaged_with_target" | "shared_engager" | "colleague_at_account" | "shared_employer" | "shared_school";
  in_rep_network: boolean;
  why: string;
  post_url: string | null;
  at: string | null;
}

export interface WarmPath {
  id: string;
  account_domain: string;
  type: WarmPathType;
  target_contact_id: string | null;
  via: string;
  via_url: string | null;
  /** Set when the route goes through a person (LinkedIn via_url). */
  via_name?: string | null;
  via_title?: string | null;
  via_photo_url?: string | null;
  via_email?: string | null;
  via_phone?: string | null;
  route: string;
  suggested_ask: string;
  score: number;
  reciprocity: boolean;
  evidence: Evidence[];
  /** profile_similarity: "You both ..." lines, strongest first. */
  reasons?: string[];
  similarity?: number | null;
  connector?: Connector | null;
  /** mutual_connection: plain-words label saying the route is inferred. */
  proxy_label?: string | null;
}

export type EdgeKind = "reaction" | "comment" | "reply" | "repost" | "mention" | "coauthor" | "same_school" | "worked_together";
export type RoleClass = "practitioner" | "eng_leader" | "seller" | "recruiter" | "media" | "other";

export interface RelationshipEdge {
  src_name: string;
  src_url: string | null;
  src_company: string | null;
  src_role_class: RoleClass;
  /** /faces/<hash>.jpg when saved locally, else a LinkedIn media URL that expires; always falls back to initials. */
  src_photo_url?: string | null;
  dst_name: string;
  dst_url: string | null;
  dst_company: string | null;
  dst_photo_url?: string | null;
  kind: EdgeKind;
  post_url: string | null;
  at: string | null;
  /** LIKE, PRAISE, EMPATHY, INTEREST, APPRECIATION, ENTERTAINMENT; reactions only. */
  reaction_type?: string | null;
  /** The comment or reply text; for a reaction, the first words of the post it was left on. */
  text?: string | null;
  /** Tie strength for the pair (ara.researchers.ties, computed in code); optional so older briefs still load. */
  reciprocal?: boolean;
  strength?: number;
  strength_reason?: string;
}

export type TouchStatus = "clear" | "suppressed" | "owner_review" | "align_to_campaign" | "blocked";

export interface Touch {
  contact_id: string | null;
  account_domain: string;
  source: string;
  kind: string;
  owner: string | null;
  at: string | null;
  status: TouchStatus;
  reason: string;
  detail: Record<string, unknown>;
}

export type DraftFormat = "email" | "email_followup" | "linkedin_note" | "linkedin_message" | "internal_forward";
export type DraftVariant = "signal_led" | "warm_path_led" | "use_case_led" | "call_led";
export type DraftStatus = "draft" | "approved" | "sent" | "skipped" | "rejected";

export interface DraftCheck {
  passed: boolean;
  detail?: string;
  [k: string]: unknown;
}

export interface Draft {
  id: string;
  account_domain: string;
  contact_id: string;
  rep_id: string;
  format: DraftFormat;
  variant: DraftVariant;
  subject: string | null;
  body: string;
  body_pre_voice: string | null;
  fact_ids: string[];
  signal_ids: string[];
  warm_path_id: string | null;
  utterance_ids: string[];
  offer: string | null;
  ask?: string | null;
  route_kind?: "cold" | "warm_direct" | "warm_via" | "colleague_via" | null;
  blurb?: string | null;
  positioning_version: string;
  voice_profile_id: string | null;
  adapter_version?: string | null;
  persona?: string | null;
  checks: Record<string, DraftCheck | boolean | unknown>;
  passed_all_checks: boolean;
  status: DraftStatus;
  created_at: string;
}

export type FeedbackKind =
  | "thumbs_up"
  | "thumbs_down"
  | "edit"
  | "regenerate"
  | "skip"
  | "sent"
  | "replied"
  | "positive_reply"
  | "meeting"
  | "bounced"
  | "teach"
  | "fact_correction";

/** Reason chips offered with "Not right". */
export const THUMBS_DOWN_REASONS = ["too long", "generic", "wrong tone", "wrong fact"] as const;

/* ---------------------------------------------------------------- voice learning (coach, rules, outcomes, adapters) */

export interface RepRule {
  id: string;
  scope: "global" | "rep" | "persona" | "account" | "format";
  scope_id: string | null;
  text: string;
  support: number;
  applicable: number;
  contradictions: number;
  confidence: number;
  status: "candidate" | "active" | "retired";
  source: "edit" | "note" | "coach";
  check: { kind: string; args: Record<string, unknown> } | null;
  check_label?: string;
  enabled: boolean;
  formats: string[];
  severity: "gate" | "advisory";
  superseded_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface CoachResult {
  rep_id: string;
  instruction: string;
  summary: string;
  added: { id: string; text: string; check_label: string; severity: string; formats: string[]; merged_into: string | null }[];
  retired: { id: string; text: string; by: string; relation?: string }[];
  refused: string[];
  style_card_changes: string[];
  preference_pair_id: string | null;
  draft_id: string | null;
  before: string | null;
  after: string | null;
  after_passed: boolean | null;
  after_failures: string[];
  affected_draft_ids: string[];
  affected: number;
  open_drafts: number;
  clarification: string | null;
  message: string;
}

export interface TeamHint {
  text: string;
  metric: "replied" | "meeting";
  n: number;
  n_rest: number;
  rate: number;
  rate_rest: number;
  lift: number | null;
  z: number | null;
  p: number | null;
  label: "insufficient" | "candidate" | "rule";
  direction: "up" | "down";
}

export interface VoiceAdapter {
  version: number;
  job_id: string | null;
  output_name: string | null;
  base: string;
  stage: "sft" | "dpo";
  trained_at: string;
  rows_sft: number;
  rows_dpo: number;
  eval: { voice_score?: number; pass_rate?: number; holdout_win_rate?: number | null; rubric_mean?: number | null; at?: string };
  status: "candidate" | "active" | "rolled_back" | "failed" | "retired";
  note: string;
  job?: { status?: string; output_name?: string | null; dry_run?: boolean; error?: string };
}

export interface VoiceCard {
  active: VoiceAdapter | null;
  adapters: VoiceAdapter[];
  trend: { version: number; status: string; trained_at: string; voice_score: number | null; pass_rate: number | null; holdout_win_rate: number | null }[];
  plan: { ok: boolean; reasons: string[]; stage: string; counts: Record<string, number>; new_rows: number; base: string } | null;
  progress: { sft: { have: number; need: number }; dpo: { have: number; need: number }; new_rows: { have: number; need: number }; retrain_days: number } | null;
  can_train: boolean;
  reasons: string[];
  ab_by_adapter: { cells: Record<string, { variant: string; format: string; sent: number; replied: number; reply_rate: number | null; label: string }> } | null;
}

export interface Outcome {
  id: string;
  draft_id: string;
  rep_id: string;
  kind: "sent" | "opened" | "replied" | "positive_reply" | "meeting" | "bounced";
  at: string;
  source: string;
  channel: string | null;
}

export interface Feedback {
  id: string;
  draft_id: string;
  rep_id: string;
  kind: FeedbackKind;
  note: string | null;
  before: string | null;
  after: string | null;
  at: string;
}

export interface Utterance {
  id: string;
  interaction_id: string;
  speaker: string;
  speaker_side: "rep" | "prospect" | "unknown";
  t_seconds: number | null;
  text: string;
}

export interface Interaction {
  id: string;
  account_domain: string;
  kind: "call" | "email" | "slack" | "note";
  source: string;
  at: string;
  participants: string[];
  title: string | null;
  url: string | null;
  extracted: Record<string, unknown>;
}

export interface CostLedger {
  crustdata_credits: number;
  anthropic_usd: number;
  together_usd: number;
  other_usd: number;
  calls: number;
  cache_hits: number;
}

export type RunMode = "full" | "watch" | "digest" | "ae";

export interface RunSummary {
  run_id: string;
  account_domain: string;
  mode: RunMode;
  rep_id: string | null;
  started_at: string;
  finished_at: string | null;
  stage: string;
  cost: CostLedger;
  counts: Record<string, number>;
  errors: string[];
  notes: string[];
  effective_run_id?: string;
}

export interface RunEvent {
  id: number;
  run_id: string;
  at: string;
  stage: string;
  kind: string;
  detail: string;
}

/* ---------------------------------------------------------------- plan (ara/plan.py) */

export type Priority = 1 | 2 | 3;
export type PlanStatus = "ready" | "coordinate" | "fix" | "intro" | "draft" | "waiting" | "blocked" | "watch" | "call" | "wait" | "run";

/** One contact's line in the plan: priority, the one thing to do, and why. */
export interface PlanItem {
  rank: number;
  contact_id: string;
  name: string | null;
  title: string | null;
  buying_role: BuyingRole;
  touch_status: TouchStatus;
  owner: string | null;
  priority: Priority;
  status: PlanStatus;
  do: string;
  why: string;
  draft_id: string | null;
  draft_label: string | null;
  tab: string;
}

export interface PlanCounts {
  p1: number;
  p2: number;
  p3: number;
  blocked: number;
  ready: number;
}

/** Account-level head of the plan; `queue` and `contacts` are present on the brief, absent on list rows. */
export interface PlanSummary {
  priority: Priority;
  label: string;
  status: PlanStatus;
  kind: "call" | "contact" | "run" | "none";
  tab: string;
  do: string;
  why: string;
  contact_id: string | null;
  contact_name?: string | null;
  draft_id: string | null;
  counts: PlanCounts;
  computed_on: string;
}

export interface Plan extends PlanSummary {
  note: string | null;
  queue: PlanItem[];
  contacts: Record<string, PlanItem>;
  legend: Record<string, string>;
}

/* ---------------------------------------------------------------- API payloads */

export interface AccountRow {
  account: Account;
  latest_run: RunSummary | null;
  run_count: number;
  plan?: PlanSummary | null;
}

export interface Brief {
  domain: string;
  account: Account;
  run: RunSummary | null;
  runs: RunSummary[];
  facts: Fact[];
  contacts: Contact[];
  signals: Signal[];
  warm_paths: WarmPath[];
  relationships: RelationshipEdge[];
  touches: Touch[];
  drafts: Draft[];
  /** Drafts the drafter rejected for failing checks: one row each, with the sentence to show in their place. */
  draft_gaps?: DraftGap[];
  interactions: Interaction[];
  utterances: Record<string, Utterance[]>;
  next_step: Record<string, unknown> | null;
  plan: Plan | null;
  /** The fixed company card (ara/company_card.py); absent on briefs exported before it existed. */
  company_card?: CompanyCard | null;
  missing: string[];
  tech_stack?: TechStack | null;
}

/** One technology in a Devin-lens group. `jobs` = job posts confirming use (Sumble). */
export interface StackItem {
  name: string;
  jobs: number | null;
  people?: number | null;
  category?: string | null;
  url?: string | null;
  devin_relevant: boolean;
  integrates: boolean | null;
}

export interface StackGroup {
  key: string;
  label: string;
  note?: string;
  items: StackItem[];
}

/** "What they run": Sumble tech stack grouped through the Devin lens (brief.tech_stack, plan.stack). */
export interface TechStack {
  source: string;
  url?: string | null;
  org?: { name: string | null; url: string | null; employees: number | null; job_posts: number | null; teams: number | null; people: number | null };
  highlights: string[];
  groups: StackGroup[];
  teams?: { name: string; url: string | null; jobs: number | null; technologies: string[] }[];
  jobs?: { title: string | null; url: string | null; posted: string | null; matched: string[] }[];
  people?: { name: string | null; title: string | null; linkedin_url: string | null; contact_id: string | null }[];
  retrieved_at?: string | null;
}

/** One answer on the company card: the fact behind it, or null with a plain reason. */
export interface CompanyCardLeaf {
  value: unknown;
  display: string | null;
  fact_id: string | null;
  confidence: number | null;
  as_of: string | null;
  agreement: Agreement | null;
  source: string | null;
  url: string | null;
  tier: number | null;
  evidence: Evidence[];
  reason: string | null;
  /** Revenue and net income only: the prior fiscal year, for direction. */
  prior?: { value: number; display: string; as_of: string | null; fiscal_year: string | null; url: string | null; change_pct: number | null; direction: string | null } | null;
}

/** One month of the Crustdata headcount series (the fact company.headcount.series). */
export interface HeadcountPoint {
  date: string;
  total: number;
  engineering: number | null;
}

export interface HeadcountSeries {
  cadence: "monthly";
  months: number;
  points: HeadcountPoint[];
  as_of: string;
  engineering_as_of: string | null;
  growth_6m_pct: number | null;
  growth_12m_pct: number | null;
  engineering_growth_12m_pct: number | null;
  functions: string[];
}

export interface CompanyCard {
  domain: string | null;
  name: string | null;
  legal_name: string | null;
  one_liner: CompanyCardLeaf;
  hq: CompanyCardLeaf;
  industry: CompanyCardLeaf;
  business_model: CompanyCardLeaf;
  sells_to: CompanyCardLeaf;
  revenue: CompanyCardLeaf;
  net_income: CompanyCardLeaf;
  fiscal_year_end?: CompanyCardLeaf;
  funding: CompanyCardLeaf;
  founded: CompanyCardLeaf;
  ownership: CompanyCardLeaf;
  engineering_locations: CompanyCardLeaf;
  headcount: {
    total: CompanyCardLeaf;
    engineering: CompanyCardLeaf;
    sec_reported?: CompanyCardLeaf;
    growth_6m: CompanyCardLeaf;
    growth_12m: CompanyCardLeaf;
    series?: CompanyCardLeaf;
    /** Plain words: "Grew 28.8% in the last 12 months (187,181 people, Sep 2026); engineering grew 10.4% (29,572, Nov 2025)." */
    summary?: string | null;
  };
  /** Where the answers come from (SEC filings for a public company; website and Crustdata for a private one). */
  basis?: string | null;
  sources: { source: string; url: string | null; tier: number | null; fields: string[] }[];
  answered: string[];
  run_id?: string | null;
}

export interface DraftGap {
  contact_id: string;
  name: string;
  draft_id: string | null;
  format: DraftFormat;
  variant: DraftVariant;
  failed: string[];
  all_rejected: boolean;
  text: string;
}

export interface HierarchyPayload {
  markdown: string | null;
  weights: Record<string, unknown> | null;
  taxonomy: unknown;
}

export interface RepPayload {
  rep_id: string;
  summary_markdown: string | null;
  style_card: Record<string, unknown> | null;
  rules: unknown;
  feedback: Feedback[];
  drafts: Draft[];
  voice?: VoiceCard;
  hints?: TeamHint[];
}

export interface PositioningPayload {
  manifest: Record<string, unknown> | null;
  files: { name: string; size: number; modified: string }[];
  proposed_diff: string | null;
  banned_words: string[];
}

export interface CustomerRow {
  slug: string;
  name: string;
  domain: string;
  industry: string | null;
  conversion_date_proxy: string | null;
  date_basis: string | null;
  source_url: string | null;
  champions: string[];
  search_name?: string;
  group: string;
  dossier: boolean;
  n_events: number;
  job: Record<string, unknown> | null;
}

export interface CustomersPayload {
  customers: CustomerRow[];
  jobs: Record<string, unknown>;
}

export interface CustomerGraphPayload {
  markdown: string | null;
  customers: Record<string, string>;
}

export interface ArchetypePattern {
  title: string;
  pattern?: string;
  support?: number;
  weight?: number;
  n_real?: number;
  n_synthetic?: number;
  basis?: string;
  evidence_kinds?: string[];
  examples?: string[];
  [k: string]: unknown;
}

export interface ArchetypeGroup {
  group: string;
  description?: string;
  generated_at?: string;
  n_customers?: number;
  n_synthetic_deals?: number;
  weighted_sources?: number;
  confidence?: string;
  confidence_rule?: string;
  examples?: string[];
  synthetic_examples?: string[];
  champion?: ArchetypePattern[];
  economic_buyer?: ArchetypePattern[];
  blocker?: ArchetypePattern[];
  [k: string]: unknown;
}

export interface ArchetypesPayload {
  markdown: string | null;
  groups: Record<string, ArchetypeGroup | { error: string } | null>;
}

export interface HealthPayload {
  ok: boolean;
  time: string;
  db: string;
  pipeline: boolean;
  offline: boolean;
}

/* ---------------------------------------------------------------- watchlist (GET /watchlist) */

export type WatchTier = "hot" | "warm" | "watch";

export interface WatchEvidence {
  kind: string;
  text: string;
  quote: string | null;
  url: string | null;
  date: string | null;
}

export interface WatchCompany {
  fortune_rank: number | null;
  name: string;
  domain: string;
  industry: string | null;
  score: number;
  tier: WatchTier;
  headcount: { now: number | null; d180_pct: number | null; eng_now: number | null; eng_d180_pct: number | null };
  evidence: WatchEvidence[];
  why_now: string;
  devin_angle: string | null;
  researched: boolean;
}

export interface Watchlist {
  /** Present (true) on the sample file shipped before the live watcher landed. */
  fixture?: boolean;
  refreshed_at: string | null;
  universe: string;
  count: number;
  credits_used: number;
  companies: WatchCompany[];
}

/* ---------------------------------------------------------------- break-in plan (GET /accounts/{domain}/plan) */

export interface PlanRoute {
  type: "warm" | "cold";
  via_name: string | null;
  via_title: string | null;
  via_company: string | null;
  via_linkedin: string | null;
  relationship: string | null;
  strength: string | number | null;
  ask: string | null;
  /** The Cognition colleague whose network holds the connector, when it is not the rep's own. */
  through_rep?: { rep: string; name: string } | null;
}

export interface PriorTouch {
  date: string | null;
  channel: string;
  direction: string | null;
  subject: string | null;
  summary: string | null;
  owner: string | null;
  source: string | null;
  url: string | null;
}

export interface PlanFollower {
  name: string; linkedin: string | null; title: string | null; company: string | null;
  reactions: number; comments: number; total: number; last_at: string | null; same_company: boolean; ask: string;
}

export interface PlanTarget {
  contact_id: string;
  name: string;
  title: string | null;
  role: string | null;
  linkedin: string | null;
  email: string | null;
  photo: string | null;
  route: PlanRoute;
  prior_touches: PriorTouch[];
  last_touch_days: number | null;
  next_step: string | null;
  /** Sumble corroboration that helped pick this target, when there is any. */
  evidence?: string | null;
  /** The rep's connections who engage with this person's posts (any employer), most engaged first; worth one question. */
  followers?: PlanFollower[];
  drafts: {
    email: { subject: string; body: string } | null;
    linkedin: { body: string } | null;
    intro_request: { body: string } | null;
    voiced_by: string | null;
  };
}

export interface PlanStep {
  order: number;
  when: string;
  action: string;
  target_contact_id: string | null;
}

/** One line in a person card: how this person relates to another plan person (`to` is their key) or to a company. */
export interface PersonRelation {
  to: string | null;
  kind: "works_with" | "reports_to" | "engages_with" | "former_colleague" | "same_school" | "customer_of_devin" | "partner_of_cognition" | "connected_to" | string;
  text: string;
  count: number | null;
  last_at: string | null;
}

export interface PersonEvidence {
  text: string;
  url: string | null;
  date: string | null;
  source: string | null;
}

/** A person the plan names: who they are, how Cognition knows them, why they matter for this account. All sentences
 *  are templated server-side from data (ara/breakin/people.py); nothing here is model text. */
export interface PlanPerson {
  name: string;
  title: string | null;
  company: string | null;
  linkedin: string | null;
  photo: string | null;
  kind: "target" | "connector" | "colleague" | "bridge" | "other";
  /** Set when the person is one of the account's buying-map contacts (opens the person sheet in Full research). */
  contact_id: string | null;
  known_by: { rep: string; name: string } | null;
  /** "YYYY-MM" the LinkedIn connection was made, when someone at Cognition is connected. */
  connected_since: string | null;
  how_known: string;
  why_relevant: string;
  relations: PersonRelation[];
  evidence: PersonEvidence[];
}

/** A string the console wraps in a PersonChip, exactly as it appears in the plan prose (full names, unique first names). */
export interface PlanMention {
  text: string;
  key: string;
}

export interface SettingKey {
  key: string; label: string; group: string; secret: boolean; help: string; kind: "text" | "switch" | "list";
  set: boolean; masked: string | null; source: "console" | "env" | "unset";
}

export interface WhyNowItem {
  id?: string;
  text: string;
  /** <= 12 words, the concrete thing that happened (model-written when available, else cut from the claim). */
  headline?: string | null;
  /** <= 20 words, why it means they could use Devin now. */
  so_what?: string | null;
  url: string | null;
  date: string | null;
  cls?: string | null;
  strength?: number | null;
  quote?: string | null;
  deal_evidence?: DealEvidence | null;
}

export interface BreakInPlan {
  fixture?: boolean;
  domain: string;
  account: { name: string | null; domain: string };
  rep: string | null;
  generated_at: string | null;
  summary: string;
  why_now: WhyNowItem[];
  targets: PlanTarget[];
  steps: PlanStep[];
  hubspot: { connected: boolean; source: string | null; error: string | null } | null;
  stack?: TechStack | null;
  people?: Record<string, PlanPerson>;
  mentions?: PlanMention[];
  /** Everyone at Cognition who knows someone at the account, the rep's own network first (ara/breakin/ins.py). */
  ins?: PlanIn[];
}

export interface PlanInConnection {
  name: string;
  title: string | null;
  linkedin: string | null;
  photo: string | null;
  connected_since: string | null;
  /** True when the person used to work at the account (then `left` is "YYYY-MM" when known). */
  former: boolean;
  left: string | null;
  /** Whether the rule (intro credibility) lets this person be a route to one of the plan's targets. */
  can_vouch: boolean;
  vouch_score: number;
  vouch_reason: string;
  vouch_for: { contact_id: string; name: string; title: string | null } | null;
}

export interface PlanIn {
  rep: string;
  name: string;
  yours: boolean;
  connections: PlanInConnection[];
  can_vouch: number;
}

/* ---------------------------------------------------------------- outreach loop (ara/outreach) */

export type OutreachStatus = "pending" | "queued" | "dry_run" | "sent" | "skipped" | "handoff" | "replied" | "meeting";
export type ReplyLabel = "positive" | "neutral" | "negative" | "out_of_office";

export interface OutreachReply {
  text: string;
  quote: string;
  label: ReplyLabel;
  reason: string | null;
  model: string | null;
  at: string;
  source: string;
  external_id: string | null;
}

export interface OutreachContact {
  contact_id: string;
  name: string | null;
  title: string | null;
  role: string | null;
  linkedin: string | null;
  email: string | null;
  photo: string | null;
  route: { type: "warm" | "cold" | null; strength: string | null; via_name: string | null; via_linkedin: string | null; through_rep: { rep: string; name: string } | null };
  next_step: string | null;
  signal_cls: string | null;
  message: string | null;
  note: string | null;
  draft_id: string | null;
  checks: Record<string, { passed: boolean; detail: string }>;
  checks_passed: boolean | null;
  status: OutreachStatus;
  reason: string | null;
  heyreach_lead_id: string | number | null;
  heyreach_list_id: string | number | null;
  sent_at: string | null;
  reply: OutreachReply | null;
  replied_at: string | null;
  meeting_at: string | null;
  crm_proposal: { id: string; dry_run: boolean; entity: string; field: string } | null;
}

export interface OutreachTodo {
  contact_id: string;
  for: string | null;
  via_name: string | null;
  via_linkedin: string | null;
  kind: string;
  body: string;
  ask: string | null;
  status: string;
}

export interface OutreachDoc {
  outreach_id: string;
  domain: string;
  account: { name: string | null; domain: string };
  rep: string;
  channel: "linkedin" | "email";
  mode: "dry_run" | "live" | "handoff";
  requested_dry_run: boolean;
  guard: { ok: boolean; reason: string };
  created_at: string;
  updated_at: string;
  run_id: string | null;
  research_source: string;
  plan_generated_at: string | null;
  summary: string | null;
  why_now: { text: string; url: string | null; date: string | null }[];
  signals: { cls: string; claim: string; url: string | null }[];
  contacts: OutreachContact[];
  todos: OutreachTodo[];
  heyreach: { calls: { path: string; dry_run: boolean; payload?: unknown; response?: unknown; reason?: string }[]; list_id: string | number | null; campaign_id: string | null; note: string | null };
  counts: Record<string, number>;
}

/** GET /outreach rows: the doc without messages and payloads. */
export interface OutreachSummary {
  outreach_id: string;
  domain: string;
  account: { name: string | null; domain: string };
  rep: string;
  channel: "linkedin" | "email";
  mode: "dry_run" | "live" | "handoff";
  created_at: string;
  updated_at: string;
  counts: Record<string, number>;
  contacts: { contact_id: string; name: string | null; title: string | null; role: string | null; status: OutreachStatus; reason: string | null; replied_at: string | null; meeting_at: string | null; photo: string | null; route: string | null; label: ReplyLabel | null }[];
  todos: number;
}

export interface OutreachCell {
  sent: number;
  replied: number;
  positive: number;
  meeting: number;
  rate: number | null;
}

export interface OutreachStats {
  sent: number;
  replied: number;
  meetings: number;
  reply_rate: number | null;
  labels: Record<ReplyLabel, number>;
  by_route: Record<string, OutreachCell>;
  by_role: Record<string, OutreachCell>;
  by_signal: Record<string, OutreachCell>;
  by_strength: Record<string, OutreachCell>;
}

export interface OutreachReport {
  outreach_id: string;
  domain: string;
  account: { name: string | null; domain: string };
  rep: string;
  mode: string;
  generated_at: string;
  loop: OutreachStats & { targets: number; dry_run: number; skipped: number; handoff: number };
  rep_wide: OutreachStats & { loops: number; accounts: string[] };
  sent: { contact_id: string; name: string | null; title: string | null; role: string | null; route: OutreachContact["route"]; status: OutreachStatus; sent_at: string | null; message: string | null; reason: string | null }[];
  replied: { contact_id: string; name: string | null; label: ReplyLabel | null; quote: string | null; at: string | null; meeting: boolean; route: string | null; role: string | null }[];
  todos: OutreachTodo[];
  what_to_change: { change: string; because: string }[];
  paragraph: string;
  model: string | null;
}

export interface OutreachConfig {
  heyreach: { configured: boolean; send_live: boolean; allowlist: "*" | string[]; campaign_id: string | null; linkedin_account_id: string | null; webhook_secret: boolean; mode: "live" | "dry_run"; reason: string };
  crm: string;
  crm_write: boolean;
}

export interface OutreachRequest {
  rep: string;
  contact_ids?: string[];
  channel?: "linkedin" | "email";
  campaign_id?: string | null;
  dry_run?: boolean | null;
  research?: boolean;
}

/* ---------------------------------------------------------------- org chart (GET /accounts/{domain}/org-chart) */

/** One person in the inferred org chart (ara.researchers.hierarchy). Every reporting line is inferred, never a fact. */
export interface OrgNode {
  id: string;
  name: string;
  title: string | null;
  role: BuyingRole;
  photo_url: string | null;
  linkedin_url: string | null;
  seniority: string | null;
  department: string | null;
  sub_department: string | null;
  persona_fit: number;
  is_anchor: boolean;
  manager_id: string | null;
  manager_confidence: number;
  manager_rationale: string;
  reports: string[];
  email_known: boolean;
  phone_known: boolean;
  /** Rung on the title ladder (10 CEO ... 1 individual contributor) and its label. */
  rank?: number;
  rank_label?: string;
}

/** One post interaction behind an engagement line: who did what on whose post, when, and the link. */
export interface OrgEdgeItem {
  kind: EdgeKind;
  src: string | null;
  dst: string | null;
  src_name: string;
  dst_name: string;
  at: string | null;
  post_url: string | null;
  text: string | null;
  reaction_type: string | null;
}

export interface OrgEdge {
  src: string;
  dst: string;
  kind: "reports_to" | "engagement";
  /** reports_to: the inference confidence; engagement: tie strength (ara.researchers.ties). */
  strength: number;
  reciprocal: boolean;
  count: number;
  last_at: string | null;
  reason: string;
  /** engagement only: interactions in each direction and the posts behind them (newest first, capped). */
  a_to_b?: number;
  b_to_a?: number;
  items?: OrgEdgeItem[];
}

export interface OrgChart {
  domain: string;
  run_id: string | null;
  generated_at: string;
  roots: string[];
  /** Anchors first, in approach order (champion, economic buyer, evaluator, blocker), then the rest by seniority. */
  nodes: OrgNode[];
  edges: OrgEdge[];
  stats: { nodes: number; inferred_lines: number; strong_ties: number; people_in_account: number };
  notes?: string[];
}

/* ---------------------------------------------------------------- data mode */

export type DataMode = "live" | "static";

const FORCED_STATIC = process.env.NEXT_PUBLIC_DATA_MODE === "static";
let fallbackStatic = false;
const modeListeners = new Set<(m: DataMode) => void>();

/** "static" when NEXT_PUBLIC_DATA_MODE=static or after a live request failed with a network error. */
export function dataMode(): DataMode {
  return FORCED_STATIC || fallbackStatic ? "static" : "live";
}

export function isStatic(): boolean {
  return dataMode() === "static";
}

export function subscribeDataMode(listener: (m: DataMode) => void): () => void {
  modeListeners.add(listener);
  return () => {
    modeListeners.delete(listener);
  };
}

function enterFallback() {
  if (fallbackStatic || FORCED_STATIC) return;
  fallbackStatic = true;
  for (const l of modeListeners) l("static");
}

export const READ_ONLY_MESSAGE = "Read-only demo: connect the API to act";

/* ---------------------------------------------------------------- client */

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** Thrown by mutations in static mode after the toast has been shown; callers may ignore it silently. */
export class ReadOnlyError extends ApiError {
  constructor() {
    super(0, READ_ONLY_MESSAGE);
    this.name = "ReadOnlyError";
  }
}

export function isReadOnlyError(e: unknown): e is ReadOnlyError {
  return e instanceof ReadOnlyError;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
      cache: "no-store",
    });
  } catch (e) {
    throw new ApiError(0, `API unreachable at ${API_URL} (${(e as Error).message})`);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
      else if (body.detail) detail = JSON.stringify(body.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }
  const ct = res.headers.get("content-type") ?? "";
  if (ct.includes("application/json")) return (await res.json()) as T;
  return (await res.text()) as unknown as T;
}

/** Read one exported file under /public/data. Same-origin, so the password cookie travels with it. */
async function staticGet<T>(file: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/data/${file}`, { cache: "no-store" });
  } catch (e) {
    throw new ApiError(0, `static data unreachable (${(e as Error).message})`);
  }
  if (res.status === 401) throw new ApiError(401, "Session expired: sign in again");
  if (!res.ok) throw new ApiError(res.status, `no static data for ${file} (run: .venv/bin/python -m ara.export_static)`);
  return (await res.json()) as T;
}

/* The export's own index files, read once per page: accounts.json says which accounts have a brief (and so a company
 * card); manifest.json says what else was exported. Checking them first keeps the demo from requesting files the
 * export never wrote, which would otherwise log a 404 in the console for every such account. */
let staticAccountsCache: Promise<AccountRow[]> | null = null;
function staticAccounts(): Promise<AccountRow[]> {
  staticAccountsCache ??= staticGet<AccountRow[]>("accounts.json").catch((e: unknown) => {
    staticAccountsCache = null;
    throw e;
  });
  return staticAccountsCache;
}
interface StaticManifest {
  runs?: { domain: string; run_id: string }[];
  outreach?: unknown;
  [k: string]: unknown;
}
let staticManifestCache: Promise<StaticManifest> | null = null;
function staticManifest(): Promise<StaticManifest> {
  staticManifestCache ??= staticGet<StaticManifest>("manifest.json").catch(() => ({}) as StaticManifest);
  return staticManifestCache;
}
async function requireBriefExport(domain: string, what: string): Promise<void> {
  const rows = await staticAccounts().catch(() => null);
  if (rows && !rows.some((r) => r.account.domain === domain)) throw new ApiError(404, `${what} for ${domain} is not in the static export`);
}

async function readOnly<T>(): Promise<T> {
  const { toast } = await import("./toast");
  toast(READ_ONLY_MESSAGE, { tone: "warning" });
  throw new ReadOnlyError();
}

/** Live first; on a network error switch the whole client to static and serve from /data. */
function reads<A extends unknown[], T>(live: (...a: A) => Promise<T>, stat: (...a: A) => Promise<T>): (...a: A) => Promise<T> {
  return async (...a: A) => {
    if (isStatic()) return stat(...a);
    try {
      return await live(...a);
    } catch (e) {
      if (e instanceof ApiError && e.status === 0) {
        enterFallback();
        return stat(...a);
      }
      throw e;
    }
  };
}

/** Like `reads`, for endpoints that are newer than some API builds: a 404/405 from a live API that does not have
 *  the route yet also serves the static copy (without switching the whole session to static). */
function readsNew<A extends unknown[], T>(live: (...a: A) => Promise<T>, stat: (...a: A) => Promise<T>): (...a: A) => Promise<T> {
  const base = reads(live, stat);
  return async (...a: A) => {
    try {
      return await base(...a);
    } catch (e) {
      if (e instanceof ApiError && (e.status === 404 || e.status === 405) && !isStatic()) return stat(...a);
      throw e;
    }
  };
}

function writes<A extends unknown[], T>(live: (...a: A) => Promise<T>): (...a: A) => Promise<T> {
  return async (...a: A) => {
    if (isStatic()) return readOnly<T>();
    try {
      return await live(...a);
    } catch (e) {
      if (e instanceof ApiError && e.status === 0) {
        enterFallback();
        return readOnly<T>();
      }
      throw e;
    }
  };
}

const enc = encodeURIComponent;

export const api = {
  health: reads(
    () => request<HealthPayload>("/health"),
    async () => ({ ok: true, time: new Date().toISOString(), db: "static export", pipeline: false, offline: true }),
  ),
  accounts: reads(
    () => request<AccountRow[]>("/accounts"),
    () => staticAccounts(),
  ),
  runs: reads(
    (domain?: string) => request<RunSummary[]>(`/runs${domain ? `?domain=${enc(domain)}` : ""}`),
    async (domain?: string) => {
      const rows = await staticGet<AccountRow[]>("accounts.json");
      return rows.filter((r) => !domain || r.account.domain === domain).flatMap((r) => (r.latest_run ? [r.latest_run] : []));
    },
  ),
  settings: reads(
    () => request<{ keys: SettingKey[]; path: string }>("/settings"),
    () => staticGet<{ keys: SettingKey[]; path: string }>("settings.json"),
  ),
  saveSettings: writes((values: Record<string, string>) =>
    request<{ changed: string[]; keys: SettingKey[] }>("/settings", { method: "PUT", body: JSON.stringify({ values }) }),
  ),
  testSetting: writes((service: string) => request<{ ok: boolean; detail: string }>(`/settings/test/${encodeURIComponent(service)}`, { method: "POST" })),
  startRun: writes((body: { domain: string; mode: RunMode; rep_id?: string | null }) =>
    request<{ run_id: string; pipeline: boolean }>("/runs", { method: "POST", body: JSON.stringify(body) }),
  ),
  run: reads(
    (id: string) => request<RunSummary>(`/runs/${enc(id)}`),
    (id: string) => staticGet<RunSummary>(`runs/${enc(id)}.json`),
  ),
  /** Static replacement for the SSE stream: the full event list of a finished run. */
  events: (id: string) => staticGet<RunEvent[]>(`runs/${enc(id)}/events.json`),
  eventsUrl: (id: string) => `${API_URL}/runs/${enc(id)}/events`,
  brief: reads(
    (domain: string, runId?: string | null) => request<Brief>(`/accounts/${enc(domain)}/brief${runId ? `?run_id=${enc(runId)}` : ""}`),
    async (domain: string, runId?: string | null) => {
      void runId; // the export holds one run per account; any run id resolves to it
      await requireBriefExport(domain, "brief");
      return staticGet<Brief>(`accounts/${enc(domain)}/brief.json`);
    },
  ),
  /** The company card alone (HQ, headcount, industry, business model, who they sell to, money, founded, ownership). */
  companyCard: readsNew(
    (domain: string, runId?: string | null) => request<CompanyCard>(`/accounts/${enc(domain)}/company-card${runId ? `?run_id=${enc(runId)}` : ""}`),
    async (domain: string, runId?: string | null) => {
      void runId;
      await requireBriefExport(domain, "company card");
      return staticGet<CompanyCard>(`accounts/${enc(domain)}/company-card.json`);
    },
  ),
  briefMdUrl: (domain: string, runId?: string | null) =>
    isStatic() ? `/data/accounts/${enc(domain)}/brief.md` : `${API_URL}/accounts/${enc(domain)}/brief.md${runId ? `?run_id=${enc(runId)}` : ""}`,
  draft: reads(
    (id: string) => request<{ draft: Draft; feedback: Feedback[] }>(`/drafts/${enc(id)}`),
    async (id: string) => {
      throw new ApiError(404, `draft ${id} is not in the static export`);
    },
  ),
  feedback: writes((id: string, body: { rep_id: string; kind: FeedbackKind; note?: string; before?: string; after?: string; reasons?: string[] }) =>
    request<{ feedback: Feedback; draft: Draft; recorded_by: string }>(`/drafts/${enc(id)}/feedback`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  ),
  /** Plain-words coaching: rules with code checks, a style-card patch, a checked before/after. */
  teach: writes((rep: string, body: { instruction: string; draft_id?: string | null; draft_text?: string | null; format?: string | null }) =>
    request<CoachResult>(`/reps/${enc(rep)}/teach`, { method: "POST", body: JSON.stringify(body) }),
  ),
  regenerateMany: writes((rep: string, body: { draft_ids: string[]; note?: string }) =>
    request<{ regenerated: Draft[]; failed: { draft_id: string; error: string }[] }>(`/reps/${enc(rep)}/teach/regenerate`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  ),
  setRule: writes((rep: string, ruleId: string, enabled: boolean) =>
    request<{ rule: RepRule }>(`/reps/${enc(rep)}/rules/${enc(ruleId)}`, { method: "PATCH", body: JSON.stringify({ enabled }) }),
  ),
  /** Team findings for this slice from the redacted cross-rep corpus (aggregates only). */
  hints: readsNew(
    (rep: string, q: { signal_cls?: string | null; persona?: string | null; format?: string | null } = {}) =>
      request<{ hints: TeamHint[]; corpus: { rows: number; reps: number } | null }>(
        `/reps/${enc(rep)}/hints?signal_cls=${enc(q.signal_cls ?? "")}&persona=${enc(q.persona ?? "")}&format=${enc(q.format ?? "")}`,
      ),
    async () => ({ hints: [], corpus: null }),
  ),
  /** Sent / replied / meeting for a stored draft, or for a plan message (a sent draft row is created). */
  outcome: writes((rep: string, body: { kind: Outcome["kind"]; draft_id?: string | null; contact_id?: string; domain?: string; channel?: "email" | "linkedin"; subject?: string | null; body?: string; source?: "ui" | "plan" }) =>
    request<{ outcome: Outcome; draft: Draft | null }>(`/reps/${enc(rep)}/outcomes`, { method: "POST", body: JSON.stringify(body) }),
  ),
  voice: readsNew(
    (rep: string) => request<VoiceCard & { rep_id: string }>(`/reps/${enc(rep)}/voice`),
    async (rep: string) => ({ rep_id: rep, active: null, adapters: [], trend: [], plan: null, progress: null, can_train: false, reasons: ["static export"], ab_by_adapter: null }),
  ),
  voiceTrain: writes((rep: string, body: { dry_run?: boolean; force?: boolean } = {}) =>
    request<{ submitted: boolean; dry_run: boolean; reasons: string[]; would_submit?: Record<string, unknown> }>(`/reps/${enc(rep)}/voice/train`, {
      method: "POST",
      body: JSON.stringify({ dry_run: true, ...body }),
    }),
  ),
  voicePromote: writes((rep: string, version: number) =>
    request<{ adapter: VoiceAdapter }>(`/reps/${enc(rep)}/voice/promote`, { method: "POST", body: JSON.stringify({ version }) }),
  ),
  voiceRollback: writes((rep: string) => request<{ active: VoiceAdapter | null }>(`/reps/${enc(rep)}/voice/rollback`, { method: "POST" })),
  regenerate: writes((id: string, body: { note: string; rep_id?: string }) =>
    request<{ draft: Draft; feedback: Feedback }>(`/drafts/${enc(id)}/regenerate`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  ),
  hierarchy: reads(
    () => request<HierarchyPayload>("/signals/hierarchy"),
    () => staticGet<HierarchyPayload>("signals/hierarchy.json"),
  ),
  rep: reads(
    (id: string) => request<RepPayload>(`/reps/${enc(id)}`),
    (id: string) => staticGet<RepPayload>(`reps/${enc(id)}.json`),
  ),
  positioning: reads(
    () => request<PositioningPayload>("/positioning"),
    () => staticGet<PositioningPayload>("positioning.json"),
  ),
  positioningFile: reads(
    (name: string) => request<{ name: string; content: string }>(`/positioning/kb/${enc(name)}`),
    (name: string) => staticGet<{ name: string; content: string }>(`positioning/kb/${enc(name)}.json`),
  ),
  customers: reads(
    () => request<CustomersPayload>("/customers"),
    () => staticGet<CustomersPayload>("customers.json"),
  ),
  customerGraph: reads(
    () => request<CustomerGraphPayload>("/customers/graph"),
    () => staticGet<CustomerGraphPayload>("customer-graph.json"),
  ),
  archetypes: reads(
    () => request<ArchetypesPayload>("/archetypes"),
    () => staticGet<ArchetypesPayload>("archetypes.json"),
  ),
  /** Fortune 1000 companies under efficiency pressure, ranked. Static: /data/watchlist.json (filtered here). */
  watchlist: readsNew(
    (opts: { limit?: number; tier?: WatchTier | "" } = {}) =>
      request<Watchlist>(`/watchlist?limit=${opts.limit ?? 50}&tier=${enc(opts.tier ?? "")}`),
    async (opts: { limit?: number; tier?: WatchTier | "" } = {}) => {
      const w = await staticGet<Watchlist>("watchlist.json");
      const companies = w.companies.filter((c) => !opts.tier || c.tier === opts.tier).slice(0, opts.limit ?? 50);
      return { ...w, companies, count: companies.length };
    },
  ),
  /** The rep's break-in plan for one account. Static: /data/accounts/<domain>/plan.json. */
  plan: readsNew(
    (domain: string, rep?: string | null) => request<BreakInPlan>(`/accounts/${enc(domain)}/plan${rep ? `?rep=${enc(rep)}` : ""}`),
    (domain: string, rep?: string | null) => {
      void rep; // the export holds one plan per account
      return staticGet<BreakInPlan>(`accounts/${enc(domain)}/plan.json`);
    },
  ),
  /** The inferred org chart over the buying center. Static: /data/accounts/<domain>/org-chart.json. */
  orgChart: readsNew(
    (domain: string, runId?: string | null) => request<OrgChart>(`/accounts/${enc(domain)}/org-chart${runId ? `?run_id=${enc(runId)}` : ""}`),
    (domain: string, runId?: string | null) => {
      void runId; // the export holds one chart per account
      return staticGet<OrgChart>(`accounts/${enc(domain)}/org-chart.json`);
    },
  ),
  regeneratePlan: writes((domain: string, rep?: string | null) =>
    request<BreakInPlan>(`/accounts/${enc(domain)}/plan/regenerate${rep ? `?rep=${enc(rep)}` : ""}`, { method: "POST" }),
  ),
  /* ---- outreach loop. Static: /data/outreach/index.json (list) and /data/outreach/example.json ({...doc, report}). */
  outreachConfig: readsNew(
    () => request<OutreachConfig>("/outreach/config"),
    async () => ({ heyreach: { configured: false, send_live: false, allowlist: [], campaign_id: null, linkedin_account_id: null, webhook_secret: false, mode: "dry_run" as const, reason: "static export" }, crm: "fake", crm_write: false }),
  ),
  outreachList: readsNew(
    (rep?: string | null, domain?: string | null) =>
      request<OutreachSummary[]>(`/outreach?${rep ? `rep=${enc(rep)}` : ""}${domain ? `&domain=${enc(domain)}` : ""}`),
    async (rep?: string | null, domain?: string | null) => {
      void rep;
      // No outreach loop has been exported yet: an empty list, not an error, so the page shows "No outreach yet".
      if (!(await staticManifest()).outreach) return [];
      const rows = await staticGet<OutreachSummary[]>("outreach/index.json").catch((e: unknown) => {
        if (e instanceof ApiError && e.status === 404) return [] as OutreachSummary[];
        throw e;
      });
      return rows.filter((r) => !domain || r.domain === domain);
    },
  ),
  outreach: readsNew(
    (id: string) => request<OutreachDoc>(`/outreach/${enc(id)}`),
    async (id: string) => {
      if (!(await staticManifest()).outreach) throw new ApiError(404, `outreach ${id} is not in the static export`);
      const ex = await staticGet<OutreachDoc & { report?: OutreachReport }>("outreach/example.json");
      if (ex.outreach_id !== id) throw new ApiError(404, `outreach ${id} is not in the static export`);
      return ex;
    },
  ),
  outreachReport: readsNew(
    (id: string) => request<OutreachReport>(`/outreach/${enc(id)}/report`),
    async (id: string) => {
      if (!(await staticManifest()).outreach) throw new ApiError(404, `report for ${id} is not in the static export`);
      const ex = await staticGet<OutreachDoc & { report?: OutreachReport }>("outreach/example.json");
      if (ex.outreach_id !== id || !ex.report) throw new ApiError(404, `report for ${id} is not in the static export`);
      return ex.report;
    },
  ),
  startOutreach: writes((domain: string, body: OutreachRequest) =>
    request<OutreachDoc>(`/accounts/${enc(domain)}/outreach`, { method: "POST", body: JSON.stringify(body) }),
  ),
  outreachMeeting: writes((id: string, contactId: string, body: { rep?: string | null; note?: string } = {}) =>
    request<OutreachDoc>(`/outreach/${enc(id)}/contacts/${enc(contactId)}/meeting`, { method: "POST", body: JSON.stringify(body) }),
  ),
  outreachManualReply: writes((id: string, contactId: string, body: { text: string; rep?: string | null }) =>
    request<{ matched: boolean; label?: ReplyLabel; doc: OutreachDoc }>(`/outreach/${enc(id)}/contacts/${enc(contactId)}/reply`, { method: "POST", body: JSON.stringify(body) }),
  ),
  outreachSync: writes((rep?: string | null) => request<{ ok: boolean; checked: number; replies: unknown[]; skipped?: string }>(`/outreach/sync${rep ? `?rep=${enc(rep)}` : ""}`, { method: "POST" })),
};

export type Api = typeof api;
