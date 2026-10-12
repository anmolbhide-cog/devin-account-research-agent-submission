"""Code-enforced checks on every Draft. Deterministic checks first (free), then voice distance (free), then the
genericity judge (one Haiku structured call, about $0.001). If a deterministic check fails the LLM check is skipped
and recorded as skipped. Each check is a small function returning {passed, detail}.

Inputs: the Draft, the facts and signals it may cite, the positioning KB (banned words, banned claims, proof points,
logo-only customers) and optionally the rep profile for voice distance. The drafter stores its claims list in
draft.checks["claims"]["items"] so citation coverage can be re-derived here without trusting the model.
"""
from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from ara.config import settings
from ara.facts.reconcile import HEDGE, STATE_AS_FACT
from ara.llm import get_llm, wrap_data
from ara.positioning.loader import KB, customer_names
from ara.schemas import Draft, Fact, Signal

log = logging.getLogger(__name__)

__all__ = ["DETERMINISTIC", "FIRST_TOUCH_FORMATS", "LIMITS", "proof_hash", "proof_hashes_for", "run_checks", "sentence_count",
           "word_count"]

LIMITS: dict[str, dict[str, int]] = {
    "email": {"max_words": 90, "min_sentences": 3, "max_sentences": 4, "max_questions": 1},
    "email_followup": {"max_words": 60, "max_questions": 1},
    "linkedin_note": {"max_chars": 300, "max_questions": 0},
    "linkedin_message": {"max_chars": 500, "max_questions": 1},
    "internal_forward": {"max_words": 80, "max_questions": 1},
}
FIRST_TOUCH_FORMATS = {"email", "linkedin_note", "linkedin_message"}
OFFER_REQUIRED_FORMATS = {"email", "email_followup", "linkedin_message"}
SUBJECT_ALLOWED_CAPS = {"Devin", "DeepWiki", "Java", "COBOL", "GitHub", "GitLab", "Jira", "AWS", "SRE", "CI", "PR", "PRs",
                        ".NET", "Angular", "React", "Python", "Spring", "Kubernetes", "Terraform", "Snowflake", "Databricks"}
_MEETING = re.compile(r"\b(15|20|30)[ -]?(min|mins|minutes)\b|\bhop on a call\b|\bjump on a call\b|\bquick call\b|"
                      r"\bbook(ing)?\b|\bcalendar\b|\bcalendly\b|\bmeeting\b|\bschedule (a|some) time\b|\bgrab (some )?time\b|"
                      r"\bget on a call\b|\bchat next week\b|\bset up (a|some) time\b|\bfind (some )?time\b", re.IGNORECASE)
_URL = re.compile(r"https?://[^\s)>\]]+")
# every dash a model uses as punctuation: en, em, figure, horizontal bar, two-em and three-em dashes, plus a spaced or
# unspaced ASCII "--" between words. A single hyphen (sign-off "- Anmol", "on-call", "Java 8-to-17") is fine.
_DASH = re.compile(r"[‒–—―⸺⸻]|(?<=\S)[ \t]?--[ \t]?(?=\S)")
_HEDGE_MARKERS = ("looks like", "it seems", "seems", "appears", "appear to", "likely", "may ", "might ", "probably",
                  "if i read", "as far as i can tell", "from what i can see", "reportedly", "roughly", "around ")
_COMPETITORS = ("cursor", "copilot", "claude code", "factory.ai", "augment", "replit", "codeium", "tabnine")
_NUMBER = re.compile(r"(?<![\w/])(\d[\d,]*(?:\.\d+)?)\s*(x\b|%|percent|percent)|(?<![\w/])(\d[\d,]*(?:\.\d+)?)\s*(hours?|hrs|days?|weeks?|months?|years?|engineers?|repos?|PRs?|services?|lines?|LOC)\b", re.IGNORECASE)


def _norm_url(u: str) -> str:
    return u.rstrip("/.,;:)").lower()


def word_count(s: str) -> int:
    return len([w for w in re.split(r"\s+", (s or "").strip()) if w])


