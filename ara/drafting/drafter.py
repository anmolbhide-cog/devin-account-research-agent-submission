"""Message drafter: evidence in, checked drafts out. Nothing sends.

Inputs are the Account, one Contact, the verified Signals, WarmPaths, Facts (with code-computed confidence), the
positioning KB, the rep profile and optionally a conversation context (call extraction with utterance ids) and
Touches. One Opus structured call per draft (effort "high", about $0.03-0.06 each; a failed deterministic check or a
generic verdict triggers a retry, at most three generations), then ara.drafting.checks.run_checks. Every external text
reaches the model inside wrap_data.

What code decides, per contact, before the model writes a word:
  the lead signal      ara.signals.ranking.pick_pair: evidence about this person, then their team, then their persona's
                       classes, then the account's best signal by strength x confidence x deal weight. Signals under
                       SIGNAL_FLOOR never reach a draft. Recorded in Draft.checks["lead_signal_id"/"lead_signal_cls"].
  the route kind       route_for_contact: this contact's own warm path only. cold (nobody at Cognition knows them),
                       warm_direct (the rep is connected to them), warm_via (through one of the rep's own connections),
                       colleague_via (through a Cognition colleague). Vendor clusters, shared hashtags, profile
                       similarity and two account people engaging each other are never routes and never openers.
  the ask              the first email's one question is handed to the LinkedIn message and follow-up so every channel
                       carries the same ask (checked by c_channel_consistency).
  the offer            candidate_offers: a DeepWiki URL, a Devin Review, or a scoped estimate phrased per signal class
                       (one cached, unauthenticated GitHub call picks the public repo) so the model cannot invent a link.
Inferred: the reader level (manager vs executive) from the title. A draft that fails its checks is stored with status
"rejected" and left out of the returned list, so messages/ and the brief show "no draft cleared the checks" instead.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from typing import Any

import httpx
from pydantic import BaseModel, Field

from ara.adapters.cache import CacheMiss, get_cache
from ara.config import settings
from ara.drafting.checks import KEEP_KEYS, LIMITS, proof_hashes_for, run_checks
from ara.facts.reconcile import hedge_for
from ara.facts.store import get_store
from ara.llm import get_llm, wrap_data
from ara.positioning.loader import KB, ProofPoint, load_kb, proof_for
from ara.schemas import Account, Contact, Draft, Fact, Feedback, Signal, Touch, WarmPath, now_iso, stable_id
from ara.signals.ranking import attach_deal_evidence, clears_floor, pick_pair

log = logging.getLogger(__name__)

__all__ = ["DEFAULT_FORMATS", "EMAIL_VARIANTS", "ROUTE_KINDS", "OFFER_BY_CLASS", "candidate_offers", "draft_for_contact",
           "reader_level", "regenerate", "route_for_contact", "route_kind_from_route", "sanitize"]

DEFAULT_FORMATS = ["email", "email_followup", "linkedin_note", "linkedin_message", "internal_forward"]
EMAIL_VARIANTS = ["signal_led", "warm_path_led", "use_case_led"]
ROUTE_KINDS = ("cold", "warm_direct", "warm_via", "colleague_via")
PROMPT_VERSION = "drafter-v2"
MAX_GENERATIONS = 3

# The scoped-estimate offer as a proper noun phrase per signal class ("a scoped estimate for <the work>"); the model
# makes it specific in the body (names the program, the repo, the team) but the recorded offer stays grammatical.
OFFER_BY_CLASS: dict[str, str] = {
    "modernization_program": "the legacy migration you are running",
    "version_upgrade_wave": "the framework upgrades across your repos",
    "data_platform_migration": "the data platform migration",
    "test_quality_push": "lifting test coverage on one service",
    "security_backlog": "working down the vulnerability backlog",
    "regulatory_code_change": "the code changes your compliance deadline forces",
    "ai_native_mandate": "one backlog your team picks, run by Devin end to end",
    "applied_ai_team": "one backlog your team picks, run by Devin end to end",
    "ai_tooling_in_jobs": "the async backlog your IDE assistants do not cover",
    "competitor_engagement": "the async backlog your IDE assistants do not cover",
    "existing_devin_footprint": "widening the Devin pilot to one more team",
    "devex_platform_org": "one playbook your platform team could run across its repos",
    "new_leader_champion_role": "one backlog your team picks, run by Devin end to end",
    "oncall_toil": "first-pass triage on your on-call queue",
    "outsourcing_spend": "the work currently going to your outsourcing partner",
    "efficiency_pressure": "the backlog you would otherwise hire for",
    "earnings_tech_forward": "one program named in your earnings call",
    "repo_estate_multi_scm": "one playbook run across your repo estate",
}
_GENERIC_OFFER = "the migration or upgrade you are planning"
_DASH_RE = r"[‒–—―⸺⸻]|(?<=\S)[ \t]?--[ \t]?(?=\S)"


class _Claim(BaseModel):
    text: str = Field(description="the sentence or phrase in the body that asserts something about the prospect or a result")
    support: str = Field(description="the fact id, signal id, utterance id, or 'kb:<proof slug>' that backs it")


class _DraftOut(BaseModel):
    subject: str = Field(description="email: 1-4 lowercase neutral words, <= 50 chars; other formats: empty string")
    body: str
    ask: str = Field(default="", description="the one question in the body, copied verbatim; empty when the format has no ask")
    blurb: str = Field(default="", description="warm_via / colleague_via email only: two lines (<= 40 words) the connector can forward, first person as the sender; else empty")
    fact_ids_used: list[str] = Field(default_factory=list)
    signal_ids_used: list[str] = Field(default_factory=list)
    utterance_ids_used: list[str] = Field(default_factory=list)
    offer: str = Field(description="exactly one of the candidate offers, verbatim")
    claims: list[_Claim] = Field(default_factory=list)


# ---------- helpers ----------

def reader_level(contact: Contact) -> str:
    t = f"{contact.title or ''} {contact.seniority or ''}".lower()
    if re.search(r"\b(svp|evp|vp|vice president|chief|cto|cio|ciso|president|head of|founder|ceo|coo|cxo)\b", t):
        return "executive"
    if re.search(r"\b(director|manager|lead|principal|staff|head)\b", t):
        return "manager"
    return "practitioner"


def _first(name: str | None) -> str:
    return (name or "").strip().split()[0] if (name or "").strip() else "there"


def _top_public_repo(org: str) -> dict[str, Any] | None:
    """Most-starred non-fork public repo of a GitHub org (unauthenticated, cached 7 days, free)."""
    req = {"org": org, "per_page": 50, "sort": "updated"}

    def fetch() -> Any:
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "ara-drafter/0.1"}
        if settings.github_token:
            headers["Authorization"] = f"Bearer {settings.github_token}"
        with httpx.Client(timeout=20) as h:
            r = h.get(f"https://api.github.com/orgs/{org}/repos", params={"per_page": 50, "sort": "updated"}, headers=headers)
            log.info("GET github orgs/%s/repos -> %s", org, r.status_code)
            if r.status_code != 200:
                return []
            return [{"name": x["name"], "stars": x.get("stargazers_count", 0), "fork": x.get("fork", False),
                     "language": x.get("language"), "pushed_at": x.get("pushed_at"), "archived": x.get("archived", False),
                     "html_url": x.get("html_url")} for x in r.json()]
    try:
        repos = get_cache().through("github.org_repos", req, fetch, ttl_days=7)
    except CacheMiss:
        return None
    except Exception as e:  # noqa: BLE001
        log.warning("github repos for %s failed: %s", org, e)
        return None
    cands = [r for r in repos or [] if not r.get("fork") and not r.get("archived") and r.get("language")]
    if not cands:
        return None
    return max(cands, key=lambda r: (r.get("stars", 0), r.get("pushed_at") or ""))


def candidate_offers(account: Account, signals: list[Signal], facts: list[Fact]) -> list[str]:
    """Concrete artifacts the agent can actually produce, each a grammatical noun phrase that completes
    "I can send you ...". Order = preference: a DeepWiki link, a Devin Review, then a scoped estimate phrased for the
    lead signal's class (OFFER_BY_CLASS), never built from the model's use-case sentence."""
    offers: list[str] = []
    if account.github_org:
        repo = _top_public_repo(account.github_org)
        if repo:
            offers.append(f"a DeepWiki of your public {repo['name']} repo, already generated at https://deepwiki.com/{account.github_org}/{repo['name']}")
        offers.append(f"a Devin Review on one public PR of your choosing in the {account.github_org} GitHub org")
    for s in signals:
        phrase = OFFER_BY_CLASS.get(s.cls)
        if phrase:
            offers.append(f"a scoped estimate for {phrase}, built from what you have described publicly")
            break
    if not any(o.startswith("a scoped estimate") for o in offers):
        offers.append(f"a scoped estimate for {_GENERIC_OFFER}, built with Cognition's estimator method")
    return offers[:3]


def _fact_lines(facts: list[Fact]) -> tuple[str, list[str]]:
    usable, unavailable = [], []
    for f in facts:
        h = hedge_for(f.confidence)
        if h == "__DO_NOT_USE__":
            unavailable.append(f"{f.id} {f.field} (confidence {f.confidence:.2f})")
            continue
        val = f.value if isinstance(f.value, str) else json.dumps(f.value, default=str)
        val = val if len(val) <= 400 else val[:400] + "..."
        hedge = f'hedge: "{h.strip()}"' if h else "state plainly"
        usable.append(f"- id={f.id} field={f.field} confidence={f.confidence:.2f} ({hedge}) as_of={f.as_of or 'n/a'}: "
                      + wrap_data("fact_value", val, 400))
    txt = "\n".join(usable) if usable else "(no usable facts)"
    if unavailable:
        txt += ("\n\nUNAVAILABLE (confidence below 0.60: never use these, never allude to their topic, treat them as unknown): "
                + "; ".join(unavailable))
    return txt, [f.id for f in facts if hedge_for(f.confidence) != "__DO_NOT_USE__"]


def _signal_lines(signals: list[Signal], lead: Signal | None) -> str:
    if not signals:
        return "(no verified signals)"
    out = []
    for s in signals:
        tag = "LEAD SIGNAL (open on this; cite it)" if lead is not None and s.id == lead.id else "supporting"
        out.append(f"- id={s.id} [{tag}] class={s.cls} strength={s.strength} confidence={s.confidence:.2f} "
                   f"published={s.published_at or 'n/a'} url={s.url} use_case={s.devin_use_case or 'n/a'} "
                   f"proof_slug={s.proof_point or 'n/a'}\n  claim: {wrap_data('signal_claim', s.claim, 300)}\n  "
                   f"quote: {wrap_data('signal_quote', s.quote, 500)}")
    return "\n".join(out)


def _contact_block(contact: Contact) -> str:
    return wrap_data("contact", json.dumps({
        "name": contact.name, "first_name": _first(contact.name), "title": contact.title, "seniority": contact.seniority,
        "buying_role": contact.buying_role, "department": contact.department, "sub_department": contact.sub_department,
        "start_date": contact.start_date, "location": contact.location, "posting_themes": contact.posting_themes,
        "last_post_at": contact.last_post_at, "engagement_summary": contact.engagement_summary,
        "reader_level": reader_level(contact)}, default=str))


# ---------- routes ----------

def _kind_of_path(w: WarmPath) -> str:
    """What one stored warm path says about who knows whom. Only paths through a real person the rep or a Cognition
    colleague knows count; everything else is context, not a route."""
    if w.type == "first_degree":
        return "warm_direct" if w.reciprocity else "warm_via"       # reciprocity=True: the connection IS the target
    if w.type in ("connection_alumni", "second_degree"):
        return "warm_via"
    if w.type == "mutual_connection":
        return "warm_via" if (w.connector is not None and w.connector.in_rep_network) else "cold"
    if w.type == "alumni_bridge":
        return "colleague_via"
    return "cold"  # colleague_bridge, vendor_cluster, shared_community, direct_engagement, prior_exposure, profile_similarity, ...


def route_for_contact(contact: Contact, warm_paths: list[WarmPath]) -> tuple[str, WarmPath | None]:
    """(route_kind, the path) from this contact's own warm paths, best score first. Account-wide paths
    (target_contact_id None) never make a contact warm: a stranger is never named as a connector."""
    mine = sorted((w for w in warm_paths if w.target_contact_id == contact.id), key=lambda w: w.score, reverse=True)
    for w in mine:
        k = _kind_of_path(w)
        if k != "cold":
            return k, w
    return "cold", None


def route_kind_from_route(route: dict[str, Any] | None) -> str:
    """ara.breakin.plan route dict -> route_kind (type, _direct, through_rep are what plan.py computes)."""
    if not route or route.get("type") != "warm":
        return "cold"
    if route.get("_direct"):
        return "warm_direct"
    if route.get("through_rep"):
        return "colleague_via"
    return "warm_via"


def _connector_name(w: WarmPath | None) -> str | None:
    if w is None:
        return None
    if w.connector is not None and w.connector.name:
        return w.connector.name
    if w.via_name:
        return w.via_name
    return re.sub(r"\s*\(.*$", "", w.via or "").strip() or None


def _route_block(kind: str, w: WarmPath | None, contact: Contact, account: Account, rep_name: str | None) -> str:
    first, acct = _first(contact.name), account.name or account.domain
    who = rep_name or "the sender"
    if kind == "cold":
        return (f"ROUTE: cold. Nobody at Cognition knows {first}. Write as a peer who read their team's public work: open on the "
                "dated evidence in the lead signal, make one observation about what it means for their team, and ask one small "
                "question they can answer in a sentence. No intro framing, no name-dropping, no 'decision maker', no 'reaching "
                "out'. The linkedin_note must work as a connection request: one specific line about their work, no ask, no product.")
    if kind == "warm_direct":
        return (f"ROUTE: warm_direct. {who} is already connected to {first} on LinkedIn; the data says nothing more. Write "
                "directly as a peer, no intro language; you may mention being connected once, nothing about how or when.")
    connector = _connector_name(w) or "the connector"
    rel = wrap_data("relationship", (w.route if w else "") or "", 400)
    if kind == "colleague_via":
        return (f"ROUTE: colleague_via. {connector} is {who}'s colleague at Cognition and used to work at {acct}; that is the whole "
                f"relationship the data states: {rel}. Name {connector} plainly in the first two sentences as a colleague who was at "
                f"{acct}; never claim {connector} said, suggested, mentioned or asked anything. In `blurb` write two lines (<= 40 "
                f"words, first person as {who}) that {connector} can forward to {first}, naming the offer.")
    return (f"ROUTE: warm_via. {who} is connected to {connector} on LinkedIn; that is the whole relationship the data states: {rel}. "
            f"Name {connector} plainly in the first two sentences, stating only that connection and where {connector} works; never "
            f"claim {connector} said, suggested, mentioned or asked anything. In `blurb` write two lines (<= 40 words, first person "
            f"as {who}) that {connector} can forward to {first}, naming the offer.")


def _warm_path_block(wp: WarmPath | None) -> str:
    if wp is None:
        return "(no warm path: the route is cold)"
    return wrap_data("warm_path", json.dumps({"id": wp.id, "type": wp.type, "via": wp.via, "via_url": wp.via_url,
                                              "connector": wp.connector.name if wp.connector else None, "route": wp.route,
                                              "score": wp.score}, default=str))


def _rule_objects(rep_id: str | None, persona: str | None = None, fmt: str | None = None, account: str | None = None) -> list[Any]:
    """Active, enabled Rule objects in scope: their text goes in the prompt, their `check` runs in run_checks."""
    if not rep_id:
        return []
    try:
        from ara.feedback.rules import active_rule_objects  # type: ignore
        return active_rule_objects(rep_id, persona, fmt, account)[:12]
    except Exception:  # noqa: BLE001
        return []


def _rep_rules(rep_id: str | None, persona: str | None = None, fmt: str | None = None) -> list[str]:
    return [r.text for r in _rule_objects(rep_id, persona, fmt)]


def _exemplars(rep_id: str | None, persona: str, fmt: str | None = None, signal_cls: str | None = None) -> list[str]:
    """The rep's own accepted messages, best match first: channel > signal class > persona > outcome > recency."""
    if not rep_id:
        return []
    try:
        from ara.feedback.retrieval import accepted_examples  # type: ignore
        ex = accepted_examples(rep_id, persona, k=3, format=fmt, signal_cls=signal_cls)
        return [getattr(e, "body", None) or (e.get("body") if isinstance(e, dict) else None) or str(e) for e in ex][:3]
    except Exception:  # noqa: BLE001
        return []


