"""Feedback capture: store a rep's reaction to a draft and measure what they changed.

Sources: the UI or CLI posting Feedback rows. Costs: none. Inferred: nothing; `diff_words` is a word-level
difflib diff and `edit_distance_norm` is (inserted + deleted words) / max(len before, len after), clipped to 1.

Outcome kinds: Feedback.kind carries replied / positive_reply / meeting / bounced; `outcome_kind` also reads older
notes ("replied", "meeting booked") so rows recorded before the kinds existed still count.

A material edit (distance > 0.15) also becomes a preference pair (ara.feedback.pairs) for DPO, and a sent / replied /
meeting feedback row is mirrored into the outcomes table (ara.feedback.outcomes.record_outcome).
"""
from __future__ import annotations

import difflib
import logging
import re
from typing import Any

from ara.schemas import Feedback

log = logging.getLogger(__name__)

__all__ = ["record", "diff_words", "edit_distance_norm", "tokenize", "outcome_kind", "edit_summary"]

_WORD = re.compile(r"\w+(?:'\w+)?|[^\w\s]", re.UNICODE)
_REPLIED = re.compile(r"\b(replied|reply|responded|wrote back|answered)\b", re.I)
_MEETING = re.compile(r"\b(meeting|booked|call scheduled|demo scheduled|accepted (the )?invite)\b", re.I)


def tokenize(text: str | None) -> list[str]:
    return _WORD.findall(text or "")


def diff_words(before: str | None, after: str | None) -> list[tuple[str, str]]:
    """Word-level diff as (op, text) with op in {"=", "-", "+"}. Replacements become a "-" then a "+"."""
    a, b = tokenize(before), tokenize(after)
    out: list[tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag == "equal":
            out.append(("=", " ".join(a[i1:i2])))
        elif tag == "delete":
            out.append(("-", " ".join(a[i1:i2])))
        elif tag == "insert":
            out.append(("+", " ".join(b[j1:j2])))
        else:
            out.append(("-", " ".join(a[i1:i2])))
            out.append(("+", " ".join(b[j1:j2])))
    return out


def edit_distance_norm(before: str | None, after: str | None) -> float:
    a, b = tokenize(before), tokenize(after)
    if not a and not b:
        return 0.0
    changed = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        changed += (i2 - i1) + (j2 - j1)
    return round(min(1.0, changed / max(len(a), len(b), 1)), 4)


def edit_summary(before: str | None, after: str | None) -> dict[str, Any]:
    ops = diff_words(before, after)
    return {
        "distance": edit_distance_norm(before, after),
        "removed": [t for op, t in ops if op == "-"],
        "added": [t for op, t in ops if op == "+"],
        "len_before": len(tokenize(before)), "len_after": len(tokenize(after)),
    }


def outcome_kind(fb: Feedback) -> str | None:
    """sent | replied | meeting | None. Reads Feedback.kind, then the note (until the schema has the kinds)."""
    kind = str(fb.kind)
    if kind in ("replied", "meeting", "positive_reply", "bounced"):
        return kind
    note = fb.note or ""
    if _MEETING.search(note):
        return "meeting"
    if _REPLIED.search(note):
        return "replied"
    if kind == "sent":
        return "sent"
    return None


def record(fb: Feedback, store: Any = None) -> None:
    """Persist feedback. For edits with a before/after, logs the normalised distance at info level."""
    from ara.facts.store import get_store

    store = store if store is not None else get_store()
    store.put_feedback(fb)
    if fb.kind == "edit" and (fb.before or fb.after):
        log.info("feedback %s edit on %s distance=%.3f", fb.id, fb.draft_id, edit_distance_norm(fb.before, fb.after))
        try:
            from ara.feedback.pairs import pair_from_edit
            pair_from_edit(fb, store)
        except Exception as exc:  # noqa: BLE001
            log.warning("pref pair from edit %s failed: %s", fb.id, exc)
    else:
        log.info("feedback %s %s on %s", fb.id, fb.kind, fb.draft_id)
    if fb.kind in ("sent", "replied", "positive_reply", "meeting", "bounced", "opened"):
        try:
            from ara.feedback.outcomes import record_outcome
            record_outcome(fb.draft_id, fb.kind, source="ui", raw={"feedback_id": fb.id, "note": fb.note}, store=store,
                           rep_id=fb.rep_id, at=fb.at)
        except Exception as exc:  # noqa: BLE001
            log.warning("outcome from feedback %s failed: %s", fb.id, exc)
