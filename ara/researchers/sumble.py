"""Sumble research step: what the account runs (tech stack), which engineering teams are hiring for what, the
Devin-relevant job posts behind it, and engineering people Sumble maps to the account.

Sources and cost per account (measured on ford.com, see context/SUMBLE.md):
  resolve       POST /organizations  match by domain, free attributes only                        1 credit
  tech stack    GET  /organizations/{id}/techs  confirmed-used stack, every function             ~80 credits
  tool counts   POST /organizations  firmographics + coding-agent / SCM / legacy job counts       ~25 credits
  job posts     POST /jobs  recent posts naming Devin-relevant tech, with description             5 per job
  teams         POST /teams  engineering teams ranked by job count, with their technologies       3 per team
  people        POST /people  engineering directors and up                                        3 per person
  org signals   GET  /organizations/{id}/signals  (empty on plans without signal configs)         1 per signal
  brief         GET  /organizations/{id}/intelligence-brief  (403 on this key; ARA_SUMBLE_BRIEF=1)  50
Every step stops before the run budget (ARA_SUMBLE_BUDGET) would be crossed; skipped steps are listed in the profile.

What is inferred: the Devin grouping and the "why it matters" notes are a fixed code table (DEVIN_GROUPS / NOTES), not
model output. Counts are Sumble's `job_post_used_count` (job posts confirming active use) or entity metrics.
Facts are tier 2 (structured third party); job-post quotes become tier-1 signal candidates in ara.researchers.signals.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ara.config import settings
from ara.facts import reconcile
from ara.schemas import Account, Contact, Evidence, Fact, now_iso

log = logging.getLogger(__name__)

__all__ = [
    "DEVIN_GROUPS",
    "SumbleProfile",
    "build_profile",
    "job_candidates",
    "load_profile",
    "match_contacts",
    "plan_stack",
    "profile_facts",
    "profile_path",
    "research_sumble",
    "save_profile",
    "stack_view",
    "target_evidence",
    "tech_stack_md",
]

# ---------------------------------------------------------------------------------------------------------------
# what to ask for
# ---------------------------------------------------------------------------------------------------------------
ORG_ATTRS = ["employee_count", "industry", "jobs_count_rollup", "teams_count_rollup", "people_count_rollup"]
# Per-technology job counts the tech-stack endpoint does not rank high enough to show: coding agents, SCM, legacy.
TOOL_TERMS = ["github-copilot", "cursor", "claude-code", "windsurf", "devin", "github-enterprise", "gitlab", "perforce",
              "mainframe", "cobol"]
JOB_TECHS = ["github-copilot", "cursor", "claude-code", "windsurf", "devin", "openai-codex", "amazon-q", "tabnine",
             "cobol", "mainframe", "ibm-z-os", "jcl", "cics", "ibm-assembler", "pl-i",
             "github-enterprise", "gitlab", "bitbucket", "azure-devops", "perforce", "backstage"]
JOB_ATTRS = ["description", "posted_date", "technologies", "teams"]
TEAM_ATTRS = ["jobs_count", "technology_list"]
PEOPLE_ATTRS = ["linkedin_url", "job_title"]
ENG_FUNCTIONS = ["Software Engineer", "Platform Engineer", "DevOps Engineer"]
SIGNAL_TECHS = ["github-copilot", "cursor", "claude-code", "windsurf", "devin", "cobol", "mainframe", "github-enterprise", "gitlab"]


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name) or default)
    except ValueError:
        return default


N_JOBS = _int_env("ARA_SUMBLE_JOBS", 4)
N_TEAMS = _int_env("ARA_SUMBLE_TEAMS", 5)
N_PEOPLE = _int_env("ARA_SUMBLE_PEOPLE", 5)

# ---------------------------------------------------------------------------------------------------------------
# the Devin lens: group -> (label, Sumble category slugs, extra tech names, why it matters to a Devin seller)
# ---------------------------------------------------------------------------------------------------------------
DEVIN_GROUPS: list[dict[str, Any]] = [
    {"key": "scm", "label": "Source control", "categories": ["code-hosting", "version-control-systems"],
     "names": ["GitHub", "GitHub Enterprise", "GitLab", "Bitbucket", "Azure DevOps", "Perforce", "Gerrit", "SVN", "Microsoft TFS",
               "Apache Subversion", "Mercurial", "Clear Case"],
     "note": "Devin opens PRs natively in GitHub, GitLab, Bitbucket and Azure DevOps; Perforce, SVN and TFS need a mirror."},
    {"key": "ci_cd", "label": "CI/CD", "categories": ["ci-cd"],
     "names": ["Jenkins", "GitHub Actions", "GitLab CI/CD", "CircleCI", "TeamCity", "Atlassian Bamboo", "CloudBuild", "Concourse",
               "Travis CI", "Harness", "Argo"],
     "note": "Devin runs the existing pipeline on every PR it opens; no new CI to adopt."},
    {"key": "ai_coding", "label": "AI coding tools", "categories": ["coding-agents", "vibe-coding"],
     "names": ["GitHub Copilot", "cursor", "Cursor", "Claude Code", "Windsurf", "OpenAI Codex", "Amazon Q", "DEVIN", "Devin", "Jules",
               "Cline", "KIRO", "Tabnine", "Gemini CLI", "Aider", "Factory.ai", "Roo Code"],
     "note": "Already paying for AI coding: position Devin as the agent that finishes tickets end to end, alongside or instead of IDE assistants."},
    {"key": "legacy", "label": "Legacy and mainframe", "categories": [],
     "names": ["COBOL", "Mainframe", "IBM z/OS", "JCL", "CICS", "IBM Assembler", "PL/I", "RPG", "IBM DB2", "Teradata", "SAS", "VB.NET",
               "Delphi", "PowerBuilder", "Fortran", "AngularJS", "Microsoft TFS", "Informatica"],
     "note": "Migration work (COBOL, mainframe, SAS, old frameworks) is Devin's strongest proof point: parallel sessions, human review per PR."},
    {"key": "languages", "label": "Languages and frameworks", "categories": ["programming-languages-and-frameworks", "javascript",
                                                                             "mobile-development-technologies"],
     "names": [], "note": "The codebases Devin would work in."},
    {"key": "cloud", "label": "Cloud and infrastructure", "categories": ["cloud-vendor", "cloud-and-container-orchestration-platforms",
                                                                         "infrastructure-as-code-tools", "serverless-compute"],
     "names": ["Kubernetes", "Terraform", "OpenShift"], "note": "Infrastructure-as-code and cloud migrations are repo work Devin can take."},
    {"key": "observability", "label": "Observability", "categories": ["logging-observability-monitoring", "observability-platform",
                                                                      "performance-monitoring-tracing", "incidence-response-tool"],
     "names": ["PagerDuty", "Sentry", "Datadog", "Splunk", "Dynatrace"], "note": "Alert-to-PR triage: Devin can pick up incidents from these tools."},
    {"key": "quality", "label": "Code quality and security", "categories": ["sast", "security-and-vulnerability-management",
                                                                           "test-automation-tools"],
     "names": ["SonarQube", "Checkmarx", "Veracode", "Snyk", "Fortify", "Selenium", "Playwright"],
     "note": "Scanner findings and test gaps are a ready backlog for Devin (remediation PRs, test generation)."},
    {"key": "ai_platform", "label": "AI and ML platforms", "categories": ["gen-ai", "frontier-ai-models", "large-language-models-and-ai-tools",
                                                                          "machine-learning-frameworks", "mlops", "ai-frameworks-for-language-models"],
     "names": ["GCP Vertex AI", "AWS Bedrock", "Azure OpenAI", "LangChain", "HuggingFace", "Anthropic Claude", "OpenAI ChatGPT"],
     "note": "An internal LLM platform means AI governance exists; bring the security and deployment story early."},
    {"key": "data", "label": "Data platform", "categories": ["cloud-data-warehouse", "etl", "big-data-processing-and-analytics",
                                                             "data-pipeline-orchestration", "stream-processing"],
     "names": [], "note": "Warehouse and ETL migrations (SQL translation) are parallelizable Devin work."},
]
DEVIN_SCM = {"github", "github enterprise", "gitlab", "bitbucket", "azure devops"}
ENGINEERING_FUNCTIONS = {"Engineering & R&D", "Data & Analytics", "AI & ML", "IT Security"}
GROUP_BY_KEY = {g["key"]: g for g in DEVIN_GROUPS}


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


_NAME_GROUP = {_norm(n): g["key"] for g in DEVIN_GROUPS for n in g["names"]}
_CAT_GROUP = {c: g["key"] for g in DEVIN_GROUPS for c in g["categories"]}


def group_for(name: str, category_slug: str | None = None) -> str | None:
    """Devin group for a technology: an explicit name wins over its Sumble category."""
    return _NAME_GROUP.get(_norm(name)) or (_CAT_GROUP.get(category_slug or "") if category_slug else None)


# ---------------------------------------------------------------------------------------------------------------
# profile model
# ---------------------------------------------------------------------------------------------------------------
class StackItem(BaseModel):
    name: str
    slug: str | None = None
    jobs: int | None = Field(default=None, description="job posts confirming use (techs) or mentioning it (entity metric)")
    people: int | None = Field(default=None, description="people at the org listing it as a skill (entity metric)")
    category: str | None = None
    url: str | None = None
    devin_relevant: bool = False
    integrates: bool | None = Field(default=None, description="scm only: Devin opens PRs here natively")


class StackGroup(BaseModel):
    key: str
    label: str
    note: str
    items: list[StackItem] = Field(default_factory=list)


class TeamRow(BaseModel):
    name: str
    url: str | None = None
    jobs: int | None = None
    path: list[str] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)


class JobRow(BaseModel):
    title: str | None = None
    url: str | None = None
    posted: str | None = None
    location: str | None = None
    technologies: list[str] = Field(default_factory=list)
    matched: list[str] = Field(default_factory=list, description="Devin-relevant technologies the post names")
    teams: list[str] = Field(default_factory=list)
    description: str | None = None


class PersonRow(BaseModel):
    name: str | None = None
    title: str | None = None
    linkedin_url: str | None = None
    sumble_url: str | None = None
    contact_id: str | None = Field(default=None, description="set when the person is already on the buying map")


class SumbleProfile(BaseModel):
    domain: str
    org_id: int | None = None
    slug: str | None = None
    name: str | None = None
    sumble_url: str | None = None
    employee_count: int | None = None
    industry: str | None = None
    jobs_count: int | None = None
    teams_count: int | None = None
    people_count: int | None = None
    tags: list[str] = Field(default_factory=list)
    stack: list[StackGroup] = Field(default_factory=list)
    other_functions: dict[str, list[str]] = Field(default_factory=dict, description="non-engineering functions: top tools")
    highlights: list[str] = Field(default_factory=list)
    teams: list[TeamRow] = Field(default_factory=list)
    jobs: list[JobRow] = Field(default_factory=list)
    people: list[PersonRow] = Field(default_factory=list)
    signals: list[dict[str, Any]] = Field(default_factory=list)
    brief: dict[str, Any] | None = None
    skipped: dict[str, str] = Field(default_factory=dict, description="step -> why it did not run")
    credits_used: float = 0.0
    credits_by_step: dict[str, float] = Field(default_factory=dict)
    credits_remaining: int | None = None
    retrieved_at: str = Field(default_factory=now_iso)


# ---------------------------------------------------------------------------------------------------------------
# fetching
# ---------------------------------------------------------------------------------------------------------------
_LEADER = re.compile(r"\b(chief|cto|cio|svp|evp|vp|vice president|director|head of|global head|head)\b", re.IGNORECASE)


def _since(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


def _q_in(field: str, values: list[str]) -> str:
    return f"{field} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def build_profile(account: Account, client: Any = None, *, brief: bool | None = None) -> SumbleProfile:
    """Run every Sumble step that fits the budget. Never raises for a missing key, a gated endpoint or the budget."""
    from ara.adapters.sumble import SumbleBudgetExceeded, SumbleError, SumbleUnavailable, get_sumble
    s = client or get_sumble()
    prof = SumbleProfile(domain=account.domain)
    if not s.available:
        prof.skipped["all"] = "SUMBLE_API_KEY not set"
        return prof

    def step(name: str, fn: Any) -> Any:
        before = s.ledger.credits_used
        try:
            return fn()
        except SumbleBudgetExceeded as e:
            prof.skipped[name] = f"budget: {e}"
        except SumbleUnavailable as e:
            prof.skipped[name] = f"unavailable: {e}"
        except SumbleError as e:
            prof.skipped[name] = f"error: {e}"
        except Exception as e:
            log.exception("sumble step %s failed", name)
            prof.skipped[name] = f"error: {type(e).__name__}: {e}"
        finally:
            spent = s.ledger.credits_used - before
            if spent:
                prof.credits_by_step[name] = prof.credits_by_step.get(name, 0) + spent
        return None

    org = step("resolve", lambda: s.match_organization(account.domain, account.name))
    if org is None or not org.id:
        prof.skipped.setdefault("resolve", "no Sumble organization matched the domain")
        return _finish(prof, s)
    prof.org_id, prof.slug, prof.name, prof.sumble_url = org.id, org.slug, org.name, org.sumble_url

    stack = step("tech_stack", lambda: s.tech_stack(org.id))
    tools = step("tool_counts", lambda: s.match_organization(org_id=org.id, attributes=ORG_ATTRS,
                                                            entities=[{"type": "technology", "term": t, "metrics": ["job_post_count"]} for t in TOOL_TERMS]))
    if tools is not None:
        prof.employee_count, prof.industry = tools.employee_count, tools.industry
        prof.jobs_count, prof.teams_count, prof.people_count = tools.jobs_count_rollup, tools.teams_count_rollup, tools.people_count_rollup
        prof.tags = tools.tags or []
    prof.stack, prof.other_functions = _stack_groups(stack, tools, prof.sumble_url)

    jobs = step("jobs", lambda: s.jobs(organization_ids=[org.id], attributes=JOB_ATTRS, limit=N_JOBS,
                                       query=_q_in("technology", JOB_TECHS) + " AND hiring_period EQ '6mo'"))
    if jobs == []:  # nothing in six months (empty results are free): widen to all time
        jobs = step("jobs", lambda: s.jobs(organization_ids=[org.id], attributes=JOB_ATTRS, limit=N_JOBS, query=_q_in("technology", JOB_TECHS)))
    untitled = [j.job_id for j in jobs or [] if j.job_id and not j.title]
    if untitled:  # title is free on the search call but must be asked for; 1 credit per job by id
        titles = step("job_titles", lambda: {x.job_id: x.title for x in s.jobs_by_id(untitled, ["title"])})
        for j in jobs or []:
            j.title = j.title or (titles or {}).get(j.job_id)
    prof.jobs = [_job_row(j) for j in jobs or []]
    teams = step("teams", lambda: s.teams([org.id], query=_q_in("job_function", ENG_FUNCTIONS), since=_since(365),
                                          attributes=TEAM_ATTRS, limit=N_TEAMS))
    prof.teams = [_team_row(t) for t in teams or []]
    people = step("people", lambda: s.people([org.id], attributes=PEOPLE_ATTRS, limit=N_PEOPLE, order_by="job_level",
                                             query=_q_in("job_function", ENG_FUNCTIONS) + " AND job_level_min EQ 'Director'"))
    people = [p for p in people or [] if _LEADER.search(p.job_title or "")]
    unnamed = [p.person_id for p in people if p.person_id and not p.name]
    if unnamed:  # name is free on the search call but must be asked for; 1 credit per person by id
        names = step("people_names", lambda: {x.person_id: x.name for x in s.people_by_id(unnamed, ["name"])})
        for p in people:
            p.name = p.name or (names or {}).get(p.person_id)
    prof.people = [PersonRow(name=p.name, title=p.job_title, linkedin_url=p.linkedin_url, sumble_url=p.sumble_url) for p in people]
    sigs = step("org_signals", lambda: s.org_signals(org.id, technology_slugs=SIGNAL_TECHS))
    prof.signals = [x.model_dump() for x in sigs or []]
    if sigs == [] and "org_signals" not in prof.skipped:
        prof.skipped["org_signals"] = "no signals returned (Sumble signals need a paid plan with signal configs)"
    want_brief = brief if brief is not None else os.getenv("ARA_SUMBLE_BRIEF") == "1"
    if want_brief:
        b = step("brief", lambda: s.intelligence_brief(org.id))
        prof.brief = b.model_dump() if b else None
    else:
        prof.skipped["brief"] = "off by default (50 credits; ARA_SUMBLE_BRIEF=1); HTTP 403 on this key"
    prof.highlights = highlights(prof)
    return _finish(prof, s)


def _finish(prof: SumbleProfile, s: Any) -> SumbleProfile:
    prof.credits_used = round(sum(prof.credits_by_step.values()), 1)
    prof.credits_remaining = s.ledger.credits_remaining
    return prof


def _stack_groups(stack: Any, tools: Any, org_url: str | None) -> tuple[list[StackGroup], dict[str, list[str]]]:
    by_group: dict[str, dict[str, StackItem]] = {g["key"]: {} for g in DEVIN_GROUPS}
    other: dict[str, list[str]] = {}
    for fn in (stack.business_functions if stack else []):
        if fn.business_function not in ENGINEERING_FUNCTIONS:
            names: list[str] = []
            for cat in fn.categories:
                names += [t.name for t in cat.technologies if t.name not in names]
            if names:
                other[fn.business_function] = names[:6]
        for cat in fn.categories:
            primary = {t.name for t in cat.technologies}
            slugs = {t.name: t.slug for t in cat.technologies}
            for ev in cat.evidence:
                g = group_for(ev.name, cat.category_slug)
                if not g or (fn.business_function not in ENGINEERING_FUNCTIONS and g not in ("quality", "ai_platform", "legacy")):
                    continue
                cur = by_group[g].get(_norm(ev.name))
                if cur is None or (ev.job_post_used_count or 0) > (cur.jobs or 0):
                    by_group[g][_norm(ev.name)] = StackItem(name=ev.name, slug=slugs.get(ev.name), jobs=ev.job_post_used_count,
                                                            category=cat.category_name_full, url=org_url,
                                                            devin_relevant=ev.name in primary or g in ("scm", "ai_coding", "legacy"))
    for e in (tools.entities if tools else []):
        if not e.job_post_count:
            continue
        name = _TERM_NAMES.get(e.term, e.term)
        g = group_for(name) or "scm"
        cur = by_group[g].get(_norm(name))
        if cur is None:
            by_group[g][_norm(name)] = StackItem(name=name, slug=e.term, jobs=e.job_post_count, category="job post mentions",
                                                 url=e.job_post_count_url or org_url, devin_relevant=True)
        elif e.job_post_count_url and cur.url == org_url:
            cur.url = e.job_post_count_url
    groups = []
    for g in DEVIN_GROUPS:
        items = sorted(by_group[g["key"]].values(), key=lambda i: -(i.jobs or 0))
        if g["key"] == "scm":
            for i in items:
                i.integrates = _norm(i.name) in DEVIN_SCM
        if g["key"] in ("ai_coding", "scm", "legacy"):
            for i in items:
                i.devin_relevant = True
        if items:
            groups.append(StackGroup(key=g["key"], label=g["label"], note=g["note"], items=items[:10]))
    return groups, other


_TERM_NAMES = {"github-copilot": "GitHub Copilot", "cursor": "Cursor", "claude-code": "Claude Code", "windsurf": "Windsurf",
               "devin": "Devin", "openai-codex": "OpenAI Codex", "amazon-q": "Amazon Q", "github-enterprise": "GitHub Enterprise",
               "gitlab": "GitLab", "bitbucket": "Bitbucket", "azure-devops": "Azure DevOps", "perforce": "Perforce",
               "mainframe": "Mainframe", "cobol": "COBOL", "tabnine": "Tabnine"}
_JOB_MATCH = {_TERM_NAMES.get(t, t).lower() for t in JOB_TECHS} | {"cobol", "mainframe", "jcl", "cics", "pl/i", "ibm assembler", "ibm z/os",
                                                                  "backstage"}


_CANON = {v.lower(): v for v in _TERM_NAMES.values()}


def _job_row(j: Any) -> JobRow:
    techs = [_CANON.get(t.name.lower(), t.name) if t.name.islower() else t.name for t in j.technologies]
    matched = [t for t in techs if t.lower() in _JOB_MATCH or group_for(t) in ("ai_coding", "legacy")]
    return JobRow(title=j.title, url=j.sumble_url, posted=(j.posted_date or "")[:10] or None, location=j.location,
                  technologies=techs[:20], matched=matched, teams=[t.name for t in j.teams], description=j.description)


def _team_row(t: Any) -> TeamRow:
    path = [b.get("name") for b in (t.breadcrumbs or []) if isinstance(b, dict) and b.get("name")]
    techs = sorted(t.technology_list or [], key=lambda x: -(x.jobs_count or 0))
    return TeamRow(name=t.name or "?", url=t.sumble_url, jobs=t.jobs_count, path=path, technologies=[x.name for x in techs[:8]])


def highlights(p: SumbleProfile) -> list[str]:
    """Deterministic one-liners for the brief: what matters to a Devin seller, with counts."""
    out: list[str] = []
    g = {x.key: x for x in p.stack}
    scm = g.get("scm")
    if scm and scm.items:
        native = [i for i in scm.items if i.integrates]
        other = [i for i in scm.items if not i.integrates]
        if native:
            out.append("Source control Devin plugs into: " + ", ".join(f"{i.name} ({i.jobs} job posts)" for i in native[:3]) + ".")
        if other:
            out.append("Also on " + ", ".join(i.name for i in other[:3]) + ": plan a mirror for those repos.")
    ai = g.get("ai_coding")
    if ai and ai.items:
        own = [i for i in ai.items if _norm(i.name) in ("devin", "windsurf")]
        comp = [i for i in ai.items if i not in own]
        if comp:
            out.append("AI coding tools already named in job posts: " + ", ".join(f"{i.name} ({i.jobs})" for i in comp[:4])
                       + ". Displacement or expansion angle.")
        if own:
            out.append("Existing Devin/Windsurf footprint: " + ", ".join(f"{i.name} ({i.jobs} job posts)" for i in own) + ".")
    leg = g.get("legacy")
    if leg and leg.items:
        out.append("Legacy estate to migrate: " + ", ".join(f"{i.name} ({i.jobs})" for i in leg.items[:4]) + ".")
    ci = g.get("ci_cd")
    if ci and ci.items:
        out.append("CI Devin's PRs would run through: " + ", ".join(i.name for i in ci.items[:3]) + ".")
    if p.jobs:
        recent = [j for j in p.jobs if j.matched]
        if recent:
            out.append(f"{len(recent)} recent job posts name Devin-relevant tools ({', '.join(sorted({m for j in recent for m in j.matched})[:5])}).")
    return out


# ---------------------------------------------------------------------------------------------------------------
# persistence, facts
# ---------------------------------------------------------------------------------------------------------------
def profile_path(domain: str) -> Path:
    return settings.out_dir / "sumble" / f"{domain.lower()}.json"


def save_profile(prof: SumbleProfile, also_samples: bool = False) -> Path:
    """Write out/sumble/<domain>.json (and samples/<domain>/sumble.json). A cache replay costs nothing, so it keeps
    the credit breakdown of the live fetch it replayed."""
    p = profile_path(prof.domain)
    if not prof.credits_by_step:
        prev = load_profile(prof.domain)
        if prev and prev.org_id == prof.org_id and prev.credits_by_step:
            prof.credits_by_step, prof.credits_used = prev.credits_by_step, prev.credits_used
            prof.credits_remaining = prof.credits_remaining or prev.credits_remaining
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(prof.model_dump_json(indent=1), encoding="utf-8")
    if also_samples:
        d = settings.root / "samples" / prof.domain
        if d.is_dir():
            (d / "sumble.json").write_text(prof.model_dump_json(indent=1), encoding="utf-8")
    return p


def load_profile(domain: str) -> SumbleProfile | None:
    """The account's saved profile: out/sumble/<domain>.json, else samples/<domain>/sumble.json."""
    for p in (profile_path(domain), settings.root / "samples" / domain.lower() / "sumble.json"):
        if p.exists():
            try:
                return SumbleProfile.model_validate_json(p.read_text(encoding="utf-8"))
            except ValueError:
                continue
    return None


