"""`run_outreach`: the whole loop for one (account, rep), end to end, as a status doc.

  research exists?  reuse the latest run (store, else samples/<domain>/); a new Crustdata run only with research=True
  plan              ara.breakin.plan.get_plan (cached unless the network/run changed): targets, routes, drafts
  targets           the ids the rep asked for, else the plan's targets
  per target        the plan's LinkedIn draft -> Draft row -> ara.drafting.checks.run_checks; the intro request for
                    a warm route becomes a to-do for the rep (never auto-sent to the connector)
  enqueue           linkedin: HeyReach list + campaign through ara.adapters.heyreach (dry run unless the guard passes)
                    email: a CRM task proposal (dry run unless ARA_CRM_WRITE=1) and status "handoff"
  persist           context/outreach/<outreach_id>.json; Draft rows (status sent when live) and a Feedback "sent" row
                    so ara.feedback.outcomes counts the send

Sources: the plan, the fact store / samples, the KB (checks). Costs: a plan cache miss spends the plan's Claude call;
the genericity judge (Haiku) runs per draft when ANTHROPIC_API_KEY is set. Inferred: nothing new; the route and
next-step rules are the plan's.

Rules that skip a person (status "skipped", reason given): no LinkedIn URL; the plan says do not contact; they sit
in another rep's active sequence; a hard draft check failed; the id is not in the plan. Nothing overrides them.
"""
from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

from ara.config import settings
from ara.schemas import Draft, Fact, Feedback, stable_id

log = logging.getLogger(__name__)

__all__ = ["HARD_CHECKS", "SENT_STATUSES", "connection_note", "draft_for_target", "ensure_research", "run_outreach"]

HARD_CHECKS = ("no_em_dash", "banned_words", "length_by_format", "one_question_max", "no_meeting_ask_first_touch",
               "no_customer_outside_kb", "no_banned_claims", "no_extra_links", "no_pitch_in_note")
