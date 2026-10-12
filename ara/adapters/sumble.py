"""Sumble REST client (https://api.sumble.com/v9). Cached, budgeted, credit-tracked, degrades gracefully.

Sumble builds its data from job posts and people profiles: confirmed-used tech stacks, teams extracted from postings,
job posts with extracted technologies, people with LinkedIn URLs, and (paid plans) account signals and AI briefs.
Endpoint reference, credit costs and what this key can use: context/SUMBLE.md.

Auth `Authorization: Bearer $SUMBLE_API_KEY`. Every response carries `credits_used` / `credits_remaining`; the client
logs both on every live call and keeps a ledger. Credit rules (docs, verified live on ford.com):
  organizations  1 per matched org + 1 per paid attribute + 1 per entity metric (exploded categories x techs)
  techs          1 per primary technology returned (the full `evidence` list is free)
  signals        1 per signal returned (org signals, signal search, priority signals); empty results are free
  brief          50 per completed brief; 202 pending is free
  jobs           per job: 1 + 1 per paid attribute (title free) + 1 per related person
  teams          per team: 1 + 1 per paid attribute + 1 per related person + 1 per job post
  people         per person: 1 + 1 per paid attribute (name free) + 1 per related person; email 10, phone 80 (never used)
  lookups        technologies/projects/categories/titles: 1 per 100 matched; technologies/find 1 if any result
  lists          1 per list or member returned; create/add free

Degradation: no key -> SumbleUnavailable (callers skip the step); 401/402/403 -> SumbleUnavailable with the reason and
the endpoint remembered as gated for the rest of the process; a call whose estimated cost would exceed the per-run
budget (ARA_SUMBLE_BUDGET, default 140 credits) or take the balance under ARA_SUMBLE_MIN_BALANCE (default 25) is not
made. Every response goes through ara.adapters.cache, so ARA_OFFLINE=1 replays with zero network and zero credits.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from ara.adapters.cache import CacheMiss, get_cache
from ara.config import settings

log = logging.getLogger(__name__)

__all__ = [
    "BASE",
    "Brief",
    "EntityMetric",
    "Job",
    "JobTeam",
    "JobTech",
    "OrgRow",
    "Person",
    "StackCategory",
    "StackEvidence",
    "StackFunction",
    "StackTech",
    "SuggestedContact",
    "Sumble",
    "SumbleBudgetExceeded",
    "SumbleError",
    "SumbleLedger",
    "SumbleSignal",
    "SumbleUnavailable",
    "Team",
    "TeamTech",
    "TechStack",
    "get_sumble",
    "jobs_cost",
    "org_cost",
    "people_cost",
    "teams_cost",
]

BASE = "https://api.sumble.com/v9"
DEFAULT_BUDGET = 140.0
DEFAULT_MIN_BALANCE = 25


class SumbleError(RuntimeError):
    pass


class SumbleUnavailable(SumbleError):
    """No key, plan-gated endpoint (401/402/403), or offline with nothing cached. The research step skips it."""


class SumbleBudgetExceeded(SumbleError):
    """The call's estimated cost would exceed the run budget or drain the balance; it was not made."""


# ---------------------------------------------------------------------------------------------------------------
# response models (extra fields kept, so new API fields survive a round trip)
# ---------------------------------------------------------------------------------------------------------------
class _M(BaseModel):
    model_config = ConfigDict(extra="allow")


class EntityMetric(_M):
    type: str
    term: str
    job_post_count: int | None = None
    job_post_count_url: str | None = None
    job_post_used_count: int | None = None
    team_count: int | None = None
    team_count_url: str | None = None
    people_count: int | None = None
    people_count_url: str | None = None
    people_count_growth_1y: float | None = None
    job_post_count_growth_1y: float | None = None
    components: list[EntityMetric] | None = None


