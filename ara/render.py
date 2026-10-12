"""Markdown rendering of an account brief.

Sources: none (pure function over the brief dict produced by `ara.api.build_brief`).
Costs: none. Nothing is inferred here; inferred fields (manager lines) are labelled as such.
The CLI reuses `render_brief_md` so the terminal and the web UI show the same brief.
"""
from __future__ import annotations

from typing import Any

__all__ = ["render_brief_md", "confidence_band"]


def confidence_band(c: float | None) -> str:
    """solid >= .80, outlined .60-.79, muted < .60 (mirrors the UI chips)."""
    if c is None:
        return "muted"
    if c >= 0.80:
        return "solid"
    if c >= 0.60:
        return "outlined"
    return "muted"


def _conf(c: float | None) -> str:
    if c is None:
        return "conf n/a"
    return f"conf {c:.2f}"


def _fmt_value(v: Any, unit: str | None = None) -> str:
    if v is None:
        return "not found"
    if isinstance(v, float):
        s = f"{v:,.2f}".rstrip("0").rstrip(".")
    elif isinstance(v, int):
        s = f"{v:,}"
    elif isinstance(v, (list, dict)):
        s = ", ".join(str(x) for x in v) if isinstance(v, list) else ", ".join(f"{k}: {x}" for k, x in v.items())
    else:
        s = str(v)
    if unit:
        s = f"{s} {unit}"
    return s


def _ev_line(ev: dict[str, Any]) -> str:
    bits = [f"tier {ev.get('tier')}", ev.get("source", "")]
    if ev.get("observed_at"):
        bits.append(f"published {ev['observed_at']}")
    if ev.get("retrieved_at"):
        bits.append(f"retrieved {str(ev['retrieved_at'])[:10]}")
    line = ", ".join(b for b in bits if b)
    if ev.get("url"):
        line += f" <{ev['url']}>"
    return line


def _first_evidence(obj: dict[str, Any]) -> dict[str, Any] | None:
    evs = obj.get("evidence") or []
    return evs[0] if evs else None


def _stars(n: int | None) -> str:
    n = int(n or 0)
    return "*" * n + "." * (5 - n)


# structured Sumble facts render in their own "Tech stack" section, not the facts table
STRUCTURED_FIELDS = {"company.tech_stack", "company.teams.engineering", "company.hiring.devin_relevant_jobs", "company.sumble.footprint"}