def _team_examples(rep_id: str | None, persona: str | None, fmt: str | None, signal_cls: str | None) -> list[str]:
    """Redacted messages from other reps that converted (the cross-rep corpus): shape only, never facts."""
    try:
        from ara.feedback.corpus import team_examples  # type: ignore
        rows = team_examples(signal_cls, persona, fmt, k=2, exclude_rep=rep_id)
        return [f"[{r.outcome}; {r.format}; opened on {r.signal_cls or 'n/a'}; to {r.persona or 'n/a'}]\n{r.body_redacted}" for r in rows]
    except Exception:  # noqa: BLE001
        return []


def _proofs_for_draft(kb: KB, contact: Contact, account: Account, signals: list[Signal], objection: str | None) -> list[ProofPoint]:
    out: list[ProofPoint] = []
    industry = (account.industries[0] if account.industries else None)
    for s in signals:
        if s.proof_point and s.proof_point in kb.proof_points:
            out.append(kb.proof_points[s.proof_point])
        elif s.devin_use_case:
            p = proof_for(s.devin_use_case, industry, None, kb)
            if p:
                out.append(p)
    p = proof_for(f"{contact.title or ''} {' '.join(contact.posting_themes)}", industry, objection, kb)
    if p:
        out.append(p)
    if industry and len(out) < 2:
        p2 = proof_for(None, industry, None, kb)
        if p2:
            out.append(p2)
    seen, uniq = set(), []
    for p in out:
        if p.slug not in seen:
            seen.add(p.slug)
            uniq.append(p)
    return uniq[:3]