SENT_STATUSES = {"queued", "sent", "replied", "meeting"}
NOTE_MAX = 300
_SEQ_OWNER = re.compile(r"is in (.+?)'s sequence", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


# --------------------------------------------------------------------------- research
def ensure_research(domain: str, research: bool = False, *, rep: str | None = None) -> dict[str, Any]:
    """{run_id, source}. Reuses the latest stored run or the committed sample; starts a new run only when asked."""
    from ara.breakin.plan import _sample
    from ara.facts.store import get_store
    store = get_store()
    rid = store.latest_run_id(domain)
    if rid:
        return {"run_id": rid, "source": "store"}
    if _sample(domain, "contacts.json"):
        return {"run_id": ((_sample(domain, "summary.json") or {}).get("run") or {}).get("run_id"), "source": "samples"}
    if not research:
        raise LookupError(f"no research for {domain}: run `ara research {domain}` first, or pass research=true")
    from ara.graph import run_account
    rid = run_account(domain, mode="full", rep_id=rep)
    return {"run_id": rid, "source": "new_run"}


# --------------------------------------------------------------------------- drafts and checks
def connection_note(message: str, limit: int = NOTE_MAX) -> str:
    """The message trimmed to a connection-request note: whole sentences, at most `limit` characters."""
    text = " ".join((message or "").split())
    if len(text) <= limit:
        return text
    out = ""
    for s in _SENTENCE.split(text):
        if len(out) + len(s) + (1 if out else 0) > limit:
            break
        out = f"{out} {s}".strip()
    return out or text[:limit].rsplit(" ", 1)[0]


def _facts(domain: str, run_id: str | None) -> list[Fact]:
    from ara.breakin.plan import _sample
    from ara.facts.store import get_store
    facts = get_store().facts(run_id) if run_id else []
    if facts:
        return facts
    out = []
    for f in _sample(domain, "facts.json") or []:
        try:
            out.append(Fact.model_validate(f))
        except Exception as exc:  # noqa: BLE001
            log.debug("sample fact skipped: %s", exc)
    return out


def draft_for_target(target: dict[str, Any], plan: dict[str, Any], *, rep: str, run_id: str | None, kb: Any, facts: list[Fact],
                     signals: list[Any], allowed_names: set[str], llm_checks: bool) -> tuple[Draft, bool, list[str]]:
    """The plan's LinkedIn draft as a Draft row with checks filled in. Returns (draft, hard checks passed, failed names)."""
    from ara.drafting.checks import run_checks
    body = ((target.get("drafts") or {}).get("linkedin") or {}).get("body") or ""
    route = target.get("route") or {}
    warm = route.get("type") == "warm"
    d = Draft(id=stable_id("outreach-draft", plan["domain"], rep, target["contact_id"], body), account_domain=plan["domain"],
              contact_id=target["contact_id"], rep_id=rep, run_id=run_id, persona=target.get("role"), format="linkedin_message",
              variant="warm_path_led" if warm else "signal_led", body=body, offer="a scoped example on one of your repos",
              positioning_version=getattr(kb, "version", "") or "")
    extra = " ".join([plan.get("summary") or ""] + [w.get("text") or "" for w in plan.get("why_now") or []])
    run_checks(d, facts, kb, rep_profile=None, signals=signals, allowed_names=allowed_names, extra_number_text=extra, llm_checks=llm_checks)
    failed = [k for k in HARD_CHECKS if isinstance(d.checks.get(k), dict) and not d.checks[k].get("passed")]
    if not body.strip():
        failed.append("empty")
    # run_checks skips the model judge when any deterministic check failed, including the advisory ones (offer_present,
    # citation_coverage) that the plan's drafts do not carry. Judge the message anyway when the hard checks pass.
    if llm_checks and not failed and (d.checks.get("genericity_judge") or {}).get("skipped"):
        from ara.drafting.checks import c_genericity_judge
        try:
            d.checks["genericity_judge"] = c_genericity_judge(d, {"kb": kb, "facts": facts, "signals": signals})
        except Exception as exc:  # noqa: BLE001
            d.checks["genericity_judge"] = {"passed": True, "detail": f"skipped: {exc}"[:200], "skipped": True}
    return d, not failed, failed


# --------------------------------------------------------------------------- the loop
def _skip_reason(t: dict[str, Any]) -> str | None:
    ns = t.get("next_step") or ""
    if not t.get("linkedin"):
        return "no LinkedIn URL on record"
    if ns.startswith("Do not contact"):
        return ns
    m = _SEQ_OWNER.search(ns)
    if m:
        return f"in {m.group(1)}'s active sequence; check with them first"
    return None


def _contact_row(t: dict[str, Any], signal_cls: str | None) -> dict[str, Any]:
    r = t.get("route") or {}
    return {"contact_id": t["contact_id"], "name": t.get("name"), "title": t.get("title"), "role": t.get("role"),
            "linkedin": t.get("linkedin"), "email": t.get("email"), "photo": t.get("photo"),
            "route": {k: r.get(k) for k in ("type", "strength", "via_name", "via_linkedin", "through_rep")},
            "next_step": t.get("next_step"), "signal_cls": signal_cls, "message": None, "note": None, "draft_id": None,
            "checks": {}, "checks_passed": None, "status": "pending", "reason": None, "heyreach_lead_id": None,
            "heyreach_list_id": None, "sent_at": None, "reply": None, "replied_at": None, "meeting_at": None, "crm_proposal": None}


def _list_id_from(res: Any) -> Any:
    if isinstance(res, (int, str)):
        return res
    if isinstance(res, dict):
        for k in ("id", "listId", "list_id"):
            if res.get(k) is not None:
                return res[k]
    return None


def _ledger() -> Any:
    """out/crm_proposals/fake.json, the same ledger the fake CRM path uses elsewhere."""
    from ara.adapters.crm_common import ProposalLedger
    return ProposalLedger("fake")


def _email_handoff(row: dict[str, Any], t: dict[str, Any], plan: dict[str, Any], crm: Any, at: str) -> None:
    from ara.adapters.crm_common import DryRunProposal, proposal_id
    email = (t.get("drafts") or {}).get("email") or {}
    if not t.get("email"):
        row.update(status="skipped", reason="no email on record")
        return
    why = (plan.get("why_now") or [{}])[0]
    proposed = {"to": t["email"], "subject": email.get("subject"), "body": email.get("body")}
    try:
        if crm is not None and getattr(crm, "provider", "fake") != "fake":
            p = crm.propose_update("Contact", t["email"], "outreach.email", None, proposed, why.get("text") or "", why.get("url"), at)
        else:
            p = DryRunProposal(id=proposal_id("Contact", t["email"], "outreach.email", proposed), entity="Contact", entity_id=t["email"],
                               field="outreach.email", current=None, proposed=proposed, quote=why.get("text") or "", source_url=why.get("url"),
                               at=at, would_create={"object": "tasks", "subject": f"ARA outreach: email {t.get('name')}", "body": proposed})
            _ledger().add(p, plan["domain"], {"dry_run": True})
        row.update(status="handoff", message=email.get("body"), reason="no email sender is wired: a CRM task proposal carries the draft",
                   crm_proposal={"id": p.id, "dry_run": bool(getattr(p, "dry_run", False)), "entity": p.entity, "field": p.field})
    except Exception as exc:  # noqa: BLE001
        log.warning("email handoff for %s failed: %s", t.get("name"), exc)
        row.update(status="skipped", reason=f"CRM proposal failed: {type(exc).__name__}: {exc}"[:200])


def run_outreach(domain: str, rep: str, *, contact_ids: list[str] | None = None, channel: str = "linkedin", campaign_id: str | int | None = None,
                 dry_run: bool | None = None, research: bool = False, client: Any = None, crm: Any = None, plan: dict[str, Any] | None = None,
                 plan_kw: dict[str, Any] | None = None, llm_checks: bool | None = None, now: datetime | None = None, persist: bool = True,
                 store: Any = None) -> dict[str, Any]:
    """Run the loop. `client`/`crm`/`plan` override the adapters (tests). dry_run=True forces a dry run; None follows the guard."""
    from ara.adapters.crm_common import env
    from ara.adapters.heyreach import (
        CUSTOM_FIELD_MESSAGE,
        CUSTOM_FIELD_NOTE,
        DryRunWrite,
        HeyReachClient,
        Lead,
        allowlisted,
        write_guard,
    )
    from ara.breakin.plan import crm_for_plan, get_plan, load_context
    from ara.facts.store import get_store
    from ara.outreach.store import new_id, save_doc
    from ara.positioning.loader import load_kb

    if channel not in ("linkedin", "email"):
        raise ValueError("channel must be linkedin or email")
    domain = domain.strip().lower()
    now = now or datetime.now(UTC)
    at = now.isoformat().replace("+00:00", "Z")
    store = store if store is not None else get_store()
    research_info = ensure_research(domain, research, rep=rep)
    plan = plan or get_plan(domain, rep, **(plan_kw or {}))
    ctx = load_context(domain)
    signals = [s for s in ctx["signals"] if getattr(s, "quote_verified", False)]
    signals.sort(key=lambda s: s.strength * s.confidence, reverse=True)
    signal_cls = signals[0].cls if signals else None
    kb = load_kb()
    facts = _facts(domain, ctx["run_id"])
    account_name = (plan.get("account") or {}).get("name") or domain
    allowed = {account_name} | {w for w in account_name.split()} | {t.get("name") or "" for t in plan["targets"]} \
        | {w for t in plan["targets"] for w in (t.get("name") or "").split()} \
        | {(t.get("route") or {}).get("via_name") or "" for t in plan["targets"]}
    if llm_checks is None:
        llm_checks = bool(settings.anthropic_api_key) and not settings.offline

    oid = new_id(domain, rep)
    by_id = {t["contact_id"]: t for t in plan["targets"]}
    wanted = list(contact_ids) if contact_ids else [t["contact_id"] for t in plan["targets"]]
    rows: list[dict[str, Any]] = []
    todos: list[dict[str, Any]] = []
    drafts: list[Draft] = []
    for cid in wanted:
        t = by_id.get(str(cid))
        if t is None:
            rows.append({**_contact_row({"contact_id": str(cid)}, signal_cls), "status": "skipped", "reason": "not a target in the plan"})
            continue
        row = _contact_row(t, signal_cls)
        rows.append(row)
        intro = (t.get("drafts") or {}).get("intro_request")
        r = t.get("route") or {}
        if intro and intro.get("body") and r.get("type") == "warm" and r.get("via_name"):
            todos.append({"contact_id": t["contact_id"], "for": t.get("name"), "via_name": r.get("via_name"), "via_linkedin": r.get("via_linkedin"),
                          "through_rep": r.get("through_rep"), "kind": "intro_request", "body": intro["body"],
                          "ask": r.get("ask"), "status": "todo",
                          "why": "intro requests go to the rep, never to the connector automatically"})
        reason = _skip_reason(t)
        if reason:
            row.update(status="skipped", reason=reason)
            continue
        if channel == "email":
            if crm is None:
                crm, _ = crm_for_plan()
            _email_handoff(row, t, plan, crm, at)
            continue
        d, ok, failed = draft_for_target(t, plan, rep=rep, run_id=ctx["run_id"], kb=kb, facts=facts, signals=signals,
                                          allowed_names=allowed, llm_checks=llm_checks)
        row.update(message=d.body, note=connection_note(d.body), draft_id=d.id, checks_passed=ok,
                   checks={k: {"passed": bool(v.get("passed")), "detail": str(v.get("detail") or "")[:200]} for k, v in d.checks.items() if isinstance(v, dict)})
        drafts.append(d)
        if not ok:
            row.update(status="skipped", reason="draft failed checks: " + ", ".join(failed))

    # ---- enqueue (linkedin) ----
    heyreach: dict[str, Any] = {"calls": [], "list_id": None, "campaign_id": None, "linkedin_account_id": None, "note": None}
    forced = bool(dry_run)
    guard_ok, guard_reason = write_guard([])
    mode = "dry_run" if forced or not guard_ok else "live"
    pending = [r for r in rows if r["status"] == "pending"]
    if channel == "linkedin" and pending:
        client = client or HeyReachClient()
        campaign_id = campaign_id or env("HEYREACH_CAMPAIGN_ID")
        account_id = env("HEYREACH_LINKEDIN_ACCOUNT_ID")
        if campaign_id and not account_id and mode == "live":
            camp = client.campaign(campaign_id) or {}
            ids = camp.get("campaignAccountIds") or camp.get("linkedInAccountIds") or []
            account_id = ids[0] if ids else None
        heyreach.update(campaign_id=campaign_id, linkedin_account_id=account_id)
        live_rows = [r for r in pending if mode == "live" and allowlisted(r["linkedin"])]
        dry_rows = [r for r in pending if r not in live_rows]
        for group, is_live in ((live_rows, True), (dry_rows, False)):
            if not group:
                continue
            # the dry group never reaches the network, whatever the env says; the guard records every payload
            client.force_dry_run = forced or not is_live
            leads = [Lead.from_name(r["name"] or "", r["linkedin"], email=r.get("email"), company=account_name, position=r.get("title"),
                                    custom={CUSTOM_FIELD_MESSAGE: r["message"] or "", CUSTOM_FIELD_NOTE: r["note"] or "",
                                            "ara_outreach_id": oid, "ara_contact_id": r["contact_id"]}) for r in group]
            res = client.create_list(f"ARA {account_name} {rep} {at[:10]}"[:50])
            heyreach["calls"].append(_call_record(res, "/list/CreateEmptyList"))
            dry = isinstance(res, DryRunWrite)
            list_id = "<new list id>" if dry else _list_id_from(res)
            if list_id is None:
                heyreach["note"] = "CreateEmptyList returned no id; leads were not added"
                for r in group:
                    r.update(status="skipped", reason="HeyReach list creation failed")
                continue
            for res in client.add_leads_to_list(list_id, leads):
                heyreach["calls"].append(_call_record(res, "/list/AddLeadsToListV2"))
            if campaign_id and (account_id or dry):
                for res in client.add_leads_to_campaign(campaign_id, account_id or "<sender account id>", leads):
                    heyreach["calls"].append(_call_record(res, "/campaign/AddLeadsToCampaignV2"))
            elif campaign_id:
                heyreach["note"] = "no LinkedIn sender account id (set HEYREACH_LINKEDIN_ACCOUNT_ID); leads are in the list only"
            else:
                heyreach["note"] = "no campaign id: leads are in the list; attach the list to a running campaign in HeyReach"
            if dry:
                reason = "forced dry run" if forced else write_guard([r["linkedin"] for r in group])[1]
                for r in group:
                    r.update(status="dry_run", reason=reason if forced else write_guard([r["linkedin"]])[1])
            else:
                heyreach["list_id"] = list_id
                for r in group:
                    r.update(status="queued", sent_at=at, heyreach_list_id=list_id, reason=None if (campaign_id and account_id) else heyreach["note"])
        client.force_dry_run = False
        if not live_rows:
            mode = "dry_run"
    elif channel == "email":
        mode = "handoff"

    # ---- persist drafts and the send outcome ----
    run_id = ctx["run_id"] or "outreach"
    for d in drafts:
        row = next((r for r in rows if r.get("draft_id") == d.id), None)
        if row is None:
            continue
        d.status = "sent" if row["status"] == "queued" else ("approved" if row["status"] == "dry_run" else "skipped")
        if row["status"] == "queued":
            fb = Feedback(id=stable_id(d.id, rep, "sent", at), draft_id=d.id, rep_id=rep, kind="sent", note=f"sent via heyreach outreach {oid}")
            try:
                from ara.feedback.capture import record
                record(fb, store)
            except Exception:  # noqa: BLE001
                store.put_feedback(fb)
    if drafts:
        try:
            store.put_drafts(run_id, drafts)
        except Exception as exc:  # noqa: BLE001
            log.warning("could not persist outreach drafts: %s", exc)

    counts = {"targets": len(rows)}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    doc = {
        "outreach_id": oid, "domain": domain, "account": {"name": account_name, "domain": domain}, "rep": rep, "channel": channel,
        "mode": mode, "requested_dry_run": forced, "guard": {"ok": guard_ok, "reason": guard_reason}, "created_at": at, "updated_at": at,
        "run_id": ctx["run_id"], "research_source": research_info["source"], "plan_generated_at": plan.get("generated_at"),
        "summary": plan.get("summary"), "why_now": plan.get("why_now") or [],
        "signals": [{"cls": s.cls, "claim": s.claim, "url": s.url} for s in signals[:3]],
        "contacts": rows, "todos": todos, "heyreach": heyreach, "counts": counts,
    }
    if persist:
        save_doc(doc)
    log.info("outreach %s %s/%s: %s (%s)", oid, domain, rep, counts, mode)
    return doc


def _call_record(res: Any, path: str) -> dict[str, Any]:
    from ara.adapters.heyreach import DryRunWrite
    if isinstance(res, DryRunWrite):
        return {"path": res.path, "dry_run": True, "payload": res.payload, "reason": res.reason}
    return {"path": path, "dry_run": False, "response": res}
