"""Attach an account's Sumble profile to its committed sample and static export without rerunning the whole pipeline.

`ara sumble <domain> --export` uses this after the (cached) Sumble fetch:
  1. samples/<domain>/sumble.json        the profile (what ara.api.tech_stack_for and the plan read)
  2. Sumble job-post signals             quote cut from the job description by code, verified, then the strict judge
                                         (one Claude call); merged into samples/<domain>/signals.json
  3. Sumble facts                        merged into samples/<domain>/facts.json (same ids replace)
  4. web/public/data/accounts/<domain>/brief.json and brief.md, samples/<domain>/brief.md
                                         facts, signals and the "tech_stack" view added; everything else left as it was
  5. web/public/data/accounts/<domain>/plan.json
                                         the break-in plan rebuilt (targets, why-now, stack block, prose)
Costs: zero Sumble credits beyond the fetch; one Claude judge call; one plan rebuild (one Claude call + voice rewrites).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from ara.config import settings
from ara.schemas import Account, Fact, Signal

log = logging.getLogger(__name__)

__all__ = ["attach_to_sample", "attach_to_static", "insert_md_sections", "merge_by_id", "sumble_signals"]

STATIC = settings.root / "web" / "public" / "data" / "accounts"


def sumble_signals(account: Account, prof: Any, run_id: str, judge: bool = True) -> list[Signal]:
    """Verified, judged signals from the profile's job posts (the same path find_signals uses in a full run)."""
    from ara.researchers.signals import _dedupe, _to_signal, judge_candidates, load_taxonomy
    from ara.researchers.sumble import job_candidates
    tax = load_taxonomy()
    cands = _dedupe([c for c in job_candidates(account, tax, prof) if c.verify()])
    if not cands:
        return []
    if judge:
        cands = [c for c in judge_candidates(cands, tax, account) if c.relevant]
    else:
        for c in cands:
            c.strength = 1
    return [_to_signal(c, tax[c.cls], account, run_id) for c in cands]


def merge_by_id(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = {x["id"] for x in new}
    return [x for x in old if x.get("id") not in ids] + new


def insert_md_sections(md: str, stack_md: str, new_signals_md: str) -> str:
    """Put the Tech stack section before '## Signals' and the new signal blocks at the top of that section.
    Idempotent: an existing Tech stack section is replaced."""
    head = "## Tech stack (Sumble)"
    if head in md:
        a = md.index(head)
        b = md.find("\n## ", a + len(head))
        md = md[:a] + md[b + 1:] if b != -1 else md[:a]
    anchor = "## Signals\n"
    if anchor not in md:
        return md.rstrip() + "\n\n" + stack_md
    i = md.index(anchor)
    sig_body = md[i + len(anchor):]
    if new_signals_md:
        sig_body = "\n" + new_signals_md.strip() + "\n" + sig_body
    return md[:i] + (stack_md + "\n" if stack_md else "") + anchor + sig_body


def _signals_md(account: Account, sigs: list[Signal]) -> str:
    from ara.render import render_brief_md
    md = render_brief_md({"account": account.model_dump(), "signals": [s.model_dump() for s in sigs]})
    if "## Signals\n" not in md:
        return ""
    body = md.split("## Signals\n", 1)[1]
    end = body.find("\n## ")
    body = body[:end] if end != -1 else body
    return body.strip() if "### " in body else ""


def _load(p: Path, default: Any) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
    except json.JSONDecodeError:
        return default


def attach_to_sample(domain: str, prof: Any, sigs: list[Signal], facts: list[Fact]) -> dict[str, int]:
    from ara.researchers.sumble import save_profile
    d = settings.root / "samples" / domain
    if not d.is_dir():
        return {}
    save_profile(prof, also_samples=True)
    sig_rows = merge_by_id(_load(d / "signals.json", []), [s.model_dump() for s in sigs])
    (d / "signals.json").write_text(json.dumps(sig_rows, indent=2, default=str), encoding="utf-8")
    fact_rows = merge_by_id(_load(d / "facts.json", []), [f.model_dump() for f in facts])
    (d / "facts.json").write_text(json.dumps(fact_rows, indent=2, default=str), encoding="utf-8")
    return {"signals": len(sig_rows), "facts": len(fact_rows)}


def attach_to_static(domain: str, account: Account, prof: Any, sigs: list[Signal], facts: list[Fact],
                     plan: bool = True, plan_rep: str = "admin") -> dict[str, int]:
    """Patch the static brief (JSON + Markdown) in place and rebuild the plan. Returns bytes written per file."""
    from ara.researchers.sumble import stack_view, tech_stack_md
    from ara.schemas import Contact
    from ara.static_slim import dumps
    written: dict[str, int] = {}
    bj = STATIC / domain / "brief.json"
    view = None
    if bj.exists():
        brief = json.loads(bj.read_text(encoding="utf-8"))
        brief["facts"] = merge_by_id(brief.get("facts") or [], [f.model_dump() for f in facts])
        brief["signals"] = merge_by_id(brief.get("signals") or [], [s.model_dump() for s in sigs])
        contacts = []
        for c in brief.get("contacts") or []:
            try:
                contacts.append(Contact.model_validate(c))
            except ValueError:
                continue
        view = stack_view(prof, contacts)
        brief["tech_stack"] = view
        bj.write_text(dumps(brief), encoding="utf-8")
        written[str(bj.relative_to(settings.root))] = bj.stat().st_size
    view = view or stack_view(prof)
    stack_md = tech_stack_md(view)
    sig_md = _signals_md(account, sigs)
    for md_path in (STATIC / domain / "brief.md", settings.root / "samples" / domain / "brief.md"):
        if md_path.exists():
            md_path.write_text(insert_md_sections(md_path.read_text(encoding="utf-8"), stack_md, sig_md), encoding="utf-8")
            written[str(md_path.relative_to(settings.root))] = md_path.stat().st_size
    if plan:
        from ara.breakin.plan import build_breakin_plan
        p = build_breakin_plan(domain, plan_rep)
        out = STATIC / domain / "plan.json"
        out.write_text(json.dumps(p, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
        written[str(out.relative_to(settings.root))] = out.stat().st_size
    return written