def _system_prompt(kb: KB) -> str:
    """KB-level, identical across drafts for one run so Anthropic prompt caching applies."""
    return "\n\n".join([
        "You draft outbound messages for a Cognition (Devin) sales rep. Evidence first, messaging last. You never invent "
        "a trigger, a number, a customer, a relationship or a link. Everything about the prospect comes from the facts, "
        "signals, warm path and call context you are given, each with an id; every claim you make must cite one of those "
        "ids or a KB proof slug.",
        "STRUCTURE (always, in this order, as flowing prose not a list): (1) an observation specific to this company and "
        "person, built on the LEAD SIGNAL (name the program, the post, the role or the date from its quote), (2) its "
        "implication for the reader (manager: the painful job; executive: the business consequence), (3) one sentence of "
        "credibility with one named proof point from the KB, (4) one small question they can answer in a sentence "
        "(never a meeting request on a first touch), (5) the offer, which must be exactly one of the candidate offers "
        "given, expressed as one natural sentence in the body.",
        "GREETING AND SIGN-OFF: email, email_followup and linkedin_message open with exactly 'Hi <first name>,' on its own "
        "line (capital H, a comma, nothing else on the line). A linkedin_note may skip the greeting. Sign off with a "
        "short line. The internal_forward has no greeting to the champion and no sign-off at all: it is the champion's "
        "own note to their boss, written in the champion's first person, naming the offer and why it matters.",
        "OPENER: the first sentence after the greeting is the observation itself. Never open with 'Quick one', 'Quick "
        "question', 'Hope you are well', 'I noticed', 'I came across', 'I'm reaching out', 'My name is', or who follows "
        "whom. Never mention vendors, followers, hashtags or profile similarity as the reason for writing.",
        "ROUTE: follow the ROUTE block in the user message exactly. Cold: peer observation, one small question, no intro "
        "language. Warm: name the connector plainly with only the relationship the data states; never put words in the "
        "connector's mouth.",
        "ONE ASK ACROSS CHANNELS: when a SHARED ASK is given, the question in this message is that question, shortened or "
        "reworded lightly to fit the format, never a different request.",
        "HARD RULES: no em dashes, en dashes or '--'; no banned words; no links except the offer URL; no competitor "
        "names; no pricing; no 'reports to'; never state a hedged fact plainly; numbers only from the KB proof points, "
        "facts or signals you were given; no placeholders or brackets; write the finished message. Avoid the word "
        "'platform' even when quoting a title; paraphrase instead. Devin Desktop, not Windsurf.",
        "FORMATS: email <= 90 words, 3-4 sentences, subject 1-4 neutral lowercase words (<= 50 chars); email_followup "
        "<= 60 words, references the first email in half a sentence and repeats the same ask; linkedin_note <= 300 "
        "characters, no pitch and no ask, a specific line about something they posted, built or run (from the lead "
        "signal), no product names, no links, written so it works as a connection request; linkedin_message <= 500 "
        "characters, the same observation and the same ask as the email, offer in one clause; internal_forward <= 80 "
        "words, ghostwritten for the champion to forward upward, first person as the champion, names the offer and why "
        "it matters to the business, no greeting to the champion, no sign-off.",
        "POSITIONING (data):\n" + wrap_data("kb_positioning", kb.positioning, 9000),
        "FRAMING (data):\n" + wrap_data("kb_framing", kb.framing, 6000),
        "BANNED CLAIMS: " + "; ".join(kb.banned_claims),
        "BANNED WORDS AND PHRASES: " + ", ".join(kb.banned_words),
        "OUTPUT: JSON matching the schema. claims = every assertion about the prospect or a result, each with the id "
        "that supports it (fact id, signal id, utterance id, or kb:<slug>). offer = one candidate offer verbatim. ask = "
        "the one question in the body, verbatim (empty for linkedin_note and internal_forward). blurb = only for a "
        "warm_via or colleague_via email, else empty.",
    ])


