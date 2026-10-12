"""Crustdata REST client. Cached, rate-limited, credit-tracked.

Base https://api.crustdata.com, headers: Authorization: Bearer <key>, x-api-version: 2025-11-01.
Filter grammar (indexed search endpoints): {"field": ..., "type": "=", "value": ...}; combine with
{"op": "and"|"or", "conditions": [...]}. Types seen working: "=", "in", "=>" (gte), "=<" (lte), "(.)" fuzzy text, "[.]" literal text.
Effective rate limits on this key: enrich 15 rpm, indexed search 30 rpm, live endpoints 10 rpm.
Credits are read from the X-Credits-Used response header.
"""
from __future__ import annotations

import threading
import time
from typing import Any

import httpx

from ara.adapters.cache import get_cache
from ara.config import settings
from ara.schemas import CostLedger

BASE = "https://api.crustdata.com"
API_VERSION = "2025-11-01"


# ---- filter builders ----
def eq(field: str, value: Any) -> dict:
    return {"field": field, "type": "=", "value": value}


def in_(field: str, values: list[Any]) -> dict:
    return {"field": field, "type": "in", "value": values}


def gte(field: str, value: Any) -> dict:
    return {"field": field, "type": "=>", "value": value}


def lte(field: str, value: Any) -> dict:
    return {"field": field, "type": "=<", "value": value}


def between(field: str, lo: Any, hi: Any) -> dict:
    return and_(gte(field, lo), lte(field, hi))


def fuzzy(field: str, text: str) -> dict:
    return {"field": field, "type": "(.)", "value": text}


def literal(field: str, text: str) -> dict:
    return {"field": field, "type": "[.]", "value": text}


def and_(*conds: dict) -> dict:
    return {"op": "and", "conditions": list(conds)}


def or_(*conds: dict) -> dict:
    return {"op": "or", "conditions": list(conds)}


class _RateLimiter:
    def __init__(self, rpm: int):
        self.interval = 60.0 / rpm
        self.last = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            now = time.time()
            delta = self.last + self.interval - now
            if delta > 0:
                time.sleep(delta)
            self.last = time.time()


class CrustdataError(RuntimeError):
    pass