def _ev(prof: SumbleProfile, source: str, quote: str, url: str | None = None) -> Evidence:
    return Evidence(source=source, tier=2, url=url or prof.sumble_url, quote=quote[:400], observed_at=prof.retrieved_at[:10],
                    retrieved_at=prof.retrieved_at, extractor="ara.researchers.sumble")


def _fact(entity: str, field: str, value: Any, evs: list[Evidence], rationale: str) -> Fact:
    f = Fact.make(entity, field, value, evs, as_of=evs[0].observed_at)
    f.confidence = reconcile.confidence(evs, 1, 0)
    f.rationale = rationale
    return f


def profile_facts(prof: SumbleProfile) -> list[Fact]:
    """Facts for the store and the brief. company.tech_stack carries the whole grouped view (stack_view)."""
    if not prof.org_id:
        return []
    d = prof.domain
    out: list[Fact] = []
    if prof.stack:
        out.append(_fact(d, "company.tech_stack", stack_view(prof), [_ev(prof, "sumble.techs", "; ".join(prof.highlights) or "tech stack")],
                         "Sumble confirmed-used stack (job_post_used_count) plus job-post mention counts for coding agents, SCM and legacy."))
    for g in prof.stack:
        val = ", ".join(f"{i.name} ({i.jobs})" if i.jobs is not None else i.name for i in g.items)
        src = "sumble.techs" if any(i.category != "job post mentions" for i in g.items) else "sumble.organizations"
        out.append(_fact(d, f"company.stack.{g.key}", val, [_ev(prof, src, val, g.items[0].url)],
                         f"{g.label}: count = job posts confirming use (Sumble). {g.note}"))
    if prof.teams:
        val = [t.model_dump() for t in prof.teams]
        out.append(_fact(d, "company.teams.engineering", val,
                         [_ev(prof, "sumble.teams", "; ".join(f"{t.name} ({t.jobs} posts)" for t in prof.teams), prof.teams[0].url)],
                         "Engineering teams Sumble extracted from job posts in the last 12 months, by job count."))
    if prof.jobs:
        val = [{k: v for k, v in j.model_dump().items() if k != "description"} for j in prof.jobs]
        out.append(_fact(d, "company.hiring.devin_relevant_jobs", val,
                         [_ev(prof, "sumble.jobs", "; ".join(f"{j.title} ({j.posted})" for j in prof.jobs), prof.jobs[0].url)],
                         "Job posts from the last 12 months that name coding agents, legacy or SCM tools Devin works with."))
    if prof.jobs_count or prof.teams_count:
        val = {"job_posts": prof.jobs_count, "teams": prof.teams_count, "people": prof.people_count, "employees": prof.employee_count}
        out.append(_fact(d, "company.sumble.footprint", val, [_ev(prof, "sumble.organizations", json.dumps(val))],
                         "Sumble totals including subsidiaries (job posts all-time, teams, tracked people)."))
    return out