class OrgRow(_M):
    id: int | None = None
    slug: str | None = None
    name: str | None = None
    url: str | None = None
    sumble_url: str | None = None
    employee_count: int | None = None
    industry: str | None = None
    jobs_count_rollup: int | None = None
    teams_count_rollup: int | None = None
    people_count_rollup: int | None = None
    headquarters_country: str | None = None
    tags: list[str] | None = None
    entities: list[EntityMetric] = Field(default_factory=list)


class StackTech(_M):
    name: str
    slug: str | None = None
    job_post_used_count: int = 0
    domain: str | None = None


class StackEvidence(_M):
    name: str
    job_post_used_count: int = 0


class StackCategory(_M):
    category_slug: str
    category_name: str | None = None
    category_name_full: str | None = None
    technologies: list[StackTech] = Field(default_factory=list)
    evidence: list[StackEvidence] = Field(default_factory=list)


class StackFunction(_M):
    business_function: str
    categories: list[StackCategory] = Field(default_factory=list)


class TechStack(_M):
    organization_id: int | None = None
    organization_slug: str | None = None
    business_functions: list[StackFunction] = Field(default_factory=list)


class JobTech(_M):
    name: str
    slug: str | None = None
    used: bool = False
    sumble_url: str | None = None


class JobTeam(_M):
    team_id: int | None = None
    name: str
    slug: str | None = None
    sumble_url: str | None = None


class Job(_M):
    job_id: int | None = None
    sumble_url: str | None = None
    title: str | None = None
    description: str | None = None
    location: str | None = None
    posted_date: str | None = None
    technologies: list[JobTech] = Field(default_factory=list)
    teams: list[JobTeam] = Field(default_factory=list)
    projects: list[dict[str, Any]] = Field(default_factory=list)


class TeamTech(_M):
    name: str
    slug: str | None = None
    used: bool = False
    jobs_count: int | None = None


class Team(_M):
    team_id: int | None = None
    name: str | None = None
    sumble_url: str | None = None
    jobs_count: int | None = None
    breadcrumbs: list[dict[str, Any]] = Field(default_factory=list)
    technology_list: list[TeamTech] = Field(default_factory=list)
    first_activity: str | None = None
    last_activity: str | None = None


class Person(_M):
    person_id: int | None = None
    sumble_url: str | None = None
    name: str | None = None
    linkedin_url: str | None = None
    job_title: str | None = None
    job_function: str | None = None
    job_level: str | None = None
    location: str | None = None


class SuggestedContact(_M):
    person_id: int | None = None
    name: str | None = None
    title: str | None = None
    sumble_url: str | None = None
    linkedin_url: str | None = None
    score: float | None = None


class SumbleSignal(_M):
    signal_id: int | None = None
    title: str
    subtitle: str | None = None
    explanation: str | None = None
    sales_angle: str | None = None
    date: str | None = None
    sumble_url: str | None = None
    display_type: str | None = None
    type: str | None = None
    job_post_id: int | None = None
    person_id: int | None = None
    person_sumble_url: str | None = None
    linkedin_url: str | None = None
    matched_technologies: list[dict[str, Any]] | None = None
    suggested_contacts: dict[str, Any] | None = None


class Brief(_M):
    organization_id: int | None = None
    organization_slug: str | None = None
    title: str | None = None
    body: str | None = None
    sumble_url: str | None = None


class SumbleLedger(BaseModel):
    credits_used: float = 0.0
    credits_remaining: int | None = None
    calls: int = 0
    cache_hits: int = 0
    per_call: list[dict[str, Any]] = Field(default_factory=list, description="[{endpoint, credits, remaining, at}] live calls only")
    gated: dict[str, str] = Field(default_factory=dict, description="endpoint -> reason it is unavailable on this key")


# ---------------------------------------------------------------------------------------------------------------
# cost estimates (from the documented rules; used to refuse calls that would break the budget)
# ---------------------------------------------------------------------------------------------------------------
FREE_ORG_ATTRS = {"id", "name", "slug", "url", "sumble_url", "account_status"}


