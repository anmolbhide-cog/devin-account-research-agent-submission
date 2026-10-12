"""Shared fakes for the screener and tracker tests: a Crustdata stand-in with per-row credits like the real API."""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

TODAY = date.today()


def d(days_ago: int) -> str:
    return (TODAY - timedelta(days=days_ago)).isoformat()


def month(days_ago: int) -> str:
    x = TODAY - timedelta(days=days_ago)
    return x.replace(day=1).isoformat() + "T00:00:00"


class Ledger:
    def __init__(self) -> None:
        self.crustdata_credits = 0.0
        self.cache_hits = 0
        self.calls = 0


def profile(pid: int, name: str, title: str, company_id: int, start: str, seniority: str = "Director",
            headline: str = "", department: str = "Engineering & Technology") -> dict[str, Any]:
    return {"crustdata_person_id": pid,
            "basic_profile": {"name": name, "current_title": title, "headline": headline or f"{title} at Co",
                              "normalized_title": {"department": department}},
            "social_handles": {"professional_network_identifier": {"profile_url": f"https://www.linkedin.com/in/p{pid}"}},
            "experience": {"employment_details": {"current": [
                {"crustdata_company_id": company_id, "title": title, "start_date": start, "seniority_level": seniority}]}}}


def _walk(f: dict[str, Any]) -> list[dict[str, Any]]:
    if "conditions" in f:
        return [c for x in f["conditions"] for c in _walk(x)]
    return [f]


class FakeCrustdata:
    """people: list of profiles (with department + headline used for routing); posts: company name -> list of posts;
    growth: company id -> {total, 1m, 3m, 6m, 12m}; series: company id -> weekly timeseries; jobs: company id -> listings."""

    def __init__(self, people: list[dict] | None = None, posts: dict[str, list[dict]] | None = None,
                 growth: dict[int, dict] | None = None, series: dict[int, list[dict]] | None = None,
                 jobs: dict[int, list[dict]] | None = None, identify: dict[str, dict] | None = None):
        self.people = people or []
        self.posts = posts or {}
        self.growth = growth or {}
        self.series = series or {}
        self.jobs = jobs or {}
        self.identify = identify or {}
        self.ledger = Ledger()
        self.calls: list[str] = []

    # ---- people
    def person_search(self, filters: dict, fields: list[str] | None = None, limit: int = 25, sorts: Any = None, cursor: Any = None) -> dict:
        conds = _walk(filters)
        blob = json.dumps(filters)
        ids: set[int] = set()
        start_lo, start_hi = None, None
        kws = [c["value"] for c in conds if c["type"] == "[.]"]
        dept = any(c["field"] == "basic_profile.normalized_title.department" for c in conds)
        for c in conds:
            if c["field"] == "experience.employment_details.current.company_id":
                ids |= set(c["value"]) if isinstance(c["value"], list) else {c["value"]}
            if c["field"].endswith("current.start_date"):
                if c["type"] == "=>":
                    start_lo = c["value"]
                else:
                    start_hi = c["value"]
        self.calls.append("person_search:" + ("leader" if dept else ("kw" if kws else "?")) + (":window" if start_lo else ":present"))
        out = []
        for p in self.people:
            cur = p["experience"]["employment_details"]["current"][0]
            if cur["crustdata_company_id"] not in ids:
                continue
            if start_lo and not (start_lo <= cur["start_date"][:10] <= (start_hi or "9999")):
                continue
            if dept and p["basic_profile"]["normalized_title"]["department"] != "Engineering & Technology":
                continue
            text = (p["basic_profile"]["headline"] + " " + cur["title"]).lower()
            if kws and not any(k.lower() in text for k in kws):
                continue
            out.append(p)
        rows = out[:limit]
        self.ledger.crustdata_credits += 0.03 * len(rows)
        _ = blob
        return {"profiles": rows, "total_count": len(out), "next_cursor": None}

    # ---- posts
    def social_post_search(self, filters: dict, fields: list[str] | None = None, limit: int = 10, sorts: Any = None) -> dict:
        conds = _walk(filters)
        name = next(c["value"] for c in conds if c["field"] == "actor.company_name")
        lo = next((c["value"] for c in conds if c["field"] == "date_posted" and c["type"] == "=>"), "0")
        posts = [p for p in self.posts.get(name, []) if p["date_posted"][:10] >= lo]
        self.calls.append(f"posts:{name}:{limit}")
        rows = posts[:limit]
        self.ledger.crustdata_credits += 0.5 * len(rows)
        return {"posts": rows, "total_count": len(posts)}

    # ---- companies
    def company_search(self, filters: dict, fields: list[str] | None = None, limit: int = 25, sorts: Any = None) -> dict:
        ids = filters["value"]
        rows = []
        for i in ids:
            g = self.growth.get(i)
            if not g:
                continue
            rows.append({"crustdata_company_id": i, "basic_info": {"name": f"Co{i}", "professional_network_url": f"https://www.linkedin.com/company/c{i}"},
                         "headcount": {"total": g["total"], "growth_percent": {k: g.get(k) for k in ("1m", "3m", "6m", "12m")}},
                         "metadata": {"growth_calculation_date": d(2) + "T00:00:00+00:00"}})
        self.calls.append("company_search")
        self.ledger.crustdata_credits += 0.03 * len(rows)
        return {"companies": rows}

    def company_enrich(self, company_id: int, fields: list[str] | None = None) -> dict:
        self.calls.append("company_enrich")
        self.ledger.crustdata_credits += 2
        return {"headcount": {"timeseries": self.series.get(company_id, [])}}

    def identify_by(self, kind: str, values: list[Any]) -> list[dict]:
        self.calls.append("identify")
        out = []
        for v in values:
            row = self.identify.get(str(v))
            out.append({"matched_on": v, "matches": [{"confidence_score": 1.0, "company_data": row}] if row else []})
        return out

    def job_search(self, filters: dict, fields: list[str] | None = None, limit: int = 25, sorts: Any = None) -> dict:
        conds = _walk(filters)
        cid = next(c["value"] for c in conds if c["field"] == "company.basic_info.company_id")
        kws = [c["value"] for c in conds if c["type"] == "[.]"]
        rows = [j for j in self.jobs.get(cid, []) if any(k.lower() in j["content"]["description"].lower() for k in kws)][:limit]
        self.calls.append("job_search")
        self.ledger.crustdata_credits += 0.03 * len(rows)
        return {"job_listings": rows}


def post(pid: int, name: str, title: str, text: str, days_ago: int, actor_type: str = "person") -> dict[str, Any]:
    return {"share_url": f"https://www.linkedin.com/posts/p{pid}-activity-{days_ago}", "date_posted": d(days_ago) + "T10:00:00Z",
            "text": text, "actor": {"actor_type": actor_type, "name": name, "title": title, "headline": title,
                                     "professional_network_url": f"https://www.linkedin.com/in/p{pid}"}}


def weekly(weeks: int, start_count: int, end_count: int, last_days_ago: int = 3) -> list[dict[str, Any]]:
    out = []
    for k in range(weeks + 1):
        days_ago = last_days_ago + (weeks - k) * 7
        out.append({"date": d(days_ago), "employee_count": round(start_count + (end_count - start_count) * k / weeks)})
    return out