def _user_prompt(*, fmt: str, variant: str, account: Account, contact: Contact, signals: list[Signal], lead: Signal | None,
                 warm_path: WarmPath | None, route_kind: str, facts: list[Fact], proofs: list[ProofPoint], offers: list[str],
                 rules: list[str], exemplars: list[str], touches: list[Touch], conversation_ctx: dict | None,
                 note: str | None, fix: list[str] | None, rep_profile: Any = None,
                 team_examples: list[str] | None = None, shared_ask: str | None = None) -> str:
    fact_txt, _ = _fact_lines(facts)
    lim = LIMITS[fmt]
    rep_name = getattr(rep_profile, "name", None) if rep_profile is not None else None
    parts = [
        f"FORMAT: {fmt}  VARIANT: {variant}  LIMITS: {json.dumps(lim)}",
        f"ACCOUNT: {wrap_data('account', json.dumps({'domain': account.domain, 'name': account.name, 'industries': account.industries, 'hq': account.hq, 'employee_range': account.employee_range, 'github_org': account.github_org, 'description': (account.description or '')[:600]}, default=str))}",
        "CONTACT: " + _contact_block(contact),
        _route_block(route_kind, warm_path, contact, account, rep_name),
        "FACTS (cite by id; hedge where told; never use UNAVAILABLE):\n" + fact_txt,
        "SIGNALS (cite by id; quotes are verbatim from the cited page):\n" + _signal_lines(signals, lead),
        "WARM PATH: " + _warm_path_block(warm_path),
        "PROOF POINTS you may name (cite as kb:<slug>; use at most one in the body):\n" +
        "\n".join(f"- kb:{p.slug}: {p.one_line()}" for p in proofs),
        "CANDIDATE OFFERS (pick exactly one, copy it into `offer` verbatim; in the body express it as one natural sentence "
        "of your own, making it specific to the lead signal where you can, never pasting the candidate text):\n" +
        "\n".join(f"- {o}" for o in offers),
    ]
    if shared_ask:
        parts.append("SHARED ASK (the email already asked this; ask the same thing here, shortened to fit): " + wrap_data("shared_ask", shared_ask, 300))
    signups = [t for t in touches if t.kind in ("product_signups", "signup", "product_signup") and t.contact_id is None]
    if signups:
        parts.append("ACCOUNT-LEVEL PRODUCT SIGNUPS (lead with this as the observation): " +
                     wrap_data("touch", json.dumps([t.model_dump() for t in signups], default=str), 2000))
    other = [t for t in touches if t not in signups]
    if other:
        parts.append("OTHER TOUCHES (context only): " + wrap_data("touches", json.dumps([t.model_dump() for t in other], default=str), 2000))
    if variant == "signal_led":
        parts.append("VARIANT INSTRUCTION: open on the lead signal (its quote may be paraphrased or quoted in a few words); the second signal, if any, is the timing.")
    elif variant == "warm_path_led":
        parts.append("VARIANT INSTRUCTION: open on the connector named in the ROUTE block (only the relationship the data states), then the lead signal observation.")
    elif variant == "use_case_led":
        parts.append("VARIANT INSTRUCTION: open on the job this persona owns and the matching proof point; the lead signal as supporting colour.")
    elif variant == "call_led" and conversation_ctx is not None:
        parts.append("CALL CONTEXT (cite utterance ids; open by referencing what the prospect said, quoting a few of their words; "
                     "if an objection is present, answer it with the matching proof point):\n" +
                     wrap_data("conversation", json.dumps(conversation_ctx, default=str), 20000))
    if rep_profile is not None:
        parts.append(f"REP STYLE (the sender is {rep_profile.name or rep_profile.rep_id}; write close to this so the voice pass "
                     "has little to change; the greeting form is always 'Hi <first name>,' whatever the card says; "
                     "sign-off forms are literal, <name> = the sender's name):\n" + rep_profile.style_card.prompt_block())
    if rules:
        parts.append("REP RULES (learned from this rep's edits; follow them):\n" + "\n".join(f"- {r}" for r in rules))
    if exemplars:
        parts.append("ACCEPTED EXAMPLES from this rep (shape and register only; never copy facts):\n" +
                     "\n\n".join(wrap_data(f"exemplar_{i + 1}", e, 1500) for i, e in enumerate(exemplars)))
    if team_examples:
        parts.append("WHAT CONVERTED (team, shape only; names and companies are redacted; learn the structure and the ask, "
                     "never copy a fact, a number or a phrase):\n" +
                     "\n\n".join(wrap_data(f"converted_{i + 1}", e, 1500) for i, e in enumerate(team_examples)))
    if note:
        parts.append("ONE-TIME INSTRUCTION FROM THE REP FOR THIS REGENERATION: " + wrap_data("rep_note", note, 1000))
    if fix:
        parts.append("YOUR PREVIOUS ATTEMPT FAILED THESE CODE CHECKS; fix them and keep everything else:\n" + "\n".join(f"- {f}" for f in fix))
    parts.append("Write the message now.")
    return "\n\n".join(parts)


