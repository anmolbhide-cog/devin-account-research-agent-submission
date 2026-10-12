"""Call ingestion: Fathom meetings -> Interaction + Utterances in the fact store.

Sources: Fathom external API (GET /external/v1/meetings?include_transcript=true, header X-Api-Key) when
FATHOM_API_KEY is set, else `fixtures/calls/*.json` written in the same Fathom meeting shape. Every API call
goes through ara.adapters.cache (namespace fathom.meetings) so ARA_OFFLINE=1 replays.
Costs: none (Fathom API is free on the account's plan). Inferred: speaker_side (rep vs prospect) from the
speaker's matched invitee email domain, falling back to invitee is_external and then to the display name.

A meeting belongs to an account when any invitee email domain equals the account domain, or the title
contains the account name (case-insensitive). Utterance ids are `<interaction_id>#u<idx>` so the extractor
can cite them and the UI can deep-link.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import httpx

from ara.adapters.cache import get_cache
from ara.adapters.crm import normalize_domain
from ara.config import settings
from ara.schemas import Account, Interaction, Utterance

log = logging.getLogger(__name__)

__all__ = [
    "REP_DOMAINS",
    "fetch_fathom_meetings",
    "ingest_account_calls",
    "load_fixture_meetings",
    "meeting_to_interaction",
]

FATHOM_URL = "https://api.fathom.ai/external/v1/meetings"
REP_DOMAINS = {"cognition.com", "cognition.ai"}


def _ts_seconds(ts: Any) -> float | None:
    if ts is None:
        return None
    if isinstance(ts, (int, float)):
        return float(ts)
    s = str(ts).strip()
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return float(s)
    parts = s.split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    sec = 0.0
    for n in nums:
        sec = sec * 60 + n
    return sec


def _side(speaker: dict[str, Any], invitees: list[dict[str, Any]], account_domain: str,
          rep_domains: set[str]) -> str:
    email = (speaker.get("matched_calendar_invitee_email") or speaker.get("email") or "").lower()
    name = (speaker.get("display_name") or speaker.get("name") or "").strip().lower()
    dom = email.rsplit("@", 1)[1] if "@" in email else None
    if dom:
        if dom in rep_domains:
            return "rep"
        if dom == account_domain:
            return "prospect"
    for inv in invitees:
        inv_email = (inv.get("email") or "").lower()
        inv_name = (inv.get("name") or "").strip().lower()
        if (email and inv_email == email) or (name and inv_name == name):
            if "is_external" in inv:
                return "prospect" if inv["is_external"] else "rep"
            idom = inv_email.rsplit("@", 1)[1] if "@" in inv_email else None
            if idom in rep_domains:
                return "rep"
            if idom == account_domain:
                return "prospect"
    return "unknown"


def meeting_to_interaction(meeting: dict[str, Any], account: Account, source: str = "fathom",
                           rep_domains: set[str] | None = None) -> tuple[Interaction, list[Utterance]]:
    """Map one Fathom meeting (API or fixture shape) to an Interaction plus ordered Utterances."""
    rep_domains = rep_domains or REP_DOMAINS
    dom = normalize_domain(account.domain) or account.domain
    rid = meeting.get("recording_id") or meeting.get("id") or meeting.get("url")
    iid = f"{source}:{rid}"
    invitees = meeting.get("calendar_invitees") or meeting.get("invitees") or []
    participants = [f"{i.get('name') or ''} <{i.get('email') or ''}>".strip() for i in invitees]
    at = (meeting.get("scheduled_start_time") or meeting.get("recording_start_time") or meeting.get("created_at")
          or meeting.get("at") or "")
    utts: list[Utterance] = []
    for idx, seg in enumerate(meeting.get("transcript") or []):
        sp = seg.get("speaker") if isinstance(seg.get("speaker"), dict) else {"display_name": seg.get("speaker")}
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        utts.append(Utterance(
            id=f"{iid}#u{idx:03d}", interaction_id=iid,
            speaker=sp.get("display_name") or sp.get("name") or "Unknown",
            speaker_side=_side(sp, invitees, dom, rep_domains),  # type: ignore[arg-type]
            t_seconds=_ts_seconds(seg.get("timestamp") if "timestamp" in seg else seg.get("t")),
            text=text,
        ))
    it = Interaction(id=iid, account_domain=dom, kind="call", source=source, at=at, participants=participants,
                     title=meeting.get("title") or meeting.get("meeting_title"),
                     url=meeting.get("url") or meeting.get("share_url"))
    return it, utts


def _belongs(meeting: dict[str, Any], account: Account) -> bool:
    dom = normalize_domain(account.domain) or account.domain
    for inv in meeting.get("calendar_invitees") or meeting.get("invitees") or []:
        e = (inv.get("email") or "").lower()
        if e.endswith("@" + dom) or (inv.get("email_domain") or "").lower() == dom:
            return True
    title = (meeting.get("title") or meeting.get("meeting_title") or "").lower()
    names = [n for n in [account.name, *account.aliases] if n]
    base = dom.split(".")[0]
    if len(base) >= 4:
        names.append(base)
    return any(n.lower() in title for n in names)


def fetch_fathom_meetings(max_pages: int = 5, api_key: str | None = None, *, domain: str | None = None,
                          created_after: Any = None) -> list[dict[str, Any]]:
    """Meetings with transcripts, newest first, through the response cache. Raises CacheMiss when offline.

    Field names verified against https://developers.fathom.ai/api-reference/meetings/list-meetings.md (2026-10-08):
    GET /external/v1/meetings with X-Api-Key; params cursor, include_transcript, calendar_invitees_domains[] (exact
    company-domain filter), created_after; response {items[], next_cursor, limit}; items carry recording_id, title,
    url, share_url, created_at, scheduled_start_time, recording_start_time, calendar_invitees[{name, email,
    email_domain, is_external}], recorded_by{name, email, team}, transcript[{speaker{display_name,
    matched_calendar_invitee_email}, text, timestamp}]. `domain` narrows the pull server-side.
    """
    key = api_key or settings.fathom_api_key
    if not key:
        return []
    cache = get_cache()
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(max_pages):
        params: dict[str, Any] = {"include_transcript": "true"}
        if domain:
            params["calendar_invitees_domains[]"] = normalize_domain(domain) or domain
        if created_after:
            params["created_after"] = created_after if isinstance(created_after, str) else created_after.isoformat()
        if cursor:
            params["cursor"] = cursor

        def _fetch(p: dict[str, Any] = params) -> dict[str, Any]:
            log.info("fathom GET meetings cursor=%s", p.get("cursor"))
            r = httpx.get(FATHOM_URL, params=p, headers={"X-Api-Key": key}, timeout=60)
            r.raise_for_status()
            return r.json()

        page = cache.through("fathom.meetings", {"url": FATHOM_URL, "params": params}, _fetch, ttl_days=1)
        batch = page.get("items") or page.get("meetings") or page.get("data") or []
        items.extend(batch)
        cursor = page.get("next_cursor") or page.get("cursor")
        if not cursor or not batch:
            break
    return items


def load_fixture_meetings(fixtures_dir: Path | None = None) -> list[dict[str, Any]]:
    d = Path(fixtures_dir or settings.fixtures_dir / "calls")
    out: list[dict[str, Any]] = []
    for p in sorted(d.glob("*.json")):
        if p.name.endswith(".extracted.json"):
            continue
        try:
            blob = json.loads(p.read_text())
        except json.JSONDecodeError as e:
            log.warning("fixture %s unreadable: %s", p, e)
            continue
        for m in (blob if isinstance(blob, list) else [blob]):
            m.setdefault("_fixture", p.name)
            out.append(m)
    return out


def ingest_account_calls(account: Account, store: Any = None, *, prefer_fixtures: bool | None = None,
                         fixtures_dir: Path | None = None) -> list[Interaction]:
    """The configured call source (ara.adapters.calls: gong | fathom | fixtures by ARA_CALLS and keys), with fixtures as
    the fallback when a live source matches nothing.

    Persists each call with store.put_interaction (existing `extracted` on a re-ingested call is preserved).
    """
    from ara.adapters.calls import FixtureCalls, get_call_source
    from ara.facts.store import get_store

    store = store if store is not None else get_store()
    source = get_call_source(prefer_fixtures=prefer_fixtures)
    pairs = source.fetch(account, fixtures_dir=fixtures_dir)
    if not pairs and source.name != "fixtures":
        pairs = FixtureCalls().fetch(account, fixtures_dir=fixtures_dir)

    out: list[Interaction] = []
    existing = {i.id: i for i in store.interactions(account.domain)}
    for it, utts in pairs:
        if not utts:
            log.info("skip %s: no transcript", it.id)
            continue
        if it.id in existing and existing[it.id].extracted:
            it.extracted = existing[it.id].extracted
        store.put_interaction(it, utts)
        out.append(it)
    out.sort(key=lambda i: i.at, reverse=True)
    return out
