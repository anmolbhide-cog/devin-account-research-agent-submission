"""The plan: one priority and one action per contact and per account, from the brief rows alone."""
from __future__ import annotations

from datetime import date, datetime, timezone

from ara.plan import build_plan, plan_summary

TODAY = date(2026, 10, 9)


def _contact(cid: str, role: str, name: str, *, anchor: bool = True, rank: float = 0.5) -> dict:
    return {"id": cid, "name": name, "title": f"{name} title", "buying_role": role, "is_anchor": anchor, "rank_score": rank}


def _draft(did: str, cid: str, *, fmt: str = "email", status: str = "draft", passed: bool = True, checks: dict | None = None,
           subject: str | None = "Cosmos port", created: str = "2026-10-08T10:00:00Z") -> dict:
    return {"id": did, "contact_id": cid, "format": fmt, "status": status, "passed_all_checks": passed, "subject": subject,
            "checks": checks if checks is not None else {"banned_words": {"passed": passed, "detail": ""}}, "created_at": created}


def _brief(**over) -> dict:
    base = {
        "run": {"run_id": "r1", "stage": "done", "started_at": "2026-10-08T09:00:00Z"},
        "contacts": [], "drafts": [], "touches": [], "warm_paths": [], "signals": [], "interactions": [], "next_step": None,
    }
    base.update(over)
    return base


def test_cleared_champion_with_passing_draft_is_p1_now() -> None:
    plan = build_plan(_brief(contacts=[_contact("c1", "champion", "Hadi Saab")], drafts=[_draft("d1", "c1")]), today=TODAY)
    assert plan["priority"] == 1 and plan["label"] == "Now"
    assert plan["do"].startswith('Review and send the email "Cosmos port" to Hadi')
    assert plan["contact_id"] == "c1" and plan["draft_id"] == "d1" and plan["tab"] == "messages"
    item = plan["contacts"]["c1"]
    assert item["status"] == "ready" and item["rank"] == 1
    assert plan["counts"] == {"p1": 1, "p2": 0, "p3": 0, "blocked": 0, "ready": 1}


def test_owner_review_gates_to_p2_and_names_the_owner() -> None:
    touches = [{"contact_id": None, "status": "owner_review", "reason": "Account owned by jordan.lee@cognition.com", "owner": "jordan.lee@cognition.com"}]
    plan = build_plan(_brief(contacts=[_contact("c1", "economic_buyer", "Akshara Venkatesh")], drafts=[_draft("d1", "c1")], touches=touches), today=TODAY)
    item = plan["contacts"]["c1"]
    assert item["priority"] == 2 and item["status"] == "coordinate"
    assert item["do"] == 'Get Jordan Lee\'s OK, then send the email "Cosmos port" to Akshara'
    assert plan["priority"] == 2 and plan["label"] == "This week"


def test_blocked_contact_is_never_actionable() -> None:
    touches = [{"contact_id": "c1", "status": "blocked", "reason": "On the do-not-contact list", "owner": None}]
    plan = build_plan(_brief(contacts=[_contact("c1", "champion", "Pat Doe")], drafts=[_draft("d1", "c1")], touches=touches), today=TODAY)
    item = plan["contacts"]["c1"]
    assert item["priority"] == 3 and item["status"] == "blocked" and item["do"] == "Do not contact"
    assert plan["queue"] == [] and plan["do"] == "Do not contact"


def test_failing_draft_asks_for_a_fix_first() -> None:
    d = _draft("d1", "c1", passed=False, checks={"banned_words": {"passed": False, "detail": "seamless"}, "claims_cited": {"passed": True}})
    plan = build_plan(_brief(contacts=[_contact("c1", "champion", "Sam Lee")], drafts=[d]), today=TODAY)
    item = plan["contacts"]["c1"]
    assert item["priority"] == 2 and item["status"] == "fix"
    assert item["do"].startswith('Fix the email "Cosmos port" (1 check failing)') and "banned words" in item["why"]


def test_sent_then_follow_up_after_five_days() -> None:
    sent = _draft("d1", "c1", status="sent", created="2026-10-01T10:00:00Z")
    follow = _draft("d2", "c1", fmt="email_followup", subject=None)
    early = build_plan(_brief(contacts=[_contact("c1", "champion", "Sam Lee")], drafts=[sent, follow]), today=date(2026, 10, 3))
    assert early["contacts"]["c1"]["status"] == "waiting" and "follow up on 2026-10-06" in early["contacts"]["c1"]["do"]
    late = build_plan(_brief(contacts=[_contact("c1", "champion", "Sam Lee")], drafts=[sent, follow]), today=TODAY)
    assert late["contacts"]["c1"]["status"] == "ready" and late["contacts"]["c1"]["draft_id"] == "d2"
    assert late["contacts"]["c1"]["do"] == "Send the follow-up to Sam"