def research_sumble(account: Account, run_id: str, mode: str = "full") -> list[Fact]:
    """Pipeline entry: fetch (cached), save the profile, write facts, return them. [] when Sumble is unavailable."""
    from ara.adapters.sumble import get_sumble
    from ara.facts.store import get_store
    if mode == "digest":
        return []
    s = get_sumble()
    s.reset_budget()
    prof = build_profile(account, s)
    save_profile(prof)
    facts = profile_facts(prof)
    if facts:
        get_store().put_facts(run_id, facts)
    log.info("sumble %s: %d stack groups, %d teams, %d jobs, %d people, %d signals; %.0f credits (%s); skipped %s",
             account.domain, len(prof.stack), len(prof.teams), len(prof.jobs), len(prof.people), len(prof.signals),
             prof.credits_used, prof.credits_by_step, list(prof.skipped))
    return facts


# ---------------------------------------------------------------------------------------------------------------
# views used by the brief, the plan and signals
# ---------------------------------------------------------------------------------------------------------------
def stack_view(prof: SumbleProfile, contacts: list[Contact] | None = None) -> dict[str, Any]:
    """The JSON the brief and the console render ("What they run")."""
    people = match_contacts(prof, contacts or [])
    return {
        "source": "sumble", "org": {"name": prof.name, "slug": prof.slug, "url": prof.sumble_url, "employees": prof.employee_count,
                                    "job_posts": prof.jobs_count, "teams": prof.teams_count, "people": prof.people_count},
        "highlights": prof.highlights,
        "groups": [g.model_dump() for g in prof.stack],
        "other_functions": prof.other_functions,
        "teams": [t.model_dump() for t in prof.teams],
        "jobs": [{k: v for k, v in j.model_dump().items() if k != "description"} for j in prof.jobs],
        "people": [p.model_dump() for p in people],
        "signals": prof.signals,
        "skipped": prof.skipped,
        "credits_used": prof.credits_used,
        "retrieved_at": prof.retrieved_at,
    }