class Crustdata:
    """Thin client. Every call: cache -> rate limit -> HTTP -> credits ledger."""

    def __init__(self, api_key: str | None = None, timeout: float = 240.0):
        self.api_key = api_key or settings.crustdata_api_key
        self.cache = get_cache()
        self.ledger = CostLedger()
        self._ledger_lock = threading.Lock()
        self.budget_base = 0.0  # ledger value when the current run started; see start_budget_window
        self._limits = {"enrich": _RateLimiter(15), "search": _RateLimiter(28), "live": _RateLimiter(9), "identify": _RateLimiter(28), "free": _RateLimiter(200)}
        self._http = httpx.Client(base_url=BASE, timeout=timeout, headers={
            "authorization": f"Bearer {self.api_key or ''}", "content-type": "application/json", "x-api-version": API_VERSION,
        })

    def start_budget_window(self) -> None:
        """Mark the start of a run: ARA_CREDIT_BUDGET applies to credits spent after this point. The client is one
        per process, so concurrent runs in one API process share the window (conservative, never generous)."""
        with self._ledger_lock:
            self.budget_base = self.ledger.crustdata_credits

    def spent_in_window(self) -> float:
        return round(self.ledger.crustdata_credits - self.budget_base, 2)

    def _check_budget(self, path: str, limit_class: str) -> None:
        budget = float(settings.credit_budget_per_run or 0)
        if budget <= 0 or limit_class == "free":
            return
        spent = self.spent_in_window()
        if spent >= budget:
            raise CrustdataError(f"credit budget reached: {spent:.1f} of {budget:.0f} credits spent this run "
                                 f"(ARA_CREDIT_BUDGET); skipped {path}")

    def _post(self, path: str, body: dict, limit_class: str, ttl_days: int | None = None) -> Any:
        ns = "crustdata" + path.replace("/", ".")

        def fetch() -> Any:
            if not self.api_key:
                raise CrustdataError("CRUSTDATA_API_KEY missing and no cached response")
            self._check_budget(path, limit_class)  # cached responses never reach here, so replays stay free
            for attempt in range(7):
                self._limits[limit_class].wait()  # every attempt, retries included, keeps to the endpoint's rpm
                r = self._http.post(path, json=body)
                if r.status_code == 429 or r.status_code >= 500:
                    time.sleep(min(60, 2 ** attempt * 3))
                    continue
                if r.status_code >= 400:
                    raise CrustdataError(f"{path} {r.status_code}: {r.text[:600]}")
                credits = r.headers.get("X-Credits-Used") or r.headers.get("x-credits-used")
                with self._ledger_lock:  # live reads may run on worker threads
                    self.ledger.crustdata_credits += float(credits) if credits else 0.0
                    self.ledger.calls += 1
                return r.json()
            raise CrustdataError(f"{path}: gave up after retries ({r.status_code})")

        before = self.cache.hits
        out = self.cache.through(ns, body, fetch, ttl_days)
        if self.cache.hits > before:
            self.ledger.cache_hits += 1
        return out

    # ---- account ----
    def account_credits(self) -> float | None:
        """Remaining credit balance (GET /account/credits, free, never cached). None when it cannot be read."""
        if not self.api_key:
            return None
        try:
            r = self._http.get("/account/credits")
            if r.status_code >= 400:
                return None
            return float(((r.json() or {}).get("account") or {}).get("credits"))
        except (httpx.HTTPError, TypeError, ValueError):
            return None

    # ---- company ----
    def identify(self, domain: str | None = None, name: str | None = None, domains: list[str] | None = None) -> list[dict]:
        """Free, but rate-limited in practice (~15 rpm observed). Batch with `domains` (<=20) where possible."""
        if domains:
            body: dict[str, Any] = {"domains": domains[:20]}
        else:
            body = {"domains": [domain]} if domain else {"names": [name]}
        return self._post("/company/identify", body, "identify", ttl_days=90)

    def identify_by(self, kind: str, values: list[Any]) -> list[dict]:
        """Free company identify by one identifier type: "domains", "names", "professional_network_profile_urls" or
        "crustdata_company_ids" (<=20 per call). Rows: [{matched_on, matches: [{confidence_score, company_data}]}]."""
        out = self._post("/company/identify", {kind: list(values)[:20]}, "identify", ttl_days=90)
        return out if isinstance(out, list) else []

    def company_enrich(self, company_id: int, fields: list[str] | None = None) -> dict | None:
        body: dict[str, Any] = {"crustdata_company_ids": [company_id]}
        if fields:
            body["fields"] = fields
        out = self._post("/company/enrich", body, "enrich", ttl_days=14)
        try:
            return out[0]["matches"][0]["company_data"]
        except (KeyError, IndexError, TypeError):
            return None

    def company_search(self, filters: dict, fields: list[str] | None = None, limit: int = 25, sorts: list[dict] | None = None) -> dict:
        body: dict[str, Any] = {"filters": filters, "limit": limit}
        if fields:
            body["fields"] = fields
        if sorts:
            body["sorts"] = sorts
        return self._post("/company/search", body, "search", ttl_days=14)

    # ---- people ----
    def person_search(self, filters: dict, fields: list[str] | None = None, limit: int = 25, sorts: list[dict] | None = None,
                      cursor: str | None = None) -> dict:
        body: dict[str, Any] = {"filters": filters, "limit": limit}
        if fields:
            body["fields"] = fields
        if sorts:
            body["sorts"] = sorts
        if cursor:
            body["cursor"] = cursor
        return self._post("/person/search", body, "search", ttl_days=14)

    def person_enrich_batch(self, linkedin_urls: list[str], fields: list[str] | None = None) -> list[dict]:
        """Full profiles for up to 25 LinkedIn URLs per call; 1 credit per matched profile (no contact add-ons).
        Returns the raw rows: [{matched_on, match_status, matches:[{person_data}]}]."""
        body: dict[str, Any] = {"professional_network_profile_urls": linkedin_urls[:25],
                                "fields": fields or ["basic_profile", "professional_network", "experience", "education", "social_handles"]}
        out = self._post("/person/enrich", body, "enrich", ttl_days=30)
        return out if isinstance(out, list) else []

    def person_contact_enrich(self, linkedin_urls: list[str], fields: list[str] | None = None) -> list[dict]:
        """Business emails and phone numbers for up to 25 LinkedIn URLs. No base credit; billed per contact type
        actually returned per matched person (business email 1, phone 2). Same row shape as person_enrich_batch."""
        body: dict[str, Any] = {"professional_network_profile_urls": linkedin_urls[:25],
                                "fields": fields or ["contact.business_emails", "contact.phone_numbers"]}
        out = self._post("/person/contact/enrich", body, "enrich", ttl_days=30)
        return out if isinstance(out, list) else []

    def person_photos(self, linkedin_urls: list[str]) -> list[dict]:
        """Name, title and a durable profile photo for up to 25 LinkedIn URLs, from the legacy screener enrich
        (GET /screener/person/enrich, `Authorization: Token`). Same route GTM OS uses for faces: on this key the
        2025-11-01 person/enrich returns an empty profile_picture_permalink and 403s profile_picture_url, while the
        screener returns a crustdata-media S3 permalink that does not expire. Cached 30 days."""
        urls = [u for u in linkedin_urls if u][:25]
        if not urls:
            return []
        params = {"linkedin_profile_url": ",".join(urls),
                  "fields": "name,title,profile_picture_permalink,profile_picture_url,linkedin_flagship_url"}

        def fetch() -> Any:
            if not self.api_key:
                raise CrustdataError("CRUSTDATA_API_KEY missing and no cached response")
            self._check_budget("/screener/person/enrich", "enrich")  # paid (1 credit/face): same ARA_CREDIT_BUDGET as _post
            self._limits["enrich"].wait()
            for attempt in range(4):
                r = httpx.get(f"{BASE}/screener/person/enrich", params=params, timeout=self._http.timeout,
                              headers={"authorization": f"Token {self.api_key}", "accept": "application/json"})
                if r.status_code == 429 or r.status_code >= 500:
                    time.sleep(2 ** attempt * 2)
                    continue
                if r.status_code >= 400:
                    raise CrustdataError(f"/screener/person/enrich {r.status_code}: {r.text[:600]}")
                credits = r.headers.get("X-Credits-Used") or r.headers.get("x-credits-used")
                with self._ledger_lock:  # live reads may run on worker threads
                    self.ledger.crustdata_credits += float(credits) if credits else 0.0
                    self.ledger.calls += 1
                return r.json()
            raise CrustdataError(f"/screener/person/enrich: gave up after retries ({r.status_code})")

        before = self.cache.hits
        out = self.cache.through("crustdata.screener.person.enrich", params, fetch, 30)
        if self.cache.hits > before:
            self.ledger.cache_hits += 1
        return [row for row in (out if isinstance(out, list) else [out]) if isinstance(row, dict)]

    def person_enrich_preview(self, linkedin_url: str) -> dict:
        body = {"professional_network_profile_urls": [linkedin_url], "preview": True}
        return self._post("/person/enrich", body, "enrich", ttl_days=30)

    # ---- jobs ----
    def job_search(self, filters: dict, fields: list[str] | None = None, limit: int = 25, sorts: list[dict] | None = None) -> dict:
        body: dict[str, Any] = {"filters": filters, "limit": limit}
        if fields:
            body["fields"] = fields
        if sorts:
            body["sorts"] = sorts
        return self._post("/job/search", body, "search", ttl_days=7)

    # ---- social posts ----
    def social_post_search(self, filters: dict, fields: list[str] | None = None, limit: int = 10, sorts: list[dict] | None = None) -> dict:
        """Indexed LinkedIn posts. 0.5 cr/post. Filter paths: reactors.company, comments.company, actor.company_name, text.
        Response paths differ: reactors[].reactor.company. limit=0 is NOT accepted on this account; use limit=1 for counts."""
        body: dict[str, Any] = {"filters": filters, "limit": limit}
        if fields:
            body["fields"] = fields
        if sorts:
            body["sorts"] = sorts
        return self._post("/social_post/search", body, "search", ttl_days=7)

    def social_post_list_live(self, linkedin_url: str | None = None, company_id: int | None = None, limit: int = 5,
                              fields: list[str] | None = None, max_reactors: int = 0, max_comments: int = 0,
                              post_url: str | None = None, post_types: list[str] | None = None, page: int | None = None) -> dict:
        """Live posts for one person or company, or one post by `post_url`, optionally with reactors/commenters.
        Pricing on this key: 1 cr per post, +5 when reactors are delivered (per 100), +5 when commenters are delivered."""
        body: dict[str, Any] = {} if post_url else ({"page": page} if page else {"limit": limit})
        if post_url:
            body["social_post_url"] = post_url
        elif linkedin_url:
            body["professional_network_profile_url"] = linkedin_url
        elif company_id:
            body["crustdata_company_id"] = company_id
        if fields:
            body["fields"] = fields
        if max_reactors:
            body["max_reactors"] = max_reactors
        if max_comments:
            body["max_comments"] = max_comments
        if post_types and not post_url:
            body["post_types"] = post_types
        return self._post("/social_post/professional_network/enrich/live", body, "live", ttl_days=14)

    # ---- web ----
    def web_search(self, query: str, sources: list[str] | None = None, start_date: str | int | None = None, site: str | None = None) -> dict:
        """start_date: ISO date string or Unix epoch int (the API wants an epoch integer)."""
        body: dict[str, Any] = {"query": query}
        if sources:
            body["sources"] = sources
        if start_date:
            if isinstance(start_date, str):
                from datetime import datetime, timezone
                start_date = int(datetime.fromisoformat(start_date[:10]).replace(tzinfo=timezone.utc).timestamp())
            body["start_date"] = int(start_date)
        if site:
            body["site"] = site
        return self._post("/web/search/live", body, "live", ttl_days=7)

    def web_fetch(self, urls: list[str]) -> list[dict]:
        out = self._post("/web/enrich/live", {"urls": urls[:10]}, "live", ttl_days=14)
        return out if isinstance(out, list) else out.get("results", [])

    def dev_platform_enrich(self, linkedin_url: str) -> dict:
        return self._post("/dev_platform/enrich", {"profile_url": linkedin_url}, "enrich", ttl_days=30)

    def employee_reviews(self, company_id: int) -> dict:
        return self._post("/employee_review/enrich", {"crustdata_company_id": company_id}, "enrich", ttl_days=30)


_client: Crustdata | None = None


def get_crustdata() -> Crustdata:
    global _client
    if _client is None:
        _client = Crustdata()
    return _client