def sanitize(text: str) -> str:
    """Replace every dash form (en, em, figure, bar, two-em, three-em, '--') with a comma, dropping it instead where a
    comma would double up or dangle (before punctuation, after a comma, at a line end), so the result never contains
    ', ,' or ' ,'."""
    t = text or ""
    t = re.sub(r"[ \t]*(?:" + _DASH_RE + r")[ \t]*(?=[,.;:!?)]|$)", "", t, flags=re.MULTILINE)   # before punctuation / line end
    t = re.sub(r"(?<=[,;:(])[ \t]*(?:" + _DASH_RE + r")[ \t]*", " ", t)                          # right after punctuation
    t = re.sub(r"[ \t]*(?:" + _DASH_RE + r")[ \t]*", ", ", t)                                      # the rest
    t = re.sub(r",[ \t]*(?:,[ \t]*)+", ", ", t)                                                     # ", ," -> ", "
    t = re.sub(r"[ \t]+,", ",", t)                                                                  # " ," -> ","
    t = re.sub(r",(?=[.;:!?)])", "", t)                                                             # ",." -> "."
    t = re.sub(r"[ \t]{2,}", " ", t)
    return t.strip()


_sanitize = sanitize  # back-compat for callers and tests that used the private name


def _objection_from_ctx(ctx: dict | None) -> str | None:
    if not ctx:
        return None
    for key in ("objections", "objection", "concerns"):
        v = ctx.get(key) or (ctx.get("extracted") or {}).get(key)
        if v:
            return " ".join(str(x.get("text", x) if isinstance(x, dict) else x) for x in (v if isinstance(v, list) else [v]))
    return None


def _utterance_ids(ctx: dict | None) -> list[str]:
    if not ctx:
        return []
    utts = ctx.get("utterances") or []
    return [str(u.get("id")) for u in utts if isinstance(u, dict) and u.get("id")]


def _question_in(text: str) -> str | None:
    qs = re.findall(r"([^.!?\n]*\?)", text or "")
    return qs[-1].strip() if qs else None


# ---------- public API ----------