def _li(u: str | None) -> str:
    m = re.search(r"linkedin\.com/in/([^/?#]+)", u or "", re.IGNORECASE)
    return m.group(1).lower() if m else ""


def match_contacts(prof: SumbleProfile, contacts: list[Contact]) -> list[PersonRow]:
    """Dedupe Sumble people against the buying map by LinkedIn slug, then by exact full name (people change their
    LinkedIn vanity URL; both sources are scoped to the same company). Matched rows carry the contact id."""
    by_slug = {_li(c.linkedin_url): c for c in contacts if _li(c.linkedin_url)}
    by_name = {_norm(c.name): c for c in contacts if c.name and len(c.name.split()) >= 2}
    out = []
    for p in prof.people:
        row = p.model_copy()
        c = by_slug.get(_li(p.linkedin_url)) or (by_name.get(_norm(p.name)) if p.name else None)
        row.contact_id = c.id if c else None
        out.append(row)
    return out


def target_evidence(prof: SumbleProfile | None, contacts: list[Contact]) -> dict[str, str]:
    """contact id -> one line of Sumble evidence for plan target selection: the buying-map contacts that Sumble's own
    engineering-leadership search (software, platform and DevOps functions, Director and up) also returned."""
    if not prof:
        return {}
    return {p.contact_id: f"Sumble's engineering-leadership search also returns them ({p.title or 'engineering leader'})."
            for p in match_contacts(prof, contacts) if p.contact_id}


