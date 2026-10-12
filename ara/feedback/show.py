"""Markdown summary of what the agent has learned for one rep: rules, accepted examples, A/B cells, call findings.

Sources: context/reps/<rep_id>/rules.yaml and the fact store. Costs: none. Inferred: nothing.
"""
from __future__ import annotations

from typing import Any

from ara.feedback.outcomes import ab_report, call_feature_report
from ara.feedback.retrieval import accepted_examples
from ara.feedback.rules import load_rules

__all__ = ["summary"]


def _fmt(v: Any) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def summary(rep_id: str, store: Any = None) -> str:
    from ara.facts.store import get_store

    store = store if store is not None else get_store()
    rules = load_rules(rep_id)
    active = [r for r in rules if r.status == "active"]
    cand = [r for r in rules if r.status == "candidate"]
    retired = [r for r in rules if r.status == "retired"]
    lines = [f"# Learning summary for {rep_id}", ""]
    lines.append(f"## Rules ({len(active)} active, {len(cand)} candidate, {len(retired)} retired)")
    for r in active:
        lines.append(f"- [active] {r.text} (scope {r.scope}{':' + r.scope_id if r.scope_id and r.scope != 'rep' else ''}; "
                     f"support {r.support}/{r.applicable}, contradictions {r.contradictions})")
    for r in cand:
        lines.append(f"- [candidate] {r.text} (support {r.support}/{r.applicable}, contradictions {r.contradictions})")
    if not rules:
        lines.append("- none yet")
    lines.append("")
    ex = accepted_examples(rep_id, None, k=50, store=store)
    lines.append(f"## Accepted examples: {len(ex)}")
    for d in ex[:5]:
        lines.append(f"- {d.format}/{d.variant} to {d.contact_id} ({d.account_domain}, {d.created_at[:10]})"
                     + (" [rep-edited]" if (d.checks or {}).get('edited_by_rep') else ""))
    lines.append("")
    ab = ab_report(store, rep_id)
    lines.append("## A/B cells (reply rate given sent)")
    lines.append("| variant | format | drafts | sent | replied | meeting | reply rate | p | label |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for key in ab["ranked"]:
        c = ab["cells"][key]
        lines.append(f"| {c['variant']} | {c['format']} | {c['drafts']} | {c['sent']} | {c['replied']} | {c['meeting']} | "
                     f"{_fmt(c['reply_rate'])} | {_fmt(c['p'])} | {c['label']} |")
    if not ab["cells"]:
        lines.append("| (no drafts) | | | | | | | | |")
    lines.append("")
    cf = call_feature_report(store)
    lines.append(f"## Call findings ({cf['n_calls']} extracted calls)")
    lines.append("| feature | with -> booked | without -> booked | odds | p | label |")
    lines.append("|---|---|---|---|---|---|")
    for k, p in cf["patterns"].items():
        lines.append(f"| {k} | {_fmt(p['with_rate'])} | {_fmt(p['without_rate'])} | {_fmt(p['odds_ratio'])} | {_fmt(p['p'])} | {p['label']} |")
    if not cf["patterns"]:
        lines.append("| (no extracted calls) | | | | | |")
    lines.append("")
    lines.append(f"Thresholds: candidate at n >= {cf['thresholds']['candidate_n']}, rule at n >= {cf['thresholds']['rule_n']} "
                 f"and p < {cf['thresholds']['p']}.")
    return "\n".join(lines)
