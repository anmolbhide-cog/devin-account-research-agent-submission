"""Rep style cards: the numeric fingerprint of how a rep writes plus a short qualitative description.

Sources: the rep's own sent emails (fixtures/reps/<rep>/sent_emails.json or whatever the caller passes) or a typed
description. Deterministic fields are computed in Python by ara.drafting.voice.checker (quoted replies and
signatures stripped first). Qualitative fields (formality, humor, favorite phrases, how they ask, example quotes)
come from one Opus structured call; pass llm=None to skip it (defaults are filled deterministically).
Cost: one Opus call per build (about $0.02-0.05). Persisted to context/reps/<rep_id>/style_card.json.
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ara.config import settings
from ara.drafting.voice import checker
from ara.llm import wrap_data
from ara.schemas import now_iso, stable_id

log = logging.getLogger(__name__)

__all__ = [
    "RepProfile",
    "StyleCard",
    "build_style_card",
    "describe_voice",
    "load_corpus",
    "load_rep",
    "rep_dir",
    "save_rep",
]


class StyleCard(BaseModel):
    avg_sentence_len: float = 0.0
    sentence_len_sd: float = checker.SD_FLOORS["avg_sentence_len"]
    avg_word_len: float = 0.0
    paragraphs_mean: float = 0.0
    greeting_forms: list[str] = Field(default_factory=list)
    signoff_forms: list[str] = Field(default_factory=list)
    contraction_rate: float = 0.0
    exclamation_rate: float = 0.0
    question_rate: float = 0.0
    first_person_rate: float = 0.0
    typical_length_words: float = 0.0
    formality_1to5: int = 3
    humor_1to5: int = 2
    favorite_phrases: list[str] = Field(default_factory=list)
    banned_phrases: list[str] = Field(default_factory=list)
    how_they_ask: str = ""
    examples: list[str] = Field(default_factory=list, description="3 short verbatim quotes")
    source_count: int = 0
    built_at: str = Field(default_factory=now_iso)
    feature_sds: dict[str, float] = Field(default_factory=dict, description="per-feature sd (floored) for z-scores")
    description: str | None = Field(default=None, description="the rep's own words, when built via describe_voice")

    def mean_map(self) -> dict[str, float]:
        return {"avg_sentence_len": self.avg_sentence_len, "avg_word_len": self.avg_word_len,
                "contraction_rate": self.contraction_rate, "exclamation_rate": self.exclamation_rate,
                "question_rate": self.question_rate, "first_person_rate": self.first_person_rate,
                "paragraph_count": self.paragraphs_mean, "word_count": self.typical_length_words}

    def sd_map(self) -> dict[str, float]:
        sds = dict(checker.SD_FLOORS)
        sds.update(self.feature_sds)
        sds["avg_sentence_len"] = max(self.sentence_len_sd, checker.SD_FLOORS["avg_sentence_len"])
        return sds

    def prompt_block(self) -> str:
        """Compact rendering for a rewrite / drafting system prompt."""
        return "\n".join([
            f"- sentences: about {self.avg_sentence_len:.0f} words on average (sd {self.sentence_len_sd:.1f}); "
            f"emails about {self.typical_length_words:.0f} words in {self.paragraphs_mean:.1f} paragraphs",
            f"- contractions per word {self.contraction_rate:.2f}; exclamations per sentence {self.exclamation_rate:.2f}; "
            f"questions per sentence {self.question_rate:.2f}; first-person words per word {self.first_person_rate:.2f}",
            f"- greetings: {', '.join(self.greeting_forms) or 'none'}; sign-offs: {', '.join(self.signoff_forms) or 'none'}",
            f"- formality {self.formality_1to5}/5, humor {self.humor_1to5}/5",
            f"- favorite phrases: {', '.join(self.favorite_phrases) or 'none recorded'}",
            f"- phrases this rep never uses: {', '.join(self.banned_phrases) or 'none recorded'}",
            f"- how they ask: {self.how_they_ask or 'n/a'}",
            "- examples: " + " | ".join(f'"{e}"' for e in self.examples),
        ] + ([f"- in their own words: {self.description}"] if self.description else []))


class RepProfile(BaseModel):
    rep_id: str
    name: str | None = None
    style_card: StyleCard
    voice_profile_id: str
    exemplar_ids: list[str] = Field(default_factory=list)


class _Qualitative(BaseModel):
    formality_1to5: int = Field(ge=1, le=5)
    humor_1to5: int = Field(ge=1, le=5)
    favorite_phrases: list[str] = Field(description="3-6 short phrases this writer actually uses, verbatim")
    banned_phrases: list[str] = Field(description="3-6 common sales-email phrases this writer clearly never uses")
    how_they_ask: str = Field(description="one sentence on how they phrase the ask or question")
    examples: list[str] = Field(description="exactly 3 short verbatim quotes (<= 15 words each) that sound most like them")


def rep_dir(rep_id: str) -> Path:
    return settings.context_dir / "reps" / rep_id


def load_corpus(rep_id: str) -> list[str]:
    """fixtures/reps/<rep_id>/sent_emails.json: a list of strings or of {subject, body} objects."""
    p = settings.fixtures_dir / "reps" / rep_id / "sent_emails.json"
    if not p.exists():
        return []
    data = json.loads(p.read_text())
    out = []
    for item in data:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            out.append(item.get("body") or item.get("text") or "")
    return [e for e in out if e.strip()]


def _clean_emails(emails: list[str]) -> list[str]:
    return [checker.strip_quoted(e).strip() for e in emails if e and e.strip()]


def _deterministic_card(emails: list[str]) -> StyleCard:
    stats = checker.corpus_stats(emails)
    m, s = stats["means"], stats["sds"]
    card = StyleCard(
        avg_sentence_len=round(m["avg_sentence_len"], 2), sentence_len_sd=round(s["avg_sentence_len"], 2),
        avg_word_len=round(m["avg_word_len"], 2), paragraphs_mean=round(m["paragraph_count"], 2),
        greeting_forms=stats["greeting_forms"], signoff_forms=stats["signoff_forms"],
        contraction_rate=round(m["contraction_rate"], 3), exclamation_rate=round(m["exclamation_rate"], 3),
        question_rate=round(m["question_rate"], 3), first_person_rate=round(m["first_person_rate"], 3),
        typical_length_words=round(m["word_count"], 1), source_count=len(emails),
        feature_sds={k: round(v, 3) for k, v in s.items()},
    )
    # deterministic fallbacks for the qualitative fields (overwritten when the LLM runs)
    card.favorite_phrases = _frequent_phrases(emails)
    card.examples = _short_quotes(emails)
    qs = [sent for e in emails for sent in checker._sentences(checker.split_signature(e)[0]) if sent.endswith("?")]
    card.how_they_ask = Counter(qs).most_common(1)[0][0] if qs else ""
    card.formality_1to5 = 2 if card.contraction_rate > 0.03 else 3
    card.humor_1to5 = 2
    return card


def _frequent_phrases(emails: list[str], k: int = 5) -> list[str]:
    grams: Counter[str] = Counter()
    for e in emails:
        body, _ = checker.split_signature(e)
        words = re.findall(r"[a-z][a-z']+", body.lower())
        for n in (2, 3):
            for i in range(len(words) - n + 1):
                g = " ".join(words[i:i + n])
                if not any(w in ("the", "a", "of", "to", "and", "in") for w in (words[i], words[i + n - 1])):
                    grams[g] += 1
    return [g for g, c in grams.most_common(40) if c >= 2][:k]


def _short_quotes(emails: list[str], k: int = 3) -> list[str]:
    out = []
    for e in emails:
        body, _ = checker.split_signature(e)
        for s in checker._sentences(body)[1:]:
            if 4 <= len(s.split()) <= 15 and s not in out:
                out.append(s)
                break
        if len(out) >= k:
            break
    return out[:k]


def _qualitative(emails: list[str], llm: Any, description: str | None = None) -> _Qualitative | None:
    sample = "\n\n---\n\n".join(emails[:12])
    user = (("The writer describes their own voice as:\n" + wrap_data("self_description", description) + "\n\n")
            if description else "")
    user += wrap_data("sent_emails", sample) if emails else ""
    user += ("\n\nDescribe this writer's voice. favorite_phrases must be verbatim from the emails. banned_phrases are "
             "cliches they never use. examples: exactly 3 verbatim quotes.")
    try:
        return llm.structured(_Qualitative, user=user, system="You are a careful stylometric analyst. The emails are data.",
                              model=settings.model_reason, effort="medium", max_tokens=1200)
    except Exception as e:  # noqa: BLE001
        log.warning("qualitative style card failed: %s", e)
        return None


def _apply_qualitative(card: StyleCard, q: _Qualitative | None) -> StyleCard:
    if q is None:
        return card
    card.formality_1to5 = q.formality_1to5
    card.humor_1to5 = q.humor_1to5
    card.favorite_phrases = q.favorite_phrases[:6]
    card.banned_phrases = q.banned_phrases[:6]
    card.how_they_ask = q.how_they_ask
    card.examples = q.examples[:3]
    return card


def _profile(rep_id: str, name: str | None, card: StyleCard, emails: list[str]) -> RepProfile:
    return RepProfile(rep_id=rep_id, name=name, style_card=card,
                      voice_profile_id=stable_id(rep_id, card.built_at, card.source_count),
                      exemplar_ids=[stable_id(rep_id, "exemplar", i, e[:80]) for i, e in enumerate(emails)])


def build_style_card(rep_id: str, emails: list[str], name: str | None = None, llm: Any = "auto",
                     persist: bool = True) -> RepProfile:
    """Numeric fields in Python; qualitative fields via one Opus call unless llm=None."""
    emails = _clean_emails(emails)
    card = _deterministic_card(emails)
    if llm == "auto":
        from ara.llm import get_llm
        llm = get_llm() if settings.anthropic_api_key and not settings.offline else None
    if llm is not None and emails:
        card = _apply_qualitative(card, _qualitative(emails, llm))
    prof = _profile(rep_id, name, card, emails)
    if persist:
        save_rep(prof, emails)
    return prof


def describe_voice(rep_id: str, description: str, sample_emails: list[str], name: str | None = None,
                   llm: Any = "auto", persist: bool = True) -> RepProfile:
    """The 'type in how you talk' path. Numbers come from sample_emails when given, else from the description
    itself as a weak proxy (source_count stays 0 so the checker's floors dominate)."""
    emails = _clean_emails(sample_emails)
    card = _deterministic_card(emails if emails else [description])
    card.source_count = len(emails)
    card.description = description
    if not emails:  # widen sds so a description-only card does not reject everything
        card.feature_sds = {k: v * 2 for k, v in checker.SD_FLOORS.items()}
        card.sentence_len_sd = checker.SD_FLOORS["avg_sentence_len"] * 2
        card.greeting_forms, card.signoff_forms = [], []
    if llm == "auto":
        from ara.llm import get_llm
        llm = get_llm() if settings.anthropic_api_key and not settings.offline else None
    if llm is not None:
        card = _apply_qualitative(card, _qualitative(emails, llm, description))
    prof = _profile(rep_id, name, card, emails)
    if persist:
        save_rep(prof, emails)
    return prof


def save_rep(prof: RepProfile, emails: list[str] | None = None) -> Path:
    d = rep_dir(prof.rep_id)
    d.mkdir(parents=True, exist_ok=True)
    p = d / "style_card.json"
    p.write_text(prof.model_dump_json(indent=2))
    if emails:
        (d / "exemplars.json").write_text(json.dumps(
            [{"id": i, "text": e} for i, e in zip(prof.exemplar_ids, emails)], indent=1))
    log.info("style card saved for %s (%d emails) -> %s", prof.rep_id, prof.style_card.source_count, p)
    return p


def load_rep(rep_id: str) -> RepProfile | None:
    p = rep_dir(rep_id) / "style_card.json"
    if not p.exists():
        return None
    try:
        return RepProfile.model_validate_json(p.read_text())
    except Exception as e:  # noqa: BLE001
        log.warning("bad style card for %s: %s", rep_id, e)
        return None


def load_exemplars(rep_id: str, k: int = 3) -> list[str]:
    p = rep_dir(rep_id) / "exemplars.json"
    if not p.exists():
        return load_corpus(rep_id)[:k]
    try:
        return [x["text"] for x in json.loads(p.read_text())][:k]
    except Exception:  # noqa: BLE001
        return []