def render_brief_md(brief: dict[str, Any]) -> str:
    """Render the brief dict (see `ara.api.build_brief`) as readable Markdown."""
    account: dict[str, Any] = brief.get("account") or {}
    run: dict[str, Any] | None = brief.get("run")
    facts: list[dict[str, Any]] = brief.get("facts") or []
    contacts: list[dict[str, Any]] = brief.get("contacts") or []
    signals: list[dict[str, Any]] = brief.get("signals") or []
    warm_paths: list[dict[str, Any]] = brief.get("warm_paths") or []
    relationships: list[dict[str, Any]] = brief.get("relationships") or []
    touches: list[dict[str, Any]] = brief.get("touches") or []
    drafts: list[dict[str, Any]] = brief.get("drafts") or []
    interactions: list[dict[str, Any]] = brief.get("interactions") or []
    next_step: dict[str, Any] | None = brief.get("next_step")
    plan: dict[str, Any] | None = brief.get("plan")
    missing: list[str] = brief.get("missing") or []

    domain = account.get("domain") or brief.get("domain") or "unknown"
    name = account.get("name") or domain
    by_id = {c.get("id"): c for c in contacts}
    out: list[str] = []
    out.append(f"# {name} ({domain})")
    out.append("")

    meta: list[str] = []
    if run:
        meta.append(f"run `{run.get('run_id')}` mode {run.get('mode')} stage {run.get('stage')}")
        meta.append(f"started {run.get('started_at')}")
        cost = run.get("cost") or {}
        if cost:
            meta.append(
                f"cost {cost.get('crustdata_credits', 0):.1f} credits, ${cost.get('anthropic_usd', 0):.2f} Anthropic, "
                f"{cost.get('calls', 0)} calls, {cost.get('cache_hits', 0)} cache hits"
            )
    else:
        meta.append("no run yet")
    for m in meta:
        out.append(f"- {m}")
    acct_bits = [
        ("HQ", account.get("hq")),
        ("Employees", account.get("employee_range")),
        ("Industries", ", ".join(account.get("industries") or []) or None),
        ("Ticker", account.get("ticker")),
        ("CIK", account.get("cik")),
        ("LinkedIn", account.get("linkedin_url")),
        ("GitHub", account.get("github_org")),
    ]
    for label, val in acct_bits:
        if val:
            out.append(f"- {label}: {val}")
    if account.get("resolution_confidence") is not None and account.get("resolution_rationale"):
        out.append(f"- Resolution: {_conf(account.get('resolution_confidence'))}. {account.get('resolution_rationale')}")
    out.append("")

    card: dict[str, Any] | None = brief.get("company_card")
    if card:
        out.append("## Company card")
        out.append("")
        one = card.get("one_liner") or {}
        if one.get("display"):
            out.append(str(one["display"]))
            out.append("")
        out.append("| Question | Answer | Confidence | Source |")
        out.append("|---|---|---|---|")
        hc = card.get("headcount") or {}
        rows = [("HQ", card.get("hq")), ("Industry", card.get("industry")), ("Business model", card.get("business_model")),
                ("Sells to", card.get("sells_to")), ("Headcount", hc.get("total")), ("Employees (10-K)", hc.get("sec_reported")),
                ("Engineering", hc.get("engineering")), ("Headcount over time", hc.get("series")),
                ("Growth 6m", hc.get("growth_6m")), ("Growth 12m", hc.get("growth_12m")), ("Revenue", card.get("revenue")),
                ("Net income", card.get("net_income")), ("Fiscal year ends", card.get("fiscal_year_end")), ("Funding", card.get("funding")),
                ("Founded", card.get("founded")), ("Ownership", card.get("ownership")), ("Engineering locations", card.get("engineering_locations"))]
        for label, leaf in rows:
            leaf = leaf or {}
            if leaf.get("value") is None:
                if label in ("Employees (10-K)", "Headcount over time", "Fiscal year ends"):
                    continue  # optional lines: only shown when known
                out.append(f"| {label} | _{leaf.get('reason') or 'not found'}_ | | |")
                continue
            src = leaf.get("source") or ""
            if leaf.get("url"):
                src = f"[{src}]({leaf['url']})"
            conf = leaf.get("confidence")
            out.append(f"| {label} | {leaf.get('display')} | {conf:.2f} ({confidence_band(conf)}) | {src} |" if conf is not None
                       else f"| {label} | {leaf.get('display')} | | {src} |")
        out.append("")

    if plan:
        out.append("## What to do")
        out.append("")
        who = f" ({plan['contact_name']})" if plan.get("contact_name") else ""
        out.append(f"**P{plan.get('priority')} {plan.get('label')}: {plan.get('do')}**{who}")
        if plan.get("why"):
            out.append("")
            out.append(str(plan["why"]))
        queue = plan.get("queue") or []
        if queue:
            out.append("")
            out.append("| # | P | Who | Do | Why |")
            out.append("|---|---|---|---|---|")
            for it in queue[:25]:
                who = f"{it.get('name') or it.get('contact_id')}" + (f", {it['title']}" if it.get("title") else "")
                out.append(f"| {it.get('rank')} | P{it.get('priority')} | {who} | {it.get('do')} | {it.get('why') or ''} |")
            if len(queue) > 25:
                out.append(f"| | | | ... {len(queue) - 25} more | |")
        counts = plan.get("counts") or {}
        if counts:
            out.append("")
            out.append(f"P1 now {counts.get('p1', 0)}, P2 this week {counts.get('p2', 0)}, P3 later {counts.get('p3', 0)}"
                       + (f", do not contact {counts['blocked']}" if counts.get("blocked") else "") + ".")
        out.append("")

    # Point of view
    summary = next((f for f in facts if f.get("field") == "company.summary"), None)
    out.append("## Point of view")
    out.append("")
    if summary:
        out.append(str(summary.get("value")))
        out.append("")
        out.append(f"_{_conf(summary.get('confidence'))}; {summary.get('rationale') or 'no rationale'}_")
    else:
        out.append("_No point of view yet. Run the company researcher to produce `company.summary`._")
    out.append("")

    # Facts
    out.append("## Company facts")
    out.append("")
    company_facts = [f for f in facts if f.get("field") != "company.summary" and f.get("field") not in STRUCTURED_FIELDS]
    if company_facts:
        out.append("| Field | Value | As of | Confidence | Agreement | Source |")
        out.append("|---|---|---|---|---|---|")
        for f in sorted(company_facts, key=lambda x: str(x.get("field"))):
            ev = _first_evidence(f)
            src = ev.get("source", "") if ev else ""
            if ev and ev.get("url"):
                src = f"[{src}]({ev['url']})"
            out.append(
                f"| `{f.get('field')}` | {_fmt_value(f.get('value'), f.get('unit'))} | {f.get('as_of') or ''} | "
                f"{f.get('confidence', 0):.2f} ({confidence_band(f.get('confidence'))}) | {f.get('agreement', '')} | {src} |"
            )
    else:
        out.append("_No facts recorded._")
    out.append("")
    if missing:
        out.append("### What we could not find")
        out.append("")
        for m in missing:
            out.append(f"- {m}")
        out.append("")

    # Tech stack (Sumble): grouped through the Devin lens, with teams, job posts and engineering leaders
    from ara.researchers.sumble import tech_stack_md
    stack_md = tech_stack_md(brief.get("tech_stack"))
    if stack_md:
        out.append(stack_md)

    # Signals
    out.append("## Signals")
    out.append("")
    if signals:
        for s in signals:
            who = by_id.get(s.get("contact_id"), {}).get("name") if s.get("contact_id") else None
            head = f"### {s.get('cls')} [{_stars(s.get('strength'))}] {_conf(s.get('confidence'))}"
            out.append(head)
            out.append("")
            out.append(s.get("claim", ""))
            out.append("")
            out.append(f"> {s.get('quote', '')}")
            out.append("")
            line = f"- Source: <{s.get('url')}>"
            if s.get("published_at"):
                line += f" published {s['published_at']}"
            line += "; quote verified" if s.get("quote_verified") else "; quote NOT verified"
            out.append(line)
            if who:
                out.append(f"- Contact: {who}")
            if s.get("devin_use_case"):
                out.append(f"- Devin use case: {s['devin_use_case']}")
            if s.get("proof_point"):
                out.append(f"- Proof point: {s['proof_point']}")
            de = s.get("deal_evidence") or {}
            if de.get("of"):
                months = round((de.get("median_lead_days") or 0) / 30)
                line = f"- Past deals: seen at {de.get('seen_in', 0)} of {de['of']} customers before they bought"
                if months:
                    line += f", about {months} month{'s' if months != 1 else ''} ahead"
                if de.get("lift"):
                    line += f" ({de['lift']:.1f}x the lookalike rate)"
                out.append(line)
                for ex in de.get("examples") or []:
                    when = f" ({ex['days_before_buy']} days before)" if ex.get("days_before_buy") is not None else ""
                    out.append(f"  - {ex.get('customer')}: {ex.get('title')}{when}" + (f" <{ex['url']}>" if ex.get("url") else ""))
            out.append("")
    else:
        out.append("_No current signal found._")
        out.append("")

    # Buying map
    out.append("## Buying map")
    out.append("")
    if contacts:
        anchors = [c for c in contacts if c.get("is_anchor")]
        others = [c for c in contacts if not c.get("is_anchor")]
        children: dict[str, list[dict[str, Any]]] = {}
        orphans: list[dict[str, Any]] = []
        for c in others:
            if c.get("manager_id") and c["manager_id"] in by_id:
                children.setdefault(c["manager_id"], []).append(c)
            else:
                orphans.append(c)

        def _contact_line(c: dict[str, Any], indent: int = 0) -> str:
            pad = "  " * indent
            bits = [f"**{c.get('name')}**"]
            if c.get("title"):
                bits.append(c["title"])
            bits.append(f"role {c.get('buying_role', 'unknown')}")
            bits.append(f"fit {float(c.get('persona_fit') or 0):.2f}")
            if c.get("start_date"):
                bits.append(f"since {c['start_date']}")
            if c.get("manager_id"):
                mgr = by_id.get(c["manager_id"], {}).get("name", c["manager_id"])
                bits.append(f"inferred manager: {mgr} ({_conf(c.get('manager_confidence'))})")
            if c.get("posting_themes"):
                bits.append("themes: " + ", ".join(c["posting_themes"]))
            if c.get("linkedin_url"):
                bits.append(f"<{c['linkedin_url']}>")
            return f"{pad}- " + "; ".join(bits)

        for a in anchors:
            out.append(_contact_line(a))
            for ch in children.get(a.get("id"), []):
                out.append(_contact_line(ch, 1))
        for o in orphans:
            out.append(_contact_line(o))
        out.append("")
        out.append("_Reporting lines are inferred from titles and seniority, never stated as fact._")
    else:
        out.append("_No contacts mapped._")
    out.append("")

    # Warm paths
    out.append("## Warm paths")
    out.append("")
    if warm_paths:
        for i, w in enumerate(sorted(warm_paths, key=lambda x: -float(x.get("score") or 0)), 1):
            tgt = by_id.get(w.get("target_contact_id"), {}).get("name") if w.get("target_contact_id") else None
            out.append(f"{i}. **{w.get('type')}** via {w.get('via')} (score {float(w.get('score') or 0):.2f}"
                       + (", reciprocal" if w.get("reciprocity") else "") + ")")
            if tgt:
                out.append(f"   - Target: {tgt}")
            out.append(f"   - Route: {w.get('route')}")
            if w.get("suggested_ask"):
                out.append(f"   - Ask: {w['suggested_ask']}")
            contact = " · ".join(x for x in (w.get("via_email"), w.get("via_phone")) if x)
            if contact:
                out.append(f"   - Reach {w.get('via_name') or 'them'}: {contact}")
            out.append(f"   - Evidence: {len(w.get('evidence') or [])} item(s)")
    else:
        out.append("_No warm paths found._")
    out.append("")
    if relationships:
        out.append("### Relationships")
        out.append("")
        out.append("| From | To | Kind | Date | Post |")
        out.append("|---|---|---|---|---|")
        for e in relationships[:50]:
            post = f"<{e['post_url']}>" if e.get("post_url") else ""
            out.append(f"| {e.get('src_name')} ({e.get('src_role_class')}) | {e.get('dst_name')} | {e.get('kind')} | {e.get('at') or ''} | {post} |")
        if len(relationships) > 50:
            out.append(f"\n_{len(relationships) - 50} more edges omitted._")
        out.append("")

    # Touch map
    out.append("## Touch map")
    out.append("")
    if touches:
        out.append("| Contact | Status | Source | Kind | Owner | Since | Reason |")
        out.append("|---|---|---|---|---|---|---|")
        for t in touches:
            who = by_id.get(t.get("contact_id"), {}).get("name") or t.get("contact_id") or "account"
            out.append(f"| {who} | {t.get('status')} | {t.get('source')} | {t.get('kind')} | {t.get('owner') or ''} | {t.get('at') or ''} | {t.get('reason') or ''} |")
    else:
        out.append("_No touches recorded; every contact is clear._")
    out.append("")

    # Messages
    out.append("## Messages")
    out.append("")
    if drafts:
        by_contact: dict[str, list[dict[str, Any]]] = {}
        for d in drafts:
            by_contact.setdefault(d.get("contact_id", ""), []).append(d)
        for cid, ds in by_contact.items():
            who = by_id.get(cid, {}).get("name") or cid
            out.append(f"### {who}")
            out.append("")
            for d in ds:
                checks = d.get("checks") or {}
                failed = [k for k, v in checks.items() if isinstance(v, dict) and not v.get("passed")]
                label = f"{d.get('format')} / {d.get('variant')} ({d.get('status')})"
                out.append(f"#### {label}")
                if d.get("subject"):
                    out.append(f"**Subject:** {d['subject']}")
                out.append("")
                out.append(d.get("body", ""))
                out.append("")
                if d.get("offer"):
                    out.append(f"- Offer: {d['offer']}")
                if d.get("fact_ids"):
                    out.append(f"- Facts: {', '.join(d['fact_ids'])}")
                if d.get("signal_ids"):
                    out.append(f"- Signals: {', '.join(d['signal_ids'])}")
                if checks:
                    out.append(f"- Checks: {len(checks) - len(failed)}/{len(checks)} passed"
                               + (f"; failed: {', '.join(failed)}" if failed else ""))
                if d.get("voice_profile_id"):
                    out.append(f"- Voice profile: {d['voice_profile_id']}")
                out.append("")
    else:
        out.append("_No drafts yet._")
    for g in brief.get("draft_gaps") or []:
        out.append(f"- _{g.get('text')}_")
    out.append("")

    # Conversations
    out.append("## Conversations")
    out.append("")
    if interactions:
        for it in interactions:
            out.append(f"### {it.get('kind')} on {it.get('at')}: {it.get('title') or it.get('source')}")
            if it.get("participants"):
                out.append(f"Participants: {', '.join(it['participants'])}")
            out.append("")
            ex = it.get("extracted") or {}
            for key in ("pains", "objections", "commitments", "people_mentioned"):
                vals = ex.get(key)
                if vals:
                    out.append(f"**{key.replace('_', ' ').title()}**")
                    for v in vals:
                        text = v.get("text") or v.get("value") or v if isinstance(v, dict) else v
                        out.append(f"- {text}")
                    out.append("")
            med = ex.get("meddpicc") or {}
            if med:
                out.append("| MEDDPICC | Value | Confidence |")
                out.append("|---|---|---|")
                for k, v in med.items():
                    if isinstance(v, dict):
                        out.append(f"| {k} | {v.get('value') or v.get('text') or ''} | {v.get('confidence', '')} |")
                    else:
                        out.append(f"| {k} | {v} | |")
                out.append("")
    else:
        out.append("_No conversations ingested._")
        out.append("")
    if next_step and not next_step.get("error"):
        step = next_step.get("step") if isinstance(next_step.get("step"), dict) else None
        action = (step or {}).get("action") or next_step.get("action") or next_step.get("summary") or next_step.get("rationale")
        if action:
            out.append("### Proposed next step")
            out.append("")
            out.append(str(action))
            if step and step.get("their_deadline"):
                out.append(f"- Their deadline: {step['their_deadline']}")
            if next_step.get("rationale"):
                out.append(f"- {next_step['rationale']}")
            for q in next_step.get("evidence") or next_step.get("quotes") or []:
                text = (q.get("quote") or q.get("text")) if isinstance(q, dict) else q
                speaker = f"{q.get('speaker')}: " if isinstance(q, dict) and q.get("speaker") else ""
                out.append(f"> {speaker}{text}")
            alts = [a.get("action") for a in next_step.get("alternatives") or [] if isinstance(a, dict) and a.get("action")]
            if alts:
                out.append("")
                out.append("Alternatives, in rule order:")
                for a in alts:
                    out.append(f"- {a}")
            out.append("")
    elif next_step and next_step.get("error"):
        out.append(f"_Next step unavailable: {next_step['error']}_")
        out.append("")

    return "\n".join(out).rstrip() + "\n"
