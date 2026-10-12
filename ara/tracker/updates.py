"""Check a tracked company: gather candidate updates for the window, apply the relevance rules, persist.

Sources (cost per check, Crustdata credits; capped at TRACK_MAX_CREDITS per company):
  five screener detectors (ara.screener.detectors) for this one company
    new leader / platform / applied AI   person_search, 0.03 per matching leader (usually < 0.5 total)
    AI-first posts                       free count, then up to POSTS_PER_CHECK posts at 0.5 each (2.5 max)
    efficiency pressure                  company_search 0.03; for 7d/30d windows the weekly series, company_enrich 2
  other taxonomy classes, where the repo already researches them cheaply
    job posts (job_search, 0.03 per posting, JOB_LIMIT per class) for ai_tooling_in_jobs, modernization_program,
      devex_platform_org, applied_ai_team: quote cut from the posting and verified
    news on layoffs / hiring freezes / cost cuts (the watcher's efficiency news: Parallel or Exa when keyed, else
      Crustdata web search 1 + fetch 1 per page) and SEC 8-K / 10-Q RIF or restructuring language (EDGAR, free),
      both with quotes verified on the page
Typical check: 1-6 credits.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from ara.adapters.crustdata import and_, eq, gte, literal, lte, or_
from ara.researchers.signals import _contains_keyword, _iso_date, cut_quote, load_taxonomy, verify_quote
from ara.schemas import now_iso, stable_id
from ara.screener import catalog
from ara.screener.detectors import Budget, CreditCap, PartialResult, detect_many
from ara.screener.universe import Target, resolve_domain
from ara.tracker import relevance, store

log = logging.getLogger(__name__)

__all__ = ["JOB_CLASSES", "TRACK_MAX_CREDITS", "check_all", "check_company", "track_company", "updates_payload"]

TRACK_MAX_CREDITS = 15.0
POSTS_PER_CHECK = 5
JOB_LIMIT = 5
JOB_CLASSES = ["ai_tooling_in_jobs", "modernization_program", "devex_platform_org", "applied_ai_team"]
UPDATE_KEYS = ("id", "signal", "label", "title", "detail", "date", "source", "people", "relevance", "new")


def _label(signal: str) -> str:
    if signal in catalog.SIGNALS:
        return catalog.SIGNALS[signal]["label"]
    try:
        return load_taxonomy()[signal].label
    except Exception:  # noqa: BLE001
        return signal


# ------------------------------------------------------------------------------------------- tracking
def track_company(rep: str, domain: str, name: str | None = None, cd: Any = None) -> dict[str, Any]:
    """Resolve (free company_identify) and add to the rep's list. Any company, not only the Fortune 1000."""
    store.check_rep(rep)
    d = store.clean_domain(domain)
    t = resolve_domain(d, name=name, cd=cd)
    return store.add_tracked(rep, {"domain": t.domain, "name": name or t.name, "crustdata_company_id": t.company_id,
                                   "cd_name": t.cd_name, "linkedin_url": t.linkedin_url, "fortune_rank": t.rank,
                                   "industry": t.industry or None})


def _target(rep: str, domain: str, cd: Any = None) -> Target:
    row = store.get_tracked(rep, domain)
    if row and row.get("crustdata_company_id"):
        return Target(domain=row["domain"], name=row.get("name") or row["domain"], rank=row.get("fortune_rank"),
                      industry=row.get("industry") or "", company_id=row.get("crustdata_company_id"), cd_name=row.get("cd_name"),
                      linkedin_url=row.get("linkedin_url"))
    return resolve_domain(domain, name=(row or {}).get("name"), cd=cd)


# ------------------------------------------------------------------------------------------- candidates
def _uid(*parts: Any) -> str:
    return "u_" + stable_id(*parts)[:12]


