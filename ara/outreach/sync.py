"""`ara outreach sync`: poll HeyReach conversations for recent live sends and record replies (for workspaces without
the webhook). Sources: inbox/GetConversationsV2 filtered by leadProfileUrl (and the loop's campaign id when known).
Costs: API quota only (300/min shared; one call per sent contact) plus the reply classification. Inferred: which
message is the lead's: `messages[].isFromMe == false` / sender not the account, else the conversation's last message
when `lastMessageSender`/`isLastMessageFromMe` says it came from the lead. Field names follow the n8n node and the
public reference; unknown shapes are logged and skipped, never guessed into an outcome.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from ara.outreach.replies import ReplyEvent, record_reply

log = logging.getLogger(__name__)

__all__ = ["lead_messages", "sync_replies"]

_TEXT_KEYS = ("text", "body", "message", "content", "messageText")
_AT_KEYS = ("createdAt", "created_at", "sentAt", "sent_at", "timestamp", "time", "at")
_ID_KEYS = ("id", "messageId", "message_id")


def _first(d: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return None


def _from_lead(m: dict[str, Any]) -> bool | None:
    for k in ("isFromMe", "is_from_me", "fromMe", "sentByMe", "isOutbound"):
        if isinstance(m.get(k), bool):
            return not m[k]
    s = str(m.get("sender") or m.get("senderType") or m.get("sender_type") or m.get("direction") or m.get("author") or "").upper()
    if s in ("LEAD", "CORRESPONDENT", "THEM", "PROSPECT", "INBOUND", "RECEIVED", "OTHER"):
        return True
    if s in ("ME", "ACCOUNT", "SENDER", "OUTBOUND", "SENT", "USER", "SELF"):
        return False
    return None


def lead_messages(conv: dict[str, Any]) -> list[dict[str, Any]]:
    """Messages the lead wrote in one conversation item: [{text, at, id}], oldest first. Empty when the shape is unknown."""
    out: list[dict[str, Any]] = []
    msgs = conv.get("messages")
    if isinstance(msgs, list) and msgs:
        for m in msgs:
            if not isinstance(m, dict):
                continue
            if _from_lead(m) is True:
                text = _first(m, _TEXT_KEYS)
                if text:
                    out.append({"text": str(text), "at": _first(m, _AT_KEYS), "id": _first(m, _ID_KEYS)})
        return out
    text = _first(conv, ("lastMessageText", "last_message_text", "lastMessage", "last_message"))
    if isinstance(text, dict):
        text = _first(text, _TEXT_KEYS)
    if not text:
        return out
    probe = {k: conv.get(k) for k in ("isLastMessageFromMe", "lastMessageIsFromMe", "lastMessageSender", "lastMessageFrom", "lastMessageDirection") if k in conv}
    norm: dict[str, Any] = {}
    for v in probe.values():
        if isinstance(v, bool):
            norm["isFromMe"] = v
        else:
            norm["sender"] = v
    if _from_lead(norm) is True:
        out.append({"text": str(text), "at": _first(conv, ("lastMessageAt", "last_message_at", "lastMessageTime", "updatedAt")),
                    "id": _first(conv, ("id", "conversationId", "conversation_id"))})
    return out


def sync_replies(*, client: Any = None, rep: str | None = None, within_days: int = 30, docs: list[dict[str, Any]] | None = None,
                 use_llm: bool | None = None, now: datetime | None = None, store: Any = None) -> dict[str, Any]:
    """Poll conversations for every live send in the window; record new lead replies. Returns counts and the replies found."""
    from ara.adapters.heyreach import HeyReachClient, configured
    from ara.outreach.loop import SENT_STATUSES
    from ara.outreach.store import list_docs
    now = now or datetime.now(UTC)
    cutoff = (now - timedelta(days=within_days)).isoformat()
    if client is None:
        if not configured():
            return {"ok": False, "skipped": "HEYREACH_API_KEY not set", "checked": 0, "replies": []}
        client = HeyReachClient()
    checked, found, errors = 0, [], []
    for doc in docs if docs is not None else list_docs(rep=rep):
        if doc.get("mode") != "live" or doc.get("channel") != "linkedin":
            continue
        camp = (doc.get("heyreach") or {}).get("campaign_id")
        for c in doc.get("contacts") or []:
            if c.get("status") not in SENT_STATUSES or (c.get("sent_at") or "") < cutoff or not c.get("linkedin"):
                continue
            checked += 1
            try:
                convs = client.conversations(lead_profile_url=c["linkedin"], campaign_ids=[int(camp)] if str(camp or "").isdigit() else None, limit=10, max_pages=1)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{c.get('name')}: {type(exc).__name__}: {str(exc)[:120]}")
                continue
            for conv in convs:
                msgs = [m for m in lead_messages(conv) if not c.get("sent_at") or not m.get("at") or str(m["at"]) >= c["sent_at"]]
                if not msgs:
                    continue
                last = msgs[-1]
                ev = ReplyEvent(linkedin_url=c["linkedin"], text=last["text"], at=str(last.get("at") or now.isoformat()), event_type="POLL",
                                external_id=str(last.get("id") or conv.get("id") or ""), campaign_id=str(camp or "") or None, source="heyreach_poll",
                                raw={"conversation_id": conv.get("id") or conv.get("conversationId"), "lastMessageAt": conv.get("lastMessageAt")})
                res = record_reply(ev, rep=doc.get("rep"), use_llm=use_llm, store=store, now=now)
                if res.get("matched") and not res.get("duplicate"):
                    found.append(res)
    return {"ok": True, "checked": checked, "replies": found, "errors": errors, "at": now.isoformat()}
