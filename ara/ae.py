"""Account Director outputs: account plan with a use-case hypothesis per engineering team, pre-call brief,
MEDDPICC pre-fill, and an expansion map. Built deterministically from the run's own data; the only prose is
the point of view already in the fact store. Written by outputs.write_outputs for every run that has contacts.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

__all__ = ["write_ae_outputs", "account_plan_md", "precall_md", "meddpicc_prefill"]

MEDDPICC_KEYS = ["metrics", "economic_buyer", "decision_criteria", "decision_process", "paper_process",
                 "identified_pain", "champion", "competition"]


def _fact(b: dict[str, Any], field: str) -> dict[str, Any] | None:
    return next((f for f in b.get("facts", []) if f["field"] == field), None)


def _teams(b: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    teams: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in b.get("contacts", []):
        key = c.get("sub_department") or c.get("department") or "Unknown"
        teams[key].append(c)
    return dict(sorted(teams.items(), key=lambda kv: -sum(x.get("rank_score", 0) for x in kv[1])))


def account_plan_md(b: dict[str, Any]) -> str:
    a = b.get("account") or {}
    lines = [f"# Account plan: {a.get('name') or a.get('domain')}", ""]
    pov = _fact(b, "company.summary")
    if pov:
        lines += ["## Point of view", "", str(pov["value"]), ""]
    sigs = b.get("signals", [])
    need = [s for s in sigs if s["strength"] >= 3]
    lines += ["## Why now", ""]
    if not need:
        lines.append("No strong current signal. Work the account on fit; watch mode will re-run on change.")
    for s in need[:5]:
        lines.append(f"- **{s['cls']}** ({s['strength']}/5, conf {s['confidence']:.2f}): {s['claim']} [{s['url']}]")
    lines += ["", "## Use-case hypotheses by team", "", "| Team | Leaders | Likely Devin use case | Supporting signal | Proof point |",
              "| --- | --- | --- | --- | --- |"]
    by_use_case: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in sigs:
        if s.get("devin_use_case"):
            by_use_case[s["devin_use_case"]].append(s)
    for team, members in list(_teams(b).items())[:8]:
        leaders = ", ".join(f"{m['name']} ({m['buying_role']})" for m in sorted(members, key=lambda x: -x.get("rank_score", 0))[:3])
        tl = team.lower()
        match = None
        for uc, ss in by_use_case.items():
            ucl = uc.lower()
            if any(w in tl for w in ("cloud", "devops", "platform", "sre")) and any(w in ucl for w in ("upgrade", "migration", "infra", "test", "pipeline")):
                match = (uc, ss[0]); break
            if any(w in tl for w in ("security", "cyber")) and any(w in ucl for w in ("vulnerab", "security", "remediation")):
                match = (uc, ss[0]); break
            if any(w in tl for w in ("data", "ml", "ai", "machine")) and any(w in ucl for w in ("data", "pipeline", "pyspark", "etl", "agent")):
                match = (uc, ss[0]); break
            if any(w in tl for w in ("software", "architecture", "it leadership")) and any(w in ucl for w in ("migration", "modern", "upgrade", "review")):
                match = (uc, ss[0]); break
        if match:
            uc, s = match
            lines.append(f"| {team} | {leaders} | {uc} | {s['cls']} ({s['strength']}/5) | {s.get('proof_point') or ''} |")
        else:
            lines.append(f"| {team} | {leaders} | not yet evidenced | none | |")
    wp = b.get("warm_paths", [])[:3]
    lines += ["", "## Routes in", ""]
    if not wp:
        lines.append("No warm path found; open cold with the champion and ghostwrite the internal forward.")
    for w in wp:
        lines.append(f"- [{w['type']}] {w['score']:.2f} via {w['via']}: {w['route']}")
    lines += ["", "## Recommended opening sequence", ""]
    anchors = [c for c in b.get("contacts", []) if c.get("is_anchor")]
    tmap = {t.get("contact_id"): t for t in b.get("touches", []) if t.get("contact_id")}
    order = sorted(anchors, key=lambda c: (c["buying_role"] != "champion", -c.get("rank_score", 0)))[:5]
    for i, c in enumerate(order, 1):
        st = tmap.get(c["id"], {}).get("status", "clear")
        lines.append(f"{i}. {c['name']}, {c.get('title')} ({c['buying_role']}, touch status {st})")
    return "\n".join(lines) + "\n"


def meddpicc_prefill(b: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {k: {"value": None, "confidence": 0.0, "evidence": []} for k in MEDDPICC_KEYS}
    contacts = b.get("contacts", [])
    eb = [c for c in contacts if c["buying_role"] == "economic_buyer" and c.get("is_anchor")]
    ch = [c for c in contacts if c["buying_role"] == "champion" and c.get("is_anchor")]
    if eb:
        out["economic_buyer"] = {"value": f"{eb[0]['name']} ({eb[0].get('title')})", "confidence": 0.5, "evidence": ["buying map (inferred from title)"]}
    if ch:
        out["champion"] = {"value": f"{ch[0]['name']} ({ch[0].get('title')})", "confidence": 0.5, "evidence": ["buying map (inferred from title)"]}
    pains = [s for s in b.get("signals", []) if s["strength"] >= 4]
    if pains:
        out["identified_pain"] = {"value": "; ".join(s["claim"] for s in pains[:3]), "confidence": max(s["confidence"] for s in pains) * 0.8,
                                  "evidence": [s["url"] for s in pains[:3]]}
    comp = [s for s in b.get("signals", []) if s["cls"] in ("ai_tooling_in_jobs", "competitor_engagement", "existing_devin_footprint")]
    if comp:
        out["competition"] = {"value": "; ".join(s["quote"][:80] for s in comp[:3]), "confidence": 0.6, "evidence": [s["url"] for s in comp[:3]]}
    # Calls override everything with cited values.
    for it in b.get("interactions", []):
        m = (it.get("extracted") or {}).get("meddpicc") or {}
        for k in MEDDPICC_KEYS:
            v = m.get(k) if isinstance(m, dict) else None
            if isinstance(v, dict) and v.get("value"):
                out[k] = {"value": v["value"], "confidence": v.get("confidence", 0.7), "evidence": v.get("utterance_ids") or [it["id"]]}
    return out


def precall_md(b: dict[str, Any]) -> str:
    a = b.get("account") or {}
    lines = [f"# Pre-call brief: {a.get('name') or a.get('domain')}", ""]
    its = b.get("interactions", [])
    if its:
        last = its[0]
        ex = last.get("extracted") or {}
        lines += [f"## Last conversation ({last.get('at', '')[:10]}, {last.get('kind')})", ""]
        if ex.get("summary"):
            lines += [ex["summary"], ""]
        for key, title in (("pains", "Pains they named"), ("objections", "Objections"), ("commitments", "Commitments"), ("asks", "They asked for")):
            items = ex.get(key) or []
            if items:
                lines.append(f"**{title}**")
                for x in items[:6]:
                    text = x.get("text") or x.get("what") or x if isinstance(x, dict) else str(x)
                    lines.append(f"- {text}")
                lines.append("")
    ns = b.get("next_step")
    if ns:
        lines += ["## Proposed next step", "", f"**{ns.get('step') or ns.get('action') or ''}**", ""]
        for q in (ns.get("evidence") or [])[:4]:
            lines.append(f"- {q.get('quote') if isinstance(q, dict) else q}")
        lines.append("")
    m = meddpicc_prefill(b)
    lines += ["## MEDDPICC (pre-filled; blanks are blanks)", "", "| Field | Value | Confidence |", "| --- | --- | --- |"]
    for k in MEDDPICC_KEYS:
        v = m[k]
        lines.append(f"| {k} | {v['value'] or ''} | {v['confidence']:.2f} |")
    sigs = [s for s in b.get("signals", []) if s["strength"] >= 3][:5]
    lines += ["", "## Open signals to raise", ""] + [f"- {s['claim']} [{s['url']}]" for s in sigs]
    obj = [x for it in its for x in ((it.get("extracted") or {}).get("objections") or [])]
    if obj:
        lines += ["", "## Likely objections and the positioning answer", ""]
        for o in obj[:5]:
            cat = o.get("category") if isinstance(o, dict) else "other"
            ans = {"security": "Customer Dedicated VPC via PrivateLink, customer-managed keys, zero data retention with model providers, SOC 2 Type 2 and ISO 27001.",
                   "ip": "Inputs and outputs are always the customer's IP; zero data retention enforced with model providers.",
                   "cost": "The $10M AI Productivity Guarantee funds usage until Devin delivers more engineering value than it costs.",
                   "prior_tool": "WPP rolled out an assistant to 500 engineers with no measurable gain before Devin; Modal turned off a prior review bot.",
                   "procurement": "AWS Marketplace listing and single-tenant VPC under the September 2026 AWS agreement."}.get(cat, "See positioning KB.")
            lines.append(f"- ({cat}) {o.get('text') if isinstance(o, dict) else o}\n  Answer: {ans}")
    lines += ["", "## Questions to ask", "", "- Which team owns the modernization backlog, and what is the next dated milestone?",
              "- Who signs for developer tooling, and what did the last AI tool evaluation measure?",
              "- What would a two-week pilot need to show for it to expand?"]
    return "\n".join(lines) + "\n"


def write_ae_outputs(b: dict[str, Any], d: Path) -> None:
    (d / "account_plan.md").write_text(account_plan_md(b))
    (d / "precall.md").write_text(precall_md(b))
    (d / "meddpicc.json").write_text(json.dumps(meddpicc_prefill(b), indent=2, default=str))
