"""The cross-rep corpus: what the team sent and what converted, with names and companies redacted.

File: context/corpus/converted.jsonl, one row per message:
{id, rep_id, channel, format, variant, persona, signal_cls, industry, body_redacted, outcome: sent|replied|meeting, sent_at}
Sources: `ara corpus seed` copies fixtures/corpus/converted.jsonl (dummy rows); `append_from_outcomes` (nightly) adds
the real rows from the outcomes table with redaction (contact and account names, domains, every URL and email).
Costs: none, no model calls. Privacy: only redacted bodies and aggregates ever leave this module; the API serves
hints (rates and counts) and a couple of redacted shapes for the drafter prompt, never a rep's raw sent mail.

hints(signal_cls, persona, format): "messages opening on a hiring signal to champions got 2.3x more replies (n=31)"
from a two-proportion z-test of the matching slice against the rest, labelled with ara.feedback.outcomes.label.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ara.config import settings
from ara.feedback.outcomes import label, two_proportion_z
from ara.schemas import now_iso, stable_id

log = logging.getLogger(__name__)

__all__ = ["CorpusRow", "append_from_outcomes", "corpus_path", "fixture_path", "hints", "load_corpus", "redact", "seed",
           "team_examples", "MIN_HINT_N"]

MIN_HINT_N = 5
EMAIL_FAMILY = {"email", "email_followup", "internal_forward"}
_URL = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
SIGNAL_WORDS = {
    "modernization_program": "a modernization program", "version_upgrade_wave": "a version upgrade",
    "data_platform_migration": "a data platform migration", "test_quality_push": "a test quality push",
    "security_backlog": "a security backlog", "regulatory_code_change": "a regulatory code change",
    "ai_native_mandate": "an AI mandate", "devex_platform_org": "a developer platform team", "applied_ai_team": "an applied AI team",
    "ai_tooling_in_jobs": "AI tooling in job posts", "outsourcing_spend": "outsourcing spend", "efficiency_pressure": "efficiency pressure",
    "repo_estate_multi_scm": "a sprawling repo estate", "oncall_toil": "on-call toil", "new_leader_champion_role": "a new leader",
    "existing_devin_footprint": "an existing Devin footprint", "competitor_engagement": "a competitor engagement",
    "earnings_tech_forward": "a tech-forward earnings call", "hiring": "a hiring signal",
}


class CorpusRow(BaseModel):
    id: str
    rep_id: str
    channel: str = Field(description="email | linkedin")
    format: str
    variant: str | None = None
    persona: str | None = None
    signal_cls: str | None = None
    industry: str | None = None
    body_redacted: str
    outcome: str = Field(description="sent | replied | meeting")
    sent_at: str


def corpus_path() -> Path:
    return settings.context_dir / "corpus" / "converted.jsonl"


def fixture_path() -> Path:
    return settings.fixtures_dir / "corpus" / "converted.jsonl"


def load_corpus(path: Path | None = None) -> list[CorpusRow]:
    p = path or corpus_path()
    if not p.exists():
        return []
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(CorpusRow.model_validate_json(line))
        except Exception as e:  # noqa: BLE001
            log.warning("corpus row skipped: %s", e)
    return rows


def _write(rows: list[CorpusRow], path: Path | None = None) -> Path:
    p = path or corpus_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(r.model_dump_json() for r in rows) + ("\n" if rows else ""), encoding="utf-8")
    return p


def seed(force: bool = False) -> tuple[Path, int]:
    """Copy the fixture rows into context/corpus (keeps real rows already there unless force)."""
    fx = load_corpus(fixture_path())
    have = [] if force else load_corpus()
    ids = {r.id for r in have}
    merged = have + [r for r in fx if r.id not in ids]
    p = _write(merged)
    log.info("corpus seeded: %d fixture rows, %d total -> %s", len(fx), len(merged), p)
    return p, len(merged)


def redact(text: str, names: list[str] | None = None, companies: list[str] | None = None) -> str:
    """People, companies, domains, URLs and emails out; the shape of the message stays."""
    out = _URL.sub("[link]", text or "")
    out = _EMAIL.sub("[email]", out)
    for n in sorted({n for n in (companies or []) if n and len(n) > 2}, key=len, reverse=True):
        out = re.sub(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", "[company]", out, flags=re.IGNORECASE)
    for n in sorted({n for n in (names or []) if n and len(n) > 2}, key=len, reverse=True):
        out = re.sub(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", "[name]", out)
        first = n.split()[0]
        if len(first) > 2 and first[:1].isupper():
            out = re.sub(r"(?<![\w-])" + re.escape(first) + r"(?![\w-])", "[name]", out)
    return out


def append_from_outcomes(store: Any = None, path: Path | None = None) -> int:
    """Nightly: every draft with a sent/replied/meeting outcome that is not in the corpus yet, redacted. Returns rows added."""
    from ara.facts.store import get_store
    from ara.feedback.outcomes import outcomes_by_draft
    store = store if store is not None else get_store()
    rows = load_corpus(path)
    have = {r.id for r in rows}
    outcomes = outcomes_by_draft(store)
    added = 0
    for d in store.drafts():
        outs = outcomes.get(d.id) or set()
        if "sent" not in outs:
            continue
        rid = stable_id("corpus", d.id)
        if rid in have:
            continue
        acct = store.get_account(d.account_domain)
        contact = store.get_contact(d.contact_id) if hasattr(store, "get_contact") else None
        companies = [d.account_domain, d.account_domain.split(".")[0]]
        if acct and acct.name:
            companies += [acct.name] + acct.aliases
        names = [contact.name] if contact else []
        outcome = "meeting" if "meeting" in outs else ("replied" if "replied" in outs else "sent")
        rows.append(CorpusRow(id=rid, rep_id=d.rep_id, channel="email" if d.format in EMAIL_FAMILY else "linkedin", format=d.format,
                              variant=d.variant, persona=d.persona or (contact.buying_role if contact else None),
                              signal_cls=(d.checks or {}).get("lead_signal_cls") if isinstance(d.checks, dict) else None,
                              industry=(acct.industries[0] if acct and acct.industries else None),
                              body_redacted=redact(d.body, names, companies), outcome=outcome, sent_at=d.created_at))
        added += 1
    if added:
        _write(rows, path)
    log.info("corpus append: +%d rows (%d total)", added, len(rows))
    return added


# ---------- aggregates ----------

def _match(r: CorpusRow, signal_cls: str | None, persona: str | None, fmt: str | None, channel: str | None) -> bool:
    if signal_cls and (r.signal_cls or "") != signal_cls:
        return False
    if persona and (r.persona or "").lower() != persona.lower():
        return False
    if fmt and r.format != fmt:
        return False
    if channel and r.channel != channel:
        return False
    return True


def _rate_line(what: str, rows_in: list[CorpusRow], rows_out: list[CorpusRow], metric: str) -> dict[str, Any] | None:
    win = {"replied", "meeting"} if metric == "replied" else {"meeting"}
    n1, n2 = len(rows_in), len(rows_out)
    if n1 < MIN_HINT_N or n2 < MIN_HINT_N:
        return None
    x1 = sum(1 for r in rows_in if r.outcome in win)
    x2 = sum(1 for r in rows_out if r.outcome in win)
    z, p = two_proportion_z(x1, n1, x2, n2)
    r1, r2 = x1 / n1, x2 / n2
    if r2 == 0 or r1 == 0:
        lift = None
    else:
        lift = round(r1 / r2, 1)
    noun = "replies" if metric == "replied" else "meetings"
    if lift is None:
        text = f"{what} got {r1:.0%} {noun} vs {r2:.0%} for the rest (n={n1})"
    elif lift >= 1:
        text = f"{what} got {lift}x more {noun} than the rest (n={n1})"
    else:
        text = f"{what} got {round(1 / lift, 1)}x fewer {noun} than the rest (n={n1})"
    return {"text": text, "metric": metric, "n": n1, "n_rest": n2, "rate": round(r1, 3), "rate_rest": round(r2, 3), "lift": lift,
            "z": z, "p": p, "label": label(n1, p), "direction": "up" if r1 >= r2 else "down"}


def hints(signal_cls: str | None = None, persona: str | None = None, fmt: str | None = None, channel: str | None = None,
          rows: list[CorpusRow] | None = None, k: int = 3) -> list[dict[str, Any]]:
    """Up to k one-line findings for this slice, most significant first. Aggregates only."""
    rows = rows if rows is not None else load_corpus()
    if not rows:
        return []
    channel = channel or ("email" if fmt in EMAIL_FAMILY else ("linkedin" if fmt else None))
    persona_word = {"champion": "champions", "economic_buyer": "economic buyers", "technical_evaluator": "technical evaluators",
                    "blocker": "blockers", "adjacent": "adjacent teams"}.get((persona or "").lower(), persona or "")
    out: list[dict[str, Any]] = []
    slices: list[tuple[str, dict[str, Any]]] = []
    if signal_cls and persona:
        slices.append((f"messages opening on {SIGNAL_WORDS.get(signal_cls, signal_cls.replace('_', ' '))} to {persona_word}",
                       dict(signal_cls=signal_cls, persona=persona, channel=channel)))
    if signal_cls:
        slices.append((f"messages opening on {SIGNAL_WORDS.get(signal_cls, signal_cls.replace('_', ' '))}",
                       dict(signal_cls=signal_cls, channel=channel)))
    if persona:
        slices.append((f"messages to {persona_word}", dict(persona=persona, channel=channel)))
    if fmt:
        slices.append((f"{fmt.replace('_', ' ')}s", dict(fmt=fmt)))
    if channel and not fmt:
        slices.append((f"{channel} messages", dict(channel=channel)))
    for what, sel in slices:
        inside = [r for r in rows if _match(r, sel.get("signal_cls"), sel.get("persona"), sel.get("fmt"), sel.get("channel"))]
        rest = [r for r in rows if r not in inside]
        for metric in ("replied", "meeting"):
            h = _rate_line(what, inside, rest, metric)
            if h:
                out.append(h)
    out.sort(key=lambda h: (h["label"] == "insufficient", h["p"] if h["p"] is not None else 1.0))
    return out[:k]


def team_examples(signal_cls: str | None = None, persona: str | None = None, fmt: str | None = None, k: int = 2,
                  rows: list[CorpusRow] | None = None, exclude_rep: str | None = None) -> list[CorpusRow]:
    """Redacted rows that converted (meeting first, then replied) closest to this slice: for the drafter's
    'WHAT CONVERTED (team, shape only)' block. Never the drafting rep's own rows (those are exemplars already)."""
    rows = rows if rows is not None else load_corpus()
    won = [r for r in rows if r.outcome in ("replied", "meeting") and (not exclude_rep or r.rep_id != exclude_rep)]
    channel = "email" if fmt in EMAIL_FAMILY else ("linkedin" if fmt else None)

    def score(r: CorpusRow) -> tuple[float, float, float, float, str]:
        return ((2.0 if fmt and r.format == fmt else (1.0 if channel and r.channel == channel else 0.0)),
                1.0 if signal_cls and r.signal_cls == signal_cls else 0.0,
                1.0 if persona and (r.persona or "").lower() == persona.lower() else 0.0,
                2.0 if r.outcome == "meeting" else 1.0, r.sent_at)
    won.sort(key=score, reverse=True)
    return won[:k]


def stats(rows: list[CorpusRow] | None = None) -> dict[str, Any]:
    rows = rows if rows is not None else load_corpus()
    by_outcome: dict[str, int] = {}
    reps: set[str] = set()
    for r in rows:
        by_outcome[r.outcome] = by_outcome.get(r.outcome, 0) + 1
        reps.add(r.rep_id)
    return {"rows": len(rows), "reps": len(reps), "by_outcome": by_outcome, "updated_at": now_iso()}
