"""Pydantic contracts shared by every module. Change here = change everywhere, so change carefully.

Design rules (from the PRD):
- Every claim carries Evidence. No Fact, Signal, Contact, or WarmPath exists without at least one Evidence.
- Confidence is computed by code (ara.facts.reconcile), never written by a model.
- Inferred things are labelled inferred (manager_confidence, agreement) and never stated as fact.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def stable_id(*parts: Any) -> str:
    h = hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()
    return h[:16]


Tier = Literal[1, 2, 3, 4]
# 1 = company on the record (filings, own site, blog, GitHub org, job posts, their own posts)
# 2 = structured third-party with known collection (Crustdata, LinkedIn page, Parallel/Exa extraction of a named page)
# 3 = reporting and commentary (news, analysts, talks)
# 4 = unverified (forums, Glassdoor, model prior). Never the sole evidence for a draft.


class Evidence(BaseModel):
    source: str = Field(description="e.g. crustdata.company_enrich, sec.10-K, web:ford.com, crustdata.social_post_list_live")
    tier: int = Field(ge=1, le=4)
    url: str | None = None
    quote: str | None = Field(default=None, description="Verbatim snippet (<= 60 words) or the raw field value")
    observed_at: str | None = Field(default=None, description="ISO date the source says this was true or published")
    retrieved_at: str = Field(default_factory=now_iso)
    extractor: str | None = Field(default=None, description="code path or model+prompt_version that produced it")


Agreement = Literal["single", "agree", "agree_within_tolerance", "conflict"]


class Fact(BaseModel):
    id: str
    entity_id: str = Field(description="account domain, or contact id")
    field: str = Field(description="dotted path, e.g. company.headcount.total")
    value: Any
    unit: str | None = None
    as_of: str | None = None
    evidence: list[Evidence]
    agreement: Agreement = "single"
    confidence: float = Field(ge=0, le=1)
    rationale: str = ""
    conflicts: list[Any] = Field(default_factory=list)

    @staticmethod
    def make(entity_id: str, field: str, value: Any, evidence: list[Evidence], **kw: Any) -> "Fact":
        kw.setdefault("confidence", 0.0)
        return Fact(id=stable_id(entity_id, field), entity_id=entity_id, field=field, value=value, evidence=evidence, **kw)


class Account(BaseModel):
    domain: str
    name: str | None = None
    crustdata_company_id: int | None = None
    linkedin_url: str | None = None
    linkedin_id: str | None = None
    cik: str | None = None
    ticker: str | None = None
    is_public: bool | None = None
    github_org: str | None = None
    hq: str | None = None
    industries: list[str] = Field(default_factory=list)
    employee_range: str | None = None
    description: str | None = None
    resolution_confidence: float = 0.0
    resolution_rationale: str = ""
    aliases: list[str] = Field(default_factory=list)


BuyingRole = Literal["economic_buyer", "champion", "technical_evaluator", "blocker", "adjacent", "wider_net", "unknown"]


class PersonRole(BaseModel):
    """One employment entry from the person's profile (tier 2, Crustdata person_search)."""
    company: str
    title: str | None = None
    company_id: int | None = None
    company_url: str | None = None
    domain: str | None = None
    seniority: str | None = None
    location: str | None = None
    start: str | None = Field(default=None, description="ISO date")
    end: str | None = Field(default=None, description="ISO date; None while current")
    current: bool = False
    logo_url: str | None = Field(default=None, description="company logo permalink from person_enrich (Crustdata S3 copy)")


class PersonSchool(BaseModel):
    school: str
    degree: str | None = None
    field_of_study: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    logo_url: str | None = Field(default=None, description="school logo permalink from person_enrich (Crustdata S3 copy)")
    linkedin_id: str | None = Field(default=None, description="the school's LinkedIn company id, for logo lookups")
    domain: str | None = Field(default=None, description="the school's web domain (Crustdata company identify), for its logo")


class PersonBackground(BaseModel):
    """Career history behind a contact. Raw profile fields only; nothing here is model text.
    Filled by ara.researchers.org from the same person_search that found the contact (the past-employment and
    education groups cost nothing extra on the standard sheet)."""
    roles: list[PersonRole] = Field(default_factory=list, description="all employment, current first, newest first")
    schools: list[PersonSchool] = Field(default_factory=list)
    years_at_company: float | None = None
    photo_url: str | None = None
    skills: list[str] = Field(default_factory=list, description="LinkedIn skills, from person_enrich")
    languages: list[str] = Field(default_factory=list)
    retrieved_at: str | None = None

    @property
    def filled(self) -> bool:
        return bool(self.roles or self.schools)


