"""The plan: one priority and one plain action for the account and for every contact in it.

Sources: the brief's own rows (contacts, drafts, touches, warm paths, signals, interactions) and the call-based
next step from ara.conversations.next_step. Costs: none; the plan is a deterministic rule table, so it is rebuilt
on every read and never stored. Inferred: nothing beyond the rules below, each of which is stated on the item it
produced (`why`).

Priorities (the only three the console shows):
  1  Now        a call asked for something, or a cleared contact has a draft that passed every check
  2  This week  a draft exists but needs the account owner's OK, a campaign alignment, or a fix; or an intro route
  3  Later      nothing sendable yet (no draft, no route), waiting on a reply, or do-not-contact

Contact rule table, first match wins:
  blocked / suppressed touch        -> 3  "Do not contact"
  a draft was sent                  -> 3  "Wait for a reply" (or send the follow-up once five days have passed)
  approved draft                    -> 1 (or 2 when the owner / campaign must clear it)  "Send ..."
  draft that passed every check     -> 1 for a champion or economic buyer on a clear touch map, else 2
  draft failing checks              -> 2  "Fix ... then send"
  warm path targets the contact     -> 2  "Ask <via> for an intro"
  a signal is attributed to them    -> 2  "Reply to their post"
  anchor without a draft            -> 3  "Draft outreach"
  everyone else                     -> 3  "Watch"

Account rule table:
  run still in progress (< 1h old)  -> 2  "Wait for the run"; an older unfinished run is planned from what landed
  call next step fired              -> 1  the step's action
  else                              -> the top contact item, or 3 "Run research" when there is no run.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

__all__ = ["build_plan", "plan_summary", "PRIORITY_LABEL", "ROLE_ORDER"]

PRIORITY_LABEL: dict[int, str] = {1: "Now", 2: "This week", 3: "Later"}

ROLE_ORDER: dict[str, int] = {
    "economic_buyer": 0, "champion": 1, "technical_evaluator": 2, "blocker": 3, "adjacent": 4, "wider_net": 5, "unknown": 6,
}
ROLE_LABEL: dict[str, str] = {
    "economic_buyer": "economic buyer", "champion": "champion", "technical_evaluator": "technical evaluator",
    "blocker": "blocker", "adjacent": "adjacent", "wider_net": "wider net", "unknown": "unknown role",
}
FORMAT_LABEL: dict[str, str] = {
    "email": "email", "email_followup": "follow-up email", "linkedin_note": "LinkedIn note",
    "linkedin_message": "LinkedIn message", "internal_forward": "internal forward",
}
_TOUCH_RANK: dict[str, int] = {"blocked": 0, "suppressed": 1, "owner_review": 2, "align_to_campaign": 3, "clear": 4}
_TERMINAL = {"done", "failed", "aborted"}
FOLLOW_UP_DAYS = 5
STALE_HOURS = 1


def _first(name: str | None) -> str:
    return (name or "").split()[0] if name else "them"


def _person(owner: str | None) -> str:
    """jordan.lee@cognition.com -> Jordan Lee; anything else unchanged."""
    if not owner:
        return "the account owner"
    local = owner.split("@", 1)[0] if "@" in owner else owner
    parts = [w for w in local.replace("_", ".").replace("-", ".").split(".") if w]
    return " ".join(w[:1].upper() + w[1:] for w in parts) if "@" in owner and parts else owner


def _iso_day(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(str(s)[:10])
        except ValueError:
            return None


def _stale(run: dict[str, Any] | None, now: datetime) -> bool:
    """A non-terminal run older than STALE_HOURS is planned from what landed instead of asking the rep to wait."""
    if not run:
        return False
    try:
        started = datetime.fromisoformat(str(run.get("started_at")).replace("Z", "+00:00"))
    except ValueError:
        return True
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return (now - started) > timedelta(hours=STALE_HOURS)


def _touch_state(cid: str, touches: list[dict[str, Any]]) -> tuple[str, str, str | None]:
    """Worst touch status that applies to the contact: their own rows plus account-level rows. Returns (status, reason, owner)."""
    worst: dict[str, Any] | None = None
    for t in touches:
        if t.get("contact_id") not in (cid, None):
            continue
        if worst is None or _TOUCH_RANK.get(t.get("status", "clear"), 4) < _TOUCH_RANK.get(worst.get("status", "clear"), 4):
            worst = t
    if worst is None:
        return "clear", "", None
    return str(worst.get("status") or "clear"), str(worst.get("reason") or ""), worst.get("owner")


def _draft_rank(d: dict[str, Any]) -> tuple[int, int, str]:
    status = {"approved": 0, "draft": 1, "rejected": 3, "skipped": 3, "sent": 4}.get(str(d.get("status")), 2)
    fmt = {"email": 0, "linkedin_message": 1, "linkedin_note": 2, "email_followup": 3, "internal_forward": 4}.get(str(d.get("format")), 5)
    return (status, 0 if d.get("passed_all_checks") else 1, str(fmt) + str(d.get("created_at") or ""))


def _failing(d: dict[str, Any]) -> list[str]:
    out = []
    for name, v in (d.get("checks") or {}).items():
        passed = v if isinstance(v, bool) else bool((v or {}).get("passed")) if isinstance(v, dict) else True
        if not passed:
            out.append(str(name).replace("_", " "))
    return out


def _gate(touch: str, reason: str, owner: str | None) -> tuple[int, str, str] | None:
    """Priority floor, imperative prefix and reason when the touch map asks for coordination first."""
    if touch == "owner_review":
        who = _person(owner)
        return 2, f"Get {who}'s OK, then ", reason or f"{who} owns this account"
    if touch == "align_to_campaign":
        return 2, "Align with marketing, then ", reason or "an active campaign covers this contact"
    return None


def _contact_item(c: dict[str, Any], drafts: list[dict[str, Any]], touches: list[dict[str, Any]],
                  warm: list[dict[str, Any]], signals: list[dict[str, Any]], today: date) -> dict[str, Any]:
    cid = c["id"]
    role = str(c.get("buying_role") or "unknown")
    touch, reason, owner = _touch_state(cid, touches)
    item: dict[str, Any] = {
        "contact_id": cid, "name": c.get("name"), "title": c.get("title"), "buying_role": role,
        "touch_status": touch, "owner": owner, "draft_id": None, "draft_label": None, "tab": "buying-map",
        "priority": 3, "status": "watch", "do": "Watch", "why": "",
    }
    gate = _gate(touch, reason, owner)

    if touch in ("blocked", "suppressed"):
        item.update(priority=3, status="blocked", tab="touch-map", do="Do not contact",
                    why=reason or "the touch map blocks this contact")
        return item

    mine = sorted([d for d in drafts if d.get("contact_id") == cid], key=_draft_rank)
    sent = [d for d in mine if d.get("status") == "sent"]
    if sent:
        last = max(sent, key=lambda d: str(d.get("created_at") or ""))
        sent_on = _iso_day(last.get("created_at")) or today
        follow = next((d for d in mine if d.get("format") == "email_followup" and d.get("status") in ("draft", "approved")), None)
        due = sent_on + timedelta(days=FOLLOW_UP_DAYS)
        if follow and today >= due:
            item.update(priority=2 if gate is None else gate[0], status="ready", tab="messages", draft_id=follow["id"],
                        draft_label=FORMAT_LABEL["email_followup"], do=f"Send the follow-up to {_first(c.get('name'))}",
                        why=f"{FORMAT_LABEL[str(last.get('format'))]} sent {sent_on.isoformat()}, no reply recorded in {FOLLOW_UP_DAYS} days")
        else:
            item.update(priority=3, status="waiting", tab="messages", draft_id=last["id"],
                        do=f"Wait for a reply; follow up on {due.isoformat()}" if follow else "Wait for a reply",
                        why=f"{FORMAT_LABEL.get(str(last.get('format')), 'message')} sent {sent_on.isoformat()}")
        return item

    live = [d for d in mine if d.get("status") in ("draft", "approved")]
    if live:
        best = live[0]
        label = FORMAT_LABEL.get(str(best.get("format")), str(best.get("format")))
        subject = best.get("subject")
        what = f"the {label}" + (f' "{subject}"' if subject and best.get("format") in ("email", "email_followup") else "")
        item.update(draft_id=best["id"], draft_label=label, tab="messages")
        if best.get("status") == "approved":
            p, prefix, why = (1, "", "approved by the rep") if gate is None else (gate[0], gate[1], gate[2])
            do = f"{prefix}send {what} to {_first(c.get('name'))}"
            item.update(priority=p, status="ready" if gate is None else "coordinate", do=do[0].upper() + do[1:], why=why)
            return item
        if best.get("passed_all_checks"):
            senior = role in ("economic_buyer", "champion")
            if gate is None:
                p = 1 if senior else 2
                why = f"{ROLE_LABEL[role]}, every check passed, touch map clear" if senior else f"{ROLE_LABEL[role]}: every check passed, touch map clear, but anchors go first"
                item.update(priority=p, status="ready", do=f"Review and send {what} to {_first(c.get('name'))}", why=why)
            else:
                item.update(priority=gate[0], status="coordinate", do=f"{gate[1]}send {what} to {_first(c.get('name'))}", why=gate[2])
            return item
        failing = _failing(best)
        n = len(failing)
        item.update(priority=2, status="fix",
                    do=f"Fix {what} ({n} check{'s' if n != 1 else ''} failing), then send",
                    why=("failing: " + ", ".join(failing[:3])) if failing else "the draft did not pass every check")
        return item

    routes = sorted([w for w in warm if w.get("target_contact_id") == cid], key=lambda w: -float(w.get("score") or 0))
    if routes:
        w = routes[0]
        first, via, kind = _first(c.get("name")), str(w.get("via") or "a shared contact"), str(w.get("type") or "")
        do = {
            "alumni_bridge": f"Ask {via} for an intro to {first}",
            "direct_engagement": f"Pick up the thread with {first}: they engaged with {via}",
            "prior_exposure": f"Reach {first} and reference {via}",
            "vendor_cluster": f"Open with the shared vendor ({via}) when you reach {first}",
            "shared_community": f"Open with the shared community ({via}) when you reach {first}",
        }.get(kind, f"Use the warm path via {via} to reach {first}")
        item.update(priority=2, status="intro", tab="warm-paths", do=do,
                    why=str(w.get("route") or w.get("suggested_ask") or f"{kind.replace('_', ' ')} route"))
        return item

    theirs = sorted([s for s in signals if s.get("contact_id") == cid], key=lambda s: -int(s.get("strength") or 0))
    if theirs:
        s = theirs[0]
        item.update(priority=2, status="draft", tab="signals", do=f"Reply to {_first(c.get('name'))}'s post, then draft outreach",
                    why=str(s.get("claim") or s.get("cls") or "a signal is attributed to them"))
        return item

    if c.get("is_anchor") or role in ("economic_buyer", "champion"):
        item.update(priority=3, status="draft", tab="messages", do=f"Draft outreach to {_first(c.get('name'))} once a signal lands",
                    why=f"{ROLE_LABEL[role]} with no draft yet")
        return item
    item.update(priority=3, status="watch", do="Watch", why=f"{ROLE_LABEL[role]}; no draft, route or signal")
    return item


def _sort_key(it: dict[str, Any], contacts_by_id: dict[str, dict[str, Any]]) -> tuple[Any, ...]:
    c = contacts_by_id.get(it["contact_id"], {})
    return (it["priority"], ROLE_ORDER.get(it["buying_role"], 9), -float(c.get("rank_score") or 0), str(it.get("name") or ""))


def _call_step(next_step: dict[str, Any] | None, interactions: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not next_step or not isinstance(next_step, dict) or next_step.get("error"):
        return None
    step = next_step.get("step")
    if not isinstance(step, dict) or not step.get("action"):
        return None
    it = next((i for i in interactions if i.get("id") == next_step.get("interaction_id")), None)
    when = _iso_day((it or {}).get("at"))
    rule = str(step.get("rule") or "").replace("_", " ")
    why = f"From the {when.isoformat()} call" if when else "From the latest call"
    if rule:
        why += f": rule '{rule}'"
    if step.get("their_deadline"):
        why += f"; their deadline {step['their_deadline']}"
    return {
        "priority": 1, "status": "call", "kind": "call", "tab": "conversations",
        "do": str(step["action"]), "why": why,
        "contact_id": step.get("contact_id"), "draft_id": None,
    }


def build_plan(brief: dict[str, Any], *, now: datetime | None = None, today: date | None = None) -> dict[str, Any]:
    """Plan for one brief dict (ara.api.build_brief shape, or any dict with the same list keys).

    `now` is UTC. `today` pins the clock to midnight UTC of that day (tests and replays); `now` wins when both are given.
    """
    if now is None and today is not None:
        now = datetime(today.year, today.month, today.day, tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    today = now.date()
    contacts: list[dict[str, Any]] = brief.get("contacts") or []
    drafts: list[dict[str, Any]] = brief.get("drafts") or []
    touches: list[dict[str, Any]] = brief.get("touches") or []
    warm: list[dict[str, Any]] = brief.get("warm_paths") or []
    signals: list[dict[str, Any]] = brief.get("signals") or []
    interactions: list[dict[str, Any]] = brief.get("interactions") or []
    run: dict[str, Any] | None = brief.get("run")
    by_id = {c["id"]: c for c in contacts if c.get("id")}

    items = [_contact_item(c, drafts, touches, warm, signals, today) for c in contacts if c.get("id")]
    items.sort(key=lambda it: _sort_key(it, by_id))
    for i, it in enumerate(items, start=1):
        it["rank"] = i
    counts = {"p1": sum(1 for i in items if i["priority"] == 1), "p2": sum(1 for i in items if i["priority"] == 2),
              "p3": sum(1 for i in items if i["priority"] == 3), "blocked": sum(1 for i in items if i["status"] == "blocked"),
              "ready": sum(1 for i in items if i["status"] == "ready")}
    queue = [it for it in items if it["priority"] <= 2]

    head: dict[str, Any]
    note: str | None = None
    running = bool(run) and run.get("stage") not in _TERMINAL
    if running and _stale(run, now):
        running = False
        note = f"run stalled at stage '{run.get('stage')}' (started {str(run.get('started_at'))[:10]}); planned from the rows that landed"
    if running:
        head = {"priority": 2, "status": "wait", "kind": "run", "tab": "overview", "contact_id": None, "draft_id": None,
                "do": "Wait for the run to finish", "why": f"stage '{run.get('stage')}' is still running; the plan fills in as rows land"}
    else:
        call = _call_step(brief.get("next_step"), interactions)
        if call is not None:
            head = call
        elif queue:
            top = queue[0]
            head = {"priority": top["priority"], "status": top["status"], "kind": "contact", "tab": top["tab"],
                    "contact_id": top["contact_id"], "draft_id": top["draft_id"],
                    "do": top["do"] if top["status"] in ("intro", "draft") else f"{top['do']} ({top.get('title') or ROLE_LABEL[top['buying_role']]})",
                    "why": top["why"]}
        elif run is None:
            head = {"priority": 3, "status": "run", "kind": "run", "tab": "overview", "contact_id": None, "draft_id": None,
                    "do": "Run research", "why": "no run for this account yet"}
        elif counts["blocked"] and counts["blocked"] == len(items):
            head = {"priority": 3, "status": "blocked", "kind": "none", "tab": "touch-map", "contact_id": None, "draft_id": None,
                    "do": "Do not contact", "why": "every contact is blocked or suppressed on the touch map"}
        else:
            head = {"priority": 3, "status": "watch", "kind": "none", "tab": "signals", "contact_id": None, "draft_id": None,
                    "do": "Nothing to send yet; watch for a signal", "why": "no draft passed checks and no intro route was found"}
    if head.get("contact_id") and head["contact_id"] in by_id:
        head["contact_name"] = by_id[head["contact_id"]].get("name")
    head["label"] = PRIORITY_LABEL[int(head["priority"])]
    return {
        **head,
        "note": note,
        "counts": counts,
        "queue": queue,
        "contacts": {it["contact_id"]: it for it in items},
        "legend": {str(k): v for k, v in PRIORITY_LABEL.items()},
        "computed_on": today.isoformat(),
    }


def plan_summary(plan: dict[str, Any] | None) -> dict[str, Any] | None:
    """The account-level part only, for list views."""
    if not plan:
        return None
    keys = ("priority", "label", "status", "kind", "tab", "do", "why", "contact_id", "contact_name", "draft_id", "counts", "computed_on")
    return {k: plan.get(k) for k in keys if k in plan}