def draft_for_contact(account: Account, contact: Contact, signals: list[Signal], warm_paths: list[WarmPath],
                      facts: list[Fact], kb: KB | None = None, rep_profile: Any = None,
                      conversation_ctx: dict | None = None, touches: list[Touch] | None = None,
                      formats: list[str] | None = None, run_id: str | None = None, rep_id: str | None = None,
                      check: bool = True, note: str | None = None, variants: list[str] | None = None,
                      llm_checks: bool = True, apply_voice: bool = True, route_kind: str | None = None,
                      include_rejected: bool = False) -> list[Draft]:
    """Email x variants (signal_led, warm_path_led when the route is warm, use_case_led, call_led when conversation_ctx),
    email_followup, linkedin_note, linkedin_message, internal_forward. Each draft is checked; with run_id every draft is
    persisted, failed ones with status "rejected". Returns only the drafts that cleared every check (all drafts when
    check=False or include_rejected=True). route_kind overrides the route read from this contact's warm paths
    (cold | warm_direct | warm_via | colleague_via)."""
    kb = kb or load_kb()
    rep_id = rep_id or (rep_profile.rep_id if rep_profile is not None else "unassigned")
    formats = formats or DEFAULT_FORMATS
    touches = touches or []
    if any(s.deal_weight == 1.0 and s.deal_evidence is None for s in signals):
        attach_deal_evidence(signals, account.industries[0] if account.industries else None)
    signals = [s for s in signals if s.quote_verified and clears_floor(s)]   # the floor: never force a weak signal
    pair = pick_pair(signals, contact) if signals else []
    lead = pair[0] if pair else None
    if route_kind is not None and route_kind not in ROUTE_KINDS:
        raise ValueError(f"route_kind must be one of {ROUTE_KINDS}, got {route_kind!r}")
    derived_kind, own_wp = route_for_contact(contact, warm_paths)
    if route_kind is None:
        route_kind = derived_kind
    elif route_kind == "cold":
        own_wp = None
    top_wp = own_wp if route_kind != "cold" else None
    objection = _objection_from_ctx(conversation_ctx)
    proofs = _proofs_for_draft(kb, contact, account, pair or signals[:2], objection)
    offers = candidate_offers(account, pair or signals, facts)
    lead_signal_cls = lead.cls if lead is not None else (signals[0].cls if signals else None)
    allowed = {account.name or "", account.domain.split(".")[0], contact.name, _first(contact.name)}
    connector = _connector_name(top_wp)
    if top_wp:
        allowed.add(top_wp.via)
        if connector:
            allowed.update({connector, connector.split()[0]})
    allowed = {a for a in allowed if a}
    rep_name = getattr(rep_profile, "name", None) if rep_profile is not None else None

    if variants is None:
        email_variants = list(EMAIL_VARIANTS)
        if conversation_ctx is not None:
            email_variants.append("call_led")
        if top_wp is None:
            email_variants.remove("warm_path_led")
        if not signals:
            email_variants.remove("signal_led")
    else:
        email_variants = list(variants)
    default_variant = "call_led" if conversation_ctx is not None else ("signal_led" if signals else (
        "warm_path_led" if top_wp else "use_case_led"))

    # the anchor email (default variant) goes first so its ask can be shared with the LinkedIn message and follow-up
    jobs: list[tuple[str, str]] = []
    for fmt in formats:
        if fmt == "email":
            jobs += [("email", v) for v in email_variants]
        else:
            jobs.append((fmt, default_variant))
    jobs.sort(key=lambda j: 0 if j == ("email", default_variant) else 1)

    drafts: list[Draft] = []
    shared_ask: str | None = None
    for fmt, variant in jobs:
        use_signals = pair if variant == "signal_led" else (pair or signals[:2])
        rule_objs = _rule_objects(rep_id, contact.buying_role, fmt, account.domain)
        d = _one_draft(fmt=fmt, variant=variant, account=account, contact=contact, signals=use_signals, all_signals=signals,
                       lead=lead, warm_path=top_wp, route_kind=route_kind, connector=connector, facts=facts, kb=kb, proofs=proofs,
                       offers=offers, rules=[r.text for r in rule_objs],
                       exemplars=_exemplars(rep_id, contact.buying_role, fmt, lead_signal_cls), touches=touches,
                       conversation_ctx=conversation_ctx if variant == "call_led" else None, rep_id=rep_id, rep_profile=rep_profile,
                       rep_name=rep_name, note=note, check=check, allowed=allowed, llm_checks=llm_checks, apply_voice=apply_voice,
                       shared_ask=shared_ask if fmt in ("linkedin_message", "email_followup") else None,
                       rule_objs=rule_objs, lead_signal_cls=lead_signal_cls,
                       team_examples=_team_examples(rep_id, contact.buying_role, fmt, lead_signal_cls))
        if d is None:
            continue
        drafts.append(d)
        if fmt == "email" and variant == default_variant and shared_ask is None and (_cleared(d) or not check):
            shared_ask = d.ask or _question_in(d.body)
    passing = [d for d in drafts if _cleared(d) or not check]
    rejected = [d for d in drafts if not (_cleared(d) or not check)]
    for d in rejected:
        d.status = "rejected"
        failed = [k for k, v in d.checks.items() if isinstance(v, dict) and v.get("passed") is False]
        log.warning("no draft cleared the checks for %s: %s/%s failed %s", contact.name, d.format, d.variant, ", ".join(failed))
    if run_id and drafts:
        get_store().put_drafts(run_id, drafts)
        log.info("persisted %d drafts for %s/%s under run %s (%d passed, %d rejected)", len(drafts), account.domain, contact.id,
                 run_id, len(passing), len(rejected))
    if not passing and drafts:
        log.warning("no draft cleared the checks for %s (%s)", contact.name, account.domain)
    return drafts if include_rejected else passing


# voice distance never gates (see run_checks): a draft in neutral voice still sends; KEEP_KEYS are stamps, not checks
_ADVISORY_CHECKS = ("claims", "voice_distance", "route_kind", "lead_signal_id", *KEEP_KEYS)


def _cleared(d: Draft) -> bool:
    """Every gating check that actually ran passed. A check recorded as skipped (the LLM judge when llm_checks=False
    or offline) does not block; voice distance is advisory; any other failed check rejects the draft."""
    if d.passed_all_checks:
        return True
    return all(bool(v.get("passed")) or bool(v.get("skipped")) for k, v in d.checks.items()
               if k not in _ADVISORY_CHECKS and isinstance(v, dict))


def _stamp(draft: Draft, lead: Signal | None, route_kind: str) -> None:
    """Record the code-made choices on the draft as always-passing entries, so the console lists them with the checks
    and the pass/fail roll-up is unaffected."""
    draft.checks["lead_signal_cls"] = {"passed": True, "detail": lead.cls if lead else "none", "value": lead.cls if lead else None}
    draft.checks["lead_signal_id"] = {"passed": True, "detail": lead.id if lead else "none", "value": lead.id if lead else None}
    draft.checks["route_kind"] = {"passed": True, "detail": route_kind, "value": route_kind}


