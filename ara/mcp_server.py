"""MCP server: every module as a governed tool, so a rep's agent (Devin, Claude, Cursor) gets the same
positioning version, the same suppression rules, and the same evidence standards. Nobody runs a forked prompt.

Run: .venv/bin/python -m ara.mcp_server   (stdio)   or   ARA_MCP_HTTP=1 for streamable HTTP on :8788
Register in Claude Code:  claude mcp add ara -- /path/.venv/bin/python -m ara.mcp_server
"""
from __future__ import annotations

import os
from typing import Any

from mcp.server.mcpserver import MCPServer

from ara.facts.store import get_store
from ara.outputs import load_brief

mcp = MCPServer("ara", instructions="Account research for Devin. Evidence first. Call research_account for the full loop, "
                                  "or the module tools individually. Outputs carry sources and confidence; never strip them.")


def _resolve(domain: str) -> Any:
    from ara.resolver import resolve
    return resolve(domain)


@mcp.tool()
def research_account(domain: str, mode: str = "full", rep_id: str | None = None, max_contacts: int = 5) -> dict:
    """Run the whole loop for one account (resolve, company, buying map, signals, warm paths, touches, calls, drafts).
    Returns the run summary; read the brief with get_brief."""
    from ara.graph import run_account
    run_id = run_account(domain, mode=mode, rep_id=rep_id, max_contacts=max_contacts)
    return get_store().get_run(run_id).model_dump()


@mcp.tool()
def get_brief(domain: str, run_id: str | None = None, section: str | None = None) -> dict:
    """The latest brief for an account: facts, contacts, signals, warm paths, touches, drafts, interactions.
    section narrows to one key."""
    b = load_brief(domain, run_id)
    if section:
        return {section: b.get(section)}
    b.pop("events", None)
    return b


@mcp.tool()
def research_company(domain: str, mode: str = "watch") -> list[dict]:
    """Module 1: company facts with evidence and confidence (watch = structured sources only, cheap)."""
    from ara.researchers.company import research_company as rc
    from ara.schemas import RunSummary, now_iso, stable_id
    acct = _resolve(domain)
    run_id = stable_id(domain, "mcp-company", now_iso())
    get_store().put_run(RunSummary(run_id=run_id, account_domain=acct.domain, mode=mode, started_at=now_iso(), stage="company"))
    return [f.model_dump() for f in rc(acct, run_id, mode)]


@mcp.tool()
def map_buying_center(domain: str, mode: str = "watch") -> list[dict]:
    """Module 2: anchors by buying role plus inferred direct reports (labelled inferred, with confidence)."""
    from ara.researchers.org import map_buying_center as mbc
    from ara.schemas import RunSummary, now_iso, stable_id
    acct = _resolve(domain)
    run_id = stable_id(domain, "mcp-org", now_iso())
    get_store().put_run(RunSummary(run_id=run_id, account_domain=acct.domain, mode=mode, started_at=now_iso(), stage="org"))
    return [c.model_dump() for c in mbc(acct, run_id, mode)]


@mcp.tool()
def find_signals(domain: str, mode: str = "watch") -> list[dict]:
    """Module 3: intent signals with verified quotes, URLs, strength and confidence. Empty list means none found."""
    from ara.researchers.signals import find_signals as fs
    from ara.schemas import RunSummary, now_iso, stable_id
    acct = _resolve(domain)
    run_id = stable_id(domain, "mcp-signals", now_iso())
    get_store().put_run(RunSummary(run_id=run_id, account_domain=acct.domain, mode=mode, started_at=now_iso(), stage="signals"))
    return [s.model_dump() for s in fs(acct, [], run_id, mode)]


@mcp.tool()
def find_warm_paths(domain: str) -> dict:
    """Module 2b: warm paths from the LinkedIn engagement graph, alumni, and customer overlap, plus relationship edges."""
    from ara.researchers.org import map_buying_center as mbc
    from ara.researchers.warm_paths import find_warm_paths as fwp
    from ara.schemas import RunSummary, now_iso, stable_id
    acct = _resolve(domain)
    run_id = stable_id(domain, "mcp-warm", now_iso())
    get_store().put_run(RunSummary(run_id=run_id, account_domain=acct.domain, mode="full", started_at=now_iso(), stage="warm_paths"))
    cs = mbc(acct, run_id, "watch")
    paths, edges = fwp(acct, cs, run_id, "full")
    return {"warm_paths": [p.model_dump() for p in paths], "relationships": [e.model_dump() for e in edges]}