class RecentPost(BaseModel):
    """One of the contact's own posts (original or reshare with commentary) from the last year."""
    url: str
    at: str | None = None
    kind: str | None = Field(default=None, description="original or repost_quote")
    text: str | None = Field(default=None, description="first words of the post")
    reactions: int = 0
    comments: int = 0


class Contact(BaseModel):
    id: str = Field(description="crustdata_person_id as str, or linkedin slug")
    account_domain: str
    name: str
    title: str | None = None
    headline: str | None = None
    linkedin_url: str | None = None
    photo_url: str | None = Field(default=None, description="face for the UI: /faces/<hash>.jpg (ara.people_photos), else the Crustdata permalink or null")
    summary: str | None = Field(default=None, description="LinkedIn about text, from person_enrich")
    followers: int | None = None
    connections: int | None = None
    email: str | None = None
    phone: str | None = Field(default=None, description="phone number from Crustdata contact enrich; None when not on file")
    seniority: str | None = None
    department: str | None = None
    sub_department: str | None = None
    function_category: str | None = None
    start_date: str | None = None
    location: str | None = None
    buying_role: BuyingRole = "unknown"
    persona_fit: float = Field(default=0.0, ge=0, le=1)
    rank_score: float = 0.0
    manager_id: str | None = Field(default=None, description="INFERRED reporting line; never stated as fact")
    manager_confidence: float = 0.0
    manager_rationale: str = ""
    reports_count: int = Field(default=0, description="people in the inferred org chart whose manager_id is this contact (ara.researchers.hierarchy)")
    closeness: dict[str, dict[str, Any]] = Field(default_factory=dict, description="other_contact_id -> {strength, reciprocal, engagements, last_at} for the engagement lines the org chart draws between two drawn people")
    is_anchor: bool = False
    posting_themes: list[str] = Field(default_factory=list)
    last_post_at: str | None = None
    engagement_summary: str | None = None
    recent_posts: list[RecentPost] = Field(default_factory=list, description="own posts in the last 365 days, newest first")
    background: PersonBackground = Field(default_factory=PersonBackground)
    evidence: list[Evidence] = Field(default_factory=list)
    confidence: float = 0.0


class DealExample(BaseModel):
    """One dated, cited event from a customer dossier (context/signals/customers/<slug>.json) of the same class."""
    customer: str
    event_date: str | None = None
    days_before_buy: int | None = Field(default=None, description="days between the event and the customer's conversion date")
    title: str
    url: str | None = None
    quote: str | None = Field(default=None, description="the customer's own words when the event is a post or filing")


class DealEvidence(BaseModel):
    """How this signal class behaved in past Cognition deals. Computed in code by ara.signals.ranking from the customer
    dossiers and the backtest (context/signals/hierarchy.json); a model never writes any of it."""
    cls: str
    seen_in: int = Field(default=0, description="customers whose dossier shows this class in the year before they bought")
    of: int = Field(default=0, description="customers with a dossier")
    lift: float | None = Field(default=None, description="backtest lift vs lookalike controls; None when the class was not backtested")
    median_lead_days: int | None = None
    label: str | None = Field(default=None, description="backtest label: strong, weak, hypothesis, not predictive")
    examples: list[DealExample] = Field(default_factory=list, description="<= 3 events, one per customer")


class Signal(BaseModel):
    id: str
    account_domain: str
    cls: str = Field(description="signal class from the taxonomy, e.g. modernization_program")
    claim: str = Field(description="one line a rep can read")
    quote: str = Field(description="verbatim, <= 60 words, must appear on the cited page")
    url: str
    published_at: str | None = None
    contact_id: str | None = None
    devin_use_case: str | None = None
    proof_point: str | None = Field(default=None, description="customer slug from positioning KB, e.g. itau")
    strength: int = Field(ge=1, le=5, description="how much it implies a Devin need (class ceiling applies)")
    confidence: float = Field(ge=0, le=1, description="how sure we are it is real and current")
    evidence: list[Evidence]
    quote_verified: bool = False
    # Past-deal context, filled by ara.signals.ranking.attach_deal_evidence. Defaults keep runs written before it loadable.
    deal_evidence: DealEvidence | None = None
    deal_weight: float = Field(default=1.0, description="ranking multiplier from backtest lift (1.0 when not predictive or unknown)")
    rank_score: float = Field(default=0.0, description="strength x confidence x deal_weight, computed in code")


