"""Offline tests for the Sumble adapter and research step (ara/adapters/sumble.py, ara/researchers/sumble.py): mocked
HTTP only, a temporary response cache, no credits. Covers degradation (no key, plan-gated, budget), the credit ledger,
cache replay, the async people poll, the Devin grouping and highlights, facts, signal candidates, people dedupe, the
plan hooks (target evidence, why-now fill) and the Markdown section."""
from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from ara.adapters.cache import ResponseCache
from ara.adapters.sumble import (
    Sumble,
    SumbleBudgetExceeded,
    SumbleUnavailable,
    jobs_cost,
    org_cost,
    people_cost,
)
from ara.researchers import sumble as rs
from ara.schemas import Account, Contact

JOB_DESC = ("We are modernizing a mainframe core (COBOL, DB2, CICS) that runs payments. You will use GitHub Copilot and "
            "Claude Code daily. Our Platform Engineering group owns the CI pipelines.")

TECHS = {
    "credits_used": 9, "credits_remaining": 400, "organization_id": 7, "organization_slug": "acme",
    "business_functions": [
        {"business_function": "Engineering & R&D", "categories": [
            {"category_slug": "ci-cd", "category_name": "CI/CD", "category_name_full": "CI/CD",
             "technologies": [{"name": "GitHub", "slug": "github", "job_post_used_count": 120}],
             "evidence": [{"name": "GitHub", "job_post_used_count": 120}, {"name": "Jenkins", "job_post_used_count": 40},
                          {"name": "Bitbucket", "job_post_used_count": 3}]},
            {"category_slug": "programming-languages-and-frameworks", "category_name": "Languages", "category_name_full": "Programming Languages",
             "technologies": [{"name": "Java", "slug": "java", "job_post_used_count": 300}],
             "evidence": [{"name": "Java", "job_post_used_count": 300}, {"name": "COBOL", "job_post_used_count": 12}]},
        ]},
        {"business_function": "Sales", "categories": [
            {"category_slug": "crm", "category_name": "CRM", "category_name_full": "CRM",
             "technologies": [{"name": "Salesforce", "slug": "salesforce", "job_post_used_count": 50}],
             "evidence": [{"name": "Salesforce", "job_post_used_count": 50}]}]},
    ],
}


def org_row(attrs: dict[str, Any], entities: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"credits_used": 1, "credits_remaining": 499, "organizations": [{"attributes": attrs, "entities": entities or []}], "total": 1}


class FakeSumble:
    """Routes requests by path and records them. `status` overrides the HTTP status for a path."""

    def __init__(self, status: dict[str, int] | None = None):
        self.calls: list[tuple[str, str, Any]] = []
        self.status = status or {}
        self.people_polls = 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path.replace("/v9", "")
        body = json.loads(req.content) if req.content else None
        self.calls.append((req.method, path, body))
        if path in self.status:
            return httpx.Response(self.status[path], json={"detail": "No company research found for your domain."})
        if path == "/organizations":
            ents = body["select"].get("entities") or []
            if ents:
                return httpx.Response(200, json=org_row(
                    {"id": 7, "name": "Acme", "slug": "acme", "sumble_url": "https://sumble.com/l/org/x", "employee_count": 5000,
                     "jobs_count_rollup": 900, "teams_count_rollup": 80},
                    [{"type": "technology", "term": "github-copilot", "job_post_count": 30, "job_post_count_url": "https://sumble.com/j"},
                     {"type": "technology", "term": "windsurf", "job_post_count": 2},
                     {"type": "technology", "term": "perforce", "job_post_count": 4},
                     {"type": "technology", "term": "cursor", "job_post_count": 0}]))
            return httpx.Response(200, json=org_row({"id": 7, "name": "Acme", "slug": "acme", "sumble_url": "https://sumble.com/l/org/x"}))
        if path == "/organizations/7/techs":
            return httpx.Response(200, json=TECHS)
        if path == "/organizations/7/signals":
            return httpx.Response(200, json={"credits_used": 0, "credits_remaining": 380, "signals": []})
        if path == "/jobs":
            if "jobs" in body:  # titles by id
                return httpx.Response(200, json={"credits_used": 1, "credits_remaining": 390,
                                                 "jobs": [{"job_id": 11, "attributes": {"title": "Software Engineer III"}}]})
            return httpx.Response(200, json={"credits_used": 5, "credits_remaining": 395, "total": 1, "jobs": [
                {"job_id": 11, "sumble_url": "https://sumble.com/l/job/11", "attributes": {
                    "description": JOB_DESC, "posted_date": "2026-10-01T00:00:00",
                    "technologies": [{"name": "COBOL", "slug": "cobol", "used": True}, {"name": "GitHub Copilot", "slug": "github-copilot", "used": True},
                                     {"name": "Java", "slug": "java", "used": True}],
                    "teams": [{"team_id": 3, "name": "Platform Engineering"}]}}]})
        if path == "/teams":
            return httpx.Response(200, json={"credits_used": 3, "credits_remaining": 387, "teams": [
                {"team_id": 3, "name": "Platform Engineering", "sumble_url": "https://sumble.com/l/team/3",
                 "attributes": {"jobs_count": 25, "technology_list": [{"name": "Kubernetes", "jobs_count": 9}, {"name": "Go", "jobs_count": 12}]}}]})
        if path == "/people":
            if body.get("request_id"):
                self.people_polls += 1
                if body["request_id"] == "names":
                    return httpx.Response(200, json={"status": "succeeded", "credits_used": 1, "credits_remaining": 380,
                                                     "people": [{"person_id": 101, "attributes": {"name": "Pat Lee"}}]})
                return httpx.Response(200, json={"status": "succeeded", "credits_used": 6, "credits_remaining": 381, "people": [
                    {"person_id": 101, "sumble_url": "https://sumble.com/p/101",
                     "attributes": {"job_title": "VP Platform Engineering", "linkedin_url": "https://www.linkedin.com/in/patlee"}},
                    {"person_id": 102, "attributes": {"job_title": "Software Engineer", "linkedin_url": "https://www.linkedin.com/in/x"}}]})
            rid = "names" if "people" in body else "search"
            return httpx.Response(200, json={"request_id": rid, "status": "pending", "credits_used": 0, "credits_remaining": 387})
        return httpx.Response(404, json={"detail": "not found"})


