"""Screener runs: estimate, execute (async, one at a time, with progress and a hard credit cap), persist, list.

  context/screener/runs/<run_id>.json                         one document per run (params, status, progress, results)
  context/screener/cache/<window_end>/<window>/<signal>.json  {domain: {hits, present}} per detector result, so
                                                              re-running the same signals and window the same day
                                                              costs nothing (and costs only the new companies when the
                                                              universe grows)

Statuses: queued -> running -> done | failed | capped. "capped" means a paid call would have passed max_credits;
results then hold every company finished before the cap.
Order of signals inside a run: cheapest first (efficiency, new leader, applied AI, platform/devex, AI-first posts).
With match "all", each signal runs only on the companies that matched every signal before it.
"""
from __future__ import annotations

import json
import logging
import queue
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from ara.config import settings
from ara.schemas import now_iso, stable_id
from ara.screener import catalog, rank
from ara.screener.detectors import Budget, CreditCap, PartialResult, detect_many
from ara.screener.universe import Target, load_universe

log = logging.getLogger(__name__)

__all__ = ["DEFAULT_MAX_CREDITS", "RunParams", "estimate", "execute", "get_run", "list_runs", "start_run"]

SCREENER_DIR = settings.context_dir / "screener"
RUNS_DIR = SCREENER_DIR / "runs"
CACHE_DIR = SCREENER_DIR / "cache"
DEFAULT_MAX_CREDITS = 300.0
ORDER = ["efficiency_pressure", "new_leader_champion_role", "applied_ai_team", "devex_platform_org", "ai_native_mandate"]
PRESENT_SIGNALS = ("devex_platform_org", "applied_ai_team")
_REP = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")


@dataclass
class RunParams:
    signals: list[str] = field(default_factory=lambda: list(catalog.SIGNAL_KEYS))
    window: str = "90d"
    universe: str = "fortune1000"
    match: str = "any"
    max_credits: float = DEFAULT_MAX_CREDITS
    rep: str | None = None
    limit: int | None = None  # only the first N companies of the universe (Fortune rank order)

    def validate(self) -> RunParams:
        bad = [s for s in self.signals if s not in catalog.SIGNALS]
        if not self.signals or bad:
            raise ValueError(f"signals must be a non-empty subset of {catalog.SIGNAL_KEYS}; unknown {bad}")
        catalog.window_days(self.window)
        if self.universe not in ("fortune1000", "tracked", "researched"):
            raise ValueError("universe must be fortune1000 | tracked | researched")
        if self.match not in ("any", "all"):
            raise ValueError("match must be any | all")
        if self.max_credits < 0:
            raise ValueError("max_credits must be >= 0")
        if self.rep is not None and not _REP.match(self.rep):
            raise ValueError("invalid rep id")
        if self.universe == "tracked" and not self.rep:
            raise ValueError("universe 'tracked' needs a rep")
        self.signals = [s for s in catalog.SIGNAL_KEYS if s in self.signals]
        return self

    def to_dict(self) -> dict[str, Any]:
        return {"signals": self.signals, "window": self.window, "universe": self.universe, "match": self.match,
                "max_credits": self.max_credits, "rep": self.rep, "limit": self.limit}


# ------------------------------------------------------------------------------------------- result cache
def _cache_path(signal: str, window: str, end: date, root: Path | None = None) -> Path:
    return Path(root or CACHE_DIR) / end.isoformat() / window / f"{signal}.json"


def load_cache(signal: str, window: str, end: date) -> dict[str, dict[str, Any]]:
    p = _cache_path(signal, window, end)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_cache(signal: str, window: str, end: date, data: dict[str, dict[str, Any]]) -> None:
    p = _cache_path(signal, window, end)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")


# ------------------------------------------------------------------------------------------- estimate
_CALLS_WHAT = {
    "new_leader_champion_role": "person_search, up to 50 companies per call: engineering VP / Director / CXO started in window; 0.03 per leader returned",
    "applied_ai_team": "person_search, up to 50 companies per call: leaders with applied AI keywords in headline or title; 0.03 per leader returned",
    "devex_platform_org": "person_search, up to 50 companies per call: leaders with platform / developer experience keywords; 0.03 per leader returned",
    "ai_native_mandate": "social_post_search per company: free count (limit 0), then one 0.5-credit quote post for companies with 2+ posts",
    "efficiency_pressure": "company_search, 50 companies per call: headcount growth; 0.03 per company (7d/30d: + 2 per weekly series for 1-month decliners)",
}


def estimate(params: RunParams, targets: list[Target] | None = None, end: date | None = None) -> dict[str, Any]:
    params.validate()
    end = end or date.today()
    targets = targets if targets is not None else load_universe(params.universe, rep=params.rep, limit=params.limit, resolve=False)
    calls, total_pairs, cached_pairs, credits = [], 0, 0, 0.0
    for s in params.signals:
        cache = load_cache(s, params.window, end)
        todo = [t for t in targets if t.domain not in cache]
        total_pairs += len(targets)
        cached_pairs += len(targets) - len(todo)
        c = sum(catalog.credits_per_company(s, params.window, t.rank) for t in todo)
        credits += c
        calls.append({"signal": s, "what": _CALLS_WHAT[s], "companies": len(todo), "credits": round(c, 2)})
    return {"companies": len(targets), "credits_estimate": round(credits, 1),
            "cached_share": round(cached_pairs / total_pairs, 3) if total_pairs else 0.0, "calls": calls}