def org_cost(attributes: list[str], entities: list[dict[str, Any]], n_orgs: int = 1, category_sizes: dict[str, int] | None = None) -> int:
    per = 1 + sum(1 for a in attributes if a not in FREE_ORG_ATTRS)
    for e in entities:
        m = e.get("metrics")
        n_metrics = len(m) if isinstance(m, list) else 8
        mult = (category_sizes or {}).get(e.get("term", ""), 20) if e.get("granularity") == "exploded" else 1
        per += n_metrics * mult
    return per * n_orgs


def jobs_cost(attributes: list[str], limit: int, related_people: int = 0) -> int:
    return limit * (1 + sum(1 for a in attributes if a != "title") + related_people)


def teams_cost(attributes: list[str], limit: int, related_people: int = 0, job_posts: int = 0) -> int:
    return limit * (1 + len(attributes) + related_people + job_posts)


def people_cost(attributes: list[str], limit: int) -> int:
    return limit * (1 + sum(1 for a in attributes if a != "name"))


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name) or default)
    except ValueError:
        return default


class Sumble:
    """Thin client. Every call: cache -> budget check -> HTTP -> ledger. Raises SumbleUnavailable / SumbleBudgetExceeded."""

    def __init__(self, api_key: str | None = None, budget: float | None = None, min_balance: int | None = None,
                 timeout: float = 70.0, transport: httpx.BaseTransport | None = None):
        self.api_key = api_key if api_key is not None else (os.getenv("SUMBLE_API_KEY") or getattr(settings, "sumble_api_key", None))
        self.budget = budget if budget is not None else _env_float("ARA_SUMBLE_BUDGET", DEFAULT_BUDGET)
        self.min_balance = min_balance if min_balance is not None else int(_env_float("ARA_SUMBLE_MIN_BALANCE", DEFAULT_MIN_BALANCE))
        self.cache = get_cache()
        self.ledger = SumbleLedger()
        self._lock = threading.Lock()
        self._http = httpx.Client(base_url=BASE, timeout=timeout, transport=transport,
                                  headers={"authorization": f"Bearer {self.api_key or ''}", "content-type": "application/json"})

    # ---- plumbing ----
    @property
    def available(self) -> bool:
        return bool(self.api_key) or settings.offline

    def remaining_budget(self) -> float:
        return self.budget - self.ledger.credits_used

    def reset_budget(self, budget: float | None = None) -> None:
        """Start a new per-run budget window (the ledger keeps its history)."""
        self.ledger.credits_used = 0.0
        if budget is not None:
            self.budget = budget

    def _check_budget(self, endpoint: str, est: float) -> None:
        if est > self.remaining_budget() + 1e-9:
            raise SumbleBudgetExceeded(f"{endpoint}: estimated {est:.0f} credits exceeds the remaining run budget "
                                       f"{self.remaining_budget():.0f} (ARA_SUMBLE_BUDGET={self.budget:.0f})")
        bal = self.ledger.credits_remaining
        if bal is not None and bal - est < self.min_balance:
            raise SumbleBudgetExceeded(f"{endpoint}: estimated {est:.0f} credits would take the balance {bal} under "
                                       f"ARA_SUMBLE_MIN_BALANCE={self.min_balance}")

    def _record(self, endpoint: str, data: Any) -> None:
        if not isinstance(data, dict):
            return
        used = data.get("credits_used")
        rem = data.get("credits_remaining")
        with self._lock:
            self.ledger.calls += 1
            if isinstance(used, (int, float)):
                self.ledger.credits_used += float(used)
            if isinstance(rem, int):
                self.ledger.credits_remaining = rem
            self.ledger.per_call.append({"endpoint": endpoint, "credits": used, "remaining": rem, "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
        log.info("sumble %s credits_used=%s credits_remaining=%s (run total %.0f / budget %.0f)",
                 endpoint, used, rem, self.ledger.credits_used, self.budget)

    def _http_call(self, endpoint: str, method: str, path: str, params: dict | None, body: Any) -> httpx.Response:
        r: httpx.Response | None = None
        for attempt in range(5):
            r = self._http.request(method, path, params=params, json=body)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(min(20.0, 1.5 * 2 ** attempt))
                continue
            return r
        assert r is not None
        return r

    def _raise_for(self, endpoint: str, r: httpx.Response) -> None:
        if r.status_code < 400:
            return
        text = r.text[:400]
        if r.status_code in (401, 402, 403):
            reason = {401: "invalid or missing API key", 402: "insufficient credits", 403: "not available on this plan"}[r.status_code]
            self.ledger.gated[endpoint] = f"HTTP {r.status_code}: {reason}. {text}"
            raise SumbleUnavailable(f"{endpoint}: HTTP {r.status_code} {reason}: {text}")
        if r.status_code == 404:
            raise SumbleError(f"{endpoint}: not found: {text}")
        raise SumbleError(f"{endpoint}: HTTP {r.status_code}: {text}")

    def _call(self, endpoint: str, method: str, path: str, *, params: dict | None = None, body: Any = None,
              est: float = 0.0, ttl_days: int = 14, poll: bool = False) -> dict:
        """Cached request. `endpoint` names the cache namespace and the ledger row; `est` is the worst-case cost."""
        if endpoint in self.ledger.gated:
            raise SumbleUnavailable(f"{endpoint}: {self.ledger.gated[endpoint]}")
        req = {"method": method, "path": path, "params": params or {}, "body": body}

        def fetch() -> Any:
            if not self.api_key:
                raise SumbleUnavailable("SUMBLE_API_KEY is not set and nothing is cached")
            self._check_budget(endpoint, est)
            r = self._http_call(endpoint, method, path, params, body)
            self._raise_for(endpoint, r)
            data = r.json()
            if poll and isinstance(data, dict) and data.get("request_id") and data.get("status") in ("pending", "running"):
                data = self._poll(endpoint, path, data["request_id"])
            if r.status_code == 202 or (isinstance(data, dict) and data.get("status") == "pending"):
                data = self._retry_pending(endpoint, method, path, params, body, r)
            self._record(endpoint, data)
            return data

        before = self.cache.hits
        try:
            out = self.cache.through(f"sumble.{endpoint}", req, fetch, ttl_days)
        except CacheMiss as e:
            raise SumbleUnavailable(str(e)) from e
        if self.cache.hits > before:
            self.ledger.cache_hits += 1
        return out if isinstance(out, dict) else {}

    def _poll(self, endpoint: str, path: str, request_id: str, max_wait: float = 120.0) -> dict:
        """POST /people is asynchronous: poll with {request_id} until succeeded/failed. Credits land on the success poll."""
        t0 = time.time()
        delay = 1.0
        while time.time() - t0 < max_wait:
            time.sleep(delay)
            r = self._http_call(endpoint, "POST", path, None, {"request_id": request_id})
            self._raise_for(endpoint, r)
            data = r.json()
            st = data.get("status")
            if st == "succeeded":
                return data
            if st == "failed":
                raise SumbleError(f"{endpoint}: async request {request_id} failed")
            delay = min(5.0, delay * 1.5)
        raise SumbleError(f"{endpoint}: async request {request_id} still running after {max_wait:.0f}s")

    def _retry_pending(self, endpoint: str, method: str, path: str, params: dict | None, body: Any, r: httpx.Response,
                       max_wait: float = 150.0) -> dict:
        """Intelligence briefs answer 202 + Retry-After while generating (free); retry the same URL until done."""
        t0 = time.time()
        while time.time() - t0 < max_wait:
            try:
                wait = float(r.headers.get("retry-after") or 10)
            except ValueError:
                wait = 10.0
            time.sleep(min(30.0, max(2.0, wait)))
            r = self._http_call(endpoint, method, path, params, body)
            self._raise_for(endpoint, r)
            data = r.json()
            if r.status_code != 202 and data.get("status") != "pending":
                return data
        raise SumbleError(f"{endpoint}: still pending after {max_wait:.0f}s (not cached; retry later)")

    # ---- organizations ----
    def organizations(self, organizations: list[dict[str, Any]] | None = None, *, filter_query: str | None = None,
                      attributes: list[str] | None = None, entities: list[dict[str, Any]] | None = None, limit: int = 10,
                      category_sizes: dict[str, int] | None = None) -> list[OrgRow]:
        """POST /organizations, match mode (`organizations`) or search mode (`filter_query`)."""
        # id/slug/name/url/sumble_url are free but only come back when asked for
        attributes = list(dict.fromkeys(["id", "slug", "name", "url", "sumble_url", *(attributes or [])]))
        entities = entities or []
        body: dict[str, Any] = {"select": {"attributes": attributes, "entities": entities}}
        if organizations:
            body["organizations"] = organizations
            n = len(organizations)
        else:
            body["filter"] = {"query": filter_query or ""}
            body["limit"] = limit
            n = limit
        data = self._call("organizations", "POST", "/organizations", body=body, est=org_cost(attributes, entities, n, category_sizes))
        rows = []
        for row in data.get("organizations") or []:
            attrs = row.get("attributes") or {}
            if not attrs.get("id"):
                continue
            rows.append(OrgRow(**attrs, entities=[EntityMetric(**e) for e in row.get("entities") or []]))
        return rows

    def match_organization(self, domain: str | None = None, name: str | None = None, *, attributes: list[str] | None = None,
                           entities: list[dict[str, Any]] | None = None, org_id: int | None = None,
                           category_sizes: dict[str, int] | None = None) -> OrgRow | None:
        inp: dict[str, Any] = {"id": org_id} if org_id else {k: v for k, v in (("url", domain), ("name", name)) if v}
        rows = self.organizations([inp], attributes=attributes, entities=entities, category_sizes=category_sizes)
        return rows[0] if rows else None

    def tech_stack(self, org_id: int, est: float = 120.0) -> TechStack:
        """GET /organizations/{id}/techs: confirmed-used stack by business function and category (1 cr per primary tech)."""
        data = self._call("techs", "GET", f"/organizations/{org_id}/techs", est=est)
        return TechStack(**{k: data.get(k) for k in ("organization_id", "organization_slug")},
                         business_functions=data.get("business_functions") or [])

    def org_signals(self, org_id: int, technology_slugs: list[str] | None = None, est: float = 40.0) -> list[SumbleSignal]:
        params = {"technology_slugs": technology_slugs} if technology_slugs else None
        data = self._call("org_signals", "GET", f"/organizations/{org_id}/signals", params=params, est=est, ttl_days=7)
        return [SumbleSignal(**s) for s in data.get("signals") or []]

    def intelligence_brief(self, org_id: int) -> Brief | None:
        """50 credits when completed. Off by default in research (ARA_SUMBLE_BRIEF=1 turns it on)."""
        data = self._call("intelligence_brief", "GET", f"/organizations/{org_id}/intelligence-brief", est=50, ttl_days=14)
        return Brief(**data) if data.get("body") else None

    # ---- intelligence ----
    def search_signals(self, filter: dict[str, Any] | None = None, limit: int = 25) -> list[SumbleSignal]:
        data = self._call("signals", "POST", "/signals", body={"filter": filter or {}, "limit": limit}, est=limit, ttl_days=7)
        return [SumbleSignal(**s) for s in data.get("signals") or []]

    def priority_signals(self, filter: dict[str, Any] | None = None, limit: int = 20) -> list[dict[str, Any]]:
        data = self._call("priority_signals", "POST", "/signals/priority", body={"filter": filter or {}, "limit": limit}, est=limit, ttl_days=7)
        return list(data.get("priority_signals") or [])

    def signal_configs(self) -> dict[str, Any]:
        """Free. `message` explains when the plan has no signal configs (signals need a paid plan)."""
        return self._call("signal_configs", "POST", "/signals/configs", body={}, ttl_days=7)

    # ---- jobs / teams / people ----
    def jobs(self, *, organization_ids: list[int] | None = None, query: str | None = None, attributes: list[str] | None = None,
             limit: int = 10, offset: int = 0, related_people: dict[str, Any] | None = None) -> list[Job]:
        attributes = attributes or ["title"]
        filt: dict[str, Any] = {}
        if organization_ids:
            filt["organization_ids"] = organization_ids
        if query:
            filt["query"] = {"query": query}
        select: dict[str, Any] = {"attributes": attributes}
        if related_people:
            select["related_people"] = related_people
        body = {"filter": filt, "select": select, "limit": limit, "offset": offset}
        est = jobs_cost(attributes, limit, int((related_people or {}).get("limit", 0)))
        data = self._call("jobs", "POST", "/jobs", body=body, est=est)
        return [_job(row) for row in data.get("jobs") or []]

    def jobs_by_id(self, job_ids: list[int], attributes: list[str]) -> list[Job]:
        body = {"jobs": [{"job_id": j} for j in job_ids], "select": {"attributes": attributes}}
        data = self._call("jobs", "POST", "/jobs", body=body, est=jobs_cost(attributes, len(job_ids)))
        return [_job(row) for row in data.get("jobs") or [] if row.get("job_id")]

    def teams(self, organization_ids: list[int], *, query: str | None = None, since: str | None = None,
              attributes: list[str] | None = None, limit: int = 10, order_by: str = "jobs_count",
              related_people: dict[str, Any] | None = None, job_posts: dict[str, Any] | None = None) -> list[Team]:
        attributes = attributes or []
        filt: dict[str, Any] = {"organization_ids": organization_ids}
        if query:
            filt["query"] = {"query": query}
        if since:
            filt["since"] = since
        select: dict[str, Any] = {"attributes": attributes}
        if related_people:
            select["related_people"] = related_people
        if job_posts:
            select["job_posts"] = job_posts
        body = {"filter": filt, "select": select, "limit": limit, "order_by_column": order_by}
        est = teams_cost(attributes, limit, int((related_people or {}).get("max_per_team", 0)), int((job_posts or {}).get("max_per_team", 0)))
        data = self._call("teams", "POST", "/teams", body=body, est=est)
        out = []
        for row in data.get("teams") or []:
            a = row.get("attributes") or {}
            out.append(Team(team_id=row.get("team_id"), name=row.get("name"), sumble_url=row.get("sumble_url"),
                            **{k: v for k, v in a.items() if v is not None},
                            related_people=row.get("related_people"), job_posts=row.get("job_posts")))
        return out

    def people(self, organization_ids: list[int], *, query: str | None = None, attributes: list[str] | None = None,
               limit: int = 10, order_by: str | None = None) -> list[Person]:
        attributes = attributes or ["name"]
        body: dict[str, Any] = {"filter": {"organization_ids": organization_ids}, "select": {"attributes": attributes}, "limit": limit}
        if query:
            body["filter"]["query"] = {"query": query}
        if order_by:
            body["order_by_column"] = order_by
        data = self._call("people", "POST", "/people", body=body, est=people_cost(attributes, limit), poll=True)
        return [_person(row) for row in data.get("people") or [] if row.get("person_id")]

    def people_by_id(self, person_ids: list[int], attributes: list[str]) -> list[Person]:
        body = {"people": [{"person_id": i} for i in person_ids[:200]], "select": {"attributes": attributes}}
        data = self._call("people", "POST", "/people", body=body, est=people_cost(attributes, len(person_ids)), poll=True)
        return [_person(row) for row in data.get("people") or [] if row.get("person_id")]

    def people_by_linkedin(self, linkedin_urls: list[str], attributes: list[str]) -> list[Person]:
        body = {"people": [{"linkedin_url": u} for u in linkedin_urls[:200]], "select": {"attributes": attributes}}
        data = self._call("people", "POST", "/people", body=body, est=people_cost(attributes, len(linkedin_urls)), poll=True)
        return [_person(row) for row in data.get("people") or [] if row.get("person_id")]

    # ---- lookups ----
    def technologies_find(self, query: str) -> list[dict[str, Any]]:
        return list(self._call("technologies_find", "POST", "/technologies/find", body={"query": query}, est=1, ttl_days=90).get("technologies") or [])

    def technologies_lookup(self, names: list[str]) -> list[dict[str, Any]]:
        data = self._call("technologies_lookup", "POST", "/technologies/lookup", body={"technologies": names}, est=1 + len(names) // 100, ttl_days=90)
        return list(data.get("results") or data.get("technologies") or [])

    def categories_lookup(self, categories: list[str]) -> list[dict[str, Any]]:
        data = self._call("categories_lookup", "POST", "/technologies/categories/lookup", body={"technology_categories": categories},
                          est=1 + len(categories) // 100, ttl_days=90)
        return list(data.get("results") or data.get("technology_categories") or [])

    def projects_lookup(self, projects: list[str]) -> list[dict[str, Any]]:
        data = self._call("projects_lookup", "POST", "/projects/lookup", body={"projects": projects}, est=1, ttl_days=90)
        return list(data.get("results") or [])

    def title_lookup(self, titles: list[str]) -> list[dict[str, Any]]:
        data = self._call("title_lookup", "POST", "/jobs/title-lookup", body={"titles": titles}, est=1 + len(titles) // 100, ttl_days=90)
        return list(data.get("results") or [])

    def locations_find(self, query: str) -> list[dict[str, Any]]:
        data = self._call("locations_find", "POST", "/locations/find", body={"query": query}, est=0, ttl_days=90)
        return list(data.get("locations") or [])

    # ---- lists (read; create/add are free but nothing in research writes to them) ----
    def organization_lists(self) -> list[dict[str, Any]]:
        return list(self._call("organization_lists", "GET", "/organization-lists", est=20, ttl_days=1).get("organization_lists") or [])

    def organization_list(self, list_id: int) -> dict[str, Any]:
        return self._call("organization_list", "GET", f"/organization-lists/{list_id}", est=200, ttl_days=1)

    def contact_lists(self) -> list[dict[str, Any]]:
        return list(self._call("contact_lists", "GET", "/contact-lists", est=20, ttl_days=1).get("contact_lists") or [])

    def contact_list(self, list_id: int) -> dict[str, Any]:
        return self._call("contact_list", "GET", f"/contact-lists/{list_id}", est=200, ttl_days=1)

    def create_organization_list(self, name: str) -> dict[str, Any]:
        r = self._http.post("/organization-lists", json={"name": name})
        self._raise_for("organization_lists_create", r)
        return r.json()

    def add_organizations_to_list(self, list_id: int, organizations: list[dict[str, Any]]) -> dict[str, Any]:
        r = self._http.post(f"/organization-lists/{list_id}/organizations", json={"organizations": organizations})
        self._raise_for("organization_lists_add", r)
        return r.json()

    def documentation_search(self, query: str) -> dict[str, Any]:
        return self._call("documentation_search", "GET", "/documentation/search", params={"query": query}, est=0, ttl_days=30)


def _job(row: dict[str, Any]) -> Job:
    a = row.get("attributes") or {}
    return Job(job_id=row.get("job_id"), sumble_url=row.get("sumble_url"),
               **{k: v for k, v in a.items() if v is not None and k != "organization"},
               organization=a.get("organization"), related_people=row.get("related_people"))


def _person(row: dict[str, Any]) -> Person:
    a = row.get("attributes") or {}
    return Person(person_id=row.get("person_id"), sumble_url=row.get("sumble_url"), **{k: v for k, v in a.items() if v is not None})


_client: Sumble | None = None


def get_sumble() -> Sumble:
    global _client
    if _client is None:
        _client = Sumble()
    return _client
