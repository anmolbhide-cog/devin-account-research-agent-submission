"""Next step after a call: the PRD rule table, applied deterministically to the extracted call notes.

Sources: Interaction.extracted (from ara.conversations.extract) and the stored utterances for quotes; the contact
list for name matching. Costs: one optional Haiku call for the one-paragraph rationale (about $0.001); the
decision itself is code. Inferred: which contact a spoken name refers to (last-name match, flagged in evidence).

Rule table, in priority order (first match is the step, the rest are alternatives):
  1. asked-for artifact          -> deliver it within 24h (draft: email, call_led)
  2. security objection          -> security note to the blocker persona + add the named security lead
  3. new name on the call        -> add to the buying map with utterance evidence
  4. champion, no economic buyer -> ghostwritten forward for the champion + exec touch around the 3rd interaction
  5. commitment with a date      -> reminder + check-in draft two days before
  6. competitor spoken of well   -> battle-card reframe (never name-calling)
  7. cold sentiment              -> two-week pause, then a value touch
  8. pilot discussed             -> pilot scoping outline
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any

from ara.config import settings
from ara.llm import wrap_data
from ara.schemas import Account, Contact, Interaction, Utterance, now_iso, stable_id

log = logging.getLogger(__name__)

__all__ = ["propose_next_step", "RULES", "match_contact"]

RULES: list[str] = ["deliver_artifact", "security_note", "add_to_buying_map", "exec_touch", "commitment_reminder",
                    "battle_card_reframe", "pause_then_value_touch", "pilot_scoping"]

_ORDINALS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth", "eleventh",
             "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth", "eighteenth", "nineteenth",
             "twentieth", "twentyfirst", "twentysecond", "twentythird", "twentyfourth", "twentyfifth", "twentysixth",
             "twentyseventh", "twentyeighth", "twentyninth", "thirtieth", "thirtyfirst"]
_SECURITY_HINT = re.compile(r"appsec|app ?security|security|infosec|ciso|governance|privacy|compliance", re.I)


def match_contact(name: str | None, contacts: list[Contact]) -> Contact | None:
    """Spoken name -> Contact. Exact full name first, then unique last-name or first-name match."""
    if not name:
        return None
    n = re.sub(r"[^a-z ]", "", name.lower()).strip()
    if not n:
        return None
    for c in contacts:
        if re.sub(r"[^a-z ]", "", c.name.lower()).strip() == n:
            return c
    parts = n.split()
    for part in (parts[-1], parts[0]):
        hits = [c for c in contacts if part in re.sub(r"[^a-z ]", "", c.name.lower()).split()]
        if len(hits) == 1:
            return hits[0]
    return None


def _parse_date(s: str | None, anchor: date | None = None) -> date | None:
    if not s:
        return None
    s = str(s).strip()
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        pass
    anchor = anchor or date.today()
    low = s.lower()
    # "Friday the ninth", "the 9th", "by the 15th": day of month, this month or next
    m = re.search(r"\bthe (\d{1,2})(?:st|nd|rd|th)?\b|\bthe (first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|"
                  r"eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|nineteenth|twentieth|"
                  r"twenty[- ]first|twenty[- ]second|twenty[- ]third|twenty[- ]fourth|twenty[- ]fifth|twenty[- ]sixth|"
                  r"twenty[- ]seventh|twenty[- ]eighth|twenty[- ]ninth|thirtieth|thirty[- ]first)\b", low)
    if m:
        day = int(m.group(1)) if m.group(1) else _ORDINALS.index(re.sub(r"[- ]", "", m.group(2))) + 1
        for months_ahead in (0, 1):
            y, mo = anchor.year, anchor.month + months_ahead
            if mo > 12:
                y, mo = y + 1, mo - 12
            try:
                cand = date(y, mo, day)
            except ValueError:
                continue
            if cand >= anchor:
                return cand
    m = re.search(r"in (\d+) days?", low)
    if m:
        return anchor + timedelta(days=int(m.group(1)))
    if "tomorrow" in low:
        return anchor + timedelta(days=1)
    if "tonight" in low or "today" in low or "end of day" in low:
        return anchor
    if "end of next week" in low or "next friday" in low:
        days_to_friday = (4 - anchor.weekday()) % 7
        return anchor + timedelta(days=days_to_friday + 7)
    if "end of the week" in low or "end of this week" in low or "this friday" in low:
        return anchor + timedelta(days=(4 - anchor.weekday()) % 7)
    if "next week" in low:
        return anchor + timedelta(days=7 - anchor.weekday())
    if "monday" in low:
        return anchor + timedelta(days=((0 - anchor.weekday()) % 7) or 7)
    return None


def _quotes(ids: list[str], by_id: dict[str, Utterance]) -> list[dict[str, Any]]:
    out = []
    for i in ids:
        u = by_id.get(i)
        if u:
            out.append({"utterance_id": i, "speaker": u.speaker, "quote": u.text[:300]})
    return out


def _rep_names(interaction: Interaction, utterances: list[Utterance]) -> set[str]:
    return {u.speaker.lower() for u in utterances if u.speaker_side == "rep"}


def _is_rep(who: str | None, rep_names: set[str]) -> bool:
    if not who:
        return False
    w = who.lower()
    return any(w == r or w.split()[0] == r.split()[0] for r in rep_names if r)


def _evaluate(account: Account, interaction: Interaction, utterances: list[Utterance], contacts: list[Contact],
              n_interactions: int) -> list[dict[str, Any]]:
    ex = interaction.extracted or {}
    by_id = {u.id: u for u in utterances}
    rep_names = _rep_names(interaction, utterances)
    call_date = _parse_date(interaction.at) or date.today()
    found: list[dict[str, Any]] = []

    # 1. asked-for artifact: what THEY asked us for, ranked by (explicit ask > our commitment, has a date, citations)
    rep_commits = [c for c in (ex.get("commitments") or []) if _is_rep(c.get("who"), rep_names) and c.get("what")]

    def _linked_due(what: str) -> str | None:
        keys = [w for w in re.findall(r"[a-z]{5,}", (what or "").lower()) if w not in ("their", "about", "which", "would")]
        for c in rep_commits:
            if c.get("due") and any(k in (c.get("what") or "").lower() for k in keys):
                return c["due"]
        return None

    artifacts: list[dict[str, Any]] = []
    for a in ex.get("asks") or []:
        if _is_rep(a.get("by_whom"), rep_names):
            continue  # we asked them; not an artifact we owe
        if a.get("artifact") or re.search(r"estimate|proposal|doc|packet|deck|pricing|outline|quote|architecture|recap", a.get("text", ""), re.I):
            what = a.get("artifact") or a.get("text")
            artifacts.append({"what": what, "asked_by": a.get("by_whom"), "ids": a.get("utterance_ids") or [],
                              "text": a.get("text"), "due": _linked_due(what), "is_ask": True})
    for c in rep_commits:
        artifacts.append({"what": c.get("what"), "asked_by": None, "ids": c.get("utterance_ids") or [], "due": c.get("due"),
                          "text": c.get("what"), "is_ask": False})
    if artifacts:
        primary = max(artifacts, key=lambda a: (2 * int(a["is_ask"]) + int(bool(a.get("due"))), len(a["ids"])))
        asker = match_contact(primary.get("asked_by"), contacts) or next(
            (match_contact(by_id[i].speaker, contacts) for i in primary["ids"] if i in by_id and by_id[i].speaker_side == "prospect"), None)
        due = _parse_date(primary.get("due"), call_date)
        asked = [a["what"] for a in artifacts if a["is_ask"]]
        others = [w for w in asked if w != primary["what"]][:2]
        found.append({
            "rule": "deliver_artifact",
            "action": f"Deliver the asked-for artifact within 24h: {primary['what']}",
            "artifact": primary["what"], "their_deadline": due.isoformat() if due else primary.get("due"),
            "contact_id": asker.id if asker else None, "contact_name": asker.name if asker else primary.get("asked_by"),
            "utterance_ids": sorted({i for a in artifacts for i in a["ids"]}),
            "asked_artifacts": asked, "our_commitments": [c.get("what") for c in rep_commits],
            "draft": {"format": "email", "variant": "call_led", "contact_id": asker.id if asker else None,
                      "must_include": [primary["what"]] + ([f"their deadline: {due.isoformat()}"] if due else []) + others},
        })

    # 2. security objection
    sec = [o for o in (ex.get("objections") or []) if o.get("category") == "security"]
    if sec:
        leads = [p for p in (ex.get("people_mentioned") or []) if _SECURITY_HINT.search(p.get("role_hint") or "")]
        blocker = next((c for c in contacts if c.buying_role == "blocker"), None)
        lead_names = [p["name"] for p in leads]
        found.append({
            "rule": "security_note",
            "action": "Send a security note written for the blocker persona (governance / AppSec), answering each security "
                      "objection with source documents" + (f"; add {', '.join(lead_names)} to the buying map" if lead_names else ""),
            "objections": [o.get("text") for o in sec],
            "security_leads": [{"name": p["name"], "role_hint": p.get("role_hint"), "utterance_ids": p.get("utterance_ids")} for p in leads],
            "contact_id": blocker.id if blocker else None, "contact_name": blocker.name if blocker else (lead_names[0] if lead_names else None),
            "utterance_ids": sorted({i for o in sec for i in (o.get("utterance_ids") or [])} | {i for p in leads for i in (p.get("utterance_ids") or [])}),
            "draft": {"format": "email", "variant": "call_led", "contact_id": blocker.id if blocker else None,
                      "must_include": [o.get("text") for o in sec][:4] + ["link to the architecture and data handling documents"]},
        })

    # 3. new names
    new_people = []
    for p in ex.get("people_mentioned") or []:
        if p.get("on_call"):
            continue
        if _is_rep(p.get("name"), rep_names) or match_contact(p.get("name"), contacts):
            continue
        new_people.append(p)
    if new_people:
        found.append({
            "rule": "add_to_buying_map",
            "action": "Add to the buying map (inferred from the call, verify before outreach): "
                      + "; ".join(f"{p['name']} ({p.get('role_hint') or 'role unknown'})" for p in new_people),
            "people": new_people,
            "utterance_ids": sorted({i for p in new_people for i in (p.get("utterance_ids") or [])}),
        })

    # 4. champion without economic buyer
    med = ex.get("meddpicc") or {}
    champ, eb = med.get("champion") or {}, med.get("economic_buyer") or {}
    if champ.get("value") and float(champ.get("confidence") or 0) >= 0.5 and not eb.get("value"):
        cc = match_contact(champ["value"], contacts)
        when = "now (this is interaction %d)" % n_interactions if n_interactions >= 3 else f"after the 3rd interaction (this is #{n_interactions})"
        found.append({
            "rule": "exec_touch",
            "action": f"Ghostwrite a forward for the champion ({champ['value']}) to send upward, and plan an exec touch {when}; "
                      "no economic buyer is identified yet",
            "champion": champ["value"], "contact_id": cc.id if cc else None,
            "utterance_ids": list(champ.get("utterance_ids") or []),
            "draft": {"format": "internal_forward", "variant": "call_led", "contact_id": cc.id if cc else None,
                      "must_include": ["one paragraph the champion can forward unedited", "the numbers they stated"]},
        })

    # 5. commitments with dates
    dated = []
    for c in ex.get("commitments") or []:
        d = _parse_date(c.get("due"), call_date)
        if d:
            dated.append({**c, "due_iso": d.isoformat(), "remind_on": (d - timedelta(days=2)).isoformat(),
                          "side": "rep" if _is_rep(c.get("who"), rep_names) else "prospect"})
    if dated:
        found.append({
            "rule": "commitment_reminder",
            "action": "Set reminders two days before each dated commitment and prepare a check-in draft: "
                      + "; ".join(f"{c['who']}: {c['what']} by {c['due_iso']} (remind {c['remind_on']})" for c in dated),
            "commitments": dated,
            "utterance_ids": sorted({i for c in dated for i in (c.get("utterance_ids") or [])}),
        })

    # 6. competitor spoken of positively
    pos = [c for c in (ex.get("competitors_tools") or []) if c.get("sentiment") == "positive"]
    if pos:
        found.append({
            "rule": "battle_card_reframe",
            "action": "Reframe against " + ", ".join(c["name"] for c in pos) + " using the battle card: acknowledge what works, "
                      "position on the task shape they described, never disparage",
            "competitors": pos,
            "utterance_ids": sorted({i for c in pos for i in (c.get("utterance_ids") or [])}),
        })

    # 7. cold
    sent = ex.get("sentiment") or {}
    if sent.get("label") == "cold":
        found.append({
            "rule": "pause_then_value_touch",
            "action": "Pause outreach for two weeks, then send a value touch (one useful artifact, no ask)",
            "resume_on": (date.today() + timedelta(days=14)).isoformat(),
            "utterance_ids": list(sent.get("utterance_ids") or []),
        })

    # 8. pilot
    pilot_ids = [u.id for u in utterances if re.search(r"\bpilot\b", u.text, re.I)]
    if pilot_ids:
        found.append({
            "rule": "pilot_scoping",
            "action": "Prepare a pilot scoping outline (duration, services in scope, success metric they named, who pairs with whom)",
            "utterance_ids": pilot_ids[:6],
        })
    return found


def _rationale(step: dict[str, Any], alternatives: list[dict[str, Any]], evidence: list[dict[str, Any]], llm: Any) -> str:
    quotes = "\n".join(f"- {e['speaker']}: {e['quote']}" for e in evidence[:8])
    user = (f"Chosen next step: {step['action']}\nRule: {step['rule']}\n"
            f"Alternatives: {'; '.join(a['action'] for a in alternatives[:4]) or 'none'}\n"
            + wrap_data("call_quotes", quotes)
            + "\nWrite one paragraph (max 80 words) explaining to the rep why this step comes first, grounded only in the quotes. "
              "Plain prose, no em dashes, no bullet points, no claims beyond the quotes.")
    try:
        return llm.text(user, "You explain a sales next step to a rep in one short paragraph.", model=settings.model_fast,
                        effort="low", max_tokens=300)
    except Exception as e:  # noqa: BLE001
        log.warning("rationale call failed: %s", e)
        return ""


def propose_next_step(account: Account, interactions: list[Interaction], contacts: list[Contact], run_id: str, *,
                      store: Any = None, crm: Any = None, llm: Any = None, write_rationale: bool = True) -> dict[str, Any]:
    """Apply the rule table to the most recent extracted call. Returns step, alternatives, evidence, draft_request, crm_task."""
    from ara.facts.store import get_store

    store = store if store is not None else get_store()
    extracted = [i for i in interactions if i.extracted]
    if not extracted:
        return {"step": None, "alternatives": [], "evidence": [], "draft_request": None, "crm_task": None,
                "rationale": "No extracted call for this account yet.", "rules_fired": []}
    latest = max(extracted, key=lambda i: i.at)
    utterances = store.utterances(latest.id)
    by_id = {u.id: u for u in utterances}
    found = _evaluate(account, latest, utterances, contacts, n_interactions=len(interactions))
    found.sort(key=lambda f: RULES.index(f["rule"]))
    if not found:
        return {"step": None, "alternatives": [], "evidence": [], "draft_request": None, "crm_task": None,
                "rationale": "No rule fired on the latest call.", "rules_fired": [], "interaction_id": latest.id}
    step, alternatives = found[0], found[1:]
    evidence = _quotes(step["utterance_ids"], by_id)
    for alt in alternatives:
        alt["evidence"] = _quotes(alt.get("utterance_ids") or [], by_id)[:3]
    draft_request = step.get("draft") or next((a.get("draft") for a in alternatives if a.get("draft")), None)
    if draft_request and not draft_request.get("contact_id"):
        draft_request["contact_id"] = step.get("contact_id") or next((c.id for c in contacts if c.buying_role == "champion"), None)

    quote = evidence[0]["quote"] if evidence else ""
    crm_task: dict[str, Any] = {
        "entity": "Task", "entity_id": account.domain, "field": "NextStep", "current": None,
        "proposed": step["action"] + (f" (their deadline {step['their_deadline']})" if step.get("their_deadline") else ""),
        "quote": quote, "source_url": latest.url, "at": latest.at,
    }
    if crm is not None:
        try:
            p = crm.propose_update(**crm_task)
            crm_task = p.model_dump() if hasattr(p, "model_dump") else dict(p)
        except Exception as e:  # noqa: BLE001
            log.warning("crm.propose_update failed: %s", e)
            crm_task["id"] = stable_id("proposal", account.domain, "NextStep", step["action"])
    else:
        crm_task["id"] = stable_id("proposal", account.domain, "NextStep", step["action"])
        crm_task["status"] = "proposed"

    rationale = ""
    if write_rationale:
        from ara.llm import get_llm
        rationale = _rationale(step, alternatives, evidence, llm or get_llm())
    result = {
        "step": step, "alternatives": alternatives, "evidence": evidence, "draft_request": draft_request,
        "crm_task": crm_task, "rationale": rationale, "rules_fired": [f["rule"] for f in found],
        "interaction_id": latest.id, "run_id": run_id, "computed_at": now_iso(),
    }
    try:
        store.event(run_id, "next_step", "proposed", {"rule": step["rule"], "interaction_id": latest.id})
    except Exception:  # noqa: BLE001
        pass
    log.info("next_step %s: %s (+%d alternatives)", account.domain, step["rule"], len(alternatives))
    return result
