"""Slack delivery: account briefs, next steps and the per-rep digest, as messages a rep can act on.

Verified on 2026-10-08 against https://docs.slack.dev/reference/methods/chat.postMessage (POST
https://slack.com/api/chat.postMessage, token in the Authorization header, args channel + text and/or blocks, JSON
body, response {ok, channel, ts, message} or {ok: false, error}; scope chat:write; about 1 message/s per channel),
https://docs.slack.dev/reference/methods/auth.test (POST, no scope, {ok, url, team, user, team_id, user_id, bot_id})
and https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks (POST JSON {"text", "blocks"} to the
hook URL; plain-text "ok" on success).

Costs: none. Inferred: nothing. Nothing is sent unless SLACK_BOT_TOKEN (+ SLACK_CHANNEL_ID) or SLACK_WEBHOOK_URL is set;
without them `post` returns {"ok": False, "skipped": "slack not configured"} and the caller prints instead.

Env: SLACK_BOT_TOKEN, SLACK_CHANNEL_ID, SLACK_WEBHOOK_URL, ARA_UI_URL (links; default http://localhost:3000).
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from ara.adapters.crm_common import HttpClient, env

log = logging.getLogger(__name__)

__all__ = [
    "auth_test",
    "brief_blocks",
    "configured",
    "digest_blocks",
    "next_step_blocks",
    "post",
    "post_brief",
    "post_digest",
    "post_next_step",
]

API = "https://slack.com"


def configured() -> bool:
    return bool(env("SLACK_WEBHOOK_URL") or (env("SLACK_BOT_TOKEN") and env("SLACK_CHANNEL_ID")))


def ui_url(path: str = "") -> str:
    return (env("ARA_UI_URL", "http://localhost:3000") or "http://localhost:3000").rstrip("/") + path


def _client(transport: httpx.BaseTransport | None = None, base: str = API) -> HttpClient:
    tok = env("SLACK_BOT_TOKEN")
    return HttpClient("slack", base, headers={"Authorization": f"Bearer {tok}"} if tok else {}, rate=(1, 1.0), transport=transport, cache=False)


def post(text: str, blocks: list[dict[str, Any]] | None = None, channel: str | None = None, *,
         token: str | None = None, webhook_url: str | None = None, transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    """chat.postMessage with a bot token, else an incoming webhook, else skip. Never raises on delivery errors."""
    token = token or env("SLACK_BOT_TOKEN")
    channel = channel or env("SLACK_CHANNEL_ID")
    hook = webhook_url or env("SLACK_WEBHOOK_URL")
    body: dict[str, Any] = {"text": text}
    if blocks:
        body["blocks"] = blocks
    try:
        if token and channel:
            http = HttpClient("slack", API, headers={"Authorization": f"Bearer {token}"}, rate=(1, 1.0), transport=transport, cache=False)
            res = http.write("POST", "/api/chat.postMessage", json_body={**body, "channel": channel}) or {}
            if not res.get("ok"):
                log.warning("slack chat.postMessage error: %s", res.get("error"))
            return res
        if hook:
            u = httpx.URL(hook)
            http = HttpClient("slack-hook", f"{u.scheme}://{u.host}", rate=(1, 1.0), transport=transport, cache=False)
            res = http.write("POST", u.path, json_body=body)
            ok = (res == "ok") or (isinstance(res, dict) and res.get("ok"))
            return {"ok": bool(ok), "raw": res, "via": "webhook"}
    except Exception as e:  # noqa: BLE001
        log.warning("slack post failed: %s", str(e)[:200])
        return {"ok": False, "error": str(e)[:200]}
    log.info("slack not configured; message not sent: %s", text[:80])
    return {"ok": False, "skipped": "slack not configured", "text": text, "blocks": blocks}


def auth_test(transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    tok = env("SLACK_BOT_TOKEN")
    if not tok:
        return {"ok": bool(env("SLACK_WEBHOOK_URL")), "detail": "webhook only" if env("SLACK_WEBHOOK_URL") else "not configured"}
    try:
        res = _client(transport).write("POST", "/api/auth.test") or {}
        return {"ok": bool(res.get("ok")), "detail": f"{res.get('team')} as {res.get('user')}" if res.get("ok") else res.get("error")}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}


# --------------------------------------------------------------------------- message builders (pure)

def _section(text: str) -> dict[str, Any]:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text[:2900]}}


def brief_blocks(brief: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    domain = brief.get("domain") or (brief.get("account") or {}).get("domain") or "?"
    acct = brief.get("account") or {}
    run = brief.get("run") or {}
    sigs = sorted(brief.get("signals") or [], key=lambda s: (-(s.get("strength") or 0), -(s.get("confidence") or 0)))[:3]
    contacts = sorted(brief.get("contacts") or [], key=lambda c: -(c.get("rank_score") or 0))[:4]
    ns = (brief.get("next_step") or {}).get("step") or {}
    link = ui_url(f"/accounts/{domain}")
    head = f"*ARA brief: {acct.get('name') or domain}* ({domain})"
    lines = [head]
    if sigs:
        lines.append("*Top signals*")
        lines += [f"- [{s.get('cls')}] {s.get('claim')} (strength {s.get('strength')}/5) <{s.get('url')}|source>" for s in sigs]
    else:
        lines.append("_No verified signal cleared the bar._")
    if contacts:
        lines.append("*Who*")
        lines += [f"- {c.get('name')}: {c.get('title') or ''} ({c.get('buying_role')})" for c in contacts]
    if ns.get("action"):
        lines.append(f"*Next step*: {ns['action']}")
    lines.append(f"<{link}|Open in ARA>" + (f" run `{run.get('run_id')}`" if run.get("run_id") else ""))
    text = "\n".join(lines)
    blocks = [{"type": "header", "text": {"type": "plain_text", "text": f"ARA: {acct.get('name') or domain}"[:150]}}, _section(text)]
    return text, blocks


def next_step_blocks(step: dict[str, Any], domain: str, interaction: dict[str, Any] | None = None) -> tuple[str, list[dict[str, Any]]]:
    s = step.get("step") or step
    ev = (step.get("evidence") or [])[:2]
    lines = [f"*Next step for {domain}*: {s.get('action') or 'none'}"]
    if s.get("their_deadline"):
        lines.append(f"Their deadline: {s['their_deadline']}")
    if s.get("contact_name"):
        lines.append(f"Contact: {s['contact_name']}")
    for e in ev:
        lines.append(f"> {e.get('speaker')}: {e.get('quote')}")
    if interaction and interaction.get("url"):
        lines.append(f"<{interaction['url']}|Call recording>")
    alts = [a.get("action") for a in (step.get("alternatives") or [])][:2]
    if alts:
        lines.append("Also: " + "; ".join(a for a in alts if a))
    lines.append(f"<{ui_url(f'/accounts/{domain}')}|Open in ARA>")
    text = "\n".join(lines)
    return text, [_section(text)]


def digest_blocks(rep_id: str, changes: list[dict[str, Any]], since: str | None) -> tuple[str, list[dict[str, Any]]]:
    lines = [f"*ARA digest for {rep_id}*" + (f" since {since[:16]}" if since else "")]
    if not changes:
        lines.append("_Nothing changed on your accounts._")
    for ch in changes[:20]:
        lines.append(f"- *{ch.get('domain')}*: " + "; ".join(ch.get("items") or []) + f" <{ui_url(f'/accounts/{ch.get('domain')}')}|open>")
    text = "\n".join(lines)
    return text, [_section(text)]


# --------------------------------------------------------------------------- high level

def post_brief(domain: str, run_id: str | None = None, *, store: Any = None, channel: str | None = None,
               transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    from ara.api import build_brief
    brief = build_brief(domain, run_id)
    text, blocks = brief_blocks(brief)
    return post(text, blocks, channel, transport=transport)


def post_next_step(step: dict[str, Any], domain: str, interaction: dict[str, Any] | None = None, *, channel: str | None = None,
                   transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    if not (step.get("step") or step.get("action")):
        return {"ok": False, "skipped": "no step"}
    text, blocks = next_step_blocks(step, domain, interaction)
    return post(text, blocks, channel, transport=transport)


def post_digest(rep_id: str, changes: list[dict[str, Any]], since: str | None, *, channel: str | None = None,
                transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    text, blocks = digest_blocks(rep_id, changes, since)
    return post(text, blocks, channel, transport=transport)
