"""Per-run output folder: out/<domain>/<run_id>/ with brief.md, JSON per module, messages/*.md, run.log.jsonl.

This is the artifact a rep (or a judge) reads first, so it is written on every run, even partial ones.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ara.config import settings
from ara.facts.store import get_store

__all__ = ["write_outputs", "load_brief", "run_dir", "visible_drafts", "draft_gaps"]


def run_dir(domain: str, run_id: str) -> Path:
    p = settings.out_dir / domain / run_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "contact"


def visible_drafts(drafts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drafts a rep may act on: everything the drafter did not reject for failing its checks."""
    return [d for d in drafts if d.get("status") != "rejected"]


def draft_gaps(drafts: list[dict[str, Any]], names: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """One row per rejected draft: who, which format/variant, which checks failed, and the sentence to show in its
    place ("No draft cleared the checks for X: email / signal_led failed ..."). A contact whose every draft was rejected
    is flagged with all_rejected so the brief can say so plainly."""
    names = names or {}
    by_contact: dict[str, list[dict[str, Any]]] = {}
    for d in drafts:
        by_contact.setdefault(str(d.get("contact_id") or ""), []).append(d)
    out: list[dict[str, Any]] = []
    for cid, ds in by_contact.items():
        rejected = [d for d in ds if d.get("status") == "rejected"]
        if not rejected:
            continue
        all_rejected = len(rejected) == len(ds)
        who = names.get(cid) or cid
        for d in rejected:
            failed = [k for k, v in (d.get("checks") or {}).items() if isinstance(v, dict) and v.get("passed") is False]
            out.append({"contact_id": cid, "name": who, "draft_id": d.get("id"), "format": d.get("format"), "variant": d.get("variant"),
                        "failed": failed, "all_rejected": all_rejected,
                        "text": f"No draft cleared the checks for {who}: {d.get('format')} / {d.get('variant')} failed "
                                + (", ".join(failed) or "its checks") + "."})
    return out


def load_brief(domain: str, run_id: str | None = None) -> dict[str, Any]:
    """Everything the UI and the markdown renderer need for one run, as plain dicts."""
    store = get_store()
    run_id = run_id or store.latest_run_id(domain)
    if not run_id:
        return {"account": None, "run": None}
    acct = store.get_account(domain)
    run = store.get_run(run_id)
    contacts = [c.model_dump() for c in store.contacts(run_id)]
    drafts = [d.model_dump() for d in store.drafts(run_id=run_id)]
    return {
        "account": acct.model_dump() if acct else {"domain": domain},
        "run": run.model_dump() if run else None,
        "facts": [f.model_dump() for f in store.facts(run_id)],
        "contacts": contacts,
        "signals": [s.model_dump() for s in store.signals(run_id)],
        "warm_paths": [w.model_dump() for w in store.warm_paths(run_id)],
        "relationships": [r.model_dump() for r in store.relationships(run_id)],
        "touches": [t.model_dump() for t in store.touches(run_id)],
        "drafts": visible_drafts(drafts),
        "draft_gaps": draft_gaps(drafts, {c["id"]: c["name"] for c in contacts}),
        "interactions": [i.model_dump() for i in store.interactions(domain)],
        "events": store.events(run_id),
    }


def _fallback_brief_md(b: dict[str, Any]) -> str:
    a = b.get("account") or {}
    lines = [f"# {a.get('name') or a.get('domain')} ({a.get('domain')})", ""]
    run = b.get("run") or {}
    lines.append(f"Run {run.get('run_id')} mode {run.get('mode')} stage {run.get('stage')} cost {json.dumps(run.get('cost', {}))}")
    lines.append("")
    summary = next((f for f in b.get("facts", []) if f["field"] == "company.summary"), None)
    if summary:
        lines += ["## Point of view", "", str(summary["value"]), ""]
    lines += ["## Company facts", "", "| Field | Value | Confidence | As of | Sources |", "| --- | --- | --- | --- | --- |"]
    for f in b.get("facts", []):
        if f["field"] == "company.summary":
            continue
        v = f["value"]
        v = json.dumps(v)[:80] if isinstance(v, (list, dict)) else str(v)[:80]
        srcs = ", ".join(sorted({e["source"] for e in f["evidence"]}))
        lines.append(f"| {f['field']} | {v} | {f['confidence']:.2f} | {f.get('as_of') or ''} | {srcs} |")
    lines += ["", "## Buying map", ""]
    anchors = [c for c in b.get("contacts", []) if c.get("is_anchor")]
    by_mgr: dict[str, list] = {}
    for c in b.get("contacts", []):
        if c.get("manager_id"):
            by_mgr.setdefault(c["manager_id"], []).append(c)
    for c in anchors:
        url = f" ([profile]({c['linkedin_url']}))" if c.get("linkedin_url") else ""
        lines.append(f"- **{c['name']}**, {c.get('title')}{url}. Role: {c['buying_role']}, fit {c['persona_fit']:.2f}, started {c.get('start_date') or '?'}")
        for r in by_mgr.get(c["id"], []):
            lines.append(f"    - {r['name']}, {r.get('title')} (inferred report, {r['manager_confidence']:.2f})")
    lines += ["", "## Signals", ""]
    if not b.get("signals"):
        lines.append("No current signal found.")
    for s in b.get("signals", []):
        lines.append(f"- [{s['cls']}] strength {s['strength']}/5, confidence {s['confidence']:.2f}: {s['claim']}")
        lines.append(f"  > \"{s['quote']}\" ({s.get('published_at') or 'undated'}) {s['url']}")
    lines += ["", "## Warm paths", ""]
    for w in b.get("warm_paths", []):
        lines.append(f"- [{w['type']}] score {w['score']:.2f} via {w['via']}: {w['route']}")
    lines += ["", "## Touch map", ""]
    for t in b.get("touches", []):
        lines.append(f"- {t.get('contact_id') or 'account'}: {t['status']} ({t['source']}/{t['kind']}) {t['reason']}")
    lines += ["", "## Messages", ""]
    for d in b.get("drafts", []):
        lines.append(f"- {d['contact_id']} {d['format']}/{d['variant']} checks={'pass' if d['passed_all_checks'] else 'FAIL'}: {d.get('subject') or ''}")
    for g in b.get("draft_gaps", []):
        lines.append(f"- {g['text']}")
    if run.get("errors"):
        lines += ["", "## Gaps and errors", ""] + [f"- {e}" for e in run["errors"]]
    return "\n".join(lines) + "\n"


def write_outputs(domain: str, run_id: str) -> Path:
    b = load_brief(domain, run_id)
    d = run_dir(domain, run_id)
    try:
        from ara.render import render_brief_md
        md = render_brief_md(b)
    except Exception:  # noqa: BLE001
        md = _fallback_brief_md(b)
    (d / "brief.md").write_text(md)
    if b.get("contacts"):
        from ara.ae import write_ae_outputs
        write_ae_outputs(b, d)
    for key in ("facts", "contacts", "signals", "warm_paths", "relationships", "touches", "interactions"):
        (d / f"{key}.json").write_text(json.dumps(b.get(key, []), indent=2, default=str))
    (d / "summary.json").write_text(json.dumps({"account": b.get("account"), "run": b.get("run")}, indent=2, default=str))
    with (d / "run.log.jsonl").open("w") as fh:
        for e in b.get("events", []):
            fh.write(json.dumps(e, default=str) + "\n")
    msgs = d / "messages"
    msgs.mkdir(exist_ok=True)
    for stale in msgs.glob("*.md"):
        stale.unlink()
    names = {c["id"]: c["name"] for c in b.get("contacts", [])}
    by_contact: dict[str, list] = {}
    for dr in b.get("drafts", []):  # rejected drafts are already left out by load_brief
        by_contact.setdefault(dr["contact_id"], []).append(dr)
    gaps_by_contact: dict[str, list[dict[str, Any]]] = {}
    for g in b.get("draft_gaps", []):
        gaps_by_contact.setdefault(g["contact_id"], []).append(g)
    for cid in list(by_contact) + [c for c in gaps_by_contact if c not in by_contact]:
        ds = by_contact.get(cid, [])
        out = [f"# {names.get(cid, cid)}", ""]
        for dr in ds:
            lead = (dr.get("checks") or {}).get("lead_signal_cls")
            lead_txt = f"; lead signal: {lead.get('detail')}" if isinstance(lead, dict) and lead.get("detail") else ""
            route = f"; route: {dr['route_kind']}" if dr.get("route_kind") else ""
            out.append(f"## {dr['format']} / {dr['variant']}  (checks: {'pass' if dr['passed_all_checks'] else 'FAIL'}; voice: {dr.get('voice_profile_id') or 'none'}; positioning {dr.get('positioning_version')}{lead_txt}{route})")
            if dr.get("subject"):
                out.append(f"Subject: {dr['subject']}")
            out += ["", dr["body"], ""]
            if dr.get("blurb"):
                out += [f"Forwardable blurb for the connector: {dr['blurb']}", ""]
            if dr.get("offer"):
                out.append(f"Offer: {dr['offer']}")
            out.append(f"Facts: {', '.join(dr.get('fact_ids') or [])}  Signals: {', '.join(dr.get('signal_ids') or [])}")
            failed = [k for k, v in (dr.get("checks") or {}).items() if isinstance(v, dict) and v.get("passed") is False]
            if failed:
                out.append(f"Failed checks: {', '.join(failed)}")
            out.append("")
        for g in gaps_by_contact.get(cid, []):
            out += [f"_{g['text']}_", ""]
        (msgs / f"{_slug(names.get(cid, cid))}.md").write_text("\n".join(out))
    return d
