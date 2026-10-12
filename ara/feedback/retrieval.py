"""Accepted examples for few-shot drafting: the rep's own drafts that went out or were approved.

Sources: drafts, feedback and outcomes in the fact store. Costs: none (keyword similarity, no embeddings).
Inferred: persona of a draft, from Draft.persona (stamped at draft time) else the contact's buying_role/title.

Ranking (lexicographic): channel match (email family vs LinkedIn, exact format first) > lead signal class (stored in
draft.checks["lead_signal_cls"]) > persona > outcome weight (meeting 3, replied 2, sent 1, approved 0.5) > keyword
overlap with `query` > recency. When an edit exists for a draft, the returned Draft carries the rep's edited text
(`after`), since that is what the rep actually accepted.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from ara.schemas import Contact, Draft

log = logging.getLogger(__name__)

__all__ = ["accepted_examples", "keyword_similarity", "persona_of", "channel_of", "OUTCOME_WEIGHT"]

OUTCOME_WEIGHT = {"meeting": 3.0, "replied": 2.0, "positive_reply": 2.0, "sent": 1.0, "approved": 0.5}
EMAIL_FAMILY = {"email", "email_followup", "internal_forward"}


def channel_of(fmt: str | None) -> str:
    return "email" if fmt in EMAIL_FAMILY else "linkedin"

_STOP = set("a an and are as at be but by for from has have i if in is it of on or that the this to was we were will "
            "with you your our they their not no so do did can could would should just into than then there here".split())


def _words(text: str | None) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9']+", (text or "").lower()) if w not in _STOP and len(w) > 2}


def keyword_similarity(a: str | None, b: str | None) -> float:
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return 0.0
    return round(len(wa & wb) / len(wa | wb), 4)


def _contact_for(draft: Draft, store: Any) -> Contact | None:
    """Latest stored Contact row for the draft's contact (any run). Uses a read-only query on the store."""
    try:
        with store._conn() as c:  # noqa: SLF001  (store has no cross-run contact getter yet)
            r = c.execute("SELECT json FROM contacts WHERE id=? ORDER BY run_id DESC LIMIT 1", (draft.contact_id,)).fetchone()
        return Contact.model_validate_json(r["json"]) if r else None
    except Exception:  # noqa: BLE001
        return None


def persona_of(draft: Draft, store: Any) -> str:
    """'champion | SVP Cloud Transformation' style label; empty when unknown."""
    c = _contact_for(draft, store)
    if c is None:
        return draft.persona or (str(draft.checks.get("persona", "")) if isinstance(draft.checks, dict) else "")
    return f"{draft.persona or c.buying_role} | {c.title or ''} | {c.department or ''}".strip()


def _persona_match(persona: str | None, label: str) -> float:
    if not persona or not label:
        return 0.0
    p, l = persona.lower(), label.lower()
    if p in l:
        return 1.0
    return 0.5 if _words(p) & _words(l) else 0.0


def accepted_examples(rep_id: str, persona: str | None = None, k: int = 3, store: Any = None,
                      query: str | None = None, format: str | None = None, signal_cls: str | None = None,
                      channel: str | None = None, strict_format: bool = False) -> list[Draft]:
    """Up to k drafts the rep sent/approved (or thumbs-upped), with edited text applied, best match first.
    `format` prefers that format and restricts to its channel family (exact only when strict_format); `channel`
    ("email" | "linkedin") restricts without a preferred format."""
    from ara.facts.store import get_store
    from ara.feedback.outcomes import outcomes_by_draft

    store = store if store is not None else get_store()
    drafts = store.drafts(rep_id=rep_id)
    by_draft: dict[str, list[Any]] = {}
    for fb in store.feedback(rep_id=rep_id):
        by_draft.setdefault(fb.draft_id, []).append(fb)
    outcomes = outcomes_by_draft(store, rep_id)
    want_channel = channel or (channel_of(format) if format else None)

    scored: list[tuple[tuple[float, float, float, float, float, str], Draft]] = []
    for d in drafts:
        fbs = by_draft.get(d.id, [])
        kinds = {fb.kind for fb in fbs}
        outs = outcomes.get(d.id, set())
        accepted = d.status in ("sent", "approved") or bool(kinds & {"sent", "thumbs_up"}) or "sent" in outs
        if not accepted or kinds & {"thumbs_down", "rejected"} and d.status not in ("sent", "approved"):
            continue
        if format and strict_format and d.format != format:
            continue
        if want_channel and channel_of(d.format) != want_channel:
            continue
        edits = sorted([fb for fb in fbs if fb.kind == "edit" and fb.after], key=lambda fb: fb.at)
        ex = d.model_copy(deep=True)
        if edits:
            ex.body = edits[-1].after or ex.body
            ex.checks = {**(ex.checks or {}), "edited_by_rep": True, "edit_feedback_id": edits[-1].id}
        ch = 2.0 if format and d.format == format else (1.0 if want_channel else 0.0)
        lead = (d.checks or {}).get("lead_signal_cls") if isinstance(d.checks, dict) else None
        sc = 1.0 if signal_cls and lead and str(lead) == signal_cls else 0.0
        pm = _persona_match(persona, persona_of(d, store))
        if "meeting" in outs:
            ow = OUTCOME_WEIGHT["meeting"]
        elif "replied" in outs:
            ow = OUTCOME_WEIGHT["replied"]
        elif "sent" in outs or d.status == "sent" or "sent" in kinds:
            ow = OUTCOME_WEIGHT["sent"]
        else:
            ow = OUTCOME_WEIGHT["approved"]
        sim = keyword_similarity(query, f"{ex.subject or ''} {ex.body}") if query else 0.0
        scored.append(((ch, sc, pm, ow, sim, d.created_at), ex))
    scored.sort(key=lambda t: t[0], reverse=True)
    out = [d for _, d in scored[:k]]
    log.info("accepted_examples %s persona=%s format=%s signal=%s -> %d of %d", rep_id, persona, format, signal_cls, len(out), len(scored))
    return out
