"""Outcomes: record what happened to a draft, match inbound events to drafts, and analyse which variants and which
call behaviours lead to replies and meetings.

Sources: the outcomes table (record_outcome: UI buttons, HeyReach / HubSpot / Outreach / Salesloft webhooks), drafts +
feedback (A/B cells) and interactions + utterances (call features) in the fact store.
Costs: none. Inferred: nothing; labels are thresholds on counts and p-values. `opened` is recorded, never learned from.

Labels: "insufficient" below n=10, "candidate" at n>=10, "rule" at n>=30 with p<0.05. A/B cells compare each
(variant, format) cell against all other cells with a two-proportion z-test on reply rate given sent. Call
features use scipy.stats.fisher_exact on a 2x2 (feature present x next meeting booked).
"""
from __future__ import annotations

import json
import logging
import math
import re
from collections import defaultdict
from typing import Any

from ara.feedback.capture import outcome_kind
from ara.schemas import Draft, Interaction, Outcome, Utterance, now_iso, stable_id

log = logging.getLogger(__name__)

__all__ = ["ab_report", "call_feature_report", "call_features", "two_proportion_z", "label", "outcomes_by_draft",
           "record_outcome", "match_draft", "N_CANDIDATE", "N_RULE", "P_RULE", "LEARNABLE"]

LEARNABLE = ("sent", "replied", "positive_reply", "meeting", "bounced")  # opened is noise (bots, previews): never learned from
EMAIL_FAMILY = {"email", "email_followup", "internal_forward"}


def record_outcome(draft_id: str, kind: str, source: str = "ui", external_id: str | None = None, raw: dict[str, Any] | None = None,
                   *, store: Any = None, rep_id: str | None = None, channel: str | None = None, at: str | None = None) -> Outcome:
    """Persist one outcome for a draft. Idempotent on (draft, kind, source, external_id). Webhook agents call this.
    A sent/replied/meeting outcome also moves the draft to status sent (it must have gone out)."""
    from ara.facts.store import get_store
    store = store if store is not None else get_store()
    d = store.get_draft(draft_id)
    rep_id = rep_id or (d.rep_id if d else "unassigned")
    if channel is None and d is not None:
        channel = "email" if d.format in EMAIL_FAMILY else "linkedin"
    o = Outcome(id=stable_id("outcome", draft_id, kind, source, external_id or ""), draft_id=draft_id, rep_id=rep_id,
                kind=kind, at=at or now_iso(), source=source, channel=channel, external_id=external_id, raw_json=raw or {})  # type: ignore[arg-type]
    store.put_outcome(o)
    if d is not None and kind in ("sent", "replied", "positive_reply", "meeting") and d.status != "sent":
        d.status = "sent"
        rid = d.run_id or (store.draft_run_id(draft_id) if hasattr(store, "draft_run_id") else None) or "manual"
        store.put_drafts(rid, [d])
    log.info("outcome %s %s on %s via %s", o.id, kind, draft_id, source)
    return o


def _norm_url(u: str | None) -> str:
    return (u or "").strip().lower().rstrip("/").removeprefix("https://").removeprefix("http://").removeprefix("www.")


