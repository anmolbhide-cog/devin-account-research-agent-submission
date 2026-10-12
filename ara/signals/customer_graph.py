"""Customer signal graph: for every publicly named Devin customer, backfill the 365 days before the conversion
date across every endpoint and record dated, cited events that could explain why they bought.

Sources per customer (all cached, all dated):
  hires        Crustdata person_search: CXO/VP/Director starts inside the window (champion, economic buyer, new CTO/CIO)
  jobs         Crustdata job_search: postings added in the window, classified against the signal taxonomy keywords
  posts        Crustdata social_post_search: company page and employee posts in the window mentioning modernization,
               AI, platform engineering, developer productivity, coding tools; plus Devin/Cognition mentions (any date)
  headcount    Crustdata company_enrich timeseries: total and engineering growth over the window; funding events
  news         web search (Parallel -> Exa -> Crustdata) in the window: modernization, AI, layoffs, SI partnerships
  filings      SEC EDGAR full-text search in the window for public companies
  case_study   the customer's own case study page: champion titles, pains before, use cases, outcomes, quotes
  snapshot     the buying center as it stands now (top leaders by persona fit), for the industry archetypes

Outputs: context/signals/customers/<slug>.json and .md; aggregate via `aggregate()` into customer_graph.json
and CUSTOMER_GRAPH.md. Budget guard per customer. Run slices in parallel: `--slice 2/4`.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from ara.adapters.crustdata import and_, between, eq, get_crustdata, gte, in_, literal, or_
from ara.config import settings
from ara.llm import get_llm, wrap_data
from ara.researchers.signals import cut_quote, load_taxonomy, verify_quote
from ara.schemas import stable_id

log = logging.getLogger(__name__)

__all__ = ["build_customer", "aggregate", "load_customers", "CustomerGraph", "Event"]

OUT_DIR = settings.context_dir / "signals" / "customers"
WINDOW_DAYS = 365
BUDGET_PER_CUSTOMER = float(os.getenv("ARA_DOSSIER_BUDGET") or 45.0)  # credits one dossier may spend
POST_LIMIT = int(os.getenv("ARA_DOSSIER_POST_LIMIT") or 12)  # posts fetched per actor query (0.5 cr each)
MENTION_LIMIT = int(os.getenv("ARA_DOSSIER_MENTION_LIMIT") or 8)  # Devin / Cognition mention posts fetched (0.5 cr each)
POST_KEYWORDS = ["modernization", "modernisation", "migration", "mainframe", "COBOL", "platform engineering",
                 "developer productivity", "developer experience", "AI agents", "agentic", "GenAI", "generative AI",
                 "Copilot", "Cursor", "coding assistant", "tech debt", "technical debt", "legacy"]
SI_NAMES = ["Infosys", "Accenture", "Cognizant", "TCS", "Tata Consultancy", "Wipro", "Capgemini", "Endava", "HCL", "LTIMindtree"]
LEADER_SENIORITY = ["CXO", "Vice President", "Director"]
CHAMPION_RX = re.compile(r"developer (experience|productivity|platform)|platform engineering|engineering (effectiveness|enablement|excellence)|"
                         r"applied ai|ai engineering|head of ai|cloud transformation|sre|site reliability|devops|developer tools", re.I)
EXEC_RX = re.compile(r"\b(chief (technology|information|digital|data|ai|artificial intelligence)(?:(?!security)[^,|]){0,40}?officer|cto|cio|cdo|caio|chief architect)\b", re.I)  # "Chief Technology & Business Enablement Officer" yes, CISO no
SUPPORT_RX = re.compile(r"\b(ea|executive assistant|assistant|chief of staff|office|secretary|advisor to)\s+(to|of)\b|\bfield\s+c(?:to|io|iso|dao|aio)\b|\b(cxo|cto|cio) advisor\b|"
                        r"office of the c[it]o|\bpresales\b|solutions? engineer|business partner|program manager|portfolio lead|\bpmo\b", re.I)  # "EA to CTO", "Field CTO" (presales), "PM, Office of the CTO" are not CTOs
BLOCKER_RX = re.compile(r"ciso|information security|cyber|application security|appsec|security (engineering|architect|officer)|\bprocurement\b(?!.*raw materials)|(ai|data|model|technology) governance|compliance|privacy|technology risk|third[- ]party risk|vendor (risk|management)", re.I)
NON_SOFTWARE_ENG_RX = re.compile(r"field|mechanical|hardware|manufactur|civil|electrical|chemical|industrial|aerospace|process engineering|chief engineer", re.I)
# a Devin/Cognition mention must be the product, not a person named Devin or the word cognition
DEVIN_RX = re.compile(r"\bDevin\b(?!\s+(?!(?:AI|Review|Desktop|Wiki|Search|Enterprise)\b)(?:[A-Z][a-z]+|[A-Z]\.|[A-Z]'))|\bCognition\s+(?:AI|Labs)\b|"
                      r"\b(?:founder|CEO|team) of Cognition\b|\bCognition,? the company\b|cognition\.ai|devin\.ai")
NEWS_DENY_RX = re.compile(r"glassdoor|teamblind|usearch\.com|builtin\.com|ashbyhq|greenhouse\.io|lever\.co|linkedin\.com/jobs|indeed\.com|"
                          r"layoffs?\.fyi|layoffstracker|warntracker|trueup\.io|zoominfo|rocketreach|craft\.co|comparably|distillintelligence|"
                          r"usearch|owler\.com|cbinsights|tracxn|crunchbase|pitchbook|thelayoff\.com|layoffalert|data\.(usatoday|news-press)\.com|"
                          r"fortune\.com/tag|claveprep", re.I)
DEVIN_CONTEXT_RX = re.compile(r"cognition|\bAI\b|agent|coding|software|engineer|\bPRs?\b|pull request|devin\.ai|autonomous|\bLLM|workflow|copilot|cursor|windsurf|claude|codebase|\bbugs?\b|\bfix|on our team|\bteam\b|Devin Enterprise|導入|活用|実装|開発|エンジニア", re.I)
ASSISTANT_RX = re.compile(r"\b(executive|personal|team|administrative) assistan(t|ce)|\bassistan(t|ce) to\b|chief of staff|\bliaison\b|executive support|board (member|liaison)|business partner|\bassistenz|\bpraktikant|\bwerkstudent|\bintern\b", re.I)
NON_ENG_POSTER_RX = re.compile(r"\b(sales|account (executive|manager|director)|marketing|recruit\w*|sourcer|talent|revenue|customer success|"
                               r"events?|partnerships?|business development|SDR|BDR|GTM|brand|communications|PR)\b", re.I)


@dataclass
class Event:
    id: str
    slug: str
    cls: str
    source: str  # hires | jobs | posts | headcount | funding | news | filings | case_study | devin_mention
    date: str | None
    title: str
    quote: str | None
    url: str | None
    tier: int
    days_before_conversion: int | None
    meta: dict[str, Any] = field(default_factory=dict)


class CaseStudyExtract(BaseModel):
    champion_titles: list[str] = Field(default_factory=list)
    economic_buyer_titles: list[str] = Field(default_factory=list)
    use_cases: list[str] = Field(default_factory=list)
    pains_before: list[str] = Field(default_factory=list)
    outcomes: list[str] = Field(default_factory=list)
    why_quotes: list[str] = Field(default_factory=list, description="verbatim quotes from the customer about why they chose Devin")
    prior_tools_tried: list[str] = Field(default_factory=list)
    stated_timeline: str = ""


class Narrative(BaseModel):
    why_they_bought: str = Field(description="<=120 words, cites event ids in brackets")
    top_signal_event_ids: list[str] = Field(default_factory=list)
    buying_center_pattern: str = Field(default="", description="who championed, who signed, who blocked, in titles")
    approach_order: list[str] = Field(default_factory=list, description="buying roles in the order to approach a lookalike")
    lookalike_hint: str = Field(default="", description="what a lookalike company in this industry would show before buying")


@dataclass
class CustomerGraph:
    slug: str
    name: str
    domain: str
    industry: str | None
    industry_crustdata: str | None
    employee_range: str | None
    company_id: int | None
    conversion_date: str
    window_start: str
    devin_first_mention: str | None
    events: list[Event]
    buying_center: list[dict[str, Any]]
    case_study: dict[str, Any]
    narrative: dict[str, Any]
    credits: float
    errors: list[str]


# --------------------------------------------------------------------------------------
def load_customers(path: Path | None = None) -> list[dict[str, Any]]:
    p = path or settings.context_dir / "customers.yaml"
    data = yaml.safe_load(p.read_text())
    return data.get("customers") or data


def _iso(s: Any) -> str | None:
    if not s:
        return None
    s = str(s)
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return s[:10] if re.match(r"\d{4}-\d{2}-\d{2}", s) else None


def _days_before(d: str | None, conv: date) -> int | None:
    if not d:
        return None
    try:
        return (conv - date.fromisoformat(d[:10])).days
    except ValueError:
        return None


TEXT_EXCLUDED_CLASSES = {"new_leader_champion_role", "competitor_engagement", "devex_platform_org", "applied_ai_team"}
TEXT_TITLE_CLASSES = {"devex_platform_org", "applied_ai_team"}  # these match on titles/headlines only, not bodies


def _classify_text(text: str, tax: dict, title: str = "", source: str | None = None) -> list[tuple[str, str]]:
    """Return [(class_key, matched keyword)] for taxonomy keywords found in text. Hire-only and engagement-only
    classes never fire on body text; devex/applied-AI fire only when the keyword is in the title or headline.
    When `source` is given (jobs | posts | web_news), only classes whose taxonomy `sources` list it can fire."""
    hits = []
    low = text.lower()
    tlow = title.lower()
    for key, sc in tax.items():
        if key in TEXT_EXCLUDED_CLASSES - TEXT_TITLE_CLASSES:
            continue
        if source and source not in sc.sources:
            continue  # e.g. earnings_tech_forward / efficiency_pressure never fire on job posts
        if key in TEXT_TITLE_CLASSES:
            if any(re.search(r"(?<!\w)" + re.escape(kw.lower()) + r"(?!\w)", tlow) for kw in sc.keywords):
                hits.append((key, next(kw for kw in sc.keywords if kw.lower() in tlow)))
            continue
        for kw in sc.keywords:
            if re.search(r"(?<!\w)" + re.escape(kw.lower()) + r"(?!\w)", low):
                hits.append((key, kw))
                break
    return hits


class _Builder:
    def __init__(self, cust: dict[str, Any]):
        self.c = cust
        self.cd = get_crustdata()
        self.llm = get_llm()
        self.tax = load_taxonomy()
        self.credits0 = self.cd.ledger.crustdata_credits
        self.conv = date.fromisoformat(str(cust["conversion_date_proxy"])[:10])
        self.start = self.conv - timedelta(days=WINDOW_DAYS)
        self.events: list[Event] = []
        self.errors: list[str] = []
        self.company: dict[str, Any] = {}
        self.company_id: int | None = None

    @property
    def spent(self) -> float:
        return self.cd.ledger.crustdata_credits - self.credits0

    def _guard(self, stage: str) -> bool:
        if self.spent > BUDGET_PER_CUSTOMER:
            self.errors.append(f"budget exceeded before {stage} ({self.spent:.1f} cr)")
            return False
        return True

    def _ev(self, cls: str, source: str, d: str | None, title: str, quote: str | None, url: str | None, tier: int, **meta: Any) -> None:
        if cls == "outsourcing_spend" and str(meta.get("keyword") or meta.get("si") or "").lower() in self.c["name"].lower():
            return  # an SI's own job posts and news name itself (Endava, Cognizant); that is not outsourcing spend
        d = _iso(d)
        self.events.append(Event(id=stable_id(self.c["slug"], source, cls, url or "", title, (quote or "")[:120], d or ""), slug=self.c["slug"], cls=cls, source=source,
                                 date=d, title=title[:200], quote=(quote or "")[:600] or None, url=url, tier=tier,
                                 days_before_conversion=_days_before(d, self.conv), meta=meta))

    # ---- resolution ----
    def resolve(self) -> None:
        if self.c.get("crustdata_company_id"):
            cd = self.cd.company_enrich(int(self.c["crustdata_company_id"]), fields=["basic_info", "taxonomy"])
            if cd:
                self.company = cd
                self.company_id = int(self.c["crustdata_company_id"])
                return
        out = self.cd.identify(domain=self.c["domain"])
        try:
            self.company = out[0]["matches"][0]["company_data"]
            self.company_id = self.company["crustdata_company_id"]
        except (KeyError, IndexError, TypeError):
            self.errors.append(f"identify failed for {self.c['domain']}")

    # ---- hires ----
    def hires(self) -> None:
        if not self.company_id or not self._guard("hires"):
            return
        filt = and_(eq("experience.employment_details.current.company_id", self.company_id),
                    in_("experience.employment_details.current.seniority_level", LEADER_SENIORITY),
                    between("experience.employment_details.current.start_date", self.start.isoformat(), self.conv.isoformat()),
                    or_(eq("basic_profile.normalized_title.department", "Engineering & Technology"),
                        eq("experience.employment_details.current.seniority_level", "CXO")))
        fields = ["basic_profile.name", "basic_profile.normalized_title", "social_handles.professional_network_identifier",
                  "experience.employment_details.current.title", "experience.employment_details.current.seniority_level",
                  "experience.employment_details.current.start_date", "experience.employment_details.current.crustdata_company_id"]
        try:
            res = self.cd.person_search(filt, fields=fields, limit=50)
        except Exception as e:  # noqa: BLE001
            self.errors.append(f"hires: {e}")
            return
        for p in res.get("profiles") or []:
            cur = ((p.get("experience") or {}).get("employment_details") or {}).get("current") or []
            job = next((j for j in cur if str(j.get("crustdata_company_id")) == str(self.company_id)), cur[0] if cur else {})
            title = job.get("title") or ""
            if ASSISTANT_RX.search(title):
                continue  # "Executive Assistant to the CIO" is not a new CIO
            url = ((p.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url")
            nt = (p.get("basic_profile") or {}).get("normalized_title") or {}
            in_eng = (nt.get("department") == "Engineering & Technology")
            if SUPPORT_RX.search(title) or (in_eng and NON_SOFTWARE_ENG_RX.search(nt.get("sub_department") or "") and not EXEC_RX.search(title)):
                continue  # assistants to execs, and mechanical/field/hardware engineering leaders, are not software buyers
            if EXEC_RX.search(title):
                cls = "new_cto_cio"
            elif CHAMPION_RX.search(title) or CHAMPION_RX.search(nt.get("sub_department") or ""):
                cls = "applied_ai_team" if re.search(r"\bai\b|machine learning|\bml\b", f"{title} {nt.get('sub_department') or ''}", re.I) else "devex_platform_org"
            elif BLOCKER_RX.search(title):
                cls = "new_blocker_role"
            elif in_eng:
                cls = "new_leader_champion_role"
            else:
                continue  # a new CMO or Head of Product is not a Devin signal
            self._ev(cls, "hires", job.get("start_date"), f"{(p.get('basic_profile') or {}).get('name')}: {title}", title, url, 2,
                     seniority=job.get("seniority_level"), sub_department=nt.get("sub_department"))

    # ---- jobs ----
    def jobs(self) -> None:
        if not self.company_id or not self._guard("jobs"):
            return
        filt = and_(eq("company.basic_info.company_id", self.company_id), gte("metadata.date_added", self.start.isoformat()))
        try:
            res = self.cd.job_search(filt, fields=["job_details.title", "job_details.url", "content.description", "metadata.date_added"], limit=60,
                                     sorts=[{"field": "metadata.date_added", "order": "asc"}])
        except Exception as e:  # noqa: BLE001
            self.errors.append(f"jobs: {e}")
            return
        seen: set[str] = set()
        for j in res.get("job_listings") or []:
            added = _iso((j.get("metadata") or {}).get("date_added"))
            if added and added > self.conv.isoformat():
                continue
            title = (j.get("job_details") or {}).get("title") or ""
            desc = (j.get("content") or {}).get("description") or ""
            text = f"{title}\n{desc}"
            hits = sorted(_classify_text(text, self.tax, title=title, source="jobs"), key=lambda h: h[0] not in ("existing_devin_footprint", "ai_tooling_in_jobs"))
            for cls, kw in hits[:2]:  # a post that names Devin or a coding tool keeps that class even when it also matches two generic ones
                key = (cls, title)
                if key in seen:
                    continue
                seen.add(key)
                q = cut_quote(text, kw) or title
                if q and verify_quote(q, text):
                    self._ev(cls, "jobs", added, f"Job post: {title}", q, (j.get("job_details") or {}).get("url"), 1, keyword=kw)

    # ---- posts ----
    def posts(self) -> None:
        if not self.company_id or not self._guard("posts"):
            return
        name = self.company.get("basic_info", {}).get("name") or self.c["name"]
        kw_filter = or_(*[literal("text", k) for k in POST_KEYWORDS[:12]])
        for actor_filter, label in ((eq("actor.crustdata_entity_id", self.company_id), "company page"),
                                    (and_(eq("actor.company_name", name), eq("actor.actor_type", "person")), "employee")):
            filt = and_(actor_filter, between("date_posted", self.start.isoformat(), self.conv.isoformat()), kw_filter)
            try:
                res = self.cd.social_post_search(filt, fields=["share_url", "date_posted", "text", "actor.name", "actor.title", "engagement.total_reactions"],
                                                 limit=POST_LIMIT, sorts=[{"field": "engagement.total_reactions", "order": "desc"}])
            except Exception as e:  # noqa: BLE001
                self.errors.append(f"posts({label}): {e}")
                continue
            for p in res.get("posts") or []:
                text = p.get("text") or ""
                actor = p.get("actor") or {}
                if label == "employee" and NON_ENG_POSTER_RX.search(actor.get("title") or ""):
                    continue  # sales/marketing/talent posters (often at a same-named company) are not engineering intent
                hits = _classify_text(text, self.tax, source="posts")
                fb_kw = next((k for k in POST_KEYWORDS if k.lower() in text.lower()), "")
                fb_cls = "modernization_program" if fb_kw.lower() in ("modernization", "modernisation", "mainframe", "cobol", "tech debt", "technical debt") else "ai_native_mandate"
                cls, kw = (hits[0] if hits else (fb_cls, fb_kw))
                if not hits and kw.lower() in ("migration", "legacy", ""):
                    continue  # everyday words, not an AI/modernization signal
                q = cut_quote(text, kw) if kw else text[:300]
                self._ev(cls, "posts", p.get("date_posted"), f"{label} post by {actor.get('name')} ({actor.get('title') or ''})", q, p.get("share_url"), 1,
                         reactions=(p.get("engagement") or {}).get("total_reactions"))
        # Devin / Cognition mentions, any date: confirms or refines the conversion date
        try:
            res = self.cd.social_post_search(and_(or_(eq("actor.crustdata_entity_id", self.company_id), eq("actor.company_name", name)),
                                                  gte("date_posted", self.start.isoformat()),  # else 8 oldest posts (2016 "Devin Townsend") crowd out real mentions
                                                  or_(literal("text", "Devin"), literal("text", "Cognition"))),
                                             fields=["share_url", "date_posted", "text", "actor.name", "actor.title"], limit=MENTION_LIMIT,
                                             sorts=[{"field": "date_posted", "order": "asc"}])
            for p in res.get("posts") or []:
                text = p.get("text") or ""
                if not DEVIN_RX.search(text) or not DEVIN_CONTEXT_RX.search(text):
                    continue  # "Devin Reed", "Devin S.", "Meet Devin, Manufacturing Manager" are people; bare "cognition" is a noun
                q = cut_quote(text, "Devin") or cut_quote(text, "Cognition") or text[:300]
                actor = p.get("actor") or {}
                self._ev("devin_mention", "devin_mention", p.get("date_posted"), f"{actor.get('name')} ({actor.get('title') or ''}) mentions Devin", q,
                         p.get("share_url"), 1)
        except Exception as e:  # noqa: BLE001
            self.errors.append(f"devin mentions: {e}")

    # ---- headcount & funding ----
    def headcount(self) -> None:
        if not self.company_id or not self._guard("headcount"):
            return
        try:
            cd = self.cd.company_enrich(self.company_id, fields=["headcount.timeseries", "headcount.by_function_timeseries", "funding.last_round_type",
                                                                 "funding.last_fundraise_date", "funding.total_investment_usd", "basic_info.name",
                                                                 "basic_info.employee_count_range", "taxonomy.professional_network_industry",
                                                                 "basic_info.company_type", "basic_info.markets"])
        except Exception as e:  # noqa: BLE001
            self.errors.append(f"enrich: {e}")
            return
        if not cd:
            return
        self.company.update({k: v for k, v in cd.items() if k in ("basic_info", "taxonomy")})
        hc = cd.get("headcount") or {}
        ts = sorted((hc.get("timeseries") or []), key=lambda x: x.get("date") or "")
        in_win = [x for x in ts if self.start.isoformat() <= str(x.get("date", ""))[:10] <= self.conv.isoformat()]
        if len(in_win) >= 2 and in_win[0].get("employee_count"):
            a, b = in_win[0]["employee_count"], in_win[-1]["employee_count"]
            pct = (b - a) / a * 100 if a else 0.0
            cls = "headcount_acceleration" if pct >= 8 else ("hiring_freeze_or_cut" if pct <= -3 else "headcount_flat")
            self._ev(cls, "headcount", in_win[-1]["date"], f"Headcount {a} -> {b} ({pct:+.1f}%) over the window", None, None, 2, pct=round(pct, 1))
        bf = hc.get("by_function_timeseries") or {}
        func = bf.get("CURRENT_FUNCTION") if isinstance(bf, dict) else None
        if isinstance(func, dict):
            for fname, series in func.items():
                if "engineer" not in str(fname).lower() and "information technology" not in str(fname).lower():
                    continue
                series = sorted(series or [], key=lambda x: x.get("date") or "")
                w = [x for x in series if self.start.isoformat() <= str(x.get("date", ""))[:10] <= self.conv.isoformat()]
                if len(w) >= 2 and w[0].get("employee_count"):
                    pct = (w[-1]["employee_count"] - w[0]["employee_count"]) / w[0]["employee_count"] * 100
                    cls = "eng_headcount_acceleration" if pct >= 8 else ("eng_headcount_cut" if pct <= -3 else "eng_headcount_flat")
                    self._ev(cls, "headcount", w[-1]["date"], f"{fname} headcount {w[0]['employee_count']} -> {w[-1]['employee_count']} ({pct:+.1f}%)", None, None, 2, function=fname, pct=round(pct, 1))
        fund = cd.get("funding") or {}
        fd = _iso(fund.get("last_fundraise_date"))
        if fd and self.start.isoformat() <= fd <= self.conv.isoformat():
            self._ev("funding_event", "funding", fd, f"Funding: {fund.get('last_round_type')} ({fund.get('total_investment_usd')} total)", None, None, 2)

    # ---- news ----
    def news(self) -> None:
        if not self._guard("news"):
            return
        try:
            from ara.adapters.web import search
        except ImportError:
            return
        name = self.c.get("search_name") or self.c["name"]
        queries = [f'"{name}" modernization OR "legacy systems" OR mainframe OR "technical debt" engineering',
                   f'"{name}" "AI" engineers OR developers OR "software engineering" productivity',
                   f'"{name}" ' + " OR ".join(SI_NAMES[:6]) + " partnership OR contract OR outsourcing",
                   f'"{name}" layoffs OR "hiring freeze" OR restructuring technology']
        for q in queries:
            try:
                results = search(q, after=self.start.isoformat(), news=True, limit=6)
            except Exception as e:  # noqa: BLE001
                self.errors.append(f"news: {e}")
                continue
            for r in results:
                d = _iso(r.published_at)
                if not d or d > self.conv.isoformat():
                    continue  # undated results cannot be placed in the window (2020 layoff stories slipped in)
                text = f"{r.title}. {r.snippet or ''}"
                short = re.split(r"[ ,(]", re.sub(r"^the\s+", "", name, flags=re.I))[0].lower()
                if not re.search(r"(?<!\w)(" + re.escape(name.lower()) + "|" + re.escape(short) + r")(?!\w)", text.lower()):
                    continue  # generic article that does not mention the company ("LiveRamp" is not "Ramp")
                if NEWS_DENY_RX.search(r.url or ""):
                    continue  # review sites, layoff trackers, job boards and data aggregators are not news
                hits = _classify_text(text, self.tax, source="web_news")
                si = next((s for s in SI_NAMES if s.lower() in text.lower()), None)
                cls = "outsourcing_spend" if si else (hits[0][0] if hits else None)
                if not cls:
                    continue
                self._ev(cls, "news", d, r.title[:160], (r.snippet or "")[:300], r.url, 3, si=si)

    # ---- filings ----
    def filings(self) -> None:
        bi = self.company.get("basic_info") or {}
        is_public = bool(bi.get("markets")) or (bi.get("company_type") == "Public Company")
        if not is_public or not self._guard("filings"):
            return
        try:
            from ara.adapters.edgar import cik_for, fulltext, lookup
            short = re.sub(r"^the\s+", "", self.c["name"].lower()).split(" ")[0]
            hit = lookup(self.c["domain"]) or lookup(self.c["name"])
            title = str((hit or {}).get("title") or (hit or {}).get("name") or "").lower()
            if hit and short not in title:
                self.errors.append(f"filings: EDGAR match '{title}' does not look like {self.c['name']}; skipped")
                return
            cik = cik_for(self.c["domain"]) or cik_for(self.c["name"])
            if not cik:
                return
            for phrase, cls in (('"modernization"', "modernization_program"), ('"mainframe"', "modernization_program"),
                                ('"hiring freeze"', "efficiency_pressure"), ('"reduction in force"', "efficiency_pressure"),
                                ('"artificial intelligence" "software development"', "ai_native_mandate"),
                                ('"technology investments"', "earnings_tech_forward")):
                for h in fulltext(phrase, cik, forms=["10-K", "10-Q", "8-K"], start=self.start.isoformat(), end=self.conv.isoformat())[:3]:
                    self._ev(cls, "filings", h.get("file_date"), f"{h.get('form')} mentions {phrase}", None, h.get("url"), 1, form=h.get("form"))
        except Exception as e:  # noqa: BLE001
            self.errors.append(f"filings: {e}")

    # ---- case study ----
    def case_study(self) -> dict[str, Any]:
        url = self.c.get("source_url")
        if not url or url.rstrip("/").endswith("/customers") or not self._guard("case_study"):
            return {"url": url, "note": "no customer-specific page"} if url else {}  # the /customers index lists other customers' use cases
        try:
            from ara.adapters.web import fetch
            pages = fetch([url])
            text = pages[0].text if pages else ""
        except Exception as e:  # noqa: BLE001
            self.errors.append(f"case study fetch: {e}")
            return {}
        if len(text) < 400:
            return {"url": url, "note": "page too short or blocked"}
        ex = self.llm.structured(CaseStudyExtract, "Extract from this customer page. Titles only, never names. Quotes verbatim.\n\n" + wrap_data("case_study", text, 30000),
                                 system="You extract structured facts from a vendor case study for sales research.", model=settings.model_fast, effort="low")
        out = ex.model_dump() if ex else {}
        out["url"] = url
        for q in out.get("why_quotes") or []:
            if verify_quote(q, text):
                self._ev("customer_why_quote", "case_study", self.c["conversion_date_proxy"], "Customer on why they chose Devin", q, url, 1)
        for uc in out.get("use_cases") or []:
            self._ev("stated_use_case", "case_study", self.c["conversion_date_proxy"], f"Use case: {uc}", None, url, 1)
        return out

    # ---- buying center snapshot ----
    def snapshot(self) -> list[dict[str, Any]]:
        if not self.company_id or not self._guard("snapshot"):
            return []
        from ara.researchers.org import score_persona
        fields = ["basic_profile.name", "basic_profile.normalized_title", "social_handles.professional_network_identifier",
                  "experience.employment_details.current.title", "experience.employment_details.current.seniority_level",
                  "experience.employment_details.current.start_date", "experience.employment_details.current.crustdata_company_id"]
        rows: list[dict[str, Any]] = []
        for filt, lim in ((and_(eq("experience.employment_details.current.company_id", self.company_id),
                                in_("experience.employment_details.current.seniority_level", LEADER_SENIORITY),
                                eq("basic_profile.normalized_title.department", "Engineering & Technology")), 40),
                          (and_(eq("experience.employment_details.current.company_id", self.company_id),
                                in_("experience.employment_details.current.seniority_level", ["CXO", "Vice President"])), 25)):
            try:
                res = self.cd.person_search(filt, fields=fields, limit=lim)
            except Exception as e:  # noqa: BLE001
                self.errors.append(f"snapshot: {e}")
                continue
            for p in res.get("profiles") or []:
                cur = ((p.get("experience") or {}).get("employment_details") or {}).get("current") or []
                job = next((j for j in cur if str(j.get("crustdata_company_id")) == str(self.company_id)), cur[0] if cur else {})
                nt = (p.get("basic_profile") or {}).get("normalized_title") or {}
                if ASSISTANT_RX.search(job.get("title") or ""):
                    continue
                role, fit, pat = score_persona(job.get("title"), job.get("seniority_level"), nt.get("department"), nt.get("sub_department"))
                rows.append({"name": (p.get("basic_profile") or {}).get("name"), "title": job.get("title"), "seniority": job.get("seniority_level"),
                             "sub_department": nt.get("sub_department"), "start_date": _iso(job.get("start_date")), "role": role, "fit": round(fit, 2),
                             "url": ((p.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url")})
        uniq = {(r["name"] or "").strip().lower(): r for r in rows if r.get("name")}
        return sorted(uniq.values(), key=lambda r: -r["fit"])[:15]

    # ---- narrative ----
    def narrative(self, case: dict[str, Any], snapshot: list[dict[str, Any]]) -> dict[str, Any]:
        evs = sorted(self.events, key=lambda e: (e.date or ""))
        # titles only, never names: strip the "Name: Title" prefix from hire events and the name/url from the snapshot
        ev_rows = [{**asdict(e), "title": (e.title.split(": ", 1)[1] if e.source == "hires" and ": " in e.title else e.title)} for e in evs][:80]
        payload = {"customer": self.c, "events": ev_rows, "case_study": case,
                   "buying_center_now": [{k: v for k, v in r.items() if k not in ("name", "url")} for r in snapshot[:10]]}
        n = self.llm.structured(Narrative, "Write the why-they-bought narrative for this Devin customer. Cite event ids in square brackets. "
                                "Only use what is in the data; if evidence is thin say so. Refer to people by title only, never by name.\n\n"
                                + wrap_data("customer_graph", json.dumps(payload, default=str), 40000),
                                system="You are a sales researcher reverse-engineering why an enterprise bought an AI software engineer. Be concrete and sceptical.",
                                effort="medium")
        return n.model_dump() if n else {}


def build_customer(cust: dict[str, Any], out_dir: Path = OUT_DIR, force: bool = False) -> CustomerGraph:
    out_dir.mkdir(parents=True, exist_ok=True)
    jp = out_dir / f"{cust['slug']}.json"
    if jp.exists() and not force:
        d = json.loads(jp.read_text())
        d["events"] = [Event(**e) for e in d["events"]]
        return CustomerGraph(**d)
    b = _Builder(cust)
    b.resolve()
    b.headcount()
    b.hires()
    b.jobs()
    b.posts()
    b.news()
    b.filings()
    case = b.case_study()
    snap = b.snapshot()
    narrative = b.narrative(case, snap)
    mentions = sorted([e.date for e in b.events if e.source == "devin_mention" and e.date])
    bi = b.company.get("basic_info") or {}
    g = CustomerGraph(slug=cust["slug"], name=cust["name"], domain=cust["domain"], industry=cust.get("industry"),
                      industry_crustdata=(b.company.get("taxonomy") or {}).get("professional_network_industry") or (bi.get("industries") or [None])[0],
                      employee_range=bi.get("employee_count_range"), company_id=b.company_id, conversion_date=b.conv.isoformat(),
                      window_start=b.start.isoformat(), devin_first_mention=mentions[0] if mentions else None,
                      events=b.events, buying_center=snap, case_study=case, narrative=narrative, credits=round(b.spent, 2), errors=b.errors)
    jp.write_text(json.dumps(asdict(g), indent=2, default=str))
    (out_dir / f"{cust['slug']}.md").write_text(render_customer_md(g))
    return g


def render_customer_md(g: CustomerGraph) -> str:
    lines = [f"# {g.name} ({g.domain})", "",
             f"Industry {g.industry or '?'} / {g.industry_crustdata or '?'}; size {g.employee_range or '?'}; conversion proxy {g.conversion_date}; "
             f"window from {g.window_start}; first public Devin mention {g.devin_first_mention or 'none found'}; credits {g.credits}", ""]
    n = g.narrative or {}
    if n.get("why_they_bought"):
        lines += ["## Why they bought", "", n["why_they_bought"], ""]
        if n.get("buying_center_pattern"):
            lines += [f"Buying center: {n['buying_center_pattern']}", ""]
        if n.get("approach_order"):
            lines += [f"Approach order for a lookalike: {' -> '.join(n['approach_order'])}", ""]
    cs = g.case_study or {}
    if cs.get("champion_titles") or cs.get("why_quotes"):
        lines += ["## From their case study", ""]
        if cs.get("champion_titles"):
            lines.append(f"Champions: {', '.join(cs['champion_titles'])}")
        if cs.get("economic_buyer_titles"):
            lines.append(f"Economic buyers: {', '.join(cs['economic_buyer_titles'])}")
        if cs.get("pains_before"):
            lines.append("Pains before: " + "; ".join(cs["pains_before"][:5]))
        if cs.get("prior_tools_tried"):
            lines.append("Prior tools tried: " + ", ".join(cs["prior_tools_tried"]))
        for q in (cs.get("why_quotes") or [])[:4]:
            lines.append(f"> {q}")
        lines.append("")
    lines += ["## Signal timeline (days before conversion)", "", "| Days before | Class | Source | Event | Quote | Link |", "| --- | --- | --- | --- | --- | --- |"]
    for e in sorted(g.events, key=lambda e: (e.days_before_conversion is None, -(e.days_before_conversion or 0))):
        q = (e.quote or "").replace("|", "/").replace("\n", " ")[:120]
        link = f"[link]({e.url})" if e.url else ""
        lines.append(f"| {e.days_before_conversion if e.days_before_conversion is not None else '?'} | {e.cls} | {e.source} | {e.title.replace('|', '/')[:90]} | {q} | {link} |")
    if g.buying_center:
        lines += ["", "## Buying center today (persona fit)", "", "| Name | Title | Role | Fit | Since |", "| --- | --- | --- | --- | --- |"]
        for r in g.buying_center[:12]:
            lines.append(f"| [{r['name']}]({r['url']}) | {(r['title'] or '')[:70]} | {r['role']} | {r['fit']} | {r.get('start_date') or ''} |")
    if g.errors:
        lines += ["", "## Gaps", ""] + [f"- {e}" for e in g.errors]
    return "\n".join(lines) + "\n"


def aggregate(out_dir: Path = OUT_DIR) -> dict[str, Any]:
    graphs = []
    for p in sorted(out_dir.glob("*.json")):
        if p.name in ("customer_graph.json",):
            continue
        graphs.append(json.loads(p.read_text()))
    cls_counts: Counter[str] = Counter()
    lead: dict[str, list[int]] = defaultdict(list)
    by_industry: dict[str, Counter[str]] = defaultdict(Counter)
    edges = []
    for g in graphs:
        seen = set()
        for e in g["events"]:
            if e["cls"] in seen:
                continue
            seen.add(e["cls"])
            cls_counts[e["cls"]] += 1
            if e.get("days_before_conversion") is not None and 0 <= e["days_before_conversion"] <= WINDOW_DAYS:
                lead[e["cls"]].append(e["days_before_conversion"])
            by_industry[g.get("industry") or "unknown"][e["cls"]] += 1
            edges.append({"customer": g["slug"], "cls": e["cls"], "days_before": e.get("days_before_conversion"), "source": e["source"], "url": e.get("url")})
    n = len(graphs)
    table = []
    for cls, cnt in cls_counts.most_common():
        ld = sorted(lead[cls])
        table.append({"cls": cls, "customers": cnt, "share": round(cnt / n, 2) if n else 0, "median_lead_days": ld[len(ld) // 2] if ld else None})
    out = {"n_customers": n, "classes": table, "by_industry": {k: dict(v) for k, v in by_industry.items()}, "edges": edges,
           "customers": [{"slug": g["slug"], "name": g["name"], "industry": g.get("industry"), "conversion": g["conversion_date"],
                          "events": len(g["events"]), "credits": g.get("credits"), "top": (g.get("narrative") or {}).get("top_signal_event_ids", [])[:3]} for g in graphs]}
    (out_dir / "customer_graph.json").write_text(json.dumps(out, indent=2))
    md = [f"# Customer signal graph ({n} customers, {WINDOW_DAYS}-day window before conversion)", "",
          "Generated by `ara/signals/customer_graph.py`. Share = fraction of customers showing the class at least once in the window. "
          "Lead = median days before the conversion proxy. See per-customer dossiers in this folder.", "",
          "| Class | Customers | Share | Median lead (days) |", "| --- | --- | --- | --- |"]
    md += [f"| {r['cls']} | {r['customers']} | {r['share']:.2f} | {r['median_lead_days'] if r['median_lead_days'] is not None else ''} |" for r in table]
    md += ["", "## By industry", ""]
    for ind, c in sorted(by_industry.items()):
        md.append(f"- **{ind}**: " + ", ".join(f"{k} ({v})" for k, v in c.most_common(6)))
    md += ["", "## Customers", "", "| Customer | Industry | Conversion | Events | Credits |", "| --- | --- | --- | --- | --- |"]
    md += [f"| [{c['name']}]({c['slug']}.md) | {c['industry'] or ''} | {c['conversion']} | {c['events']} | {c['credits']} |" for c in out["customers"]]
    (out_dir / "CUSTOMER_GRAPH.md").write_text("\n".join(md) + "\n")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slice", default="1/1", help="i/n: build the i-th of n slices of the customer list")
    ap.add_argument("--only", nargs="*", help="slugs to build")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--aggregate", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    custs = load_customers()
    if a.only:
        custs = [c for c in custs if c["slug"] in a.only]
    else:
        i, n = (int(x) for x in a.slice.split("/"))
        custs = custs[i - 1::n]
    for c in custs:
        try:
            g = build_customer(c, force=a.force)
            print(f"{c['slug']}: {len(g.events)} events, {g.credits} cr, errors={len(g.errors)}", file=sys.stderr)
        except Exception as e:  # noqa: BLE001
            print(f"{c['slug']}: FAILED {e}", file=sys.stderr)
    if a.aggregate:
        agg = aggregate()
        print(json.dumps({"n": agg["n_customers"], "classes": agg["classes"][:12]}, indent=2))


if __name__ == "__main__":
    main()