def _from_hit(h: dict[str, Any], all_hits: list[dict[str, Any]]) -> dict[str, Any]:
    s = h["signal"]
    meta = dict(h.get("meta") or {})
    person = h.get("person")
    if s == "efficiency_pressure":
        kind, src_kind = "headcount", "crustdata.headcount"
        title = f"Headcount down {abs(meta.get('pct') or 0):.1f}%"
    elif s == "ai_native_mandate":
        kind, src_kind = "post", "linkedin.post"
        if h.get("quote"):
            title = f"{person['name']} posted about {meta.get('keyword') or 'AI-first engineering'}"
        else:
            meta["count_only"] = True
            title = f"{meta.get('posts_in_window')} employee posts about AI-first or coding agents"
        authors = {(x.get("person") or {}).get("linkedin") or (x.get("person") or {}).get("name")
                   for x in all_hits if x["signal"] == s and x.get("person")}
        meta["distinct_authors"] = len({a for a in authors if a})
        meta["quote_verified"] = True if h.get("quote") else None
    else:
        kind, src_kind = "leader", "crustdata.person"
        meta["status"] = h.get("status")
        if s == "new_leader_champion_role":
            title = f"New {person['title']}: {person['name']}"
        elif h.get("status") == "already_present":
            title = f"{person['name']} leads the team as {person['title']}"
        else:
            title = f"{person['name']} started as {person['title']}"
    people = [{k: person.get(k) for k in ("name", "title", "linkedin", "started_on", "seniority")}] if person else []
    return {"id": _uid(s, kind, h.get("url") or "", person.get("linkedin") if person else "", h.get("date") or ""),
            "signal": s, "label": _label(s), "kind": kind, "title": title, "detail": h.get("text") or "",
            "date": h.get("date"), "source": {"kind": src_kind, "url": h.get("url"), "quote": h.get("quote")},
            "people": people, "meta": meta}


def _jobs(t: Target, start: date, end: date, cd: Any, budget: Budget) -> list[dict[str, Any]]:
    if not t.company_id:
        return []
    tax = load_taxonomy()
    out = []
    seen: set[tuple[str, str]] = set()  # one update per (class, job title): the same role posted in five cities is one
    for key in JOB_CLASSES:
        sc = tax.get(key)
        if not sc:
            continue
        kws = sc.keywords[:5]
        filt = and_(eq("company.basic_info.company_id", int(t.company_id)), gte("metadata.date_added", start.isoformat()),
                    lte("metadata.date_added", end.isoformat()), or_(*[literal("content.description", k) for k in kws]))
        budget.spend_ok(JOB_LIMIT * 0.03)
        log.info("crustdata.job_search %s %s", t.domain, key)
        try:
            res = cd.job_search(filt, fields=["job_details.title", "job_details.url", "content.description", "metadata.date_added"],
                                limit=JOB_LIMIT, sorts=[{"field": "metadata.date_added", "order": "desc"}])
        except CreditCap:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("job_search %s %s: %s", t.domain, key, e)
            continue
        for j in res.get("job_listings") or []:
            jd = j.get("job_details") or {}
            desc = (j.get("content") or {}).get("description") or ""
            kw = _contains_keyword(desc, kws)
            quote = cut_quote(desc, kw) if kw else None
            title_key = " ".join((jd.get("title") or "").lower().split())
            if not jd.get("url") or not quote or (key, title_key) in seen:
                continue
            seen.add((key, title_key))
            d = _iso_date((j.get("metadata") or {}).get("date_added"))
            out.append({"id": _uid(key, "job", jd["url"]), "signal": key, "label": _label(key), "kind": "job",
                        "title": f"Job post '{jd.get('title') or 'untitled'}' mentions {kw}",
                        "detail": f"A {t.name} job posting dated {d} asks for {kw}.", "date": d,
                        "source": {"kind": "crustdata.job_post", "url": jd["url"], "quote": quote}, "people": [],
                        "meta": {"keyword": kw, "quote_verified": verify_quote(quote, desc), "job_title": jd.get("title") or ""}})
    return out


def _news_and_filings(t: Target) -> list[dict[str, Any]]:
    from ara.watcher import pipeline
    from ara.watcher.universe import Company
    st = pipeline.CompanyState(company=Company(rank=t.rank or 0, name=t.name, domain=t.domain, industry=t.industry or ""))
    out = []
    sc = pipeline._taxonomy_class()
    for label, fn in (("news", lambda: pipeline._news(st, sc)), ("filing", lambda: pipeline._filing(st))):
        try:
            items = fn()
        except Exception as e:  # noqa: BLE001
            log.warning("%s for %s failed: %s", label, t.domain, e)
            continue
        for ev in items:
            quote, kw = ev.get("quote") or "", ev.get("keyword") or ""
            out.append({"id": _uid("efficiency_pressure", ev["kind"], ev.get("url") or ""), "signal": "efficiency_pressure",
                        "label": _label("efficiency_pressure"), "kind": ev["kind"],
                        "title": ev.get("text") or label, "detail": f"{'Filing' if ev['kind'] == 'filing' else 'News'} mentions {kw}.",
                        "date": ev.get("date"), "source": {"kind": "sec.filing" if ev["kind"] == "filing" else "news",
                                                           "url": ev.get("url"), "quote": quote or None},
                        "people": [], "meta": {"keyword": kw, "quote_verified": True if quote else None,
                                               "denial": bool(quote and kw and pipeline.denies(quote, kw))}})
    return out