def _one_draft(*, fmt: str, variant: str, account: Account, contact: Contact, signals: list[Signal],
               all_signals: list[Signal], lead: Signal | None, warm_path: WarmPath | None, route_kind: str,
               connector: str | None, facts: list[Fact], kb: KB, proofs: list[ProofPoint], offers: list[str],
               rules: list[str], exemplars: list[str], touches: list[Touch], conversation_ctx: dict | None, rep_id: str,
               rep_profile: Any, rep_name: str | None, note: str | None, check: bool, allowed: set[str], llm_checks: bool,
               attempt_tag: str = "", apply_voice: bool = True, shared_ask: str | None = None,
               rule_objs: list[Any] | None = None, lead_signal_cls: str | None = None,
               team_examples: list[str] | None = None) -> Draft | None:
    fix: list[str] | None = None
    draft: Draft | None = None
    utt_ids = _utterance_ids(conversation_ctx)
    extra_numbers = " ".join(offers) + " " + (json.dumps(conversation_ctx, default=str) if conversation_ctx else "")
    is_followup = fmt in ("email_followup", "internal_forward")
    support_ids = {warm_path.id} if warm_path else set()
    check_kw = dict(signals=all_signals, allowed_names=allowed, is_followup=is_followup, utterance_ids=utt_ids,
                    extra_number_text=extra_numbers, extra_support_ids=support_ids, rep_rules=rule_objs,
                    contact_first_name=_first(contact.name), rep_first_name=_first(rep_name) if rep_name else None,
                    route_kind=route_kind, connector_name=connector if route_kind in ("warm_via", "colleague_via") else None,
                    lead_signal_id=lead.id if lead else None, shared_ask=shared_ask)
    for attempt in range(MAX_GENERATIONS):
        user = _user_prompt(fmt=fmt, variant=variant, account=account, contact=contact, signals=signals, lead=lead,
                            warm_path=warm_path, route_kind=route_kind, facts=facts, proofs=proofs, offers=offers, rules=rules,
                            exemplars=exemplars, touches=touches, conversation_ctx=conversation_ctx, note=note, fix=fix,
                            rep_profile=rep_profile, team_examples=team_examples, shared_ask=shared_ask)
        try:
            out = get_llm().structured(_DraftOut, user=user, system=_system_prompt(kb), model=settings.model_reason,
                                       effort="high", max_tokens=6000)
        except Exception as e:  # noqa: BLE001
            log.warning("draft %s/%s failed: %s", fmt, variant, e)
            return None
        if out is None:
            log.warning("draft %s/%s refused", fmt, variant)
            return None
        body = sanitize(out.body)
        subject = sanitize(out.subject) if fmt == "email" else None
        offer = out.offer.strip() if out.offer and out.offer.strip() in offers else (offers[0] if offers else None)
        wp_cited = warm_path is not None and (variant in ("warm_path_led", "call_led") or any(c.support == warm_path.id for c in out.claims))
        did = stable_id(account.domain, contact.id, fmt, variant, kb.version, rep_id, note or "", attempt_tag)
        blurb = sanitize(out.blurb) if route_kind in ("warm_via", "colleague_via") and fmt == "email" else None
        draft = Draft(
            id=did, account_domain=account.domain, contact_id=contact.id, rep_id=rep_id, format=fmt, variant=variant,
            persona=contact.buying_role, subject=subject, body=body, body_pre_voice=body,
            fact_ids=[f for f in out.fact_ids_used if any(f == x.id for x in facts)],
            signal_ids=[s for s in out.signal_ids_used if any(s == x.id for x in all_signals)],
            warm_path_id=warm_path.id if wp_cited else None,
            utterance_ids=[u for u in out.utterance_ids_used if u in utt_ids] if utt_ids else [],
            offer=offer, ask=sanitize(out.ask) or _question_in(body), route_kind=route_kind, blurb=blurb or None,
            positioning_version=kb.version,
            voice_profile_id=getattr(rep_profile, "voice_profile_id", None),
            checks={"claims": {"passed": True, "detail": f"{len(out.claims)} claims", "items": [c.model_dump() for c in out.claims]},
                    "lead_signal_cls": lead_signal_cls},
            created_at=now_iso(),
        )
        draft.checks["kb_proof_hashes"] = proof_hashes_for(draft, kb)
        if lead is not None and lead.id not in draft.signal_ids and any(c.support == lead.id for c in out.claims):
            draft.signal_ids.append(lead.id)
        if not check:
            _stamp(draft, lead, route_kind)
            return draft
        # pre-voice checks: no rep profile yet (the body is neutral by design), no LLM judge yet
        run_checks(draft, facts, kb, rep_profile=None, llm_checks=False, **check_kw)
        det_failed = _det_failures(draft)
        if det_failed:
            if attempt < MAX_GENERATIONS - 1:
                fix = det_failed
                log.info("retrying %s/%s after failed checks: %s", fmt, variant, "; ".join(det_failed)[:300])
                continue
            _stamp(draft, lead, route_kind)
            return draft
        if apply_voice and rep_profile is not None and fmt != "internal_forward":
            _voice_pass(draft, rep_profile, fmt, facts, kb, check_kw)
        run_checks(draft, facts, kb, rep_profile=rep_profile, llm_checks=llm_checks, **check_kw)
        _stamp(draft, lead, route_kind)
        judge = draft.checks.get("genericity_judge") or {}
        if isinstance(judge, dict) and judge.get("passed") is False and not judge.get("skipped") and attempt < MAX_GENERATIONS - 1:
            fix = [f"genericity_judge: {judge.get('detail')} (name the program, the post, the role or the date from the lead signal)"]
            log.info("retrying %s/%s after the genericity judge: %s", fmt, variant, judge.get("detail"))
            continue
        return draft
    assert draft is not None
    return draft