@mcp.tool()
def check_touches(domain: str, rep_id: str | None = None) -> list[dict]:
    """Campaign awareness: who at the account is already in a sequence, opportunity, or marketing campaign."""
    from ara.researchers.touches import check_touches as ct
    from ara.schemas import Contact
    b = load_brief(domain)
    contacts = [Contact.model_validate(c) for c in b.get("contacts", [])]
    acct = _resolve(domain)
    return [t.model_dump() for t in ct(acct, contacts, b.get("run", {}).get("run_id") or "mcp", rep_id)]


@mcp.tool()
def draft_messages(domain: str, contact_id: str, rep_id: str | None = None) -> list[dict]:
    """Draft email variants and LinkedIn messages for one contact from the latest brief, checks included."""
    from ara.drafting.checks import run_checks
    from ara.drafting.drafter import draft_for_contact
    from ara.positioning.loader import load_kb
    from ara.schemas import Account, Contact, Fact, Signal, Touch, WarmPath
    b = load_brief(domain)
    acct = Account.model_validate(b["account"])
    contact = next((Contact.model_validate(c) for c in b["contacts"] if c["id"] == contact_id), None)
    if contact is None:
        return [{"error": f"contact {contact_id} not in latest run"}]
    kb = load_kb()
    profile = None
    if rep_id:
        from ara.drafting.voice.style_card import load_rep
        profile = load_rep(rep_id)
    sigs = [Signal.model_validate(s) for s in b["signals"]]
    facts = [Fact.model_validate(f) for f in b["facts"]]
    drafts = draft_for_contact(acct, contact, sigs, [WarmPath.model_validate(w) for w in b["warm_paths"]], facts, kb, profile,
                               touches=[Touch.model_validate(t) for t in b["touches"]])
    out = []
    for d in drafts:
        d.rep_id = rep_id or "unassigned"
        out.append(run_checks(d, facts, kb, rep_profile=profile, signals=sigs).model_dump())
    get_store().put_drafts(b["run"]["run_id"], [type(drafts[0]).model_validate(o) for o in out] if out else [])
    return out


@mcp.tool()
def prep_meeting(domain: str) -> dict:
    """AE pre-call brief: what changed since the last run, open MEDDPICC gaps, objections and answers, proposed next step."""
    from ara.conversations.next_step import propose_next_step
    from ara.schemas import Account, Contact, Interaction
    b = load_brief(domain)
    acct = Account.model_validate(b["account"])
    its = [Interaction.model_validate(i) for i in b.get("interactions", [])]
    cs = [Contact.model_validate(c) for c in b.get("contacts", [])]
    step = propose_next_step(acct, its, cs, b["run"]["run_id"]) if its else None
    latest = its[0].extracted if its else {}
    return {"account": acct.model_dump(), "last_call": latest, "next_step": step,
            "open_signals": [s for s in b["signals"] if s["strength"] >= 4][:5],
            "touch_map": b["touches"]}


@mcp.tool()
def record_feedback(draft_id: str, rep_id: str, kind: str, note: str | None = None, after: str | None = None) -> dict:
    """Thumbs, edits, regenerate notes, or sent/replied/meeting outcomes on a draft. Feeds rules and A/B."""
    from ara.feedback.capture import record
    from ara.schemas import Feedback, stable_id
    d = get_store().get_draft(draft_id)
    fb = Feedback(id=stable_id(draft_id, kind, note or "", after or ""), draft_id=draft_id, rep_id=rep_id, kind=kind,  # type: ignore[arg-type]
                  note=note, before=d.body if d else None, after=after)
    record(fb)
    return fb.model_dump()


@mcp.tool()
def signal_hierarchy() -> str:
    """The learned ranking of signal classes from the customer backtest (context/signals/HIERARCHY.md)."""
    from ara.config import settings
    p = settings.context_dir / "signals" / "HIERARCHY.md"
    return p.read_text() if p.exists() else "No hierarchy yet. Run `ara backtest`."


if __name__ == "__main__":
    if os.getenv("ARA_MCP_HTTP") == "1":
        mcp.run(transport="streamable-http", port=8788)
    else:
        mcp.run()
