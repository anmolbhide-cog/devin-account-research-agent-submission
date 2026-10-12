"""Call source selection: Gong, Fathom or fixtures, chosen by ARA_CALLS and the keys that are set.

Sources: ara.adapters.gong (GongClient), the Fathom path in ara.conversations.ingest (fetch_fathom_meetings, verified
against https://developers.fathom.ai/api-reference/meetings/list-meetings.md), and fixtures/calls/*.json.
Costs: none. Inferred: nothing beyond what the sources infer (speaker side).

`get_call_source()` returns an object with `.name` and `.fetch(account, *, since=None, fixtures_dir=None)` that yields
(Interaction, Utterances) pairs; `ara.conversations.ingest.ingest_account_calls` persists them. Fixtures behaviour is
byte-for-byte what it was before (ids `fathom:<recording_id>`, source "fathom").

Env: ARA_CALLS=gong|fathom|fixtures (default: gong if GONG keys exist, else fathom if FATHOM_API_KEY, else fixtures),
ARA_CALLS_FIXTURES=1 (legacy alias for fixtures).
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from ara.adapters.crm_common import env
from ara.config import settings
from ara.schemas import Account, Interaction, Utterance

log = logging.getLogger(__name__)

__all__ = ["CallSource", "FathomCalls", "FixtureCalls", "GongCalls", "call_source_name", "get_call_source"]


class CallSource(Protocol):
    name: str

    def fetch(self, account: Account, *, since: datetime | str | None = None,
              fixtures_dir: Path | None = None) -> list[tuple[Interaction, list[Utterance]]]: ...


class FixtureCalls:
    name = "fixtures"

    def fetch(self, account: Account, *, since: datetime | str | None = None,
              fixtures_dir: Path | None = None) -> list[tuple[Interaction, list[Utterance]]]:
        from ara.conversations.ingest import _belongs, load_fixture_meetings, meeting_to_interaction
        meetings = [m for m in load_fixture_meetings(fixtures_dir) if _belongs(m, account)]
        log.info("fixtures: %d call(s) match %s", len(meetings), account.domain)
        return [meeting_to_interaction(m, account, source="fathom") for m in meetings]


class FathomCalls:
    name = "fathom"

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or settings.fathom_api_key

    def fetch(self, account: Account, *, since: datetime | str | None = None,
              fixtures_dir: Path | None = None) -> list[tuple[Interaction, list[Utterance]]]:
        from ara.adapters.cache import CacheMiss
        from ara.conversations.ingest import _belongs, fetch_fathom_meetings, meeting_to_interaction
        try:
            meetings = [m for m in fetch_fathom_meetings(api_key=self.api_key, domain=account.domain, created_after=since) if _belongs(m, account)]
            log.info("fathom: %d meeting(s) match %s", len(meetings), account.domain)
        except CacheMiss as e:
            log.info("fathom offline, no cache: %s", e)
            return []
        except Exception as e:  # noqa: BLE001
            log.warning("fathom fetch failed: %s", e)
            return []
        return [meeting_to_interaction(m, account, source="fathom") for m in meetings]


class GongCalls:
    name = "gong"

    def __init__(self, client: Any = None):
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            from ara.adapters.gong import GongClient
            self._client = GongClient()
        return self._client

    def fetch(self, account: Account, *, since: datetime | str | None = None,
              fixtures_dir: Path | None = None) -> list[tuple[Interaction, list[Utterance]]]:
        from ara.adapters.cache import CacheMiss
        try:
            return self.client.interactions_for_account(account, since)
        except CacheMiss as e:
            log.info("gong offline, no cache: %s", e)
            return []
        except Exception as e:  # noqa: BLE001
            log.warning("gong fetch failed: %s", e)
            return []


def call_source_name(prefer_fixtures: bool | None = None) -> str:
    if prefer_fixtures or env("ARA_CALLS_FIXTURES", "0") == "1":
        return "fixtures"
    name = (env("ARA_CALLS") or "").strip().lower()
    if name in ("gong", "fathom", "fixtures"):
        if name == "gong" and not (env("GONG_ACCESS_KEY") and env("GONG_ACCESS_KEY_SECRET")):
            log.warning("ARA_CALLS=gong but GONG_ACCESS_KEY/SECRET are not set; using fixtures")
            return "fathom" if settings.fathom_api_key else "fixtures"
        if name == "fathom" and not settings.fathom_api_key:
            log.warning("ARA_CALLS=fathom but FATHOM_API_KEY is not set; using fixtures")
            return "fixtures"
        return name
    if env("GONG_ACCESS_KEY") and env("GONG_ACCESS_KEY_SECRET"):
        return "gong"
    if settings.fathom_api_key:
        return "fathom"
    return "fixtures"


def get_call_source(name: str | None = None, *, prefer_fixtures: bool | None = None) -> CallSource:
    n = name or call_source_name(prefer_fixtures)
    if n == "gong":
        return GongCalls()
    if n == "fathom":
        return FathomCalls()
    return FixtureCalls()