@pytest.fixture()
def client(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr("ara.adapters.sumble.time.sleep", lambda s: None)

    def make(fake: FakeSumble | None = None, key: str | None = "test-key", budget: float = 140) -> tuple[Sumble, FakeSumble]:
        fake = fake or FakeSumble()
        s = Sumble(api_key=key, budget=budget, min_balance=25, transport=httpx.MockTransport(fake))
        s.cache = ResponseCache(root=tmp_path / "cache", ttl_days=30)
        return s, fake
    return make


def test_cost_estimates_follow_the_docs() -> None:
    assert org_cost(["id", "name", "employee_count", "industry"], [{"term": "x", "metrics": ["job_post_count", "people_count"]}]) == 1 + 2 + 2
    assert jobs_cost(["title", "description", "teams"], limit=5) == 5 * 3
    assert people_cost(["name", "linkedin_url", "job_title"], limit=10) == 10 * 3


def test_missing_key_degrades(client: Any) -> None:
    s, fake = client(key="")
    assert s.available is False
    prof = rs.build_profile(Account(domain="acme.com", name="Acme"), s)
    assert prof.org_id is None and "all" in prof.skipped and not fake.calls
    with pytest.raises(SumbleUnavailable):
        s.tech_stack(7)


def test_plan_gated_endpoint_is_remembered(client: Any) -> None:
    s, fake = client(FakeSumble(status={"/organizations/7/intelligence-brief": 403}))
    with pytest.raises(SumbleUnavailable):
        s.intelligence_brief(7)
    assert "intelligence_brief" in s.ledger.gated
    n = len(fake.calls)
    with pytest.raises(SumbleUnavailable):  # not retried
        s.intelligence_brief(7)
    assert len(fake.calls) == n


def test_budget_refuses_before_calling(client: Any) -> None:
    s, fake = client(budget=10)
    with pytest.raises(SumbleBudgetExceeded):
        s.jobs(organization_ids=[7], attributes=["description", "teams"], limit=10)
    assert not fake.calls


def test_ledger_and_cache_replay(client: Any) -> None:
    s, fake = client()
    t = s.tech_stack(7)
    assert [f.business_function for f in t.business_functions] == ["Engineering & R&D", "Sales"]
    assert s.ledger.credits_used == 9 and s.ledger.credits_remaining == 400
    assert s.ledger.per_call[-1]["endpoint"] == "techs"
    s.tech_stack(7)  # replay: no HTTP, no credits
    assert len(fake.calls) == 1 and s.ledger.credits_used == 9 and s.ledger.cache_hits == 1


def test_people_endpoint_polls_until_done(client: Any) -> None:
    s, fake = client()
    people = s.people([7], attributes=["linkedin_url", "job_title"], limit=2)
    assert fake.people_polls == 1 and [p.job_title for p in people] == ["VP Platform Engineering", "Software Engineer"]
    assert s.ledger.credits_used == 6


def test_build_profile_groups_through_the_devin_lens(client: Any) -> None:
    s, _fake = client()
    prof = rs.build_profile(Account(domain="acme.com", name="Acme"), s)
    groups = {g.key: g for g in prof.stack}
    scm = {i.name: i for i in groups["scm"].items}
    assert scm["GitHub"].integrates is True and scm["GitHub"].jobs == 120
    assert scm["Perforce"].integrates is False  # from the tool-count entity metrics
    assert [i.name for i in groups["ai_coding"].items] == ["GitHub Copilot", "Windsurf"]  # zero counts dropped
    assert "COBOL" in [i.name for i in groups["legacy"].items]
    assert "Jenkins" in [i.name for i in groups["ci_cd"].items]
    assert "Salesforce" not in json.dumps([g.model_dump() for g in prof.stack])
    assert prof.other_functions == {"Sales": ["Salesforce"]}
    assert prof.jobs[0].title == "Software Engineer III" and set(prof.jobs[0].matched) == {"COBOL", "GitHub Copilot"}
    assert prof.teams[0].technologies[0] == "Go"
    assert [p.name for p in prof.people] == ["Pat Lee"]  # only leaders, named by id
    assert prof.credits_used == sum(prof.credits_by_step.values()) > 0
    assert "brief" in prof.skipped and "org_signals" in prof.skipped
    text = " ".join(prof.highlights)
    assert "GitHub (120 job posts)" in text and "plan a mirror" in text and "Windsurf" in text and "COBOL" in text


def test_facts_and_views(client: Any) -> None:
    s, _ = client()
    prof = rs.build_profile(Account(domain="acme.com", name="Acme"), s)
    facts = {f.field: f for f in rs.profile_facts(prof)}
    assert {"company.tech_stack", "company.stack.scm", "company.teams.engineering", "company.hiring.devin_relevant_jobs"} <= set(facts)
    f = facts["company.stack.scm"]
    assert f.evidence[0].tier == 2 and f.evidence[0].source.startswith("sumble.") and 0.7 < f.confidence <= 0.8
    md = rs.tech_stack_md(rs.stack_view(prof))
    assert md.startswith("## Tech stack (Sumble)") and "**GitHub** (120)" in md and "Platform Engineering" in md
    plan_block = rs.plan_stack(prof)
    assert plan_block and {g["key"] for g in plan_block["groups"]} <= {"scm", "ci_cd", "ai_coding", "legacy", "languages", "cloud"}


def test_job_candidates_quote_verbatim(client: Any) -> None:
    from ara.researchers.signals import load_taxonomy
    s, _ = client()
    prof = rs.build_profile(Account(domain="acme.com", name="Acme"), s)
    cands = rs.job_candidates(Account(domain="acme.com"), load_taxonomy(), prof)
    classes = {c.cls for c in cands}
    assert {"modernization_program", "ai_tooling_in_jobs"} <= classes
    assert all(c.verify() for c in cands) and all(c.source == "sumble.jobs" and c.tier == 1 for c in cands)


def test_people_dedupe_and_target_evidence(client: Any) -> None:
    s, _ = client()
    prof = rs.build_profile(Account(domain="acme.com", name="Acme"), s)
    on_map = Contact(id="c1", account_domain="acme.com", name="Pat Lee", linkedin_url="https://linkedin.com/in/PatLee/")
    renamed = Contact(id="c2", account_domain="acme.com", name="Pat Lee", linkedin_url="https://linkedin.com/in/pat-lee-99")
    assert rs.match_contacts(prof, [on_map])[0].contact_id == "c1"
    assert rs.match_contacts(prof, [renamed])[0].contact_id == "c2"  # vanity URL changed: exact name fallback
    assert rs.target_evidence(prof, [on_map]) and rs.target_evidence(None, [on_map]) == {}


def test_plan_hooks() -> None:
    import ara.breakin.plan as bp
    a = Contact(id="a", account_domain="x.com", name="A B", buying_role="champion", rank_score=1.0)
    b = Contact(id="b", account_domain="x.com", name="C D", buying_role="champion", rank_score=0.95)
    routes = {"a": {"strength": "none"}, "b": {"strength": "none"}}
    assert bp.select_targets([a, b], routes, set(), n=1)[0].id == "a"
    assert bp.select_targets([a, b], routes, set(), n=1, evidence={"b": "x"})[0].id == "b"  # bonus breaks a near tie
    routes["a"] = {"strength": "strong"}
    assert bp.select_targets([a, b], routes, set(), n=1, evidence={"b": "x"})[0].id == "a"  # never beats route strength
    prof = rs.SumbleProfile(domain="x.com", jobs=[rs.JobRow(title="SWE", url="https://s/j1", posted="2026-10-01", matched=["COBOL"]),
                                                  rs.JobRow(title="Old", url="https://s/j0", posted="2026-01-01", matched=["Cursor"])])
    filled = bp.stack_why_now(prof, [{"text": "signal", "url": "https://x", "date": None}], k=2)
    assert filled == [{"text": "Job post 'SWE' names COBOL (Sumble)", "url": "https://s/j1", "date": "2026-10-01"}]
    assert bp.stack_why_now(prof, [{}, {}, {}], k=3) == []


def test_insert_md_sections_is_idempotent() -> None:
    from ara.sumble_export import insert_md_sections, merge_by_id
    md = "# X\n\n## Company facts\n\nrows\n\n## Signals\n\n### old\n\n## Warm paths\n"
    once = insert_md_sections(md, "## Tech stack (Sumble)\n\n- a\n", "### new\n")
    twice = insert_md_sections(once, "## Tech stack (Sumble)\n\n- a\n", "")
    assert once.index("## Tech stack") < once.index("## Signals") < once.index("### new") < once.index("### old")
    assert twice.count("## Tech stack (Sumble)") == 1
    assert merge_by_id([{"id": 1, "v": 0}, {"id": 2}], [{"id": 1, "v": 1}]) == [{"id": 2}, {"id": 1, "v": 1}]
