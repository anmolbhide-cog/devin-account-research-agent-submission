"""Stylometric features and the voice-distance check. Pure Python, no model, no network, no cost.

Features (all computed the same way for a rep's corpus and for a candidate draft): sentence length, word length,
contraction rate, exclamation rate, question rate, first-person rate, paragraph count, word count, greeting form,
sign-off form. z-scores use the style card's means and sds; every sd has a floor so a one-email card cannot explode.
Nothing here is inferred beyond the regexes that find greetings, sign-offs and quoted replies.
"""
from __future__ import annotations

import re
import statistics
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from ara.drafting.voice.style_card import StyleCard

__all__ = [
    "FEATURES",
    "SD_FLOORS",
    "Z_LIMIT",
    "greeting_of",
    "signoff_of",
    "split_signature",
    "strip_quoted",
    "stylometrics",
    "voice_distance",
]

Z_LIMIT = 2.5
FEATURES = ["avg_sentence_len", "avg_word_len", "contraction_rate", "exclamation_rate", "question_rate",
            "first_person_rate", "paragraph_count", "word_count"]
SD_FLOORS: dict[str, float] = {
    "avg_sentence_len": 4.0, "avg_word_len": 0.5, "contraction_rate": 0.03, "exclamation_rate": 0.15,
    "question_rate": 0.15, "first_person_rate": 0.03, "paragraph_count": 1.0, "word_count": 20.0,
}

_CONTRACTION = re.compile(r"\b\w+'(s|re|ve|ll|d|m|t)\b|\bcan't\b|\bwon't\b", re.IGNORECASE)
_FIRST_PERSON = re.compile(r"\b(i|i'm|i've|i'll|i'd|me|my|mine|we|we're|we've|we'll|our|ours|us)\b", re.IGNORECASE)
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’.-]*")
_GREETING = re.compile(r"^\s*(hi|hey|hello|hiya|dear|good (morning|afternoon|evening)|yo|morning|afternoon)\b[^\n]{0,40}$", re.IGNORECASE)
_SIGNOFF = re.compile(r"^\s*(?:-{1,2}\s*\w[^\n]{0,40}|(?:best|thanks|thank you|cheers|regards|kind regards|warm regards|"
                      r"sincerely|talk soon|appreciate it|take care|all the best|many thanks|yours)\b[^\n]{0,40})$", re.IGNORECASE)
_FORM_LEXICON = {"hi", "hey", "hello", "hiya", "dear", "good", "morning", "afternoon", "evening", "yo", "best", "thanks",
                 "thank", "you", "cheers", "regards", "kind", "warm", "sincerely", "talk", "soon", "appreciate", "it", "take",
                 "care", "all", "the", "many", "yours", "team", "there", "everyone", "folks"}
_QUOTED_HDR = re.compile(r"^(On .{5,120} wrote:|From: .+|-----Original Message-----|_{10,}|>)", re.MULTILINE)


def strip_quoted(text: str) -> str:
    """Drop quoted replies: everything from the first 'On ... wrote:' / 'From:' header or '>' line onward."""
    m = _QUOTED_HDR.search(text)
    return text[: m.start()].rstrip() if m else text


def split_signature(text: str) -> tuple[str, str | None]:
    """Return (body without the sign-off block, sign-off line) using a trailing-lines scan."""
    lines = text.rstrip().split("\n")
    # explicit signature separator
    for i, ln in enumerate(lines):
        if ln.strip() == "--":
            return "\n".join(lines[:i]).rstrip(), (lines[i + 1].strip() if i + 1 < len(lines) else "--")
    # scan the last 4 non-empty lines for a sign-off
    idx = [i for i, ln in enumerate(lines) if ln.strip()]
    for i in reversed(idx[-4:]):
        if _SIGNOFF.match(lines[i]) and i > 0:
            return "\n".join(lines[:i]).rstrip(), lines[i].strip()
    return text.rstrip(), None


def greeting_of(text: str) -> str | None:
    for ln in text.lstrip().split("\n")[:2]:
        if _GREETING.match(ln):
            return _normalize_form(ln)
    return None


def signoff_of(text: str) -> str | None:
    _, s = split_signature(text)
    return _normalize_form(s) if s else None