def plan_stack(prof: SumbleProfile | None) -> dict[str, Any] | None:
    """Compact block for the break-in plan: Devin-relevant groups only, top items, highlights, source link."""
    if not prof or not prof.stack:
        return None
    keep = ("scm", "ci_cd", "ai_coding", "legacy", "languages", "cloud")
    groups = [{"key": g.key, "label": g.label, "items": [{"name": i.name, "jobs": i.jobs, "integrates": i.integrates,
                                                          "devin_relevant": i.devin_relevant} for i in g.items[:5]]}
              for g in prof.stack if g.key in keep]
    return {"source": "sumble", "url": prof.sumble_url, "highlights": prof.highlights[:4], "groups": groups,
            "retrieved_at": prof.retrieved_at[:10]}


def tech_stack_md(view: dict[str, Any] | None) -> str:
    """Markdown section for brief.md."""
    if not view or not view.get("groups"):
        return ""
    lines = ["## Tech stack (Sumble)", ""]
    org = view.get("org") or {}
    if org.get("url"):
        lines.append(f"Source: [{org.get('name') or 'Sumble'} on Sumble]({org['url']}); counts are job posts confirming use. "
                     f"Retrieved {str(view.get('retrieved_at', ''))[:10]}.")
        lines.append("")
    for h in view.get("highlights") or []:
        lines.append(f"- **{h}**")
    if view.get("highlights"):
        lines.append("")
    for g in view["groups"]:
        items = ", ".join((f"**{i['name']}**" if i.get("devin_relevant") else i["name"]) + (f" ({i['jobs']})" if i.get("jobs") is not None else "")
                          for i in g["items"])
        lines.append(f"- {g['label']}: {items}")
    if view.get("teams"):
        lines += ["", "Engineering teams hiring (last 12 months):"]
        for t in view["teams"]:
            tech = f"; {', '.join(t['technologies'][:5])}" if t.get("technologies") else ""
            lines.append(f"- [{t['name']}]({t.get('url') or ''}) {t.get('jobs') or 0} job posts{tech}")
    if view.get("jobs"):
        lines += ["", "Recent job posts naming Devin-relevant tools:"]
        for j in view["jobs"]:
            lines.append(f"- [{j.get('title')}]({j.get('url') or ''}) {j.get('posted') or ''}: {', '.join(j.get('matched') or []) or 'n/a'}")
    if view.get("people"):
        lines += ["", "Engineering leaders Sumble maps to the account:"]
        for p in view["people"]:
            tag = " (on the buying map)" if p.get("contact_id") else ""
            lines.append(f"- {p.get('name')}, {p.get('title') or '?'}{tag} {p.get('linkedin_url') or ''}".rstrip())
    return "\n".join(lines) + "\n"


