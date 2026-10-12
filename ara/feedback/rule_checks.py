"""Compile a rep rule's `check` ({kind, args}) into a (Draft, ctx) -> {passed, detail} callable.

Every kind but llm_judge is pure Python (regexes and counts on the body), free and deterministic. llm_judge is one
Haiku yes/no (about $0.0005) and is always advisory: a model opinion never fails a draft on its own.

Rep rules only ever ADD constraints. `violates_global` refuses a check that would require what a global check
forbids (a link, a meeting ask, a banned word, a dash, a second question), so the coach cannot be talked into
"add a Calendly link" and run_checks stays the only gate.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from ara.config import settings
from ara.drafting.checks import LIMITS, _MEETING, _URL, sentence_count, word_count
from ara.schemas import Draft

log = logging.getLogger(__name__)

__all__ = ["KINDS", "compile", "describe", "violates_global", "normalize_check"]

KINDS = ("banned_phrase", "required_phrase", "max_words", "max_sentences", "min_sentences", "max_paragraphs",
         "require_number", "forbid_number", "require_question", "forbid_question", "greeting_form", "signoff_form",
         "regex_forbid", "regex_require", "llm_judge")
_NUMBER = re.compile(r"(?<![\w/])\d[\d,]*(?:\.\d+)?\s*(?:x\b|%|percent|hours?|hrs|days?|weeks?|months?|years?|engineers?|repos?|"
                     r"PRs?|services?|lines?|LOC|people|teams?|minutes?|k\b|m\b|million|billion)?", re.IGNORECASE)
_DASH = re.compile(r"[—–]")
CheckFn = Callable[[Draft, dict[str, Any]], dict[str, Any]]


def _ok(detail: str = "") -> dict[str, Any]:
    return {"passed": True, "detail": detail}


def _fail(detail: str) -> dict[str, Any]:
    return {"passed": False, "detail": detail}


def _text(d: Draft) -> str:
    return (d.subject or "") + "\n" + (d.body or "")


def _phrase_re(p: str) -> re.Pattern[str]:
    return re.compile(r"(?<![\w-])" + re.escape(p.strip().lower()) + r"(?![\w-])")


def _phrases(args: dict[str, Any]) -> list[str]:
    raw = args.get("phrases") or args.get("phrase") or args.get("value") or []
    if isinstance(raw, str):
        raw = [raw]
    return [str(x).strip() for x in raw if str(x).strip()]


def _int(args: dict[str, Any], *keys: str, default: int | None = None) -> int | None:
    for k in keys:
        v = args.get(k)
        if v is not None:
            try:
                return int(v)
            except (TypeError, ValueError):
                continue
    return default


def _body_sans_forms(body: str) -> str:
    """Body without greeting and sign-off lines so a 'max 3 sentences' rule counts what the reader reads."""
    from ara.drafting.voice import checker
    core, _ = checker.split_signature(body or "")
    lines = core.split("\n")
    if lines and checker.greeting_of(core):
        lines = lines[1:]
    return "\n".join(lines)


def normalize_check(check: dict[str, Any] | None) -> dict[str, Any] | None:
    """Coerce a coach-emitted check into {kind, args} with the canonical arg names; None when unusable."""
    if not check or not isinstance(check, dict):
        return None
    kind = str(check.get("kind") or "").strip()
    if kind not in KINDS:
        return None
    args = dict(check.get("args") or {})
    if kind in ("banned_phrase", "required_phrase"):
        ph = _phrases(args)
        if not ph:
            return None
        args = {"phrases": ph}
    elif kind in ("max_words", "max_sentences", "min_sentences", "max_paragraphs"):
        n = _int(args, "n", "max", "min", "value", "limit")
        if n is None or n <= 0:
            return None
        args = {"n": n}
    elif kind in ("greeting_form", "signoff_form"):
        forms = _phrases({"phrases": args.get("forms") or args.get("form") or args.get("value") or []})
        if not forms:
            return None
        args = {"forms": forms}
    elif kind in ("regex_forbid", "regex_require"):
        pat = str(args.get("pattern") or args.get("regex") or args.get("value") or "").strip()
        if not pat:
            return None
        try:
            re.compile(pat)
        except re.error:
            return None
        args = {"pattern": pat, "why": str(args.get("why") or "")}
    elif kind == "llm_judge":
        q = str(args.get("question") or args.get("prompt") or args.get("value") or "").strip()
        if not q:
            return None
        args = {"question": q}
    else:
        args = {}
    return {"kind": kind, "args": args}


def describe(check: dict[str, Any] | None) -> str:
    """Short human label: 'max 3 sentences', 'never: I hope this finds you well'."""
    c = normalize_check(check)
    if not c:
        return "prompt only"
    k, a = c["kind"], c["args"]
    if k == "banned_phrase":
        return "never: " + ", ".join(a["phrases"])
    if k == "required_phrase":
        return "must include: " + ", ".join(a["phrases"])
    if k == "max_words":
        return f"max {a['n']} words"
    if k == "max_sentences":
        return f"max {a['n']} sentences"
    if k == "min_sentences":
        return f"min {a['n']} sentences"
    if k == "max_paragraphs":
        return f"max {a['n']} paragraphs"
    if k == "require_number":
        return "must mention a number"
    if k == "forbid_number":
        return "no numbers"
    if k == "require_question":
        return "must end on a question"
    if k == "forbid_question":
        return "no questions"
    if k == "greeting_form":
        return "greeting: " + " / ".join(a["forms"])
    if k == "signoff_form":
        return "sign-off: " + " / ".join(a["forms"])
    if k == "regex_forbid":
        return "forbid pattern " + a["pattern"]
    if k == "regex_require":
        return "require pattern " + a["pattern"]
    if k == "llm_judge":
        return "judge: " + a["question"][:60]
    return k


def violates_global(check: dict[str, Any] | None, kb: Any = None) -> str | None:
    """Why this check would relax a global check (None when it is a legitimate extra constraint)."""
    c = normalize_check(check)
    if not c:
        return None
    k, a = c["kind"], c["args"]
    banned = {w.lower() for w in (getattr(kb, "banned_words", None) or [])}
    if k in ("required_phrase", "regex_require", "greeting_form", "signoff_form"):
        texts = list(a.get("phrases") or a.get("forms") or []) + ([a["pattern"]] if "pattern" in a else [])
        for t in texts:
            low = t.lower()
            if _URL.search(t) or "calendly" in low or "http" in low or "www." in low:
                return f"'{t}' would add a link; links other than the offer are banned globally"
            if _MEETING.search(t):
                return f"'{t}' is a meeting ask; first touches never ask for a meeting"
            if _DASH.search(t):
                return f"'{t}' contains a dash; em and en dashes are banned in every format"
            hit = next((w for w in banned if _phrase_re(w).search(low)), None)
            if hit:
                return f"'{t}' contains the banned word '{hit}'"
            if k == "required_phrase" and t.count("?") >= 2:
                return f"'{t}' asks two questions; one question max"
    if k == "max_words":
        for fmt, lim in LIMITS.items():
            if "max_words" in lim and a["n"] > lim["max_words"] and False:  # pragma: no cover (narrowing only)
                pass
    return None


def _kind_fn(kind: str, args: dict[str, Any], rule_text: str) -> CheckFn:
    if kind == "banned_phrase":
        pats = [(p, _phrase_re(p)) for p in args["phrases"]]

        def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
            low = _text(d).lower()
            hits = [p for p, r in pats if r.search(low)]
            return _ok() if not hits else _fail("uses: " + ", ".join(hits))
        return fn
    if kind == "required_phrase":
        pats = [(p, _phrase_re(p)) for p in args["phrases"]]

        def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
            low = _text(d).lower()
            return _ok() if any(r.search(low) for _, r in pats) else _fail("missing: " + " or ".join(p for p, _ in pats))
        return fn
    if kind == "max_words":
        def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
            n = word_count(_body_sans_forms(d.body))
            return _ok(f"{n} words") if n <= args["n"] else _fail(f"{n} words > {args['n']}")
        return fn
    if kind in ("max_sentences", "min_sentences"):
        def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
            core = _body_sans_forms(d.body)
            n = sentence_count(core)
            if kind == "max_sentences":
                if n <= args["n"]:
                    return _ok(f"{n} sentences")
                # name the sentences so a retry knows the closing question counts as one
                parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n{2,}", core.strip()) if len(p.split()) > 2]
                listed = "; ".join(f"[{i + 1}] {p[:40]}" for i, p in enumerate(parts[:6]))
                return _fail(f"{n} sentences > {args['n']} (the closing question counts): {listed}")
            return _ok(f"{n} sentences") if n >= args["n"] else _fail(f"{n} sentences < {args['n']}")
        return fn
    if kind == "max_paragraphs":
        def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
            n = len([p for p in re.split(r"\n\s*\n", _body_sans_forms(d.body).strip()) if p.strip()])
            return _ok(f"{n} paragraphs") if n <= args["n"] else _fail(f"{n} paragraphs > {args['n']}")
        return fn
    if kind == "require_number":
        def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
            m = _NUMBER.search(d.body or "")
            return _ok(f"number: {m.group(0).strip()}") if m else _fail("no number in the body")
        return fn
    if kind == "forbid_number":
        def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
            m = _NUMBER.search(d.body or "")
            return _ok() if not m else _fail(f"number present: {m.group(0).strip()}")
        return fn
    if kind == "require_question":
        def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
            return _ok() if "?" in (d.body or "") else _fail("no question in the body")
        return fn
    if kind == "forbid_question":
        def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
            n = (d.body or "").count("?")
            return _ok() if n == 0 else _fail(f"{n} question(s)")
        return fn
    if kind in ("greeting_form", "signoff_form"):
        forms = [f.lower() for f in args["forms"]]

        def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
            from ara.drafting.voice import checker
            got = checker.greeting_of(d.body or "") if kind == "greeting_form" else checker.signoff_of(d.body or "")
            if got is None:
                return _fail(f"no {'greeting' if kind == 'greeting_form' else 'sign-off'} found; want one of {forms}")
            return _ok(got) if got.lower() in forms else _fail(f"'{got}' is not one of {forms}")
        return fn
    if kind in ("regex_forbid", "regex_require"):
        pat = re.compile(args["pattern"], re.IGNORECASE | re.MULTILINE)

        def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
            m = pat.search(_text(d))
            if kind == "regex_forbid":
                return _ok() if not m else _fail(f"matches '{m.group(0)[:40]}'" + (f": {args['why']}" if args.get("why") else ""))
            return _ok(m.group(0)[:40]) if m else _fail(f"pattern not found: {args['pattern']}")
        return fn
    if kind == "llm_judge":
        question = args["question"]

        class _Verdict(BaseModel):
            follows: bool = Field(description="true when the message follows the rule")
            reason: str = Field(description="one line")

        def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
            if settings.offline or not settings.anthropic_api_key:
                return {"passed": True, "detail": "skipped: offline", "skipped": True, "advisory": True}
            from ara.llm import get_llm, wrap_data
            user = (f"Rule: {rule_text}\nQuestion: {question}\n\n" + wrap_data("message", _text(d)) +
                    "\n\nDoes the message follow the rule? Answer follows=true/false with a one-line reason.")
            try:
                res = get_llm().structured(_Verdict, user=user, system="You check an outbound message against one writing rule.",
                                           model=settings.model_fast, effort="low", max_tokens=200)
            except Exception as e:  # noqa: BLE001
                return {"passed": True, "detail": f"skipped: judge error {e}", "skipped": True, "advisory": True}
            if res is None:
                return {"passed": True, "detail": "skipped: no judgement", "skipped": True, "advisory": True}
            return {"passed": res.follows, "detail": res.reason, "advisory": True}
        return fn
    raise ValueError(f"unknown check kind {kind}")


def compile(rule: Any) -> CheckFn | None:  # noqa: A001  (the design names it compile)
    """(Draft, ctx) -> {passed, detail} for a Rule (or dict with `check` and `text`); None when the rule is prompt-only.
    Format scoping is applied here so a rule for linkedin_message never fails an email."""
    check = getattr(rule, "check", None) if not isinstance(rule, dict) else rule.get("check")
    text = getattr(rule, "text", "") if not isinstance(rule, dict) else rule.get("text", "")
    formats = list(getattr(rule, "formats", None) or (rule.get("formats") if isinstance(rule, dict) else None) or [])
    c = normalize_check(check)
    if not c:
        return None
    inner = _kind_fn(c["kind"], c["args"], text)
    advisory = c["kind"] == "llm_judge" or (getattr(rule, "severity", None) or (rule.get("severity") if isinstance(rule, dict) else None)) == "advisory"

    def fn(d: Draft, ctx: dict[str, Any]) -> dict[str, Any]:
        if formats and d.format not in formats:
            return {"passed": True, "detail": f"n/a for {d.format}", "advisory": advisory}
        r = inner(d, ctx)
        r.setdefault("advisory", advisory)
        r["rule"] = text
        return r
    fn.__name__ = f"rep_rule_{c['kind']}"
    return fn
