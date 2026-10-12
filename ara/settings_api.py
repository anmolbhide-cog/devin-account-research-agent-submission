"""Keys and switches a rep can set from the console (GET/PUT /settings, POST /settings/test/{service}).

Values are written to context/secrets.env (git-ignored, on the persisted disk in a deployment) and applied to the
running process at once: os.environ, the frozen Settings object's matching field, and the cached adapter clients are
reset so the next call uses the new key. Reads never return a secret, only whether it is set and its last four
characters. The console reaches this through the logged-in relay, like everything else.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ara.config import settings

__all__ = ["router", "SECRETS_PATH", "KEYS", "apply_values", "read_secrets"]

log = logging.getLogger(__name__)
router = APIRouter(tags=["settings"])
SECRETS_PATH: Path = settings.context_dir / "secrets.env"

# key -> (label, group, secret?, help, settings field or None)
KEYS: list[dict[str, Any]] = [
    {"key": "HEYREACH_API_KEY", "label": "HeyReach API key", "group": "heyreach", "secret": True, "field": None,
     "help": "HeyReach → Settings → Integrations → API. The only thing that can send a LinkedIn message from Cog."},
    {"key": "HEYREACH_CAMPAIGN_ID", "label": "Campaign id", "group": "heyreach", "secret": False, "field": None,
     "help": "The HeyReach campaign Cog adds people to. Create and start it in HeyReach; Cog never starts campaigns."},
    {"key": "HEYREACH_LINKEDIN_ACCOUNT_ID", "label": "LinkedIn sender account id", "group": "heyreach", "secret": False, "field": None,
     "help": "Optional: the connected LinkedIn account that sends. Defaults to the campaign's first sender."},
    {"key": "HEYREACH_WEBHOOK_SECRET", "label": "Webhook secret", "group": "heyreach", "secret": True, "field": None,
     "help": "Any long random string; put the same value in the HeyReach webhook URL (?secret=...) so replies are trusted."},
    {"key": "ARA_SEND_LIVE", "label": "Send for real", "group": "heyreach", "secret": False, "field": None, "kind": "switch",
     "help": "Off: every send is a dry run that stores the payload. On: people on the allowlist are actually queued."},
    {"key": "ARA_SEND_ALLOWLIST", "label": "Allowlist", "group": "heyreach", "secret": False, "field": None, "kind": "list",
     "help": "LinkedIn profile URLs that may receive a live send, one per line. Start with your own. * means everyone."},
    {"key": "HUBSPOT_ACCESS_TOKEN", "label": "HubSpot private app token", "group": "hubspot", "secret": True, "field": None,
     "help": "Read-only use: prior emails, calls, meetings, notes and sequences on each contact. Scopes in context/INTEGRATIONS.md."},
    {"key": "CRUSTDATA_API_KEY", "label": "Crustdata API key", "group": "data", "secret": True, "field": "crustdata_api_key",
     "help": "People, companies, posts and engagement. Spend is capped per run by ARA_CREDIT_BUDGET."},
    {"key": "SUMBLE_API_KEY", "label": "Sumble API key", "group": "data", "secret": True, "field": "sumble_api_key",
     "help": "Tech stack, teams and job posts. Capped per run by ARA_SUMBLE_BUDGET."},
    {"key": "PARALLEL_API_KEY", "label": "Parallel API key", "group": "data", "secret": True, "field": "parallel_api_key",
     "help": "Web search and page reads for news and filings (falls back to Crustdata web search without it)."},
    {"key": "ANTHROPIC_API_KEY", "label": "Anthropic API key", "group": "models", "secret": True, "field": "anthropic_api_key",
     "help": "Claude: extraction, judging, drafting and the Teach box."},
    {"key": "TOGETHER_API_KEY", "label": "Together API key", "group": "models", "secret": True, "field": "together_api_key",
     "help": "Your voice: open-weight rewrites and fine-tuning. Without it drafts are voiced by Claude Haiku."},
]
_BY_KEY = {k["key"]: k for k in KEYS}


def read_secrets(path: Path | None = None) -> dict[str, str]:
    path = path or SECRETS_PATH  # resolved at call time so tests (and a deployment) can point it elsewhere
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _write_secrets(values: dict[str, str], path: Path | None = None) -> None:
    path = path or SECRETS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "# Keys set from the console (Settings). Git-ignored; loaded after .env and wins over it.\n"
    body += "".join(f"{k}={v}\n" for k, v in sorted(values.items()) if v != "")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(body, encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)


def _reset_clients(changed: set[str]) -> None:
    """Drop cached adapter clients whose key changed, so the next call builds one with the new value."""
    try:
        if "CRUSTDATA_API_KEY" in changed:
            import ara.adapters.crustdata as cd
            cd._client = None
        if "SUMBLE_API_KEY" in changed:
            import ara.adapters.sumble as sm
            sm._client = None
        if "HUBSPOT_ACCESS_TOKEN" in changed:
            import ara.adapters.crm as crm
            crm._crm = None
        if "ANTHROPIC_API_KEY" in changed or "TOGETHER_API_KEY" in changed:
            import ara.llm as llm
            for name in ("_llm", "_client", "_together"):
                if hasattr(llm, name):
                    setattr(llm, name, None)
    except Exception as exc:  # noqa: BLE001
        log.warning("client reset after settings change: %s", exc)


def apply_values(values: dict[str, str], path: Path | None = None) -> list[str]:
    """Persist and apply. Returns the keys that changed."""
    path = path or SECRETS_PATH
    current = read_secrets(path)
    changed: set[str] = set()
    for k, v in values.items():
        if k not in _BY_KEY:
            raise HTTPException(400, f"unknown setting {k}")
        v = (v or "").strip()
        if _BY_KEY[k].get("kind") == "list":
            v = ",".join(x.strip() for x in v.replace("\n", ",").split(",") if x.strip())
        if _BY_KEY[k].get("kind") == "switch":
            v = "1" if v.lower() in ("1", "true", "on", "yes") else ""
        if current.get(k, "") == v and (os.environ.get(k) or "") == v:
            continue
        current[k] = v
        changed.add(k)
        if v:
            os.environ[k] = v
        else:
            os.environ.pop(k, None)
        field = _BY_KEY[k].get("field")
        if field:
            object.__setattr__(settings, field, v or None)  # frozen dataclass; this is the one sanctioned mutation
    if changed:
        _write_secrets(current, path)
        _reset_clients(changed)
        log.info("settings: %s updated from the console", ", ".join(sorted(changed)))
    return sorted(changed)


def _masked(v: str | None) -> str | None:
    if not v:
        return None
    return ("•" * 8 + v[-4:]) if len(v) > 6 else "•" * len(v)


@router.get("/settings")
def get_settings() -> dict[str, Any]:
    stored = read_secrets()
    rows = []
    for k in KEYS:
        v = os.environ.get(k["key"]) or ""
        rows.append({**{x: k[x] for x in ("key", "label", "group", "secret", "help")}, "kind": k.get("kind", "text"),
                     "set": bool(v), "masked": _masked(v) if k["secret"] else (v or None),
                     "source": "console" if k["key"] in stored and stored[k["key"]] == v and v else ("env" if v else "unset")})
    return {"keys": rows, "path": str(SECRETS_PATH)}


class SettingsBody(BaseModel):
    values: dict[str, str]


@router.put("/settings")
def put_settings(body: SettingsBody) -> dict[str, Any]:
    changed = apply_values(body.values)
    return {"changed": changed, **get_settings()}


@router.post("/settings/test/{service}")
def test_service(service: str) -> dict[str, Any]:
    """A free, read-only call that proves the key works."""
    try:
        if service == "heyreach":
            from ara.adapters.heyreach import HeyReach
            return HeyReach().status()
        if service == "hubspot":
            from ara.adapters.crm import crm_name, get_crm
            if crm_name() != "hubspot":
                return {"ok": False, "detail": "HUBSPOT_ACCESS_TOKEN not set (the fake CRM is in use)"}
            crm = get_crm()
            st = crm.status() if hasattr(crm, "status") else {"ok": True, "detail": "connected"}
            return st if isinstance(st, dict) else {"ok": True, "detail": str(st)}
        if service == "crustdata":
            from ara.adapters.crustdata import get_crustdata
            bal = get_crustdata().account_credits()
            return {"ok": bal is not None, "detail": f"{bal:,.0f} credits left" if bal is not None else "could not read the balance"}
        if service == "sumble":
            from ara.adapters.sumble import get_sumble
            s = get_sumble()
            bal = s.balance() if hasattr(s, "balance") else None
            return {"ok": bool(settings.sumble_api_key), "detail": f"{bal} credits left" if bal is not None else ("key set" if settings.sumble_api_key else "not set")}
        if service == "anthropic":
            return {"ok": bool(settings.anthropic_api_key), "detail": "key set" if settings.anthropic_api_key else "not set"}
        if service == "together":
            return {"ok": bool(settings.together_api_key), "detail": "key set" if settings.together_api_key else "not set"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": str(exc)[:200]}
    raise HTTPException(404, f"unknown service {service}")