def test_warm_path_and_signal_fallbacks_without_drafts() -> None:
    contacts = [_contact("c1", "champion", "Casey Picker"), _contact("c2", "technical_evaluator", "Jared Sheehan", anchor=False), _contact("c3", "wider_net", "Someone Else", anchor=False)]
    warm = [{"target_contact_id": "c1", "type": "alumni_bridge", "via": "Maria Gomez", "route": "Maria worked with Casey at Ford", "score": 0.7}]
    signals = [{"contact_id": "c2", "cls": "modernization_program", "claim": "Jared posted about a Java upgrade", "strength": 4}]
    plan = build_plan(_brief(contacts=contacts, warm_paths=warm, signals=signals), today=TODAY)
    assert plan["contacts"]["c1"]["do"] == "Ask Maria Gomez for an intro to Casey" and plan["contacts"]["c1"]["tab"] == "warm-paths"
    assert plan["contacts"]["c2"]["status"] == "draft" and plan["contacts"]["c2"]["priority"] == 2
    assert plan["contacts"]["c3"]["priority"] == 3 and plan["contacts"]["c3"]["do"] == "Watch"
    assert [it["contact_id"] for it in plan["queue"]] == ["c1", "c2"]
    assert plan["priority"] == 2 and plan["kind"] == "contact"


def test_call_next_step_beats_every_contact() -> None:
    ns = {"step": {"rule": "deliver_artifact", "action": "Deliver the asked-for artifact within 24h: scoped estimate", "their_deadline": "2026-10-09", "contact_id": "c1"},
          "interaction_id": "i1", "evidence": []}
    plan = build_plan(_brief(contacts=[_contact("c1", "champion", "Kishore Sayee")], drafts=[_draft("d1", "c1")],
                             interactions=[{"id": "i1", "at": "2026-10-02T15:00:00Z"}], next_step=ns), today=TODAY)
    assert plan["priority"] == 1 and plan["kind"] == "call" and plan["tab"] == "conversations"
    assert plan["do"].startswith("Deliver the asked-for artifact") and "2026-10-02 call" in plan["why"] and "2026-10-09" in plan["why"]
    assert plan["contact_name"] == "Kishore Sayee"
    # a broken next_step never hides the contact plan
    broken = build_plan(_brief(contacts=[_contact("c1", "champion", "Kishore Sayee")], drafts=[_draft("d1", "c1")], next_step={"error": "boom"}), today=TODAY)
    assert broken["kind"] == "contact" and broken["priority"] == 1


def test_running_and_stalled_runs() -> None:
    fresh = _brief(run={"run_id": "r", "stage": "org", "started_at": "2026-10-08T23:30:00Z"}, contacts=[_contact("c1", "champion", "A B")], drafts=[_draft("d1", "c1")])
    plan = build_plan(fresh, today=date(2026, 10, 8))
    # `today` pinned to the run's own day: midnight is before 23:30, so the run counts as fresh
    assert plan["status"] == "wait" and plan["do"] == "Wait for the run to finish" and plan["priority"] == 2
    stalled = build_plan(fresh, now=datetime(2026, 10, 9, 12, tzinfo=timezone.utc))  # 12.5h later, past STALE_HOURS
    assert stalled["kind"] == "contact" and stalled["note"] and "stalled" in stalled["note"]


def test_no_run_and_summary_shape() -> None:
    plan = build_plan(_brief(run=None), today=TODAY)
    assert plan["do"] == "Run research" and plan["priority"] == 3
    s = plan_summary(plan)
    assert s is not None and "queue" not in s and "contacts" not in s and s["label"] == "Later"
    assert plan_summary(None) is None


def test_queue_order_is_priority_then_role_then_rank() -> None:
    contacts = [_contact("eb", "economic_buyer", "E B", rank=0.2), _contact("ch", "champion", "C H", rank=0.9),
                _contact("te", "technical_evaluator", "T E", rank=0.95, anchor=False)]
    drafts = [_draft("d1", "eb"), _draft("d2", "ch"), _draft("d3", "te")]
    plan = build_plan(_brief(contacts=contacts, drafts=drafts), today=TODAY)
    assert [it["contact_id"] for it in plan["queue"]] == ["eb", "ch", "te"]
    assert [it["priority"] for it in plan["queue"]] == [1, 1, 2]
    assert plan["contacts"]["te"]["why"].endswith("anchors go first")