WarmPathType = Literal["direct_engagement", "prior_exposure", "alumni_bridge", "vendor_cluster", "shared_community",
                       "first_degree", "connection_alumni", "connection_bridge", "second_degree", "shared_background",
                       "mutual_connection", "profile_similarity",
                       "colleague_bridge"]


class Connector(BaseModel):
    """The person in the middle of a mutual_connection route: someone in the rep's orbit who appears to know the
    target. `basis` says how we inferred it; nothing here is a confirmed LinkedIn mutual connection."""
    name: str
    url: str | None = None
    photo_url: str | None = None
    headline: str | None = None
    basis: Literal["engaged_with_target", "shared_engager", "colleague_at_account", "shared_employer", "shared_school"] = "engaged_with_target"
    in_rep_network: bool = Field(default=False, description="a 1st-degree connection in the rep's imported Connections.csv")
    why: str = Field(default="", description="one line: why we think they know the target, with dates")
    post_url: str | None = None
    at: str | None = None


class WarmPath(BaseModel):
    id: str
    account_domain: str
    type: WarmPathType
    target_contact_id: str | None = None
    via: str = Field(description="who or what the route goes through (person, vendor, community)")
    via_url: str | None = None
    via_name: str | None = Field(default=None, description="display name when the route goes through a person")
    via_title: str | None = None
    via_photo_url: str | None = Field(default=None, description="LinkedIn profile photo (Crustdata person_enrich); may expire")
    via_email: str | None = Field(default=None, description="business email from Crustdata contact enrich; None when not on file")
    via_phone: str | None = Field(default=None, description="phone number from Crustdata contact enrich; None when not on file")
    route: str = Field(description="one line: the recommended first move")
    suggested_ask: str = ""
    score: float = Field(ge=0, le=1)
    reciprocity: bool = False
    evidence: list[Evidence]
    reasons: list[str] = Field(default_factory=list, description="profile_similarity: 'You both ...' lines, strongest first")
    similarity: float | None = Field(default=None, description="profile_similarity: noisy-or similarity before role fit")
    connector: Connector | None = None
    proxy_label: str | None = Field(default=None, description="mutual_connection: plain-words label that this is inferred")


EdgeKind = Literal["reaction", "comment", "reply", "repost", "mention", "coauthor", "same_school", "worked_together"]
# engagement kinds come from posts; same_school / worked_together come from the two profiles' education and employment
ENGAGEMENT_KINDS = ("reaction", "comment", "reply", "repost", "mention", "coauthor")


class RelationshipEdge(BaseModel):
    src_name: str
    src_url: str | None = None
    src_company: str | None = None
    src_role_class: Literal["practitioner", "eng_leader", "seller", "recruiter", "media", "other"] = "other"
    src_photo_url: str | None = None
    dst_name: str
    dst_url: str | None = None
    dst_company: str | None = None
    dst_photo_url: str | None = None
    kind: EdgeKind
    post_url: str | None = None
    at: str | None = None
    reaction_type: str | None = Field(default=None, description="LIKE, PRAISE, EMPATHY, INTEREST, APPRECIATION, ENTERTAINMENT for reactions")
    text: str | None = Field(default=None, description="the comment or reply text; for reactions, the first words of the post")
    # Tie strength between src and dst, computed in code by ara.researchers.ties (never by a model). Every edge of the
    # same pair carries the same values. Defaults keep relationships written before ties existed loadable.
    reciprocal: bool = Field(default=False, description="engagement exists in both directions within 180 days")
    strength: float = Field(default=0.0, ge=0, le=1)
    strength_reason: str = ""


TouchStatus = Literal["clear", "suppressed", "owner_review", "align_to_campaign", "blocked"]


class Touch(BaseModel):
    contact_id: str | None = None
    account_domain: str
    source: str = Field(description="crm, sequencer, marketing, own_run_log, product")
    kind: str = Field(description="sequence_enrollment, email_sent, open_opportunity, abm_campaign, signup, dnc ...")
    owner: str | None = None
    at: str | None = None
    status: TouchStatus = "clear"
    reason: str = ""
    detail: dict[str, Any] = Field(default_factory=dict)


DraftFormat = Literal["email", "email_followup", "linkedin_note", "linkedin_message", "internal_forward"]
DraftVariant = Literal["signal_led", "warm_path_led", "use_case_led", "call_led"]


