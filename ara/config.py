"""Central configuration. Keys come from the environment (.env is loaded once)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
load_dotenv(ROOT / "context" / "secrets.env", override=True)  # keys set from the console (Settings) win over .env


def _env(name: str, default: str | None = None) -> str | None:
    v = os.getenv(name)
    return v if v not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    root: Path = ROOT
    out_dir: Path = ROOT / "out"
    cache_dir: Path = Path(_env("ARA_CACHE_DIR", str(ROOT / ".cache")))  # point at fixtures/cache to replay a shipped run
    context_dir: Path = ROOT / "context"
    fixtures_dir: Path = ROOT / "fixtures"
    db_path: Path = ROOT / "out" / "ara.sqlite"

    anthropic_api_key: str | None = _env("ANTHROPIC_API_KEY")
    crustdata_api_key: str | None = _env("CRUSTDATA_API_KEY")
    together_api_key: str | None = _env("TOGETHER_API_KEY")
    parallel_api_key: str | None = _env("PARALLEL_API_KEY")
    exa_api_key: str | None = _env("EXA_API_KEY")
    serpapi_api_key: str | None = _env("SERPAPI_API_KEY")
    github_token: str | None = _env("GITHUB_TOKEN")
    fathom_api_key: str | None = _env("FATHOM_API_KEY")
    sumble_api_key: str | None = _env("SUMBLE_API_KEY")

    # Models. Opus 5.5 for reasoning and drafting; Haiku 5.5 for volume classification.
    model_reason: str = _env("ARA_MODEL_REASON", "claude-opus-5-5")
    model_fast: str = _env("ARA_MODEL_FAST", "claude-haiku-5-5")
    together_model: str = _env("ARA_TOGETHER_MODEL", "openai/gpt-oss-120b")

    # Behaviour
    offline: bool = _env("ARA_OFFLINE", "0") == "1"  # replay from cache only, never call the network
    cache_ttl_days: int = int(_env("ARA_CACHE_TTL_DAYS", "30"))
    # Crustdata credits one run may spend on uncached calls (enforced in ara.adapters.crustdata). A Fortune 100 account
    # costs roughly: org/buying center 160-240, warm paths 95-135, company facts 10-12, signals 0-36; 0 past the cache.
    credit_budget_per_run: float = float(_env("ARA_CREDIT_BUDGET", "400"))

    def has(self, key: str) -> bool:
        return bool(getattr(self, key, None))


settings = Settings()
for d in (settings.out_dir, settings.cache_dir):
    d.mkdir(parents=True, exist_ok=True)
