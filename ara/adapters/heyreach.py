"""HeyReach adapter: the one place ARA can hand a LinkedIn message to a sender, behind a double guard.

Verified on 2026-10-10 against the HeyReach public API reference (Postman collection 23808049/2sA2xb5F75, base
https://api.heyreach.io/api/public, header X-API-KEY, 300 requests/minute shared) and HeyReach's own n8n node
(github.com/HeyReach/n8n-nodes-heyreach, which mirrors the public routes). Endpoints, payloads and what the docs
left unclear are recorded in context/HEYREACH.md. Read that file before changing a payload.

Reads (cached, replay offline): campaign/GetAll, campaign/GetById, li_account/GetAll, list/GetAll,
inbox/GetConversationsV2, inbox/GetChatroom/{accountId}/{conversationId}, webhooks/GetAllWebhooks.
Writes: list/CreateEmptyList, list/AddLeadsToListV2, campaign/AddLeadsToCampaignV2, webhooks/CreateWebhook.
Never called: campaign/StartCampaign, Resume, Pause, inbox/SendMessage. A person creates and starts the campaign in
HeyReach; ARA only adds leads to it (and never passes resumePausedCampaign / resumeFinishedCampaign).

THE GUARD (`write_guard`): a write reaches the network only when ALL of these hold:
  1. HEYREACH_API_KEY is set,
  2. ARA_SEND_LIVE == "1",
  3. every recipient LinkedIn URL is in ARA_SEND_ALLOWLIST (comma list of URLs or /in/ slugs), or the list is "*".
Otherwise the write is a dry run: nothing is sent, the exact method, path and payload are written to
out/heyreach/dry_runs/<ts>_<path>.json and returned as a DryRunWrite. Writes that carry no recipient (CreateEmptyList,
CreateWebhook) still need 1 and 2.

Costs: none (HeyReach has no per-call charge; the plan includes the API). Inferred: nothing.
Env: HEYREACH_API_KEY, ARA_SEND_LIVE, ARA_SEND_ALLOWLIST, HEYREACH_CAMPAIGN_ID (default campaign),
HEYREACH_LINKEDIN_ACCOUNT_ID (sender; else the campaign's first account), HEYREACH_WEBHOOK_SECRET (inbound).
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field

from ara.adapters.crm_common import HttpClient, env
from ara.config import settings
from ara.schemas import now_iso

log = logging.getLogger(__name__)

__all__ = [
    "BASE_URL",
    "CUSTOM_FIELD_MESSAGE",
    "CUSTOM_FIELD_NOTE",
    "REPLY_EVENTS",
    "DryRunWrite",
    "HeyReachClient",
    "Lead",
    "allowlist",
    "allowlisted",
    "configured",
    "linkedin_slug",
    "send_live",
    "status",
    "write_guard",
]

BASE_URL = "https://api.heyreach.io/api/public"
RATE = (250, 60.0)  # HeyReach allows 300/min; stay under it
MAX_LEADS_PER_CALL = 100
_FIELD_NAME = re.compile(r"^[A-Za-z0-9_]+$")
# Custom variables the campaign sequence references as {{ara_message}} / {{ara_note}} (see context/HEYREACH.md).
CUSTOM_FIELD_MESSAGE = "ara_message"
CUSTOM_FIELD_NOTE = "ara_note"
REPLY_EVENTS = {"MESSAGE_REPLY_RECEIVED", "EVERY_MESSAGE_REPLY_RECEIVED", "INMAIL_REPLY_RECEIVED"}
WEBHOOK_EVENTS = {"CONNECTION_REQUEST_SENT", "CONNECTION_REQUEST_ACCEPTED", "MESSAGE_SENT", "MESSAGE_REPLY_RECEIVED",
                  "EVERY_MESSAGE_REPLY_RECEIVED", "INMAIL_SENT", "INMAIL_REPLY_RECEIVED", "FOLLOW_SENT", "LIKED_POST",
                  "VIEWED_PROFILE", "CAMPAIGN_COMPLETED", "LEAD_TAG_UPDATED"}


# --------------------------------------------------------------------------- guard

def configured() -> bool:
    return bool(env("HEYREACH_API_KEY"))


def send_live() -> bool:
    return env("ARA_SEND_LIVE", "0") == "1"


def linkedin_slug(url: str | None) -> str | None:
    """'https://www.linkedin.com/in/Jane-Doe/' -> 'jane-doe'; a bare slug passes through."""
    if not url:
        return None
    s = url.strip().lower()
    m = re.search(r"linkedin\.com/in/([^/?#]+)", s)
    if m:
        return m.group(1).strip("/")
    s = s.rstrip("/")
    return s.rsplit("/", 1)[-1] or None


def allowlist() -> set[str] | None:
    """Set of slugs, or None when ARA_SEND_ALLOWLIST is '*' (everyone). Empty set when unset."""
    raw = (env("ARA_SEND_ALLOWLIST") or "").strip()
    if raw == "*":
        return None
    return {s for s in (linkedin_slug(x) for x in raw.split(",")) if s}


def allowlisted(url: str | None) -> bool:
    al = allowlist()
    if al is None:
        return True
    slug = linkedin_slug(url)
    return bool(slug) and slug in al


def write_guard(recipients: list[str | None] | None = None) -> tuple[bool, str]:
    """(allowed, reason). Allowed only with a key, ARA_SEND_LIVE=1 and every recipient on the allowlist."""
    if not configured():
        return False, "HEYREACH_API_KEY is not set"
    if not send_live():
        return False, "ARA_SEND_LIVE is not 1"
    if allowlist() == set():
        return False, "ARA_SEND_ALLOWLIST is empty (nobody may receive a message)"
    off = [u for u in (recipients or []) if not allowlisted(u)]
    if off:
        return False, "not on ARA_SEND_ALLOWLIST: " + ", ".join(str(u) for u in off)
    return True, "live"


class DryRunWrite(BaseModel):
    """Returned instead of a response when the guard refused a write. Nothing was sent."""
    dry_run: bool = True
    method: str
    path: str
    payload: dict[str, Any]
    reason: str
    recipients: list[str] = Field(default_factory=list)
    at: str = Field(default_factory=now_iso)
    stored_at: str | None = None


def _store_dry_run(w: DryRunWrite, out_dir: Path | None = None) -> Path:
    d = Path(out_dir or settings.out_dir / "heyreach" / "dry_runs")
    d.mkdir(parents=True, exist_ok=True)
    ts = w.at.replace(":", "").replace("-", "")
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", w.path.strip("/"))[:60]
    p = d / f"{ts}_{safe}.json"
    w.stored_at = str(p)
    p.write_text(json.dumps(w.model_dump(), indent=2, default=str), encoding="utf-8")
    return p


# --------------------------------------------------------------------------- lead payloads

class Lead(BaseModel):
    """One person to add. `custom` becomes HeyReach customUserFields (names alphanumeric/underscore only)."""
    first_name: str
    last_name: str = ""
    profile_url: str
    email: str | None = None
    company: str | None = None
    position: str | None = None
    location: str | None = None
    custom: dict[str, str] = Field(default_factory=dict)

    @classmethod
    def from_name(cls, name: str, profile_url: str, **kw: Any) -> Lead:
        parts = (name or "").strip().split()
        return cls(first_name=parts[0] if parts else "", last_name=" ".join(parts[1:]), profile_url=profile_url, **kw)

    def to_payload(self) -> dict[str, Any]:
        body: dict[str, Any] = {"firstName": self.first_name, "lastName": self.last_name, "profileUrl": self.profile_url}
        for key, val in (("emailAddress", self.email), ("companyName", self.company), ("position", self.position), ("location", self.location)):
            if val:
                body[key] = val
        fields = []
        for k, v in self.custom.items():
            if not _FIELD_NAME.match(k):
                raise ValueError(f"custom field name {k!r} must be alphanumeric or underscore (HeyReach returns 400 otherwise)")
            fields.append({"name": k, "value": str(v)})
        if fields:
            body["customUserFields"] = fields
        return body


# --------------------------------------------------------------------------- client

class HeyReachClient:
    provider = "heyreach"

    def __init__(self, api_key: str | None = None, *, base_url: str | None = None, transport: httpx.BaseTransport | None = None,
                 cache: bool = True, dry_run_dir: Path | None = None):
        self.api_key = api_key if api_key is not None else env("HEYREACH_API_KEY")
        self.base_url = base_url or BASE_URL
        self.http = HttpClient("heyreach", self.base_url, headers={"X-API-KEY": self.api_key or "", "Accept": "application/json"},
                               rate=RATE, transport=transport, cache=cache)
        self.dry_run_dir = dry_run_dir
        self.dry_runs: list[DryRunWrite] = []
        self.force_dry_run = False  # a caller's explicit dry_run=True: never write, whatever the env says

    # ---- reads ----
    def _read(self, method: str, path: str, body: Any = None, *, ns: str, ttl_days: float = 1 / 288) -> Any:
        if not self.api_key:
            raise RuntimeError("HEYREACH_API_KEY is not set")
        return self.http.read(method, path, json_body=body, cache_ns=ns, ttl_days=ttl_days)

    def check_api_key(self) -> bool:
        try:
            self._read("GET", "/auth/CheckApiKey", ns="heyreach.auth", ttl_days=1 / 24)
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("heyreach CheckApiKey failed: %s", str(e)[:200])
            return False

    def _paged(self, path: str, body: dict[str, Any], *, ns: str, limit: int = 100, max_pages: int = 20, ttl_days: float = 1 / 288) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        offset = 0
        for _ in range(max_pages):
            res = self._read("POST", path, {**body, "offset": offset, "limit": limit}, ns=ns, ttl_days=ttl_days) or {}
            items = res.get("items") if isinstance(res, dict) else res
            items = list(items or [])
            out.extend(items)
            total = int(res.get("totalCount") or 0) if isinstance(res, dict) else 0
            offset += len(items)
            if not items or offset >= total:
                break
        return out

    def campaigns(self, statuses: list[str] | None = None, keyword: str | None = None) -> list[dict[str, Any]]:
        """POST campaign/GetAll -> [{id, name, status, campaignAccountIds?, progressStats?}]."""
        body: dict[str, Any] = {}
        if statuses:
            body["statuses"] = statuses
        if keyword:
            body["keyword"] = keyword
        return self._paged("/campaign/GetAll", body, ns="heyreach.campaigns")

    def campaign(self, campaign_id: int | str) -> dict[str, Any] | None:
        try:
            return self.http.read("GET", "/campaign/GetById", params={"campaignId": campaign_id}, cache_ns="heyreach.campaign", ttl_days=1 / 288)
        except Exception as e:  # noqa: BLE001
            log.warning("heyreach GetById %s failed: %s", campaign_id, str(e)[:200])
            return None

    def linkedin_accounts(self) -> list[dict[str, Any]]:
        """GET li_account/GetAll -> the workspace's sender accounts [{id, firstName, lastName, emailAddress, ...}]."""
        res = self._read("GET", "/li_account/GetAll", ns="heyreach.li_accounts", ttl_days=1 / 24) or {}
        return list(res.get("items") if isinstance(res, dict) else res or [])

    def lists(self, keyword: str | None = None) -> list[dict[str, Any]]:
        return self._paged("/list/GetAll", {"keyword": keyword} if keyword else {}, ns="heyreach.lists")

    def conversations(self, *, campaign_ids: list[int] | None = None, account_ids: list[int] | None = None,
                      lead_profile_url: str | None = None, seen: bool | None = None, limit: int = 100, max_pages: int = 5) -> list[dict[str, Any]]:
        """POST inbox/GetConversationsV2 with filters {campaignIds, linkedInAccountIds, leadProfileUrl, seen}."""
        filters: dict[str, Any] = {}
        if campaign_ids:
            filters["campaignIds"] = [int(c) for c in campaign_ids]
        if account_ids:
            filters["linkedInAccountIds"] = [int(a) for a in account_ids]
        if lead_profile_url:
            filters["leadProfileUrl"] = lead_profile_url
        if seen is not None:
            filters["seen"] = seen
        return self._paged("/inbox/GetConversationsV2", {"filters": filters}, ns="heyreach.conversations", limit=limit,
                           max_pages=max_pages, ttl_days=1 / 1440)

    def chatroom(self, account_id: int, conversation_id: str) -> dict[str, Any] | None:
        try:
            return self._read("GET", f"/inbox/GetChatroom/{int(account_id)}/{conversation_id}", ns="heyreach.chatroom", ttl_days=1 / 1440)
        except Exception as e:  # noqa: BLE001
            log.warning("heyreach GetChatroom failed: %s", str(e)[:200])
            return None

    def webhooks(self) -> list[dict[str, Any]]:
        return self._paged("/webhooks/GetAllWebhooks", {}, ns="heyreach.webhooks", ttl_days=1 / 24)

    # ---- writes (guarded) ----
    def _write(self, path: str, payload: dict[str, Any], recipients: list[str | None] | None = None, method: str = "POST") -> Any:
        ok, reason = (False, "forced dry run") if self.force_dry_run else write_guard(recipients)
        if not ok:
            w = DryRunWrite(method=method, path=path, payload=payload, reason=reason, recipients=[r for r in (recipients or []) if r])
            _store_dry_run(w, self.dry_run_dir)
            self.dry_runs.append(w)
            log.info("heyreach DRY RUN %s %s (%s); payload stored at %s", method, path, reason, w.stored_at)
            return w
        log.info("heyreach LIVE %s %s (%d recipients)", method, path, len(recipients or []))
        return self.http.write(method, path, json_body=payload)

    def create_list(self, name: str) -> Any:
        """POST list/CreateEmptyList {name, type: USER_LIST} -> list id (or DryRunWrite)."""
        return self._write("/list/CreateEmptyList", {"name": name[:50], "type": "USER_LIST"})

    def add_leads_to_list(self, list_id: int | str, leads: list[Lead]) -> list[Any]:
        """POST list/AddLeadsToListV2 {listId, leads[]} in batches of 100 -> [{addedLeadsCount, updatedLeadsCount, failedLeadsCount}]."""
        out = []
        for i in range(0, len(leads), MAX_LEADS_PER_CALL):
            batch = leads[i:i + MAX_LEADS_PER_CALL]
            out.append(self._write("/list/AddLeadsToListV2", {"listId": _int_or_str(list_id), "leads": [x.to_payload() for x in batch]},
                                   [x.profile_url for x in batch]))
        return out

    def add_leads_to_campaign(self, campaign_id: int | str, linkedin_account_id: int | str, leads: list[Lead]) -> list[Any]:
        """POST campaign/AddLeadsToCampaignV2 {campaignId, accountLeadPairs[{linkedInAccountId, lead}]}. The campaign must be
        running (a person starts it in HeyReach); ARA never passes resumePausedCampaign/resumeFinishedCampaign."""
        out = []
        for i in range(0, len(leads), MAX_LEADS_PER_CALL):
            batch = leads[i:i + MAX_LEADS_PER_CALL]
            payload = {"campaignId": _int_or_str(campaign_id),
                       "accountLeadPairs": [{"linkedInAccountId": _int_or_str(linkedin_account_id), "lead": x.to_payload()} for x in batch]}
            out.append(self._write("/campaign/AddLeadsToCampaignV2", payload, [x.profile_url for x in batch]))
        return out

    def create_webhook(self, name: str, url: str, event_type: str = "MESSAGE_REPLY_RECEIVED", campaign_ids: list[int] | None = None) -> Any:
        """POST webhooks/CreateWebhook {webhookName (3-25 chars), webhookUrl, eventType, campaignIds}."""
        if event_type not in WEBHOOK_EVENTS:
            raise ValueError(f"unknown HeyReach event type {event_type}")
        payload: dict[str, Any] = {"webhookName": name[:25], "webhookUrl": url, "eventType": event_type}
        if campaign_ids and event_type not in ("LEAD_TAG_UPDATED", "EVERY_MESSAGE_REPLY_RECEIVED"):
            payload["campaignIds"] = [int(c) for c in campaign_ids]
        return self._write("/webhooks/CreateWebhook", payload)

    # ---- status ----
    def status(self) -> dict[str, Any]:
        if not self.api_key:
            return {"ok": False, "detail": "HEYREACH_API_KEY not set"}
        if not self.check_api_key():
            return {"ok": False, "detail": "CheckApiKey failed"}
        try:
            camps = self.campaigns()
            running = [c for c in camps if str(c.get("status")) == "IN_PROGRESS"]
            return {"ok": True, "detail": f"{len(camps)} campaign(s), {len(running)} running"}
        except Exception as e:  # noqa: BLE001
            return {"ok": True, "detail": f"key ok; campaign list failed: {str(e)[:120]}"}


def _int_or_str(v: int | str) -> int | str:
    try:
        return int(v)
    except (TypeError, ValueError):
        return v


def status() -> dict[str, Any]:
    """What the guard would do right now (for /webhooks/health, `ara sync status` and the UI confirmation step)."""
    al = allowlist()
    return {
        "configured": configured(),
        "send_live": send_live(),
        "allowlist": "*" if al is None else sorted(al),
        "campaign_id": env("HEYREACH_CAMPAIGN_ID"),
        "linkedin_account_id": env("HEYREACH_LINKEDIN_ACCOUNT_ID"),
        "webhook_secret": bool(env("HEYREACH_WEBHOOK_SECRET")),
        "mode": "live" if write_guard()[0] else "dry_run",
        "reason": write_guard()[1],
    }
