"""Preference pairs for DPO: the same prompt, the text the rep preferred and the text they did not.

Three sources, all written to the pref_pairs table (ara.facts.store):
- edit: a rep edit whose normalised distance is > MIN_EDIT_DISTANCE (0.15); preferred = after, non_preferred = before.
- teach: the coach's pair (ara.feedback.coach) for an explicit instruction.
- outcome: sibling drafts (same contact and run, same format family) where one replied and one went out without a
  reply; preferred = the one that replied. Only siblings, so the pair isolates the wording from the prospect.
Costs: none. Inferred: nothing.
"""
from __future__ import annotations

import logging
from typing import Any

from ara.feedback.capture import edit_distance_norm
from ara.schemas import Draft, Feedback, PrefPair, stable_id

log = logging.getLogger(__name__)

__all__ = ["MIN_EDIT_DISTANCE", "pair_from_edit", "pair_from_teach", "pairs_from_outcomes", "prompt_for", "sync_pairs"]

MIN_EDIT_DISTANCE = 0.15
EMAIL_FAMILY = {"email", "email_followup", "internal_forward"}


def prompt_for(draft: Draft | None, neutral: str | None = None, fmt: str | None = None) -> dict[str, Any]:
    """The DPO prompt: the neutral body the voice model saw plus the context that shapes it."""
    if draft is not None:
        return {"neutral": neutral or draft.body_pre_voice or draft.body, "format": draft.format, "variant": draft.variant,
                "persona": draft.persona, "signal_cls": (draft.checks or {}).get("lead_signal_cls")}
    return {"neutral": neutral or "", "format": fmt, "variant": None, "persona": None, "signal_cls": None}


def pair_from_edit(fb: Feedback, store: Any, min_distance: float = MIN_EDIT_DISTANCE) -> PrefPair | None:
    """A pref pair from one edit, or None when the edit is too small to teach anything."""
    if fb.kind != "edit" or not fb.before or not fb.after or fb.before.strip() == fb.after.strip():
        return None
    if edit_distance_norm(fb.before, fb.after) <= min_distance:
        return None
    draft = store.get_draft(fb.draft_id)
    pair = PrefPair(id=stable_id("pair", "edit", fb.id), rep_id=fb.rep_id, draft_id=fb.draft_id, source="edit",
                    prompt_json=prompt_for(draft, neutral=(draft.body_pre_voice if draft else None) or fb.before),
                    preferred=fb.after.strip(), non_preferred=fb.before.strip(), created_at=fb.at)
    store.put_pref_pair(pair)
    return pair


def pair_from_teach(rep_id: str, draft: Draft | None, preferred: str, non_preferred: str, instruction: str, store: Any,
                    fmt: str | None = None) -> PrefPair | None:
    if not preferred.strip() or not non_preferred.strip() or preferred.strip() == non_preferred.strip():
        return None
    pair = PrefPair(id=stable_id("pair", "teach", rep_id, instruction, non_preferred[:80], preferred[:80]), rep_id=rep_id,
                    draft_id=draft.id if draft else None, source="teach",
                    prompt_json={**prompt_for(draft, fmt=fmt), "instruction": instruction},
                    preferred=preferred.strip(), non_preferred=non_preferred.strip())
    store.put_pref_pair(pair)
    return pair


def _family(fmt: str) -> str:
    return "email" if fmt in EMAIL_FAMILY else "linkedin"


def pairs_from_outcomes(rep_id: str, store: Any) -> list[PrefPair]:
    """Sibling drafts (same contact, same run, same channel family): one replied, one was sent without a reply."""
    from ara.feedback.outcomes import outcomes_by_draft
    outcomes = outcomes_by_draft(store, rep_id)
    drafts = [d for d in store.drafts(rep_id=rep_id) if d.id in outcomes and "sent" in outcomes[d.id]]
    groups: dict[tuple[str, str | None, str], list[Draft]] = {}
    for d in drafts:
        groups.setdefault((d.contact_id, d.run_id, _family(d.format)), []).append(d)
    out: list[PrefPair] = []
    existing = {p.id for p in store.pref_pairs(rep_id=rep_id, source="outcome")}
    for key, sibs in groups.items():
        won = [d for d in sibs if outcomes[d.id] & {"replied", "meeting", "positive_reply"}]
        lost = [d for d in sibs if not (outcomes[d.id] & {"replied", "meeting", "positive_reply"})]
        for w in won:
            for l in lost:
                if w.body.strip() == l.body.strip():
                    continue
                pid = stable_id("pair", "outcome", w.id, l.id)
                pair = PrefPair(id=pid, rep_id=rep_id, draft_id=w.id, source="outcome",
                                prompt_json={**prompt_for(w), "sibling": l.id}, preferred=w.body.strip(), non_preferred=l.body.strip())
                if pid not in existing:
                    store.put_pref_pair(pair)
                out.append(pair)
    return out


def sync_pairs(rep_id: str, store: Any) -> dict[str, int]:
    """Idempotent: mine every edit and outcome pair not yet in the table. Returns counts by source."""
    have = {p.id for p in store.pref_pairs(rep_id=rep_id)}
    n_edit = 0
    for fb in store.feedback(rep_id=rep_id):
        if fb.kind == "edit" and stable_id("pair", "edit", fb.id) not in have and pair_from_edit(fb, store):
            n_edit += 1
    n_out = len([p for p in pairs_from_outcomes(rep_id, store) if p.id not in have])
    counts = {"edit": 0, "teach": 0, "outcome": 0}
    for p in store.pref_pairs(rep_id=rep_id):
        counts[p.source] = counts.get(p.source, 0) + 1
    log.info("pref pairs %s: +%d edit, +%d outcome -> %s", rep_id, n_edit, n_out, counts)
    return counts
