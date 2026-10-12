"""Run one deal pattern (context/signals/patterns.json) over a universe of companies and say which ones show it now,
with the dated events that satisfy it.

Universes
  watchlist    the watcher's latest refresh (context/watchlist/latest.json), hottest first; ids and 180-day headcount
               come from that file, so headcount features cost nothing
  fortune1000  the same file in Fortune-rank order
  domains      an explicit list; ids through the free company_identify

Detectors (the dossier definitions, window-aware; every paid call goes through the credit cap):
  new_leader_champion_role / new_cto_cio / devex_platform_org / applied_ai_team
               one person_search per 50 companies: VP / Director / CXO in Engineering & Technology (or any CXO)
               whose current role started inside the window; the title is classified with customer_graph's
               EXEC_RX / CHAMPION_RX exactly as the dossiers do. 0.03 cr per leader returned.
  ai_native_mandate, modernization_program
               social_post_search per company: a free count (limit 0) on the taxonomy keywords, then one 0.5-credit
               quote post (the earliest in the window) when the count is positive. The quote is cut by code.
  headcount_cut / headcount_growth / efficiency_pressure
               the watcher's cached 180-day headcount change and its dated news / filing evidence (free). Only
               filled for companies on the watchlist; others are not checked for these (noted in the result).
  job-post features (oncall_toil, repo_estate_multi_scm, test_quality_push, data_platform_migration, security_backlog,
               ai_tooling_in_jobs, version_upgrade_wave, regulatory_code_change, outsourcing_spend)
               job_search per company (0.03 cr per post, 30 posts), classified with customer_graph._classify_text.
               Only run when the pattern asks for one of them.
The match rule is patterns.match_pattern, the same code the analysis used.

Jobs run on a background thread, one at a time, persisted to context/signals/pattern_screens/<id>.json.
"""
from __future__ import annotations

import json
import logging
import queue
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from ara.adapters.crustdata import and_, between, eq, gte, in_, literal, lte, or_
from ara.config import settings
from ara.schemas import now_iso, stable_id
from ara.signals import patterns as P
from ara.signals.customer_graph import ASSISTANT_RX, CHAMPION_RX, EXEC_RX, LEADER_SENIORITY, SUPPORT_RX, _classify_text
from ara.researchers.signals import cut_quote, load_taxonomy, verify_quote

log = logging.getLogger(__name__)

__all__ = ["SCREENS_DIR", "UNIVERSES", "ScreenParams", "execute", "get_screen", "list_screens", "load_targets", "start_screen"]

SCREENS_DIR = settings.context_dir / "signals" / "pattern_screens"
UNIVERSES = ("watchlist", "fortune1000", "domains")
DEFAULT_MAX_CREDITS = 40.0
ID_CHUNK = 50
PAGE = 100
MAX_PAGES = 6
PERSON_ROW, POST_ROW, JOB_ROW = 0.03, 0.5, 0.03
JOB_LIMIT = 30
CO = "experience.employment_details.current."
PEOPLE_FIELDS = ["crustdata_person_id", "basic_profile.name", "basic_profile.normalized_title", "social_handles.professional_network_identifier",
                 CO + "crustdata_company_id", CO + "title", CO + "start_date", CO + "seniority_level"]
POST_KEYWORDS = {"ai_native_mandate": ["AI-first", "coding agents", "AI-native", "AI agents", "agentic"],
                 "modernization_program": ["COBOL", "mainframe", "legacy modernization", "modernization program", "application modernization"]}
JOB_FEATURES = {"oncall_toil", "repo_estate_multi_scm", "test_quality_push", "data_platform_migration", "security_backlog", "ai_tooling_in_jobs",
                "version_upgrade_wave", "regulatory_code_change", "outsourcing_spend", "modernization_program"}
LEADER_FEATURES = {"new_leader_champion_role", "new_cto_cio", "devex_platform_org", "applied_ai_team"}
WATCHER_FEATURES = {"headcount_cut", "headcount_growth", "efficiency_pressure"}
_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class CreditCap(RuntimeError):
    pass