def job_candidates(account: Account, taxonomy: dict[str, Any], prof: SumbleProfile | None = None) -> list[Any]:
    """Signal candidates (ara.researchers.signals.Candidate) from Sumble job posts with descriptions: each taxonomy class
    whose sources include jobs and whose keyword (or a matched technology name) appears verbatim in the description."""
    from ara.researchers.signals import Candidate, _contains_keyword, cut_quote
    prof = prof or load_profile(account.domain)
    if not prof:
        return []
    out = []
    for j in prof.jobs:
        desc = j.description or ""
        if not desc or not j.url:
            continue
        for sc in taxonomy.values():
            if "jobs" not in sc.sources:
                continue
            kws = list(sc.keywords)
            if sc.key == "ai_tooling_in_jobs":
                kws += [m for m in j.matched if group_for(m) == "ai_coding"]
            if sc.key == "modernization_program":
                kws += [m for m in j.matched if group_for(m) == "legacy"]
            kw = _contains_keyword(desc, kws)
            if not kw:
                continue
            quote = cut_quote(desc, kw)
            if not quote:
                continue
            out.append(Candidate(cls=sc.key, source="sumble.jobs", tier=1, url=j.url, quote=quote, source_text=desc,
                                 published_at=j.posted, headline=f"Job post '{j.title}' mentions {kw}", keyword=kw))
    return out