_NOT_GATES = ("claims", "genericity_judge", "voice_distance", "route_kind", "lead_signal_id", *KEEP_KEYS)


def _det_failures(d: Draft) -> list[str]:
    """Failed gating checks (advisory rep rules and the LLM judge never count)."""
    return [f"{k}: {v.get('detail')}" + (f" (rule: {v['rule']})" if v.get("rule") else "") for k, v in d.checks.items()
            if k not in _NOT_GATES and isinstance(v, dict) and not v.get("passed") and not v.get("advisory") and not v.get("skipped")]


def _voice_pass(draft: Draft, rep_profile: Any, fmt: str, facts: list[Fact], kb: KB, check_kw: dict[str, Any]) -> None:
    """Rewrite the neutral body in the rep's voice. The voice pass may never turn a passing draft into a failing one:
    if the voiced body fails a deterministic check, retry once with the failures, then keep the neutral body."""
    from ara.drafting.voice.rewrite import adapter_model_for, last_model_used, rewrite_in_voice
    from ara.drafting.voice.style_card import load_exemplars
    claims = [c["text"] for c in (draft.checks.get("claims") or {}).get("items", [])]
    preserve = claims + ([draft.offer] if draft.offer else []) + ([draft.ask] if draft.ask else [])
    # rep-only exemplars: their own accepted messages on this channel first, then the sent-mail corpus (never the team corpus)
    exemplars = _exemplars(rep_profile.rep_id, draft.persona or "", fmt, (draft.checks or {}).get("lead_signal_cls"))
    if len(exemplars) < 3:
        exemplars += [e for e in load_exemplars(rep_profile.rep_id, k=3) if e not in exemplars][: 3 - len(exemplars)]
    neutral = draft.body
    extra: list[str] | None = [f"Keep the greeting exactly 'Hi {check_kw.get('contact_first_name') or '<first name>'},' and do not open "
                               "with 'Quick one' or any stock phrase; the first sentence stays the observation."]
    for attempt in range(2):
        body, changed = rewrite_in_voice(neutral, rep_profile, exemplars, preserve, fmt=fmt, extra_instructions=extra)
        if changed:
            draft.checks["voice_rewrite"] = {"passed": True, "detail": "kept neutral body: " + "; ".join(changed)[:200], "applied": False}
            return
        trial = draft.model_copy(deep=True)
        trial.body = body
        run_checks(trial, facts, kb, rep_profile=None, llm_checks=False, **check_kw)
        failed = _det_failures(trial)
        if not failed:
            draft.body = body
            used = last_model_used()
            draft.checks["voice_rewrite"] = {"passed": True, "detail": f"applied (attempt {attempt + 1}) via {used.get('stage') or '?'}:{used.get('model') or '?'}",
                                             "applied": True, "model": used.get("model"), "stage": used.get("stage")}
            if used.get("stage") == "adapter":
                _, ver = adapter_model_for(rep_profile.rep_id)
                draft.adapter_version = f"v{ver}" if ver is not None else None
            return
        extra = (extra or []) + ["Your previous rewrite broke these code checks; fix them: " + "; ".join(failed)]
        log.info("voiced %s failed checks, %s: %s", fmt, "retrying" if attempt == 0 else "keeping neutral", "; ".join(failed)[:200])
    draft.checks["voice_rewrite"] = {"passed": True, "detail": "kept neutral body: voiced text failed " + "; ".join(extra or [])[-200:], "applied": False}


def _run_id_for_draft(draft_id: str) -> str | None:
    store = get_store()
    try:
        with sqlite3.connect(store.path) as c:
            r = c.execute("SELECT run_id FROM drafts WHERE id=?", (draft_id,)).fetchone()
        return r[0] if r else None
    except sqlite3.Error:
        return None


def regenerate(draft_id: str, note: str, rep_profile: Any = None, llm_checks: bool = True) -> Draft:
    """Re-draft one stored draft with the rep's note as a one-time instruction; records Feedback(kind=regenerate)."""
    store = get_store()
    old = store.get_draft(draft_id)
    if old is None:
        raise KeyError(f"draft {draft_id} not found")
    run_id = _run_id_for_draft(draft_id)
    if run_id is None:
        raise KeyError(f"draft {draft_id} has no run_id in the store (Draft.run_id is not a schema field)")
    account = store.get_account(old.account_domain) or Account(domain=old.account_domain)
    contacts = {c.id: c for c in store.contacts(run_id)}
    contact = contacts.get(old.contact_id)
    if contact is None:
        raise KeyError(f"contact {old.contact_id} not found in run {run_id}")
    signals = store.signals(run_id)
    warm_paths = store.warm_paths(run_id)
    facts = store.facts(run_id, old.account_domain) + store.facts(run_id, old.contact_id)
    touches = store.touches(run_id)
    if rep_profile is None and old.rep_id and old.rep_id != "unassigned":
        from ara.drafting.voice.style_card import load_rep
        rep_profile = load_rep(old.rep_id)
    kb = load_kb()
    conversation_ctx = None
    if old.variant == "call_led":
        its = store.interactions(old.account_domain)
        if its:
            conversation_ctx = {"interaction": its[0].model_dump(), "extracted": its[0].extracted,
                                "utterances": [u.model_dump() for u in store.utterances(its[0].id)]}
    new = draft_for_contact(account, contact, signals, warm_paths, facts, kb, rep_profile, conversation_ctx=conversation_ctx,
                            touches=touches, formats=[old.format], rep_id=old.rep_id, note=note, variants=[old.variant],
                            llm_checks=llm_checks, route_kind=old.route_kind, include_rejected=True)
    if not new:
        raise RuntimeError("regeneration produced no draft")
    nd = new[0]
    nd.id = stable_id(old.id, "regen", note, now_iso())
    store.put_drafts(run_id, [nd])
    store.put_feedback(Feedback(id=stable_id(old.id, "regenerate", note, nd.created_at), draft_id=old.id, rep_id=old.rep_id,
                                kind="regenerate", note=note, before=old.body, after=nd.body))
    log.info("regenerated %s -> %s", old.id, nd.id)
    return nd