@dataclass
class Budget:
    cd: Any
    max_credits: float
    start: float = 0.0

    def __post_init__(self) -> None:
        self.start = float(self.cd.ledger.crustdata_credits)

    @property
    def spent(self) -> float:
        return float(self.cd.ledger.crustdata_credits) - self.start

    def ok(self, worst_case: float) -> None:
        if self.spent + worst_case > self.max_credits + 1e-9:
            raise CreditCap(f"spent {self.spent:.2f}, next call up to {worst_case:.2f}, cap {self.max_credits:.2f}")


@dataclass
class Target:
    domain: str
    name: str
    company_id: int | None = None
    rank: int | None = None
    industry: str = ""
    watch: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScreenParams:
    pattern_id: str
    universe: str = "watchlist"
    limit: int = 25
    domains: list[str] = field(default_factory=list)
    max_credits: float = DEFAULT_MAX_CREDITS
    window_days: int | None = None
    rep: str | None = None

    def validate(self, doc: dict[str, Any] | None = None) -> ScreenParams:
        doc = doc or P.load_patterns()
        if not any(p["id"] == self.pattern_id for p in doc.get("patterns") or []):
            raise ValueError(f"unknown pattern {self.pattern_id!r}")
        if self.universe not in UNIVERSES:
            raise ValueError(f"universe must be one of {UNIVERSES}")
        if self.universe == "domains" and not self.domains:
            raise ValueError("universe 'domains' needs a list of domains")
        if not (1 <= self.limit <= 500):
            raise ValueError("limit must be 1..500")
        if self.max_credits < 0:
            raise ValueError("max_credits must be >= 0")
        self.domains = [d.strip().lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").split("/")[0] for d in self.domains if d.strip()]
        return self

    def to_dict(self) -> dict[str, Any]:
        return {"pattern_id": self.pattern_id, "universe": self.universe, "limit": self.limit, "domains": self.domains,
                "max_credits": self.max_credits, "window_days": self.window_days, "rep": self.rep}


# ------------------------------------------------------------------------------------------- universe
def load_targets(params: ScreenParams, cd: Any = None) -> list[Target]:
    try:
        from ara.watcher.store import load_latest
        rows = (load_latest() or {}).get("companies") or []
    except Exception:  # noqa: BLE001
        rows = []
    by_dom = {c.get("domain"): c for c in rows if c.get("domain")}

    def tgt(c: dict[str, Any]) -> Target:
        return Target(domain=c["domain"], name=c.get("name") or c["domain"], company_id=((c.get("_detail") or {}).get("crustdata_company_id")),
                      rank=c.get("fortune_rank"), industry=c.get("industry") or "", watch=c)

    if params.universe == "watchlist":
        rows = sorted(rows, key=lambda c: (-(c.get("score") or 0), c.get("fortune_rank") or 10_000))
        return [tgt(c) for c in rows[:params.limit]]
    if params.universe == "fortune1000":
        rows = sorted(rows, key=lambda c: c.get("fortune_rank") or 10_000)
        return [tgt(c) for c in rows[:params.limit]]
    out = [tgt(by_dom[d]) if d in by_dom else Target(domain=d, name=d) for d in params.domains[:params.limit]]
    need = [t for t in out if not t.company_id]
    if need:
        from ara.adapters.crustdata import get_crustdata
        cd = cd or get_crustdata()
        for i in range(0, len(need), 20):
            chunk = need[i:i + 20]
            try:
                res = cd.identify_by("domains", [t.domain for t in chunk])
            except Exception as e:  # noqa: BLE001
                log.warning("identify failed: %s", e)
                continue
            by = {str(r.get("matched_on") or "").lower().removeprefix("www."): r for r in res or []}
            for t in chunk:
                m = (by.get(t.domain) or {}).get("matches") or []
                if m:
                    cdata = m[0].get("company_data") or {}
                    t.company_id = int(cdata.get("crustdata_company_id") or 0) or None
                    t.name = (cdata.get("basic_info") or {}).get("name") or t.name
    return out


# ------------------------------------------------------------------------------------------- detectors
def _ev(feature: str, d: str, title: str, url: str | None, source: str, **meta: Any) -> P.Ev:
    return P.Ev(feature=feature, date=d[:10], title=title[:200], url=url, source=source, cls=feature, days_before=0, meta=meta)


def _leaders(targets: list[Target], start: date, end: date, cd: Any, budget: Budget, out: dict[str, dict[str, list[P.Ev]]]) -> None:
    for i in range(0, len(targets), ID_CHUNK):
        chunk = [t for t in targets[i:i + ID_CHUNK] if t.company_id]
        if not chunk:
            continue
        by_id = {int(t.company_id): t for t in chunk}  # type: ignore[arg-type]
        filt = and_(in_(CO + "company_id", list(by_id)), in_(CO + "seniority_level", LEADER_SENIORITY),
                    between(CO + "start_date", start.replace(day=1).isoformat(), end.isoformat()),
                    or_(eq("basic_profile.normalized_title.department", "Engineering & Technology"), eq(CO + "seniority_level", "CXO")))
        cursor = None
        for _ in range(MAX_PAGES):
            budget.ok(PAGE * PERSON_ROW)
            log.info("crustdata.person_search leaders in window, %d companies", len(by_id))
            res = cd.person_search(filt, fields=PEOPLE_FIELDS, limit=PAGE, cursor=cursor)
            for p in res.get("profiles") or []:
                for cur in ((p.get("experience") or {}).get("employment_details") or {}).get("current") or []:
                    try:
                        t = by_id.get(int(cur.get("crustdata_company_id") or 0))
                    except (TypeError, ValueError):
                        t = None
                    sd = str(cur.get("start_date") or "")[:10]
                    if not t or not sd or cur.get("seniority_level") not in LEADER_SENIORITY:
                        continue
                    title = cur.get("title") or ""
                    if ASSISTANT_RX.search(title) or SUPPORT_RX.search(title):
                        continue
                    nt = (p.get("basic_profile") or {}).get("normalized_title") or {}
                    in_eng = nt.get("department") == "Engineering & Technology"
                    if EXEC_RX.search(title):
                        feats = ["new_leader_champion_role", "new_cto_cio"]
                    elif CHAMPION_RX.search(title) or CHAMPION_RX.search(nt.get("sub_department") or ""):
                        feats = ["new_leader_champion_role", "applied_ai_team" if re.search(r"\bai\b|machine learning|\bml\b", f"{title} {nt.get('sub_department') or ''}", re.I) else "devex_platform_org"]
                    elif in_eng:
                        feats = ["new_leader_champion_role"]
                    else:
                        continue
                    name = (p.get("basic_profile") or {}).get("name") or "A leader"
                    url = ((p.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url")
                    for f in feats:
                        out.setdefault(t.domain, {}).setdefault(f, []).append(_ev(f, sd, f"{name}: {title}", url, "hires", seniority=cur.get("seniority_level")))
            cursor = res.get("next_cursor")
            if not cursor or not res.get("profiles"):
                break


def _posts(feature: str, t: Target, start: date, end: date, cd: Any, budget: Budget) -> list[P.Ev]:
    kws = POST_KEYWORDS[feature]
    filt = and_(eq("actor.company_name", t.name), gte("date_posted", start.isoformat()), lte("date_posted", end.isoformat()),
                or_(*[literal("text", k) for k in kws]))
    log.info("crustdata.social_post_search count %s %s", feature, t.domain)
    res = cd.social_post_search(filt, fields=["share_url"], limit=0)
    n = int(res.get("total_count") or 0)
    if n <= 0:
        return []
    budget.ok(POST_ROW)
    res = cd.social_post_search(filt, fields=["share_url", "date_posted", "text", "actor.name", "actor.title"], limit=1,
                                sorts=[{"field": "date_posted", "order": "asc"}])
    out = []
    for p in res.get("posts") or []:
        text, a = p.get("text") or "", p.get("actor") or {}
        kw = next((k for k in kws if k.lower() in text.lower()), kws[0])
        q = cut_quote(text, kw)
        q = q if q and verify_quote(q, text) else None
        out.append(_ev(feature, str(p.get("date_posted") or "")[:10], f"{a.get('name') or 'An employee'} ({a.get('title') or ''}) posted about {kw}",
                       p.get("share_url"), "posts", quote=q, posts_in_window=n))
    return out


def _jobs(t: Target, start: date, end: date, cd: Any, budget: Budget, tax: dict) -> dict[str, list[P.Ev]]:
    if not t.company_id:
        return {}
    budget.ok(JOB_LIMIT * JOB_ROW)
    filt = and_(eq("company.basic_info.company_id", int(t.company_id)), gte("metadata.date_added", start.isoformat()))
    log.info("crustdata.job_search %s", t.domain)
    res = cd.job_search(filt, fields=["job_details.title", "job_details.url", "content.description", "metadata.date_added"], limit=JOB_LIMIT,
                        sorts=[{"field": "metadata.date_added", "order": "asc"}])
    out: dict[str, list[P.Ev]] = {}
    for j in res.get("job_listings") or []:
        added = str((j.get("metadata") or {}).get("date_added") or "")[:10]
        if not added or added > end.isoformat():
            continue
        title = (j.get("job_details") or {}).get("title") or ""
        text = f"{title}\n{(j.get('content') or {}).get('description') or ''}"
        for cls, kw in _classify_text(text, tax, title=title, source="jobs")[:2]:
            if cls in P.FEATURES:
                q = cut_quote(text, kw) or title
                out.setdefault(cls, []).append(_ev(cls, added, f"Job post: {title}", (j.get("job_details") or {}).get("url"), "jobs", keyword=kw, quote=q))
    return out


def _watcher(t: Target, start: date, end: date) -> dict[str, list[P.Ev]]:
    w = t.watch or {}
    out: dict[str, list[P.Ev]] = {}
    hc = w.get("headcount") or {}
    pct = hc.get("d180_pct")
    as_of = str((w.get("_detail") or {}).get("as_of") or end.isoformat())[:10]
    url = next((e.get("url") for e in w.get("evidence") or [] if e.get("kind") == "headcount" and e.get("url")), None)
    if pct is not None and start.isoformat() <= as_of <= end.isoformat():
        if float(pct) <= -3:
            out["headcount_cut"] = [_ev("headcount_cut", as_of, f"Total headcount {float(pct):+.1f}% over 180 days (to {hc.get('now')})", url, "headcount", pct=pct)]
        elif float(pct) >= 8:
            out["headcount_growth"] = [_ev("headcount_growth", as_of, f"Total headcount {float(pct):+.1f}% over 180 days (to {hc.get('now')})", url, "headcount", pct=pct)]
    for e in w.get("evidence") or []:
        d = str(e.get("date") or "")[:10]
        if e.get("kind") in ("news", "filing") and d and start.isoformat() <= d <= end.isoformat():
            out.setdefault("efficiency_pressure", []).append(_ev("efficiency_pressure", d, e.get("text") or "Efficiency pressure", e.get("url"), e["kind"], quote=e.get("quote")))
    for rows in out.values():
        rows.sort(key=lambda x: x.date)
    return out


# ------------------------------------------------------------------------------------------- run
def _pattern(doc: dict[str, Any], pid: str) -> dict[str, Any]:
    return next(p for p in doc["patterns"] if p["id"] == pid)


def evaluate(targets: list[Target], pattern: dict[str, Any], start: date, end: date, cd: Any, budget: Budget,
             say: Any = None, progress: Any = None) -> tuple[list[dict[str, Any]], dict[str, dict[str, list[P.Ev]]], bool]:
    """(rows, events per domain, capped). Cheapest detectors first; a company that cannot match after a step is skipped."""
    feats = list(pattern["features"])
    tax = load_taxonomy()
    events: dict[str, dict[str, list[P.Ev]]] = {t.domain: {} for t in targets}
    capped = False
    for t in targets:  # free
        if feats and set(feats) & WATCHER_FEATURES:
            events[t.domain].update(_watcher(t, start, end))
    try:
        if set(feats) & LEADER_FEATURES:
            _leaders(targets, start, end, cd, budget, events)
        need_posts = [f for f in feats if f in POST_KEYWORDS]
        need_jobs = [f for f in feats if f in JOB_FEATURES and f not in POST_KEYWORDS] or ([f for f in feats if f in JOB_FEATURES] if not need_posts else [])
        for i, t in enumerate(targets):
            # skip companies that already cannot match (a required leader feature is missing)
            missing_fixed = [f for f in feats if f in LEADER_FEATURES | WATCHER_FEATURES and not events[t.domain].get(f)]
            if missing_fixed and not (set(missing_fixed) & WATCHER_FEATURES and not t.watch):
                if progress:
                    progress(1)
                continue
            for f in need_posts:
                try:
                    evs = _posts(f, t, start, end, cd, budget)
                except CreditCap:
                    raise
                except Exception as e:  # noqa: BLE001
                    log.warning("%s posts %s: %s", t.domain, f, e)
                    evs = []
                if evs:
                    events[t.domain].setdefault(f, []).extend(evs)
            if need_jobs and all(events[t.domain].get(f) for f in feats if f in LEADER_FEATURES | set(need_posts)):
                try:
                    for f, evs in _jobs(t, start, end, cd, budget, tax).items():
                        events[t.domain].setdefault(f, []).extend(evs)
                except CreditCap:
                    raise
                except Exception as e:  # noqa: BLE001
                    log.warning("%s jobs: %s", t.domain, e)
            if progress:
                progress(1)
    except CreditCap as e:
        capped = True
        if say:
            say(f"credit cap: {e}")
    rows = []
    for t in targets:
        evs = events[t.domain]
        for lst in evs.values():
            lst.sort(key=lambda x: x.date)
        m = P.match_pattern(evs, feats, bool(pattern.get("ordered")), int(pattern.get("gap_days") or P.GAP_DAYS))
        if not m:
            continue
        rows.append({"domain": t.domain, "name": t.name, "fortune_rank": t.rank, "industry": t.industry, "pattern_id": pattern["id"],
                     "matched_on": max(e.date for e in m),
                     "events": [{"feature": e.feature, "label": P.FEATURES[e.feature][0], "date": e.date, "title": e.title, "url": e.url,
                                 "source": e.source, "quote": (e.meta or {}).get("quote")} for e in m],
                     "features_present": sorted(evs),
                     "headcount_checked": bool(t.watch)})
    rows.sort(key=lambda r: (r["matched_on"], -(r["fortune_rank"] or 0)), reverse=True)
    return rows, events, capped


# ------------------------------------------------------------------------------------------- jobs (persisted)
def _path(job_id: str) -> Path:
    if not _ID.match(job_id or ""):
        raise ValueError("invalid screen id")
    return SCREENS_DIR / f"{job_id}.json"


def _save(doc: dict[str, Any]) -> None:
    p = _path(doc["id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    tmp.replace(p)


_active: set[str] = set()
_queue: queue.Queue[str] = queue.Queue()
_worker: threading.Thread | None = None
_lock = threading.Lock()


def get_screen(job_id: str) -> dict[str, Any] | None:
    p = _path(job_id)
    if not p.exists():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if doc.get("status") in ("queued", "running") and job_id not in _active:
        doc.update(status="failed", error="interrupted: the API restarted before the screen finished")
    return doc


def list_screens(limit: int = 20, rep: str | None = None) -> list[dict[str, Any]]:
    if not SCREENS_DIR.is_dir():
        return []
    out = []
    for p in SCREENS_DIR.glob("*.json"):
        d = get_screen(p.stem)
        if not d or (rep and (d.get("params") or {}).get("rep") not in (None, rep)):
            continue
        out.append({k: d.get(k) for k in ("id", "status", "params", "pattern_name", "started_at", "finished_at", "companies", "credits_used", "progress")}
                   | {"matched": len(d.get("results") or [])})
    out.sort(key=lambda r: r.get("started_at") or "", reverse=True)
    return out[:limit]


def new_doc(params: ScreenParams, doc: dict[str, Any] | None = None) -> dict[str, Any]:
    params.validate(doc)
    pat = _pattern(doc or P.load_patterns(), params.pattern_id)
    jid = f"pat_{time.strftime('%Y%m%d%H%M%S')}_{stable_id(json.dumps(params.to_dict(), sort_keys=True), time.time())[:6]}"
    return {"id": jid, "status": "queued", "params": params.to_dict(), "pattern_name": pat["name"], "pattern": pat, "progress": {"done": 0, "total": 0},
            "window_start": None, "window_end": None, "companies": None, "credits_used": 0.0, "started_at": None, "finished_at": None,
            "error": None, "notes": [], "results": []}


def execute(doc: dict[str, Any], cd: Any = None, persist: bool = True, say: Any = None) -> dict[str, Any]:
    from ara.adapters.crustdata import get_crustdata
    say = say or (lambda m: log.info("%s", m))
    p = ScreenParams(**doc["params"])
    cd = cd or get_crustdata()
    pat = doc["pattern"]
    days = int(p.window_days or pat.get("window_days") or P.WINDOW_DAYS)
    end = date.today()
    start = end - timedelta(days=days)
    budget = Budget(cd, p.max_credits)
    doc.update(status="running", started_at=now_iso(), window_start=start.isoformat(), window_end=end.isoformat())
    last = [0.0]

    def flush(force: bool = False) -> None:
        doc["credits_used"] = round(budget.spent, 2)
        if persist and (force or time.time() - last[0] > 2):
            last[0] = time.time()
            _save(doc)

    def advance(n: int) -> None:
        doc["progress"]["done"] = min(doc["progress"]["total"], doc["progress"]["done"] + n)
        flush()

    try:
        targets = load_targets(p, cd=cd)
        doc["companies"] = len(targets)
        doc["progress"] = {"done": 0, "total": len(targets)}
        flush(force=True)
        say(f"pattern screen {doc['id']}: {pat['name']} over {len(targets)} companies ({p.universe}), window {days}d, cap {p.max_credits}")
        rows, _events, capped = evaluate(targets, pat, start, end, cd, budget, say=say, progress=advance)
        doc["results"] = rows
        if set(pat["features"]) & WATCHER_FEATURES and any(not t.watch for t in targets):
            doc["notes"].append("headcount and efficiency features are read from the watchlist refresh; companies outside it were not checked for them")
        doc["status"] = "capped" if capped else "done"
        if capped:
            doc["notes"].append(f"credit cap {p.max_credits} reached; companies checked before the cap are included")
        else:
            doc["progress"]["done"] = doc["progress"]["total"]
    except Exception as e:  # noqa: BLE001
        log.exception("pattern screen %s failed", doc.get("id"))
        doc.update(status="failed", error=str(e)[:500])
    doc["finished_at"] = now_iso()
    flush(force=True)
    say(f"pattern screen {doc['id']}: {doc['status']}, {len(doc['results'])} matched, {doc['credits_used']} credits")
    return doc


def _work() -> None:
    while True:
        jid = _queue.get()
        try:
            doc = get_screen(jid) if jid in _active else None
            if doc is not None:
                execute(doc)
        finally:
            _active.discard(jid)
            _queue.task_done()


def start_screen(params: ScreenParams) -> dict[str, Any]:
    global _worker
    doc = new_doc(params)
    _active.add(doc["id"])
    _save(doc)
    with _lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, daemon=True, name="pattern-screen-worker")
            _worker.start()
    _queue.put(doc["id"])
    return {"id": doc["id"], "status": doc["status"]}


def wait(job_id: str, timeout: float = 60.0) -> dict[str, Any] | None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        d = get_screen(job_id)
        if d and d.get("status") not in ("queued", "running"):
            return d
        time.sleep(0.05)
    return get_screen(job_id)
