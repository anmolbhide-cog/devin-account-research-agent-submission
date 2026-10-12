"""Touch check: who else is already talking to this account, and may we? Applies context/suppression_policy.yaml.

Sources: the CRM adapter (contacts, sequences, campaigns, opportunities, DNC), the agent's own run log
(drafts with status sent in the fact store), and signals passed in by the caller (for the follow-up override).
Costs: none (no model, no credits). Inferred: nothing; every row names the CRM field or draft it came from.

Status precedence per contact: blocked > suppressed > owner_review > align_to_campaign > clear.
One Touch row per finding. `touch_map` collapses rows to the most restrictive status per contact and folds
account-level rows (contact_id None) into every contact.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from ara.adapters.crm import AccountStatus, ContactStatus, CRMAdapter, get_crm
from ara.config import settings
from ara.schemas import Account, Contact, Signal, Touch, TouchStatus

log = logging.getLogger(__name__)

__all__ = ["STATUS_RANK", "check_touches", "default_sequencers", "load_policy", "same_rep", "touch_map"]

STATUS_RANK: dict[str, int] = {"blocked": 4, "suppressed": 3, "owner_review": 2, "align_to_campaign": 1, "clear": 0}
# tie-break inside one status: policy rule order (first = most specific reason to show the rep)
RULE_ORDER: list[str] = ["dnc", "account_restriction", "closed_lost_recent", "active_sequence_other_owner", "active_sequence_own",
                         "touched_no_reply", "own_run_log_sent", "open_opportunity", "sequence_stale", "account_owner_is_not_rep",
                         "abm_campaign_active", "product_signups", "replied", "clear"]

_DEFAULT_POLICY: dict[str, Any] = {
    "cooldowns": {"touched_no_reply_days": 30, "closed_lost_days": 90, "sales_yields_to_marketing_days": 14,
                  "sequence_stale_days": 45},
    "signal_override": {"min_strength": 4, "resulting_status": "clear", "reason": "follow-up style",
                        "require_signal_after_last_touch": True},
    "campaign_alignment": {"max_days_after_start_to_align": 120},
    "collisions": {"named_account_tier_1": {"contact_status": "align_to_campaign"},
                   "others": {"contact_status": "suppressed"}},
    "rules": [],
}


def load_policy(path: Path | None = None) -> dict[str, Any]:
    p = Path(path or settings.context_dir / "suppression_policy.yaml")
    if not p.exists():
        return _DEFAULT_POLICY
    data = yaml.safe_load(p.read_text()) or {}
    merged = {**_DEFAULT_POLICY, **data}
    for k in ("cooldowns", "signal_override", "campaign_alignment", "collisions"):
        merged[k] = {**_DEFAULT_POLICY[k], **(data.get(k) or {})}
    merged["_messages"] = {r["id"]: r.get("message", "") for r in (data.get("rules") or []) if "id" in r}
    return merged


# ---- small helpers ----

def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    s = str(s).strip()
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try:
            d = datetime.fromisoformat(s[:10])
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _days_ago(s: str | None, now: datetime) -> float | None:
    d = _parse_dt(s)
    return None if d is None else (now - d).total_seconds() / 86400


def same_rep(a: str | None, b: str | None) -> bool:
    """jordan.lee@cognition.com == jordan.lee == Jordan.Lee@Cognition.com. Never true for two Nones."""
    if not a or not b:
        return False
    la, lb = a.strip().lower(), b.strip().lower()
    return la == lb or la.split("@")[0] == lb.split("@")[0]


def _msg(policy: dict[str, Any], rule_id: str, default: str, **kw: Any) -> str:
    tpl = policy.get("_messages", {}).get(rule_id) or default
    try:
        return tpl.format(**kw)
    except (KeyError, IndexError):
        return default.format(**kw)


def _fmt_days(d: float | None) -> str:
    return "?" if d is None else str(int(d))


def _signal_override(signals: list[Signal] | None, contact: Contact, since: str | None, policy: dict[str, Any],
                     now: datetime) -> list[Signal]:
    """Signals that justify a follow-up despite a cooldown: strength >= min and newer than the last touch."""
    if not signals:
        return []
    so = policy["signal_override"]
    min_strength = int(so.get("min_strength", 4))
    require_after = bool(so.get("require_signal_after_last_touch", True))
    since_dt = _parse_dt(since)
    out: list[Signal] = []
    for s in signals:
        if s.strength < min_strength or not s.quote_verified and s.confidence < 0.6:
            continue
        if s.contact_id and s.contact_id != contact.id:
            continue
        if require_after and since_dt is not None:
            pub = _parse_dt(s.published_at) or max((_parse_dt(e.observed_at or e.retrieved_at) for e in s.evidence
                                                     if (e.observed_at or e.retrieved_at)), default=None)
            if pub is None or pub < since_dt:
                continue
        out.append(s)
    return out


# ---- account-level rules ----

def _account_rows(account: Account, acct: AccountStatus, rep_id: str | None, policy: dict[str, Any],
                  now: datetime) -> list[Touch]:
    rows: list[Touch] = []
    cd = policy["cooldowns"]
    dom = account.domain
    for r in acct.restrictions:
        rows.append(Touch(account_domain=dom, source="crm", kind="restriction", status="blocked", owner=acct.owner,
                          reason=_msg(policy, "account_restriction", "Account restriction: {restriction}", restriction=r),
                          detail={"rule_id": "account_restriction", "restriction": r}))
    for o in acct.closed_lost_all:
        days = _days_ago(o.get("close_date"), now)
        if days is not None and days <= float(cd["closed_lost_days"]):
            rows.append(Touch(account_domain=dom, source="crm", kind="closed_lost", status="blocked", owner=o.get("owner"),
                              at=o.get("close_date"),
                              reason=_msg(policy, "closed_lost_recent",
                                          "Closed lost {days_ago}d ago ({opp}; {loss_reason}). Cooldown {cooldown}d.",
                                          days_ago=_fmt_days(days), opp=o.get("name"), loss_reason=o.get("loss_reason") or "no reason logged",
                                          cooldown=cd["closed_lost_days"]),
                              detail={"rule_id": "closed_lost_recent", "opportunity": o}))
    for o in acct.open_opportunities:
        owner = o.get("owner")
        who = "you" if same_rep(owner, rep_id) else (owner or "unassigned")
        rows.append(Touch(account_domain=dom, source="crm", kind="open_opportunity", status="owner_review", owner=owner,
                          at=o.get("created_at"),
                          reason=_msg(policy, "open_opportunity",
                                      "Open opportunity '{opp}' ({stage}) owned by {owner}. Owner reviews every touch.",
                                      opp=o.get("name"), stage=o.get("stage"), owner=who),
                          detail={"rule_id": "open_opportunity", "opportunity": o, "rep_is_owner": same_rep(owner, rep_id)}))
    if acct.owner and rep_id and not same_rep(acct.owner, rep_id):
        rows.append(Touch(account_domain=dom, source="crm", kind="account_owner", status="owner_review", owner=acct.owner,
                          reason=f"Account owned by {acct.owner}; you are not the owner. Owner reviews before any touch.",
                          detail={"rule_id": "account_owner_is_not_rep", "tier": acct.tier}))
    max_align = float(policy["campaign_alignment"].get("max_days_after_start_to_align", 120))
    for camp in acct.abm_campaigns:
        if not camp.get("active", True):
            continue
        started = _days_ago(camp.get("started_at"), now)
        if started is not None and (started < 0 or started > max_align):
            continue
        tier1 = acct.named_account or acct.tier == 1
        coll = policy["collisions"]["named_account_tier_1" if tier1 else "others"]
        status: TouchStatus = coll.get("contact_status", "align_to_campaign")
        yields = float(cd.get("sales_yields_to_marketing_days", 14))
        if not tier1 and started is not None and started > yields:
            status = "align_to_campaign"
        reason = _msg(policy, "abm_campaign_active",
                      "ABM campaign '{campaign}' (theme: {theme}) started {started_at}. Align messaging to the theme.",
                      campaign=camp.get("name"), theme=camp.get("theme"), started_at=camp.get("started_at"))
        if status == "suppressed":
            reason = (f"Marketing campaign '{camp.get('name')}' started {camp.get('started_at')}; non-named account, "
                      f"sales yields for {int(yields)} days.")
        rows.append(Touch(account_domain=dom, source="marketing", kind="abm_campaign", status=status, owner=camp.get("owner"),
                          at=camp.get("started_at"), reason=reason,
                          detail={"rule_id": "abm_campaign_active", "campaign": camp.get("name"), "theme": camp.get("theme"),
                                  "audience": camp.get("audience"), "creative_summary": camp.get("creative_summary"),
                                  "collision": "sales leads, marketing aligns" if tier1 else "marketing leads"}))
    if acct.product_users > 0:
        rows.append(Touch(account_domain=dom, source="product", kind="product_signups", status="clear",
                          reason=_msg(policy, "product_signups", "{count} product signup(s) at {domain}. Lead with the product-usage angle.",
                                      count=acct.product_users, domain=dom),
                          detail={"rule_id": "product_signups", "count": acct.product_users,
                                  "contact_ids": acct.product_user_ids}))
    return rows


# ---- contact-level rules ----

def _contact_rows(contact: Contact, cs: ContactStatus | None, acct_rows: list[Touch], rep_id: str | None,
                  signals: list[Signal] | None, store: Any, policy: dict[str, Any], now: datetime) -> list[Touch]:
    rows: list[Touch] = []
    cd = policy["cooldowns"]
    dom = contact.account_domain
    cid = contact.id
    cooldown = float(cd["touched_no_reply_days"])
    so = policy["signal_override"]

    if cs and cs.do_not_contact:
        rows.append(Touch(contact_id=cid, account_domain=dom, source="crm", kind="dnc", status="blocked", owner=cs.owner,
                          at=cs.raw.get("Opt_Out_At__c"),
                          reason=_msg(policy, "dnc", "{name} opted out ({reason}). Never contact.", name=cs.name,
                                      reason=cs.dnc_reason or "do not contact flag"),
                          detail={"rule_id": "dnc", "crm_id": cs.id, "fields": {
                              "HasOptedOutOfEmail": cs.raw.get("HasOptedOutOfEmail"), "DoNotCall": cs.raw.get("DoNotCall"),
                              "Do_Not_Contact__c": cs.raw.get("Do_Not_Contact__c")}}))

    # account-level findings apply to every contact (blocked / owner_review / campaign alignment)
    for ar in acct_rows:
        if ar.kind in ("restriction", "closed_lost", "open_opportunity", "account_owner", "abm_campaign"):
            rows.append(ar.model_copy(update={"contact_id": cid}))

    if cs and not cs.do_not_contact:
        stale_days = float(cd.get("sequence_stale_days", 45))
        for s in cs.active_sequences:
            since = (s.enrolled_at or "")[:10]
            idle = _days_ago(s.last_step_at or s.enrolled_at, now)
            step = s.raw.get("CurrentStepNumber")
            if s.state == "paused" or (idle is not None and idle > stale_days):
                rows.append(Touch(contact_id=cid, account_domain=dom, source="sequencer", kind="sequence_enrollment",
                                  status="owner_review", owner=s.owner_email, at=s.enrolled_at,
                                  reason=f"Sequence '{s.sequence_name}' ({s.state}, idle {_fmt_days(idle)}d) owned by "
                                         f"{s.owner_email or 'unassigned'}. Owner decides whether it resumes.",
                                  detail={"rule_id": "sequence_stale", "sequence": s.model_dump(exclude={"raw"})}))
                continue
            if same_rep(s.owner_email, rep_id):
                reason = _msg(policy, "active_sequence_own",
                              "Already in your sequence '{sequence}' since {since}. Let it run or exit them first.",
                              sequence=s.sequence_name, since=since)
                rule = "active_sequence_own"
            else:
                reason = _msg(policy, "active_sequence_other_owner",
                              "In {owner}'s sequence '{sequence}' since {since} (step {step}). Ask {owner} before touching.",
                              owner=s.owner_email or "unassigned", sequence=s.sequence_name, since=since, step=step or "?")
                rule = "active_sequence_other_owner"
            rows.append(Touch(contact_id=cid, account_domain=dom, source="sequencer", kind="sequence_enrollment",
                              status="suppressed", owner=s.owner_email, at=s.enrolled_at, reason=reason,
                              detail={"rule_id": rule, "sequence": s.model_dump(exclude={"raw"}), "provider": s.provider}))

        last_touch = max([t for t in (cs.last_touched_at, cs.last_sent_at) if t], key=lambda t: _parse_dt(t) or now,
                         default=None)
        if last_touch:
            replied = _parse_dt(cs.last_reply_at) is not None and _parse_dt(cs.last_reply_at) >= (_parse_dt(last_touch) or now)
            days = _days_ago(last_touch, now)
            if not replied and days is not None and days < cooldown:
                fresh = _signal_override(signals, contact, last_touch, policy, now)
                if fresh:
                    rows.append(Touch(contact_id=cid, account_domain=dom, source="crm", kind="touched_no_reply",
                                      status=so.get("resulting_status", "clear"), owner=cs.owner, at=last_touch,
                                      reason=f"{so.get('reason', 'follow-up style')}: touched {_fmt_days(days)}d ago with no reply, "
                                             f"but a new strength-{max(s.strength for s in fresh)} signal exists ({fresh[0].claim}).",
                                      detail={"rule_id": "touched_no_reply", "override": "signal", "signal_ids": [s.id for s in fresh],
                                              "style": "follow_up"}))
                else:
                    rows.append(Touch(contact_id=cid, account_domain=dom, source="crm", kind="touched_no_reply", status="suppressed",
                                      owner=cs.owner, at=last_touch,
                                      reason=_msg(policy, "touched_no_reply", "Touched {days_ago}d ago by {owner}, no reply. Cooldown {cooldown}d.",
                                                  days_ago=_fmt_days(days), owner=cs.owner or "unknown", cooldown=int(cooldown)),
                                      detail={"rule_id": "touched_no_reply", "last_sent_at": cs.last_sent_at,
                                              "last_reply_at": cs.last_reply_at}))
            elif not replied and days is not None:
                rows.append(Touch(contact_id=cid, account_domain=dom, source="crm", kind="touched_no_reply", status="clear",
                                  owner=cs.owner, at=last_touch,
                                  reason=f"Touched {_fmt_days(days)}d ago by {cs.owner or 'unknown'} with no reply; cooldown of "
                                         f"{int(cooldown)}d elapsed. Reference the earlier note, do not restart cold.",
                                  detail={"rule_id": "touched_no_reply", "cooldown_elapsed": True, "style": "follow_up"}))
            elif replied:
                rows.append(Touch(contact_id=cid, account_domain=dom, source="crm", kind="replied", status="clear",
                                  owner=cs.owner, at=cs.last_reply_at,
                                  reason=f"Replied {_fmt_days(_days_ago(cs.last_reply_at, now))}d ago. Continue the thread, not a new one.",
                                  detail={"rule_id": "replied", "last_reply_at": cs.last_reply_at}))

    # the agent's own run log: previously sent drafts count as touches
    try:
        drafts = store.drafts(account_domain=dom) if store is not None else []
    except Exception as e:  # noqa: BLE001
        log.warning("touches: run log read failed: %s", e)
        drafts = []
    sent = [d for d in drafts if d.contact_id == cid and d.status == "sent"]
    if sent:
        latest = max(sent, key=lambda d: d.created_at)
        days = _days_ago(latest.created_at, now)
        replied = False
        try:
            for fb in store.feedback(draft_id=latest.id):
                note = (fb.note or "").lower()
                if fb.kind in ("replied", "meeting") or "replied" in note or "meeting" in note:
                    replied = True
        except Exception:  # noqa: BLE001
            pass
        if replied:
            rows.append(Touch(contact_id=cid, account_domain=dom, source="own_run_log", kind="replied", status="clear",
                              owner=latest.rep_id, at=latest.created_at,
                              reason="They replied to an earlier ARA draft. Continue that thread.",
                              detail={"rule_id": "replied", "draft_id": latest.id}))
        elif days is not None and days < cooldown:
            fresh = _signal_override(signals, contact, latest.created_at, policy, now)
            if fresh:
                rows.append(Touch(contact_id=cid, account_domain=dom, source="own_run_log", kind="email_sent",
                                  status=so.get("resulting_status", "clear"), owner=latest.rep_id, at=latest.created_at,
                                  reason=f"{so.get('reason', 'follow-up style')}: ARA draft sent {_fmt_days(days)}d ago, no reply, "
                                         f"but a new strength-{max(s.strength for s in fresh)} signal exists ({fresh[0].claim}).",
                                  detail={"rule_id": "own_run_log_sent", "override": "signal", "draft_id": latest.id,
                                          "signal_ids": [s.id for s in fresh], "style": "follow_up"}))
            else:
                rows.append(Touch(contact_id=cid, account_domain=dom, source="own_run_log", kind="email_sent", status="suppressed",
                                  owner=latest.rep_id, at=latest.created_at,
                                  reason=_msg(policy, "own_run_log_sent",
                                              "ARA draft sent {days_ago}d ago ({format}/{variant}), no reply logged. Cooldown {cooldown}d.",
                                              days_ago=_fmt_days(days), format=latest.format, variant=latest.variant, cooldown=int(cooldown)),
                                  detail={"rule_id": "own_run_log_sent", "draft_id": latest.id, "sent_count": len(sent)}))
        else:
            rows.append(Touch(contact_id=cid, account_domain=dom, source="own_run_log", kind="email_sent", status="clear",
                              owner=latest.rep_id, at=latest.created_at,
                              reason=f"ARA draft sent {_fmt_days(days)}d ago; cooldown elapsed. Write as a follow-up.",
                              detail={"rule_id": "own_run_log_sent", "cooldown_elapsed": True, "draft_id": latest.id, "style": "follow_up"}))

    if not rows:
        rows.append(Touch(contact_id=cid, account_domain=dom, source="crm", kind="none", status="clear",
                          owner=cs.owner if cs else None,
                          reason=_msg(policy, "clear", "No CRM, sequencer, marketing, or run-log touch found."),
                          detail={"rule_id": "clear", "crm_match": bool(cs)}))
    return rows


def default_sequencers() -> list[Any]:
    """Outreach / Salesloft read-only clients for every sequencer whose key is set (empty list otherwise)."""
    import os
    out: list[Any] = []
    if os.environ.get("OUTREACH_TOKEN"):
        try:
            from ara.adapters.outreach import OutreachSequencer
            out.append(OutreachSequencer())
        except Exception as e:  # noqa: BLE001
            log.warning("outreach sequencer unavailable: %s", e)
    if os.environ.get("SALESLOFT_API_KEY"):
        try:
            from ara.adapters.salesloft import SalesloftSequencer
            out.append(SalesloftSequencer())
        except Exception as e:  # noqa: BLE001
            log.warning("salesloft sequencer unavailable: %s", e)
    return out


def _merge_sequencers(contact: Contact, cs: ContactStatus | None, sequencers: list[Any]) -> ContactStatus | None:
    """Fold active sequencer enrollments (Outreach, Salesloft) into the CRM status; creates a status when the CRM had none."""
    email = contact.email or (cs.email if cs else None)
    if not email or not sequencers:
        return cs
    found = []
    for sq in sequencers:
        try:
            found.extend(sq.active_sequences(email))
        except Exception as e:  # noqa: BLE001
            log.warning("touches: %s lookup failed for %s: %s", getattr(sq, "provider", sq), email, e)
    if not found:
        return cs
    if cs is None:
        cs = ContactStatus(id=contact.id, name=contact.name, email=email, linkedin_url=contact.linkedin_url)
    have = {(s.provider, s.sequence_id) for s in cs.active_sequences}
    cs.active_sequences = cs.active_sequences + [s for s in found if (s.provider, s.sequence_id) not in have and s.state in ("active", "paused")]
    cs.raw.setdefault("sequencers", [s.model_dump(exclude={"raw"}) for s in found])
    return cs


def check_touches(account: Account, contacts: list[Contact], run_id: str, rep_id: str | None,
                  crm: CRMAdapter | None = None, *, signals: list[Signal] | None = None, store: Any = None,
                  now: str | None = None, policy_path: Path | None = None, persist: bool = True,
                  sequencers: list[Any] | None = None) -> list[Touch]:
    """Apply the suppression policy to one account and its contacts. Persists with store.put_touches and returns rows.

    `now` pins the clock (ISO) so fixtures and tests are stable. `signals` enables the follow-up override.
    `sequencers` are read-only Outreach/Salesloft clients (`active_sequences(email)`); None means "whatever keys are
    set", so without OUTREACH_TOKEN / SALESLOFT_API_KEY the behaviour is unchanged.
    """
    from ara.facts.store import get_store

    policy = load_policy(policy_path)
    clock = _parse_dt(now) or datetime.now(UTC)
    crm = crm or get_crm()
    store = store if store is not None else get_store()
    sequencers = default_sequencers() if sequencers is None else sequencers
    acct = crm.account_status(account.domain)
    log.info("touches: %s crm=%s tier=%s open_opps=%d abm=%d product_users=%d contacts=%d", account.domain,
             "found" if acct.found else "missing", acct.tier, len(acct.open_opportunities), len(acct.abm_campaigns),
             acct.product_users, len(contacts))

    acct_rows = _account_rows(account, acct, rep_id, policy, clock)
    touches: list[Touch] = list(acct_rows)
    for c in contacts:
        cs = None
        try:
            cs = crm.get_contact(linkedin_url=c.linkedin_url, name=c.name)
        except Exception as e:  # noqa: BLE001
            log.warning("touches: crm lookup failed for %s: %s", c.name, e)
        cs = _merge_sequencers(c, cs, sequencers)
        touches.extend(_contact_rows(c, cs, acct_rows, rep_id, signals, store, policy, clock))

    for t in touches:
        t.detail.setdefault("checked_at", clock.replace(microsecond=0).isoformat())
        t.detail.setdefault("rep_id", rep_id)
    if persist:
        store.put_touches(run_id, touches)
        for t in touches:
            if t.status != "clear":
                try:
                    crm.write_touch(t)
                except Exception as e:  # noqa: BLE001
                    log.warning("touches: crm.write_touch failed: %s", e)
    return touches


def touch_map(touches: list[Touch]) -> dict[str, dict[str, Any]]:
    """contact_id -> {status, reason, owner, at, kinds, rule_ids, rows}. Most restrictive row wins.

    Account-level rows (contact_id None) fold into every contact and also appear under key "__account__".
    """
    acct_rows = [t for t in touches if t.contact_id is None]
    out: dict[str, dict[str, Any]] = {}

    def fold(key: str, rows: list[Touch]) -> None:
        if not rows:
            return
        def rank(t: Touch) -> tuple[int, int, str]:
            rid = str(t.detail.get("rule_id"))
            prio = len(RULE_ORDER) - RULE_ORDER.index(rid) if rid in RULE_ORDER else 0
            return (STATUS_RANK.get(t.status, 0), prio, t.at or "")

        best = max(rows, key=rank)
        out[key] = {
            "status": best.status, "reason": best.reason, "owner": best.owner, "at": best.at, "kind": best.kind,
            "kinds": sorted({t.kind for t in rows}), "rule_ids": sorted({str(t.detail.get("rule_id")) for t in rows}),
            "style": next((t.detail.get("style") for t in rows if t.detail.get("style")), None),
            "campaign_theme": next((t.detail.get("theme") for t in rows if t.kind == "abm_campaign"), None),
            "product_signups": next((t.detail.get("count") for t in rows if t.kind == "product_signups"), 0),
            "rows": len(rows),
        }

    fold("__account__", acct_rows)
    by_contact: dict[str, list[Touch]] = {}
    for t in touches:
        if t.contact_id is not None:
            by_contact.setdefault(t.contact_id, []).append(t)
    for cid, rows in by_contact.items():
        extra = [a for a in acct_rows if a.kind in ("restriction", "closed_lost", "open_opportunity", "account_owner", "abm_campaign")
                 and not any(r.kind == a.kind for r in rows)]
        fold(cid, rows + extra)
    return out