def sentence_count(s: str) -> int:
    body = _URL.sub("URL", s or "")
    parts = [p for p in re.split(r"(?<=[.!?])\s+|\n{2,}", body.strip()) if re.search(r"[A-Za-z]", p)]
    # drop greeting / sign-off lines and two-word fragments ("Quick one.") that are not sentences
    return len([p for p in parts if not re.match(r"^(hi|hey|hello|dear)\b[^.!?]{0,30}$", p.strip(), re.IGNORECASE)
                and not re.match(r"^(-|--|best|thanks|cheers|regards)\b[^.!?]{0,30}$", p.strip(), re.IGNORECASE)
                and len(p.split()) > 2])


# ---------- deterministic checks ----------

def _ok(detail: str = "") -> dict[str, Any]:
    return {"passed": True, "detail": detail}


def _fail(detail: str) -> dict[str, Any]:
    return {"passed": False, "detail": detail}


def c_no_em_dash(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    text = (d.subject or "") + "\n" + d.body
    n = len(_DASH.findall(text))
    return _ok() if n == 0 else _fail(f"{n} em/en dash(es) found")


def c_banned_words(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    kb: KB = ctx["kb"]
    text = ((d.subject or "") + "\n" + d.body).lower()
    hits = []
    for w in kb.banned_words:
        pat = r"(?<![\w-])" + re.escape(w) + r"(?![\w-])"
        if re.search(pat, text):
            hits.append(w)
    if ctx.get("rep_profile") is not None:
        for w in ctx["rep_profile"].style_card.banned_phrases:
            if w and re.search(r"(?<![\w-])" + re.escape(w.lower()) + r"(?![\w-])", text) and w.lower() not in hits:
                hits.append(w.lower() + " (rep)")
    return _ok() if not hits else _fail("banned: " + ", ".join(hits))


def c_length_by_format(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    lim = LIMITS.get(d.format, {})
    problems = []
    wc, sc, cc = word_count(d.body), sentence_count(d.body), len(d.body)
    if "max_words" in lim and wc > lim["max_words"]:
        problems.append(f"{wc} words > {lim['max_words']}")
    if "max_chars" in lim and cc > lim["max_chars"]:
        problems.append(f"{cc} chars > {lim['max_chars']}")
    if "min_sentences" in lim and sc < lim["min_sentences"]:
        problems.append(f"{sc} sentences < {lim['min_sentences']}")
    if "max_sentences" in lim and sc > lim["max_sentences"]:
        problems.append(f"{sc} sentences > {lim['max_sentences']}")
    detail = f"{wc} words, {sc} sentences, {cc} chars"
    return _ok(detail) if not problems else _fail("; ".join(problems) + f" ({detail})")


def c_subject_rules(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    if d.format != "email":
        return _ok("n/a for " + d.format)
    s = (d.subject or "").strip()
    if not s:
        return _fail("missing subject")
    problems = []
    words = s.split()
    if not 1 <= len(words) <= 4:
        problems.append(f"{len(words)} words (need 1-4)")
    if len(s) > 50:
        problems.append(f"{len(s)} chars > 50")
    for w in words:
        core = w.strip(",.:;")
        if core != core.lower() and core not in SUBJECT_ALLOWED_CAPS and not re.search(r"\d", core) \
                and core.lower() not in ctx.get("allowed_lower", set()):
            problems.append(f"not lowercase: {w}")
    if re.search(r"[!]", s) or re.match(r"^(re|fwd?):", s, re.IGNORECASE):
        problems.append("not neutral (exclamation or re:/fwd:)")
    kb: KB = ctx["kb"]
    for w in kb.banned_words:
        if re.search(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", s.lower()):
            problems.append(f"banned word: {w}")
    return _ok(s) if not problems else _fail("; ".join(problems))


def c_one_question_max(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    n = d.body.count("?")
    mx = LIMITS.get(d.format, {}).get("max_questions", 1)
    return _ok(f"{n} question(s)") if n <= mx else _fail(f"{n} questions > {mx}")


def c_no_meeting_ask_first_touch(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    if d.format not in FIRST_TOUCH_FORMATS or ctx.get("is_followup"):
        return _ok("n/a")
    m = _MEETING.search(d.body)
    return _ok() if not m else _fail(f"meeting ask on first touch: '{m.group(0)}'")


def c_citation_coverage(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    facts: dict[str, Fact] = {f.id: f for f in ctx.get("facts") or []}
    signal_ids = {s.id for s in ctx.get("signals") or []} | set(d.signal_ids)
    utterance_ids = set(d.utterance_ids) | set(ctx.get("utterance_ids") or [])
    extra_ids = set(ctx.get("extra_support_ids") or []) | ({d.warm_path_id} if d.warm_path_id else set())
    claims_blk = d.checks.get("claims") if isinstance(d.checks.get("claims"), dict) else None
    items = (claims_blk or {}).get("items") or []
    if not items:
        if _NUMBER.search(d.body):
            return _fail("numbers in body but no claims recorded")
        return _ok("no claims recorded")
    bad = []
    for c in items:
        text, sup = str(c.get("text", "")), str(c.get("support", "") or "")
        if sup in facts:
            f = facts[sup]
            if f.confidence < HEDGE:
                bad.append(f"'{text[:40]}' cites fact {sup} at confidence {f.confidence:.2f} (< {HEDGE})")
            elif f.confidence < STATE_AS_FACT and not any(h in text.lower() for h in _HEDGE_MARKERS):
                bad.append(f"'{text[:40]}' cites fact {sup} at {f.confidence:.2f} without a hedge")
        elif sup in signal_ids or sup in utterance_ids or sup in extra_ids or sup.startswith(("utt", "u_")) or sup.startswith("kb:"):
            continue
        else:
            bad.append(f"'{text[:40]}' has no valid support ('{sup}')")
    return _ok(f"{len(items)} claims covered") if not bad else _fail("; ".join(bad))


_ORG_PATTERN = re.compile(r"\b(?:like|at|for|with|helped|customers?(?: such as| like| including)?|teams? at|"
                          r"engineers at|folks at)\s+((?:[A-Z][\w&'-]*)(?:\s+(?:[A-Z][\w&'-]*|of|and)){0,2})")
_CAP_SEQ = re.compile(r"\b[A-Z][\w&'-]*(?:\s+[A-Z][\w&'-]*){0,3}")


def _evidence_names(ctx: dict[str, Any]) -> set[str]:
    """Capitalized sequences that appear in the evidence given to the drafter (signal claims/quotes, fact values)."""
    text = " ".join(s.claim + " " + s.quote for s in ctx.get("signals") or [])
    text += " " + " ".join(str(f.value) for f in ctx.get("facts") or [] if isinstance(f.value, str))
    text += " " + ctx.get("extra_number_text", "")
    names = set()
    for m in _CAP_SEQ.finditer(text):
        seq = m.group(0)
        names.add(seq.lower())
        for w in seq.split():
            names.add(w.lower())
    return names
_COMMON_CAPS = {"I", "The", "A", "An", "If", "When", "Your", "You", "Devin", "Cognition", "DeepWiki", "Java", "COBOL",
                "GitHub", "GitLab", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Q1", "Q2", "Q3", "Q4",
                "January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                "November", "December", "PR", "PRs", "CI", "SRE", "DevEx", "Cloud", "SVP", "VP", "CTO", "CIO", "AI",
                "Slack", "Jira", "Linear", "AWS", "Azure", "GCP", "Review", "Wiki", "Desktop", "Python", "Spring",
                "Boot", "Angular", "React", "Terraform", "Snowflake", "Databricks", "Kubernetes", "Datadog", "Sentry",
                "PagerDuty", "Teams", "Okta", "Entra", "SAML", "SCIM", "SOC", "ISO", "FedRAMP", "Lambda", "Playwright",
                "Selenium", "SonarQube", "Fortify", "Veracode", "Metabase", "Airflow", "Figma"}


def c_no_customer_outside_kb(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    kb: KB = ctx["kb"]
    allowed = {n.lower() for n in customer_names(kb)} | ctx.get("allowed_lower", set()) | {c.lower() for c in _COMMON_CAPS} \
        | _evidence_names(ctx)
    bad = []
    for m in _ORG_PATTERN.finditer(d.body):
        name = re.sub(r"['\u2019]s\b", "", m.group(1)).strip(" .,")
        toks = [t for t in name.split() if t not in ("of", "and")]
        if not toks or all(t in _COMMON_CAPS for t in toks):
            continue
        if name.lower() in allowed or toks[0].lower() in allowed or all(t.lower() in allowed for t in toks):
            continue
        bad.append(name)
    return _ok() if not bad else _fail("possible customer/org outside KB: " + ", ".join(sorted(set(bad))))


def _kb_number_tokens(kb: KB, facts: list[Fact], signals: list[Signal], extra: str) -> set[str]:
    text = " ".join([p.metric + " " + p.use_case for p in kb.proof_points.values()]) + " " + kb.roi + " " + kb.framing + \
        " " + kb.enterprise + " " + kb.positioning + " " + extra
    for f in facts:
        text += " " + str(f.value)
    for s in signals:
        text += " " + s.quote + " " + s.claim
    return set(re.findall(r"\d[\d,]*(?:\.\d+)?", text.replace("–", "-")))


def c_no_banned_claims(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    kb: KB = ctx["kb"]
    body = d.body
    low = body.lower()
    hits = []
    if re.search(r"\bnasdaq\b", low):
        hits.append("Nasdaq as customer")
    if re.search(r"40,?000 developers", low):
        hits.append("Citi 40,000 developers")
    if re.search(r"\$\s?\d[\d.,]*\s*(per|/|an?)\s*acu", low) or re.search(r"\bacu\b.*\$\d", low):
        hits.append("per-ACU dollar price")
    if re.search(r"1 acu\s*(=|is|equals)\s*15 min|15 minutes (per|of|an) acu", low):
        hits.append("1 ACU = 15 minutes")
    if re.search(r"acqui\w+ windsurf for|windsurf (deal|acquisition) (price|worth|valued)", low):
        hits.append("Windsurf acquisition price")
    if re.search(r"cognition (has|employs|is) (about |around |over |~)?\d[\d,]* (people|employees|engineers)", low):
        hits.append("Cognition headcount")
    if re.search(r"\bwindsurf\b", low) and not re.search(r"(formerly|ex-|previously|renamed|was) windsurf|windsurf,? now", low):
        hits.append("Windsurf as a current product name")
    if re.search(r"\breports? to\b|\breporting to\b|\bdirect report\b", low):
        hits.append("stated reporting line")
    if re.search(r"\$\d+\s*(/|per)\s*(mo|month|seat|user)\b", low):
        hits.append("pricing quoted")
    if d.format in FIRST_TOUCH_FORMATS and not ctx.get("is_followup"):
        for c in _COMPETITORS:
            if re.search(r"(?<![\w-])" + re.escape(c) + r"(?![\w-])", low):
                hits.append(f"competitor named: {c}")
    # unsourced numbers: every metric-looking number must exist in the KB, a fact value or a signal quote
    known = _kb_number_tokens(kb, ctx.get("facts") or [], ctx.get("signals") or [], ctx.get("extra_number_text", ""))
    for m in _NUMBER.finditer(body):
        num = (m.group(1) or m.group(3) or "").replace(",", "")
        if num and num not in known and num.replace(",", "") not in {k.replace(",", "") for k in known}:
            hits.append(f"unsourced number: {m.group(0).strip()}")
    return _ok() if not hits else _fail("; ".join(hits))


def c_offer_present(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    if d.format not in OFFER_REQUIRED_FORMATS:
        return _ok("n/a for " + d.format)
    if not (d.offer or "").strip():
        return _fail("no offer recorded")
    low = d.body.lower()
    urls = _URL.findall(d.offer)
    keys = ["deepwiki", "devin review", "review on", "estimate", "scoped", "wiki", "devinreview"]
    if any(_norm_url(u) in low for u in urls) or any(k in low for k in keys):
        return _ok(d.offer[:80])
    return _fail("offer not mentioned in body")


def c_no_extra_links(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    allowed = {_norm_url(u) for u in _URL.findall(d.offer or "")}
    bad = [u for u in _URL.findall(d.body) if _norm_url(u) not in allowed]
    if d.format == "linkedin_note" and _URL.findall(d.body):
        bad = _URL.findall(d.body)
    return _ok() if not bad else _fail("links other than the offer: " + ", ".join(bad))


def c_no_pitch_in_note(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    if d.format != "linkedin_note":
        return _ok("n/a")
    low = d.body.lower()
    hits = [w for w in ("devin", "cognition", "demo", "pricing", "our product", "we help", "we built") if w in low]
    return _ok() if not hits else _fail("pitch words in a no-pitch note: " + ", ".join(hits))


def proof_hash(p: Any) -> str:
    """Stable hash of one proof row (customer, use case, metric, url): a KB edit that changes any of them is a change."""
    raw = "|".join(str(getattr(p, k, "")) for k in ("customer", "industry", "use_case", "metric", "url"))
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def proof_hashes_for(d: Draft, kb: KB) -> dict[str, str]:
    """slug -> hash for every kb:<slug> the draft's claims cite; stamped into draft.checks['kb_proof_hashes'] at draft time."""
    out: dict[str, str] = {}
    items = ((d.checks.get("claims") or {}).get("items") or []) if isinstance(d.checks.get("claims"), dict) else []
    for c in items:
        sup = str(c.get("support") or "")
        if sup.startswith("kb:"):
            slug = sup[3:]
            if slug in kb.proof_points:
                out[slug] = proof_hash(kb.proof_points[slug])
    return out


def c_positioning_fresh(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    """The draft was written against the current positioning KB: same version, and every cited proof row unchanged."""
    kb: KB = ctx["kb"]
    problems = []
    if d.positioning_version and kb.version and d.positioning_version != kb.version:
        problems.append(f"written against KB {d.positioning_version}, current is {kb.version}")
    stamped = d.checks.get("kb_proof_hashes") if isinstance(d.checks.get("kb_proof_hashes"), dict) else {}
    items = ((d.checks.get("claims") or {}).get("items") or []) if isinstance(d.checks.get("claims"), dict) else []
    for c in items:
        sup = str(c.get("support") or "")
        if not sup.startswith("kb:"):
            continue
        slug = sup[3:]
        if slug not in kb.proof_points:
            problems.append(f"cited proof kb:{slug} no longer in the KB")
        elif stamped.get(slug) and stamped[slug] != proof_hash(kb.proof_points[slug]):
            problems.append(f"proof kb:{slug} changed since drafting")
    return _ok(f"KB {kb.version}") if not problems else _fail("; ".join(problems))


# ---------- voice and LLM ----------

def c_voice_distance(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    prof = ctx.get("rep_profile")
    if prof is None:
        return _ok("no rep profile")
    from ara.drafting.voice.checker import voice_distance
    r = voice_distance(d.body, prof.style_card)
    detail = f"max |z| {r['max_abs_z']}" + ("; " + "; ".join(r["violations"]) if r["violations"] else "")
    return {"passed": r["passed"], "detail": detail, "z": r["z"]}


class _Generic(BaseModel):
    generic: bool = Field(description="true if the message would still make sense with the company swapped for another in the same industry")
    reason: str = Field(description="one line")


def c_genericity_judge(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    if settings.offline or not settings.anthropic_api_key:
        return {"passed": True, "detail": "skipped: offline", "skipped": True}
    user = (f"Company domain: {d.account_domain}. Format: {d.format}.\n\n" + wrap_data("message", (d.subject or "") + "\n\n" + d.body) +
            "\n\nWould this message still make sense if the company name were replaced by another company in the same "
            "industry? Answer generic=true if nothing in it is specific to this company (a named repo, a quoted post, a "
            "named program, a dated event, a named person). Give a one-line reason.")
    try:
        res = get_llm().structured(_Generic, user=user, system="You judge whether outbound messages are specific or generic.",
                                   model=settings.model_fast, effort="low", max_tokens=300)
    except Exception as e:  # noqa: BLE001
        return {"passed": True, "detail": f"skipped: judge error {e}", "skipped": True}
    if res is None:
        return {"passed": True, "detail": "skipped: no judgement", "skipped": True}
    return {"passed": not res.generic, "detail": res.reason}


# ---------- greeting, opener, route framing, cross-channel consistency ----------
# These read extra context the drafter passes through run_checks(**extra_ctx): contact_first_name, rep_first_name,
# route_kind, connector_name, lead_signal_id, shared_ask. Each is skipped (passes) when its context is absent.

_GREETING_LINE = re.compile(r"^(hi|hey|hello|dear|good (morning|afternoon|evening))\b", re.IGNORECASE)
_SIGNOFF_LINE = re.compile(r"^[-–—]*\s*(thanks|best|cheers|regards|thank you)?[,.]?\s*([A-Z][\w.'-]*)\s*$")
_BANNED_OPENERS = re.compile(
    r"^(quick (one|question|note|thought|ask|hello)|just (a )?quick|hope (you|this|all)|i hope|hi again|"
    r"i('m| am) reaching out|reaching out|my name is|i wanted to|i noticed|i came across|i saw|i see (that )?you)",
    re.IGNORECASE)
_VENDOR_CLUSTER = re.compile(r"\b(follow|react(ed|s)? to|engag(e|ed) with)\b[^.?!]{0,80}\bwhich is how\b", re.IGNORECASE)
_INTRO_LANGUAGE = re.compile(
    r"\b(introduc\w*|an intro\b|intro to\b|quick intro|connect(ed|ing)? (you|us) (with|to)|mutual (connection|friend|contact|acquaintance)|"
    r"referr(ed|al)|passed (this|your name|my name|me) (along|on)|suggested (i|that i) reach out|put (me|us) in touch|"
    r"decision[- ]?maker|the right person to|who (I|we) should talk to)\b", re.IGNORECASE)
_WORD = re.compile(r"[a-z0-9']+")
_ASK_STOP = {"a", "an", "the", "to", "of", "for", "on", "in", "at", "and", "or", "you", "your", "it", "is", "be", "do",
             "would", "could", "can", "that", "this", "with", "me", "i", "we", "us", "if", "so", "worth", "look"}


def _body_lines(d: Draft) -> list[str]:
    return [ln.strip() for ln in (d.body or "").strip().splitlines() if ln.strip()]


def _question_sentence(text: str) -> str | None:
    qs = re.findall(r"([^.!?\n]*\?)", text or "")
    return qs[-1].strip() if qs else None


def _content_words(s: str | None) -> set[str]:
    return {w for w in _WORD.findall((s or "").lower()) if w not in _ASK_STOP and len(w) > 1}


def c_greeting_signoff(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    """Greeting is exactly "Hi <First>," (capital H, the reader's first name, a comma). Emails, follow-ups and LinkedIn
    messages must open with it; a LinkedIn note may skip it. The internal forward is the champion's own note to their
    boss, so it carries no greeting to the champion and no sign-off at all (the champion signs it when they send it)."""
    first = ctx.get("contact_first_name")
    if not first:
        return _ok("no contact")
    lines = _body_lines(d)
    if not lines:
        return _fail("empty body")
    head, tail = lines[0], lines[-1]
    rep_first = ctx.get("rep_first_name")
    if d.format == "internal_forward":
        problems = []
        if _GREETING_LINE.match(head) and re.match(r"^(hi|hey|hello)\s+" + re.escape(first) + r"\b", head, re.IGNORECASE):
            problems.append(f"forward is addressed to {first}, the champion, instead of being written as their note")
        m = _SIGNOFF_LINE.match(tail)
        if m and m.group(2) in {first, rep_first}:
            problems.append(f"forward is signed '{tail}'; a forward carries no sign-off")
        return _ok() if not problems else _fail("; ".join(problems))
    want = f"Hi {first},"
    if _GREETING_LINE.match(head):
        if not head.startswith(want):
            return _fail(f"greeting is '{head[:40]}', must be '{want}'")
        return _ok(want)
    if d.format in ("email", "email_followup", "linkedin_message"):
        return _fail(f"missing greeting '{want}'")
    return _ok("no greeting (allowed for a note)")


def c_opener(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    """The first sentence after the greeting is the observation, never a canned opener ("Quick one.", "Hope you are
    well", "I noticed") and never the vendor-cluster framing ("... follow X, which is how your team came up")."""
    lines = _body_lines(d)
    if not lines:
        return _ok("empty")
    text = " ".join(lines[1:] if _GREETING_LINE.match(lines[0]) and len(lines[0]) <= 40 else lines)
    if _GREETING_LINE.match(lines[0]) and len(lines[0]) > 40:  # "Hi Sam, <sentence...>" on one line
        text = re.sub(r"^(hi|hey|hello|dear)\s+[^,]{1,30},\s*", "", lines[0], flags=re.IGNORECASE) + " " + " ".join(lines[1:])
    opener = text.strip()[:80]
    m = _BANNED_OPENERS.match(opener)
    if m:
        return _fail(f"canned opener: '{m.group(0)}'")
    v = _VENDOR_CLUSTER.search(d.body or "")
    if v:
        return _fail(f"vendor-cluster framing: '{v.group(0)[:60]}'")
    return _ok(opener[:40])


def c_route_framing(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    """cold / warm_direct: a peer observation with one small question and no intro language (nobody at Cognition knows
    this person, or the rep already does). warm_via / colleague_via: the first-touch email and LinkedIn message name
    the connector plainly and claim nothing the data does not state (no "X suggested I reach out"); the email also
    carries a two-line blurb the connector can forward."""
    rk = ctx.get("route_kind")
    if not rk:
        return _ok("no route kind")
    body = d.body or ""
    if rk in ("cold", "warm_direct"):
        m = _INTRO_LANGUAGE.search(body)
        if m:
            return _fail(f"{rk} route uses intro language: '{m.group(0)}'")
        return _ok(rk)
    connector = (ctx.get("connector_name") or "").strip()
    cfirst = connector.split()[0] if connector else ""
    problems = []
    if d.format in ("email", "linkedin_message"):
        if cfirst and cfirst.lower() not in body.lower():
            problems.append(f"{rk} route but the connector {connector} is not named")
        if cfirst:
            m = re.search(r"\b" + re.escape(cfirst) + r"\b[^.?!]{0,40}\b(suggested|asked me|told me|mentioned you|recommended|said|thought)\b", body, re.IGNORECASE)
            if m:
                problems.append(f"invents what the connector said: '{m.group(0)[:50]}'")
    if d.format == "email":
        blurb = (d.blurb or "").strip()
        if not blurb:
            problems.append("no forwardable blurb for the connector")
        elif len(blurb.splitlines()) > 3 or word_count(blurb) > 60:
            problems.append(f"blurb too long ({word_count(blurb)} words); two lines")
        elif _DASH.search(blurb):
            problems.append("dash in blurb")
    return _ok(rk) if not problems else _fail("; ".join(problems))


def c_channel_consistency(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
    """Every channel for one contact leads with the same signal (the per-contact lead) and the email and LinkedIn
    message carry the same ask, differing only in length and form."""
    lead = ctx.get("lead_signal_id")
    if not lead:
        return _ok("no lead signal")
    if d.variant in ("warm_path_led", "use_case_led"):
        return _ok(f"n/a for {d.variant}")
    problems = []
    if lead not in d.signal_ids:
        problems.append("does not cite the lead signal")
    anchor = ctx.get("shared_ask")
    if anchor and d.format in ("linkedin_message", "email_followup"):
        mine = _question_sentence(d.body) or d.ask or ""
        a, b = _content_words(anchor), _content_words(mine)
        if not mine:
            problems.append("no ask to match the email's")
        elif a and b:
            overlap = len(a & b) / len(a | b)
            if overlap < 0.34 and not (a <= b or b <= a):
                problems.append(f"ask differs from the email's ('{mine[:50]}' vs '{anchor[:50]}')")
    return _ok("same lead signal" + (" and ask" if anchor else "")) if not problems else _fail("; ".join(problems))


DETERMINISTIC: list[tuple[str, Callable[[Draft, dict[str, Any]], dict[str, Any]]]] = [
    ("no_em_dash", c_no_em_dash),
    ("banned_words", c_banned_words),
    ("length_by_format", c_length_by_format),
    ("subject_rules", c_subject_rules),
    ("one_question_max", c_one_question_max),
    ("no_meeting_ask_first_touch", c_no_meeting_ask_first_touch),
    ("citation_coverage", c_citation_coverage),
    ("no_customer_outside_kb", c_no_customer_outside_kb),
    ("no_banned_claims", c_no_banned_claims),
    ("offer_present", c_offer_present),
    ("no_extra_links", c_no_extra_links),
    ("no_pitch_in_note", c_no_pitch_in_note),
    ("positioning_fresh", c_positioning_fresh),
    ("greeting_signoff", c_greeting_signoff),
    ("opener", c_opener),
    ("route_framing", c_route_framing),
    ("channel_consistency", c_channel_consistency),
    ("voice_distance", c_voice_distance),
]
LLM_CHECKS = [("genericity_judge", c_genericity_judge)]


KEEP_KEYS = ("claims", "kb_proof_hashes", "lead_signal_cls", "persona", "voice_rewrite")  # stamped at draft time, survive a re-check


def rep_rule_checks(rep_rules: list[Any] | None) -> list[tuple[str, Callable[[Draft, dict[str, Any]], dict[str, Any]], bool]]:
    """(name, fn, advisory) for every rep rule that compiles to a code check. Imported lazily: rule_checks imports this module."""
    if not rep_rules:
        return []
    from ara.feedback.rule_checks import compile as compile_rule
    out = []
    for r in rep_rules:
        fn = compile_rule(r)
        if fn is None:
            continue
        rid = getattr(r, "id", None) or (r.get("id") if isinstance(r, dict) else None) or "?"
        sev = getattr(r, "severity", None) or (r.get("severity") if isinstance(r, dict) else None) or "gate"
        kind = ((getattr(r, "check", None) or (r.get("check") if isinstance(r, dict) else None) or {}).get("kind"))
        out.append((f"rep_rule:{rid}", fn, sev == "advisory" or kind == "llm_judge"))
    return out


def run_checks(draft: Draft, facts: list[Fact], kb: KB, rep_profile: Any = None, signals: list[Signal] | None = None,
               allowed_names: set[str] | None = None, is_followup: bool = False, utterance_ids: list[str] | None = None,
               extra_number_text: str = "", llm_checks: bool = True, extra_support_ids: set[str] | None = None,
               rep_rules: list[Any] | None = None, **extra_ctx: Any) -> Draft:
    """Fill draft.checks[name] = {passed, detail} and draft.passed_all_checks. Returns the same Draft.

    rep_rules: Rule objects (ara.feedback.rules) whose `check` compiles to code; each runs as `rep_rule:<id>`. A gate
    rule fails the draft like a global check; an advisory one (or any llm_judge) is recorded and never gates. Rep rules
    cannot relax a global check: they only add entries. Rep rules with an LLM judge are skipped when llm_checks is False.
    extra_ctx (contact_first_name, rep_first_name, route_kind, connector_name, lead_signal_id, shared_ask) feeds the
    greeting, route-framing and channel-consistency checks; each is skipped when its key is absent."""
    ctx: dict[str, Any] = {"kb": kb, "facts": facts, "signals": signals or [], "rep_profile": rep_profile,
                           "allowed_lower": {n.lower() for n in (allowed_names or set())}, "is_followup": is_followup,
                           "utterance_ids": utterance_ids or [], "extra_number_text": extra_number_text,
                           "extra_support_ids": extra_support_ids or set(), **extra_ctx}
    kept = {k: v for k, v in draft.checks.items() if k in KEEP_KEYS and v is not None}
    draft.checks = kept
    det_ok = True
    for name, fn in DETERMINISTIC:
        try:
            r = fn(draft, ctx)
        except Exception as e:  # noqa: BLE001
            r = _fail(f"check error: {e}")
        draft.checks[name] = r
        if name != "voice_distance":  # voice is advisory for gating: a generic draft is still generic
            det_ok = det_ok and bool(r.get("passed"))
    for name, fn, advisory in rep_rule_checks(rep_rules):
        if advisory and not llm_checks and fn.__name__.endswith("llm_judge"):
            draft.checks[name] = {"passed": True, "detail": "skipped", "skipped": True, "advisory": True}
            continue
        try:
            r = fn(draft, ctx)
        except Exception as e:  # noqa: BLE001
            r = _fail(f"check error: {e}")
        r["advisory"] = bool(r.get("advisory", advisory))
        draft.checks[name] = r
        if not r["advisory"]:
            det_ok = det_ok and bool(r.get("passed"))
    for name, fn in LLM_CHECKS:
        if not det_ok or not llm_checks:
            draft.checks[name] = {"passed": False, "detail": "skipped: deterministic check failed" if not det_ok else "skipped",
                                  "skipped": True}
        else:
            draft.checks[name] = fn(draft, ctx)
    draft.passed_all_checks = all(bool(v.get("passed")) for k, v in draft.checks.items()
                                  if k not in KEEP_KEYS and isinstance(v, dict) and not v.get("advisory"))
    failed = [k for k, v in draft.checks.items() if k not in KEEP_KEYS and isinstance(v, dict) and not v.get("passed")]
    log.info("checks %s/%s %s: %s", draft.format, draft.variant, "PASS" if draft.passed_all_checks else "FAIL", ", ".join(failed) or "all passed")
    return draft