class Draft(BaseModel):
    id: str
    account_domain: str
    contact_id: str
    rep_id: str
    run_id: str | None = None
    persona: str | None = Field(default=None, description="buying_role of the contact at draft time")
    format: DraftFormat
    variant: DraftVariant
    subject: str | None = None
    body: str
    body_pre_voice: str | None = None
    fact_ids: list[str] = Field(default_factory=list)
    signal_ids: list[str] = Field(default_factory=list)
    warm_path_id: str | None = None
    utterance_ids: list[str] = Field(default_factory=list)
    offer: str | None = Field(default=None, description="the concrete artifact or scoped estimate offered")
    ask: str | None = Field(default=None, description="the one question in the body; shared across channels for the same contact")
    route_kind: Literal["cold", "warm_direct", "warm_via", "colleague_via"] | None = Field(
        default=None, description="how the rep reaches this person; decides the framing (peer observation vs named connector)")
    blurb: str | None = Field(default=None, description="warm_via / colleague_via: two lines the connector can forward")
    positioning_version: str = ""
    voice_profile_id: str | None = None
    adapter_version: str | None = Field(default=None, description="rep voice adapter (registry version) that voiced the body, if any")
    checks: dict[str, Any] = Field(default_factory=dict, description="name -> {passed: bool, detail: str}")
    passed_all_checks: bool = False
    status: Literal["draft", "approved", "sent", "skipped", "rejected"] = "draft"
    created_at: str = Field(default_factory=now_iso)


class Feedback(BaseModel):
    id: str
    draft_id: str
    rep_id: str
    kind: Literal["thumbs_up", "thumbs_down", "edit", "regenerate", "skip", "sent", "approved", "replied", "positive_reply",
                  "meeting", "bounced", "opened", "teach", "fact_correction"]
    note: str | None = None
    before: str | None = None
    after: str | None = None
    at: str = Field(default_factory=now_iso)


OutcomeKind = Literal["sent", "opened", "replied", "positive_reply", "meeting", "bounced"]
OutcomeSource = Literal["ui", "heyreach", "hubspot", "outreach", "salesloft", "plan"]


class Outcome(BaseModel):
    """What happened to a draft after it went out. `opened` is recorded but never learned from."""
    id: str
    draft_id: str
    rep_id: str
    kind: OutcomeKind
    at: str = Field(default_factory=now_iso)
    source: OutcomeSource = "ui"
    channel: str | None = Field(default=None, description="email | linkedin")
    external_id: str | None = Field(default=None, description="the sequencer's or CRM's id for the event")
    raw_json: dict[str, Any] = Field(default_factory=dict)


class PrefPair(BaseModel):
    """One DPO row: the same prompt, what the rep preferred and what they did not."""
    id: str
    rep_id: str
    draft_id: str | None = None
    source: Literal["edit", "teach", "outcome"]
    prompt_json: dict[str, Any] = Field(default_factory=dict, description="neutral body, format, persona, signal class")
    preferred: str
    non_preferred: str
    created_at: str = Field(default_factory=now_iso)


class Utterance(BaseModel):
    id: str
    interaction_id: str
    speaker: str
    speaker_side: Literal["rep", "prospect", "unknown"] = "unknown"
    t_seconds: float | None = None
    text: str


class Interaction(BaseModel):
    id: str
    account_domain: str
    kind: Literal["call", "email", "slack", "note"]
    source: str
    at: str
    rep_id: str | None = None
    participants: list[str] = Field(default_factory=list)
    title: str | None = None
    url: str | None = None
    extracted: dict[str, Any] = Field(default_factory=dict, description="the per-call extraction schema, fields cite utterance ids")


class CostLedger(BaseModel):
    crustdata_credits: float = 0.0
    anthropic_usd: float = 0.0
    together_usd: float = 0.0
    other_usd: float = 0.0
    calls: int = 0
    cache_hits: int = 0

    def add(self, other: "CostLedger") -> "CostLedger":
        return CostLedger(
            crustdata_credits=self.crustdata_credits + other.crustdata_credits,
            anthropic_usd=self.anthropic_usd + other.anthropic_usd,
            together_usd=self.together_usd + other.together_usd,
            other_usd=self.other_usd + other.other_usd,
            calls=self.calls + other.calls,
            cache_hits=self.cache_hits + other.cache_hits,
        )


RunMode = Literal["full", "watch", "digest", "ae"]


class RunSummary(BaseModel):
    run_id: str
    account_domain: str
    mode: RunMode
    rep_id: str | None = None
    started_at: str
    finished_at: str | None = None
    stage: str = "created"
    cost: CostLedger = Field(default_factory=CostLedger)
    counts: dict[str, int] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