# ------------------------------------------------------------------------------------------- persistence
def _run_path(run_id: str) -> Path:
    if not re.match(r"^[A-Za-z0-9_-]{1,80}$", run_id or ""):
        raise ValueError("invalid run id")
    return RUNS_DIR / f"{run_id}.json"


def save_run(doc: dict[str, Any]) -> None:
    p = _run_path(doc["run_id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    tmp.replace(p)


_active: set[str] = set()
_queue: queue.Queue[str] = queue.Queue()
_worker: threading.Thread | None = None
_wlock = threading.Lock()


def get_run(run_id: str) -> dict[str, Any] | None:
    p = _run_path(run_id)
    if not p.exists():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if doc.get("status") in ("queued", "running") and run_id not in _active:
        doc.update(status="failed", error="interrupted: the API process restarted before the run finished",
                   finished_at=doc.get("finished_at") or now_iso())
    return doc


def list_runs(rep: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    out = []
    if not RUNS_DIR.is_dir():
        return out
    for p in RUNS_DIR.glob("*.json"):
        doc = get_run(p.stem)
        if not doc or (rep and (doc.get("params") or {}).get("rep") != rep):
            continue
        res = doc.get("results") or []
        out.append({"run_id": doc["run_id"], "status": doc.get("status"), "params": doc.get("params"),
                    "progress": doc.get("progress"), "counts": {"companies": doc.get("companies"), "matched": len(res)},
                    "credits_used": doc.get("credits_used"), "started_at": doc.get("started_at"),
                    "finished_at": doc.get("finished_at"), "top": [r["name"] for r in res[:3]]})
    out.sort(key=lambda r: r.get("started_at") or r.get("finished_at") or "", reverse=True)
    return out[:limit]


# ------------------------------------------------------------------------------------------- execution
def _flags(rep: str | None, domains: list[str]) -> tuple[set[str], set[str]]:
    try:
        from ara.watcher.store import _researched_domains
        researched = _researched_domains(domains)
    except Exception:  # noqa: BLE001
        researched = set()
    tracked: set[str] = set()
    if rep:
        try:
            from ara.tracker.store import list_tracked
            tracked = {c["domain"] for c in list_tracked(rep)}
        except Exception:  # noqa: BLE001
            tracked = set()
    return researched, tracked


def refresh_flags(doc: dict[str, Any]) -> dict[str, Any]:
    """Recompute `researched` / `tracked` on the results at read time (a company tracked after the run shows as tracked)."""
    res = doc.get("results") or []
    if res:
        researched, tracked = _flags((doc.get("params") or {}).get("rep"), [r["domain"] for r in res])
        for r in res:
            r["researched"] = r["domain"] in researched or bool(r.get("researched"))
            r["tracked"] = r["domain"] in tracked
    return doc


def new_run_doc(params: RunParams) -> dict[str, Any]:
    params.validate()
    rid = f"scr_{time.strftime('%Y%m%d%H%M%S')}_{stable_id(json.dumps(params.to_dict(), sort_keys=True), time.time())[:6]}"
    return {"run_id": rid, "status": "queued", "progress": {"done": 0, "total": 0}, "params": params.to_dict(),
            "window_start": None, "window_end": None, "companies": None, "credits_used": 0.0, "started_at": None,
            "finished_at": None, "error": None, "notes": [], "results": []}


def execute(doc: dict[str, Any], cd: Any = None, persist: bool = True, say: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Run synchronously, updating `doc` (and its file when persist) as it goes. Returns the finished doc."""
    from ara.adapters.crustdata import get_crustdata
    say = say or (lambda m: log.info("%s", m))
    p = RunParams(**doc["params"]).validate()
    cd = cd or get_crustdata()
    budget = Budget(cd, max_credits=p.max_credits)
    days = catalog.window_days(p.window)
    end = date.today()
    start = end - timedelta(days=days)
    doc.update(status="running", started_at=now_iso(), window_start=start.isoformat(), window_end=end.isoformat())
    last_save = [0.0]

    def flush(force: bool = False) -> None:
        doc["credits_used"] = round(budget.spent, 2)
        if persist and (force or time.time() - last_save[0] > 2):
            last_save[0] = time.time()
            save_run(doc)

    def advance(n: int) -> None:
        doc["progress"]["done"] = min(doc["progress"]["total"], doc["progress"]["done"] + n)
        flush()

    try:
        targets = load_universe(p.universe, rep=p.rep, limit=p.limit, resolve=True, cd=cd)
        doc["companies"] = len(targets)
        signals = [s for s in ORDER if s in p.signals]
        doc["progress"] = {"done": 0, "total": len(targets) * len(signals)}
        flush(force=True)
        say(f"screener {doc['run_id']}: {len(targets)} companies, signals {signals}, window {p.window}, cap {p.max_credits}")
        hits: dict[str, dict[str, list[dict[str, Any]]]] = {}
        caches: dict[str, dict[str, dict[str, Any]]] = {}
        candidates = list(targets)
        capped = False
        by_sig: dict[str, float] = doc.setdefault("credits_by_signal", {})
        for s in signals:
            if p.match == "all" and hits:
                keep = [t for t in candidates if all(hits[x].get(t.domain) for x in hits)]
                advance(len(candidates) - len(keep))
                candidates = keep
            cache = caches[s] = load_cache(s, p.window, end)
            todo = [t for t in candidates if t.domain not in cache]
            say(f"  {s}: {len(candidates) - len(todo)} cached, {len(todo)} to check, spent {budget.spent:.2f}")
            new: dict[str, list[dict[str, Any]]] = {}
            done_all = True
            if todo:
                prog = advance if s == "ai_native_mandate" else None
                try:
                    new = detect_many(s, todo, start, end, cd=cd, budget=budget, progress=prog)
                except PartialResult as e:
                    new, done_all, capped = e.hits, False, True
                except CreditCap:
                    done_all, capped = False, True
                for t in todo:
                    if done_all or t.domain in new:
                        cache[t.domain] = {"hits": new.get(t.domain, []), "present": False}
                save_cache(s, p.window, end, cache)
            by_sig[s] = round(budget.spent - sum(by_sig.values()), 3)
            # ai_native_mandate advances per company as it counts posts; the rest advance once per signal
            advance(len(candidates) - (len(todo) if s == "ai_native_mandate" else 0))
            hits[s] = {d: rec.get("hits") or [] for d, rec in cache.items() if rec.get("hits")}
            if capped:
                doc["notes"].append(f"credit cap {p.max_credits} reached during {s}; later signals were not run")
                break
        if not capped and days >= 180:
            matched_any = {d for s in hits for d in hits[s]}
            for s in [x for x in PRESENT_SIGNALS if x in signals]:
                others = {d for x in hits if x != s for d in hits[x]} if len(signals) > 1 else matched_any
                cache = caches[s]
                todo = [t for t in candidates if t.domain in others and not (cache.get(t.domain) or {}).get("hits")
                        and not (cache.get(t.domain) or {}).get("present")]
                if not todo:
                    continue
                say(f"  {s}: already-present check for {len(todo)} companies matched elsewhere")
                try:
                    new = detect_many(s, todo, start, end, cd=cd, budget=budget, present_for={t.domain for t in todo}, skip_new=True)
                except CreditCap:
                    capped = True
                    new = {}
                    doc["notes"].append(f"credit cap reached during the already-present check for {s}")
                for t in todo:
                    if t.domain in new or not capped:
                        cache[t.domain] = {"hits": new.get(t.domain, []), "present": True}
                save_cache(s, p.window, end, cache)
                by_sig[f"{s}:present"] = round(budget.spent - sum(by_sig.values()), 3)
                hits[s] = {d: rec.get("hits") or [] for d, rec in cache.items() if rec.get("hits")}
                if capped:
                    break
        researched, tracked = _flags(p.rep, [t.domain for t in targets])
        doc["results"] = rank.rank_rows(targets, hits, p.signals, p.match, end, days, researched, tracked)
        doc["status"] = "capped" if capped else "done"
        if not capped:
            doc["progress"]["done"] = doc["progress"]["total"]
    except Exception as e:  # noqa: BLE001
        log.exception("screener run %s failed", doc.get("run_id"))
        doc.update(status="failed", error=str(e)[:500])
    doc["finished_at"] = now_iso()
    flush(force=True)
    say(f"screener {doc['run_id']}: {doc['status']}, {len(doc['results'])} companies matched, {doc['credits_used']} credits")
    return doc


def _work() -> None:
    while True:
        rid = _queue.get()
        try:
            doc = get_run(rid) if rid in _active else None
            if doc is not None:
                doc["status"] = "queued"
                execute(doc)
        finally:
            _active.discard(rid)
            _queue.task_done()


def start_run(params: RunParams) -> dict[str, Any]:
    """Queue a run on the background worker (one run at a time, so the credit cap and rate limits hold)."""
    global _worker
    doc = new_run_doc(params)
    _active.add(doc["run_id"])
    save_run(doc)
    with _wlock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, daemon=True, name="screener-worker")
            _worker.start()
    _queue.put(doc["run_id"])
    return {"run_id": doc["run_id"], "status": doc["status"]}


def wait(run_id: str, timeout: float = 60.0) -> dict[str, Any] | None:
    """Test helper: block until a queued run leaves queued/running."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        doc = get_run(run_id)
        if doc and doc.get("status") not in ("queued", "running"):
            return doc
        time.sleep(0.05)
    return get_run(run_id)