def gather(t: Target, start: date, end: date, cd: Any, budget: Budget, extra_sources: bool = True) -> tuple[list[dict[str, Any]], list[str]]:
    hits: list[dict[str, Any]] = []
    notes: list[str] = []
    for s in catalog.SIGNAL_KEYS:
        try:
            got = detect_many(s, [t], start, end, cd=cd, budget=budget, present_for={t.domain},
                              quote_posts=POSTS_PER_CHECK, min_posts=1)
        except PartialResult as e:
            got = e.hits
            notes.append(f"credit cap reached during {s}")
        except CreditCap:
            got = {}
            notes.append(f"credit cap reached before {s}")
        except Exception as e:  # noqa: BLE001
            log.warning("detector %s for %s failed: %s", s, t.domain, e)
            notes.append(f"{s} failed: {str(e)[:120]}")
            got = {}
        hits += got.get(t.domain, [])
    cands = [_from_hit(h, hits) for h in hits]
    if extra_sources:
        try:
            cands += _jobs(t, start, end, cd, budget)
        except CreditCap:
            notes.append("credit cap reached during job posts")
        cands += _news_and_filings(t)
    return cands, notes


# ------------------------------------------------------------------------------------------- check
def check_company(rep: str, domain: str, window: str = "30d", cd: Any = None, max_credits: float = TRACK_MAX_CREDITS,
                  extra_sources: bool = True, persist: bool = True) -> dict[str, Any]:
    from ara.adapters.crustdata import get_crustdata
    cd = cd or get_crustdata()
    days = catalog.window_days(window)
    t = _target(rep, domain, cd)
    end = date.today()
    start = end - timedelta(days=days)
    budget = Budget(cd, max_credits=max_credits)
    cands, notes = gather(t, start, end, cd, budget, extra_sources=extra_sources)
    shown, suppressed = relevance.evaluate(cands, start, end, store.previous_shown_ids(rep, t.domain))
    doc = {"domain": t.domain, "name": t.name, "window": window, "window_start": start.isoformat(),
           "window_end": end.isoformat(), "checked_at": now_iso(),
           "updates": [{k: u.get(k) for k in UPDATE_KEYS} for u in shown],
           "suppressed": suppressed, "rules_version": relevance.RULES_VERSION,
           "credits_used": round(budget.spent, 2), "notes": notes}
    if persist:
        store.save_check(rep, t.domain, doc)
    return doc


def updates_payload(doc: dict[str, Any]) -> dict[str, Any]:
    keys = ("domain", "name", "window", "checked_at", "updates", "suppressed", "rules_version")
    return {k: doc.get(k) for k in keys} | {"window_start": doc.get("window_start"), "window_end": doc.get("window_end"),
                                             "credits_used": doc.get("credits_used")}


def companies_payload(rep: str) -> list[dict[str, Any]]:
    out = []
    for c in store.list_tracked(rep):
        chk = store.load_check(rep, c["domain"]) or {}
        ups = chk.get("updates") or []
        top = ups[0] if ups else None
        out.append({"domain": c["domain"], "name": c.get("name"), "tracked_at": c.get("tracked_at"),
                    "last_checked": chk.get("checked_at"), "new_updates": sum(1 for u in ups if u.get("new")),
                    "top_update": {"title": top["title"], "date": top.get("date"), "signal": top["signal"]} if top else None})
    return out


def check_all(window: str = "30d", reps: list[str] | None = None, cd: Any = None, say: Any = None) -> dict[str, Any]:
    say = say or (lambda m: log.info("%s", m))
    summary: dict[str, Any] = {"checked": 0, "failed": 0, "credits": 0.0, "reps": {}}
    for rep in reps or store.list_reps():
        for c in store.list_tracked(rep):
            try:
                doc = check_company(rep, c["domain"], window=window, cd=cd)
                summary["checked"] += 1
                summary["credits"] += doc.get("credits_used") or 0
                n_new = sum(1 for u in doc["updates"] if u.get("new"))
                summary["reps"].setdefault(rep, []).append({"domain": c["domain"], "updates": len(doc["updates"]), "new": n_new})
                say(f"{rep} {c['domain']}: {len(doc['updates'])} updates ({n_new} new), {doc.get('credits_used')} credits")
            except Exception as e:  # noqa: BLE001
                summary["failed"] += 1
                say(f"{rep} {c['domain']}: failed {e}")
    summary["credits"] = round(summary["credits"], 2)
    return summary