def _normalize_form(line: str) -> str:
    """'Hi Priya,' -> 'hi <name>,' ; '- Anmol' -> '- <name>' ; 'Best, Anmol' -> 'best, <name>'."""
    out = []
    for w in line.strip().split():
        core = w.strip(",.!:;")
        if core.lower() in _FORM_LEXICON or not core or not core[0].isupper():
            out.append(w.lower())
        else:
            out.append("<name>" + w[len(core):])
    s = " ".join(out)
    s = re.sub(r"(<name>)(\s<name>)+", "<name>", s)
    return s


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n{2,}", text.strip())
    return [p.strip() for p in parts if p.strip() and _WORD.search(p)]


def stylometrics(text: str) -> dict[str, Any]:
    """Features of one text (a draft or one sent email). Quoted replies are stripped; the sign-off is detected
    but excluded from the sentence stats."""
    text = strip_quoted(text or "")
    greeting = greeting_of(text)
    body, signoff = split_signature(text)
    sents = _sentences(body)
    words = _WORD.findall(body)
    n_w = max(1, len(words))
    n_s = max(1, len(sents))
    paragraphs = [p for p in re.split(r"\n\s*\n", body.strip()) if p.strip()]
    return {
        "avg_sentence_len": len(words) / n_s if sents else 0.0,
        "avg_word_len": (sum(len(w.strip(".'’")) for w in words) / n_w) if words else 0.0,
        "contraction_rate": len(_CONTRACTION.findall(body)) / n_w,
        "exclamation_rate": body.count("!") / n_s,
        "question_rate": body.count("?") / n_s,
        "first_person_rate": len(_FIRST_PERSON.findall(body)) / n_w,
        "paragraph_count": float(len(paragraphs)),
        "word_count": float(len(words)),
        "sentence_count": float(len(sents)),
        "greeting": greeting,
        "signoff": _normalize_form(signoff) if signoff else None,
    }


def _mean_sd(values: list[float], floor: float) -> tuple[float, float]:
    if not values:
        return 0.0, floor
    mean = statistics.fmean(values)
    sd = statistics.stdev(values) if len(values) > 1 else 0.0
    return mean, max(sd, floor)


def voice_distance(text: str, card: StyleCard) -> dict[str, Any]:
    """z per feature against the card; passed when every |z| <= Z_LIMIT.

    Greeting / sign-off are categorical: 0 when the text's form is one the rep uses (or the rep has none on record),
    1.5 when the text has none but the rep usually does, 3.0 when the form is one the rep never uses.
    """
    m = stylometrics(text)
    means = card.mean_map()
    sds = card.sd_map()
    z: dict[str, float] = {}
    for f in FEATURES:
        z[f] = (m[f] - means[f]) / max(sds.get(f, SD_FLOORS[f]), SD_FLOORS[f])
    z["greeting_match"] = _form_z(m["greeting"], card.greeting_forms)
    z["signoff_match"] = _form_z(m["signoff"], card.signoff_forms)
    max_abs = max(abs(v) for v in z.values()) if z else 0.0
    violations = [f"{k}: z={v:+.1f} (draft {m.get(k, m.get('greeting') if k == 'greeting_match' else m.get('signoff'))!s}, "
                  f"rep {means.get(k, card.greeting_forms if k == 'greeting_match' else card.signoff_forms)!s})"
                  for k, v in z.items() if abs(v) > Z_LIMIT]
    return {"z": {k: round(v, 2) for k, v in z.items()}, "max_abs_z": round(max_abs, 2), "passed": max_abs <= Z_LIMIT,
            "violations": violations, "features": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in m.items()}}


def _form_z(form: str | None, rep_forms: list[str]) -> float:
    if not rep_forms:
        return 0.0
    if form is None:
        return 1.5
    return 0.0 if form in rep_forms else 3.0


def corpus_stats(emails: list[str]) -> dict[str, Any]:
    """Means and sds over a corpus (used by style_card.build_style_card)."""
    rows = [stylometrics(e) for e in emails]
    means: dict[str, float] = {}
    sds: dict[str, float] = {}
    for f in FEATURES:
        means[f], sds[f] = _mean_sd([r[f] for r in rows], SD_FLOORS[f])
    greetings = [r["greeting"] for r in rows if r["greeting"]]
    signoffs = [r["signoff"] for r in rows if r["signoff"]]
    return {"means": means, "sds": sds,
            "greeting_forms": _top_forms(greetings), "signoff_forms": _top_forms(signoffs), "rows": rows}


def _top_forms(forms: list[str], k: int = 4) -> list[str]:
    counts: dict[str, int] = {}
    for f in forms:
        counts[f] = counts.get(f, 0) + 1
    return [f for f, _ in sorted(counts.items(), key=lambda x: -x[1])[:k]]