def match_draft(rep_id: str, linkedin_url: str | None = None, email: str | None = None, channel: str | None = None,
                within_days: int = 30, *, store: Any = None, now: str | None = None) -> Draft | None:
    """The rep's most recent sent draft to the person with this LinkedIn URL or email, on this channel, within the
    window; None when nothing matches. Used by inbound webhooks (a reply arrives with a profile URL or an address)."""
    from datetime import datetime, timedelta, timezone
    from ara.facts.store import get_store
    store = store if store is not None else get_store()
    want_url, want_email = _norm_url(linkedin_url), (email or "").strip().lower()
    if not want_url and not want_email:
        return None
    contact_ids: set[str] = set()
    with store._conn() as c:  # noqa: SLF001  (one read-only query over every run's contacts)
        rows = c.execute("SELECT id, json FROM contacts").fetchall()
    for r in rows:
        j = r["json"]
        if want_url and want_url in j.lower() and _norm_url(json.loads(j).get("linkedin_url")) == want_url:
            contact_ids.add(r["id"])
        elif want_email and want_email in j.lower() and (json.loads(j).get("email") or "").lower() == want_email:
            contact_ids.add(r["id"])
    if not contact_ids:
        return None
    outcomes = outcomes_by_draft(store, rep_id)
    cutoff = (datetime.fromisoformat(now.replace("Z", "+00:00")) if now else datetime.now(timezone.utc)) - timedelta(days=within_days)
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)
    best: tuple[str, Draft] | None = None
    for d in store.drafts(rep_id=rep_id):
        if d.contact_id not in contact_ids:
            continue
        if channel and ("email" if d.format in EMAIL_FAMILY else "linkedin") != channel:
            continue
        if d.status != "sent" and "sent" not in outcomes.get(d.id, set()):
            continue
        sent_at = max([o.at for o in store.outcomes(draft_id=d.id, kind="sent")] + [d.created_at])
        try:
            when = datetime.fromisoformat(sent_at.replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if when < cutoff:
            continue
        if best is None or sent_at > best[0]:
            best = (sent_at, d)
    return best[1] if best else None

N_CANDIDATE = 10
N_RULE = 30
P_RULE = 0.05

_PROOF = re.compile(r"\b(case study|one of our customers|another customer|a customer of ours|for example,|we saw at|"
                    r"at [A-Z][a-zA-Z]+ they|they (cut|reduced|went from))\b", re.I)
_OFFER = re.compile(r"\b(i will|i'll|we will|we'll|let me) (send|get you|put together|share|scope|write|confirm|draft)\b|"
                    r"\byou will have\b", re.I)


def label(n: int, p: float | None) -> str:
    if n >= N_RULE and p is not None and p < P_RULE:
        return "rule"
    if n >= N_CANDIDATE:
        return "candidate"
    return "insufficient"


def two_proportion_z(x1: int, n1: int, x2: int, n2: int) -> tuple[float | None, float | None]:
    """Pooled two-proportion z-test. Returns (z, two-sided p) or (None, None) when a group is empty."""
    if n1 == 0 or n2 == 0:
        return None, None
    p1, p2 = x1 / n1, x2 / n2
    pool = (x1 + x2) / (n1 + n2)
    se = math.sqrt(pool * (1 - pool) * (1 / n1 + 1 / n2))
    if se == 0:
        return 0.0, 1.0
    z = (p1 - p2) / se
    try:
        from scipy.stats import norm
        p = float(2 * (1 - norm.cdf(abs(z))))
    except Exception:  # noqa: BLE001
        p = float(2 * (1 - 0.5 * (1 + math.erf(abs(z) / math.sqrt(2)))))
    return round(z, 4), round(p, 4)


def outcomes_by_draft(store: Any, rep_id: str | None = None) -> dict[str, set[str]]:
    """draft_id -> {"sent", "replied", "positive_reply", "meeting", "bounced"} from the outcomes table, feedback kinds and
    note parsing. opened is dropped on purpose."""
    out: dict[str, set[str]] = defaultdict(set)

    def add(did: str, k: str) -> None:
        if k not in LEARNABLE:
            return
        out[did].add(k)
        if k in ("replied", "positive_reply", "meeting"):
            out[did].add("sent")
            out[did].add("replied")
        if k == "bounced":
            out[did].add("sent")

    for fb in store.feedback(rep_id=rep_id):
        k = outcome_kind(fb)
        if k:
            add(fb.draft_id, k)
    for o in store.outcomes(rep_id=rep_id):
        add(o.draft_id, o.kind)
    for d in store.drafts(rep_id=rep_id):
        if d.status == "sent":
            out[d.id].add("sent")
    return out


def ab_report(store: Any, rep_id: str | None = None, by: str = "variant") -> dict[str, Any]:
    """Cells keyed 'variant|format' (by="variant") or 'adapter_version|format' (by="adapter") with sent/replied/meeting
    counts and a z-test against the other cells. The adapter view is how a candidate voice adapter is compared with
    the base model in production (reply rate given sent)."""
    drafts = store.drafts(rep_id=rep_id)
    outcomes = outcomes_by_draft(store, rep_id)
    cells: dict[str, dict[str, Any]] = {}
    for d in drafts:
        head = (d.adapter_version or "base") if by == "adapter" else d.variant
        key = f"{head}|{d.format}"
        c = cells.setdefault(key, {"variant": head, "format": d.format, "drafts": 0, "sent": 0, "replied": 0, "meeting": 0,
                                   "by": by})
        c["drafts"] += 1
        o = outcomes.get(d.id, set())
        for k in ("sent", "replied", "meeting"):
            c[k] += int(k in o)
    total_sent = sum(c["sent"] for c in cells.values())
    total_replied = sum(c["replied"] for c in cells.values())
    for key, c in cells.items():
        c["reply_rate"] = round(c["replied"] / c["sent"], 4) if c["sent"] else None
        c["meeting_rate"] = round(c["meeting"] / c["sent"], 4) if c["sent"] else None
        z, p = two_proportion_z(c["replied"], c["sent"], total_replied - c["replied"], total_sent - c["sent"])
        c["z"], c["p"] = z, p
        c["label"] = label(c["sent"], p)
    ranked = sorted(cells.values(), key=lambda c: (c["reply_rate"] or 0, c["sent"]), reverse=True)
    return {"rep_id": rep_id, "by": by, "cells": cells, "ranked": [f"{c['variant']}|{c['format']}" for c in ranked],
            "totals": {"drafts": len(drafts), "sent": total_sent, "replied": total_replied,
                       "meeting": sum(c["meeting"] for c in cells.values())},
            "thresholds": {"candidate_n": N_CANDIDATE, "rule_n": N_RULE, "p": P_RULE}}


def call_features(interaction: Interaction, utterances: list[Utterance]) -> dict[str, bool]:
    """Deterministic features of one call. offer_made / proof_point_cited / question_count read rep utterances;
    use_case_named and objection categories read the extraction."""
    ex = interaction.extracted or {}
    rep = [u.text for u in utterances if u.speaker_side == "rep"]
    rep_text = "\n".join(rep)
    rep_names = {u.speaker.lower() for u in utterances if u.speaker_side == "rep"}
    offer = bool(_OFFER.search(rep_text)) or any(
        (c.get("who") or "").lower() in rep_names for c in ex.get("commitments") or [])
    feats: dict[str, bool] = {
        "offer_made": offer,
        "use_case_named": any(p.get("use_case") for p in ex.get("pains") or []),
        "proof_point_cited": bool(_PROOF.search(rep_text)),
        "question_count>5": sum(t.count("?") for t in rep) > 5,
    }
    for cat in ("security", "ip", "cost", "steering", "prior_tool", "procurement", "other"):
        feats[f"objection:{cat}"] = any(o.get("category") == cat for o in ex.get("objections") or [])
    return feats


def _booked(interaction: Interaction, all_for_account: list[Interaction]) -> bool:
    later = any(o.at > interaction.at for o in all_for_account if o.id != interaction.id)
    commit = any(c.get("due") for c in (interaction.extracted or {}).get("commitments") or [])
    return later or commit


def call_feature_report(store: Any) -> dict[str, Any]:
    """Fisher exact per feature: (feature present) x (next meeting booked). Labels by n and p."""
    try:
        from scipy.stats import fisher_exact
    except Exception:  # noqa: BLE001
        fisher_exact = None  # type: ignore[assignment]
    rows: list[tuple[dict[str, bool], bool]] = []
    for acct in store.list_accounts():
        its = store.interactions(acct.domain)
        for it in its:
            if not it.extracted:
                continue
            rows.append((call_features(it, store.utterances(it.id)), _booked(it, its)))
    n = len(rows)
    feats = sorted({k for f, _ in rows for k in f})
    patterns: dict[str, Any] = {}
    for k in feats:
        a = sum(1 for f, y in rows if f.get(k) and y)
        b = sum(1 for f, y in rows if f.get(k) and not y)
        c = sum(1 for f, y in rows if not f.get(k) and y)
        d = sum(1 for f, y in rows if not f.get(k) and not y)
        p: float | None = None
        odds: float | None = None
        if fisher_exact is not None and n:
            try:
                res = fisher_exact([[a, b], [c, d]])
                odds, p = (None if math.isinf(res[0]) or math.isnan(res[0]) else round(float(res[0]), 4)), round(float(res[1]), 4)
            except Exception:  # noqa: BLE001
                pass
        patterns[k] = {"table": [[a, b], [c, d]], "n": n, "with_rate": round(a / (a + b), 4) if a + b else None,
                       "without_rate": round(c / (c + d), 4) if c + d else None, "odds_ratio": odds, "p": p,
                       "label": label(n, p)}
    return {"n_calls": n, "patterns": patterns, "thresholds": {"candidate_n": N_CANDIDATE, "rule_n": N_RULE, "p": P_RULE}}
