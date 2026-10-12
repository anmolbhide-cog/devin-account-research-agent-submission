"""Deep enrichment of a sampled account (samples/<domain>/*.json), one phase at a time, with a credit ledger.

Phases (run in this order, or one at a time with --phase):
  profiles   full person_enrich for every contact (photo, headline, about, career, schools, skills, followers)
  contacts   business email and phone for every contact and every real person on a warm route
  posts      a year of own posts per contact from the index (discovery, with the engagers the index holds)
  live       re-read live every post whose engager lists are incomplete, best value per credit first
  engagers   add account employees who engage with mapped people (comment, or 2+ people) as enriched contacts
  edges      colleague edges from the year of posts, merged into relationships.json, tie strength recomputed
  faces      download every new photo into web/public/faces
  domains    employer and school web domains and logo permalinks from the free company identify
  routes     rerun find_warm_paths from cache (no new spend) with the new edges, keep the rep's own routes, then fill
             every real person route's email, phone and face (contact enrich only for people not asked yet)

No credit cap: a phase stops only when the Crustdata balance (read from GET /account/credits) cannot cover the next
call, minus --reserve. Every phase appends what it spent to fixtures/live/<domain>/deep_enrich_ledger.json.
People from the rep's imported Connections.csv (the demo network) are never sent to Crustdata.

CLI:  .venv/bin/python -m ara.deep_enrich ford.com [--phase profiles] [--reserve 0]
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ara.config import settings
from ara.researchers import deep
from ara.schemas import Account, Contact, RelationshipEdge, WarmPath

log = logging.getLogger("ara.deep_enrich")

PHASES = ["profiles", "contacts", "posts", "live", "posts_new", "live_people", "engagers", "resolve", "edges", "faces", "retry", "routes", "domains"]
SAMPLES = settings.root / "samples"
WORKERS = 1  # concurrent live reads (--workers)
SCOPE = "all"  # --scope mapped: live phases only for people mapped before engagement added more


class Budget:
    """Balance-backed go/no-go. Re-reads the balance every `every` checks (another session may share the key)."""

    def __init__(self, cd: Any, reserve: float = 0.0, every: int = 10):
        self.cd, self.reserve, self.every = cd, reserve, every
        self.n = 0
        self.balance = cd.account_credits()
        self.at_spent = cd.ledger.crustdata_credits
        self.start = self.balance

    def __call__(self, cost: float) -> bool:
        self.n += 1
        if self.balance is None or self.n % self.every == 0:
            b = self.cd.account_credits()
            if b is not None:
                self.balance, self.at_spent = b, self.cd.ledger.crustdata_credits
        if self.balance is None:
            return True
        est = self.balance - (self.cd.ledger.crustdata_credits - self.at_spent)
        return est - cost >= self.reserve


def _load(domain: str, name: str) -> Any:
    p = SAMPLES / domain / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _save(domain: str, name: str, rows: Any) -> None:
    (SAMPLES / domain / f"{name}.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False, default=str) + "\n",
                                                   encoding="utf-8")


def _account(domain: str) -> Account:
    s = _load(domain, "summary") or {}
    a = s.get("account") or {}
    return Account.model_validate(a) if a else Account(domain=domain)


def _contacts(domain: str) -> list[Contact]:
    return [Contact.model_validate(x) for x in _load(domain, "contacts") or []]


def _save_contacts(domain: str, cs: list[Contact]) -> None:
    _save(domain, "contacts", [c.model_dump(mode="json") for c in cs])


def synthetic_urls(rep: str = "anmol") -> set[str]:
    """Profile keys of the made-up people in the rep's demo Connections.csv. Never enriched."""
    out: set[str] = set()
    for p in (settings.fixtures_dir / "reps" / rep / "Connections.csv", settings.context_dir / "reps" / rep / "Connections.csv"):
        if not p.exists():
            continue
        with p.open(encoding="utf-8", errors="ignore") as f:
            for row in csv.reader(f):
                for v in row:
                    if "linkedin.com/in/" in v:
                        out.add(deep.url_key(v))
    net = settings.context_dir / "reps" / rep / "network.json"
    if net.exists():
        for c in (json.loads(net.read_text(encoding="utf-8")).get("connections") or []):
            if c.get("url"):
                out.add(deep.url_key(c["url"]))
    return out - {""}


def _ledger_path(domain: str) -> Path:
    return deep._raw_dir(domain) / "deep_enrich_ledger.json"


def _record(domain: str, phase: str, credits: float, detail: dict[str, Any]) -> None:
    p = _ledger_path(domain)
    led = json.loads(p.read_text()) if p.exists() else {"runs": []}
    led["runs"].append({"at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "phase": phase,
                        "credits": round(credits, 2), **detail})
    led["total"] = round(sum(r["credits"] for r in led["runs"]), 2)
    p.write_text(json.dumps(led, indent=1), encoding="utf-8")


def _posts_path(domain: str) -> Path:
    return deep._raw_dir(domain) / "year_posts.json"


def _owner_fn(contacts: list[Contact]):
    from ara.researchers.ties import _Index
    idx = _Index(contacts)

    def owner(p: dict) -> Contact | None:
        a = p.get("actor") or {}
        hit = idx.find(a.get("name"), a.get("professional_network_url"))
        if hit:
            return hit
        r = p.get("reposter") or {}
        return idx.find(r.get("name"), r.get("professional_network_url")) if r.get("name") else None
    return owner


# ---------------------------------------------------------------------------------------------------------------
# phases
# ---------------------------------------------------------------------------------------------------------------
def phase_profiles(cd, domain: str, budget: Budget) -> dict:
    acct, cs = _account(domain), _contacts(domain)
    got = deep.enrich_full_profiles(cd, acct, cs, keep_going=budget)
    _save_contacts(domain, cs)
    return {"contacts": len(cs), "matched": sum(1 for c in cs if deep.url_key(c.linkedin_url) in got)}


def route_people(domain: str, syn: set[str]) -> list[str]:
    urls: list[str] = []
    for w in _load(domain, "warm_paths") or []:
        for u in (w.get("via_url"), (w.get("connector") or {}).get("url")):
            if u and "linkedin.com/in/" in u and deep.url_key(u) not in syn:
                urls.append(u)
    return urls


def apply_details(domain: str, details: dict[str, tuple[str | None, str | None]]) -> dict:
    cs = _contacts(domain)
    for c in cs:
        e, ph = details.get(deep.url_key(c.linkedin_url), (None, None))
        c.email, c.phone = e or c.email, ph or c.phone
    _save_contacts(domain, cs)
    paths = [WarmPath.model_validate(x) for x in _load(domain, "warm_paths") or []]
    for w in paths:
        if w.via_url:
            e, ph = details.get(deep.url_key(w.via_url), (None, None))
            w.via_email, w.via_phone = e or w.via_email, ph or w.via_phone
    _save(domain, "warm_paths", [w.model_dump(mode="json") for w in paths])
    return {"emails": sum(1 for c in cs if c.email), "phones": sum(1 for c in cs if c.phone)}


def _details_path(domain: str) -> Path:
    return deep._raw_dir(domain) / "contact_details.json"


def load_details(domain: str) -> dict[str, tuple[str | None, str | None]]:
    p = _details_path(domain)
    return {k: tuple(v) for k, v in json.loads(p.read_text()).items()} if p.exists() else {}


def phase_contacts(cd, domain: str, budget: Budget) -> dict:
    syn = synthetic_urls()
    cs = _contacts(domain)
    have = load_details(domain)
    urls = [c.linkedin_url for c in cs if c.linkedin_url and deep.url_key(c.linkedin_url) not in syn] + route_people(domain, syn)
    todo = [u for u in urls if deep.url_key(u) not in have]
    got = deep.enrich_contact_details(cd, domain, todo, keep_going=budget)
    have.update(got)
    _details_path(domain).write_text(json.dumps(have, indent=1), encoding="utf-8")
    out = apply_details(domain, have)
    return {"asked": len(todo), **out}


def phase_posts(cd, domain: str, budget: Budget) -> dict:
    acct, cs = _account(domain), _contacts(domain)
    posts = deep.year_of_posts(cd, acct, cs, keep_going=budget)
    _posts_path(domain).write_text(json.dumps(posts, ensure_ascii=False), encoding="utf-8")
    return {"posts": len(posts), "need_live": sum(1 for p in posts if deep.needs_live(p)),
            "live_worst_case": round(sum(deep.live_cost(p) for p in posts if deep.needs_live(p)), 1)}


def load_posts(domain: str) -> list[dict]:
    p = _posts_path(domain)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def phase_live(cd, domain: str, budget: Budget) -> dict:
    cs = _contacts(domain)
    posts = load_posts(domain)
    own = _owner_fn(cs)
    scope = [p for p in posts if SCOPE == "all" or not _added_by_engagement(own(p) or Contact(id="", account_domain=domain, name=""))]
    n, spent = deep.fill_engagers(cd, domain, scope, budget, own, workers=WORKERS)
    _posts_path(domain).write_text(json.dumps(posts, ensure_ascii=False), encoding="utf-8")
    return {"scope": SCOPE, "posts_in_scope": len(scope), "fetched": n,
            "still_incomplete": sum(1 for p in scope if deep.needs_live(p) and not p.get("_live_empty"))}


def _added_by_engagement(c: Contact) -> bool:
    return any((e.extractor or "").endswith(":colleague_engagement") for e in c.evidence)


def phase_posts_new(cd, domain: str, budget: Budget) -> dict:
    """The index read (posts phase) for contacts added from engagement, which it never covered. Merged, not replaced."""
    acct, cs = _account(domain), _contacts(domain)
    led_p = deep._raw_dir(domain) / "index_people.json"
    asked = set(json.loads(led_p.read_text())) if led_p.exists() else set()
    todo = [c for c in cs if c.linkedin_url and _added_by_engagement(c) and deep.url_key(c.linkedin_url) not in asked]
    posts = load_posts(domain)
    known = {deep.post_key(p) for p in posts}
    new = [p for p in deep.year_of_posts(cd, acct, todo, keep_going=budget, tag="new") if deep.post_key(p) not in known]
    posts += new
    _posts_path(domain).write_text(json.dumps(posts, ensure_ascii=False), encoding="utf-8")
    led_p.write_text(json.dumps(sorted(asked | {deep.url_key(c.linkedin_url) for c in todo}), indent=0), encoding="utf-8")
    return {"people": len(todo), "posts_added": len(new)}


def phase_live_people(cd, domain: str, budget: Budget) -> dict:
    """Every contact's last year of posts read live (the index stops weeks before today and misses some people
    entirely): new posts are added, reshares whose URL read returned the quoted post get their own engagers from the
    list, then every engaged new post's reactors and comments are read live (fill_engagers). Mapped people first,
    then the ones added from engagement."""
    from concurrent.futures import ThreadPoolExecutor
    cs, posts = _contacts(domain), load_posts(domain)
    own, syn = _owner_fn(cs), synthetic_urls()
    mine: dict[str, list[dict]] = {}
    for p in posts:
        o = own(p)
        if o:
            mine.setdefault(o.id, []).append(p)
    led_p = deep._raw_dir(domain) / "live_people.json"
    asked = json.loads(led_p.read_text()) if led_p.exists() else {}
    todo = [c for c in cs if c.linkedin_url and deep.url_key(c.linkedin_url) not in syn and deep.url_key(c.linkedin_url) not in asked
            and (SCOPE == "all" or not _added_by_engagement(c))]
    todo.sort(key=lambda c: (_added_by_engagement(c), bool(mine.get(c.id))))  # mapped people with no posts first
    by_key = {deep.post_key(p): p for p in posts}

    def want(ps: list[dict]) -> tuple[int, int] | None:
        if not ps:
            return None
        return max(deep._counts(p)[0] for p in ps), max(deep._counts(p)[1] for p in ps)

    def one(c: Contact):
        try:
            mism = [p for p in mine.get(c.id, []) if p.get("_quote_mismatch")]
            got = deep.live_person_posts(cd, c.linkedin_url or "", c.name)
            newq = [x for x in got if x.get("post_type") == "repost_quote" and deep.post_key(x) not in by_key and sum(deep._counts(x))]
            fixes = deep.quote_engagers(cd, c.linkedin_url or "", c.name, mism + newq) if (mism or newq) else []
            fk = {deep.post_key(x): x for x in fixes}
            got = [fk.get(deep.post_key(x), x) for x in got] + [x for k, x in fk.items() if k not in {deep.post_key(y) for y in got}]
            return c, got, bool(mism)
        except Exception as e:  # noqa: BLE001
            log.warning("%s: live posts for %s skipped (%s)", domain, c.name, e)
            return c, None, False
    added = fixed = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        chunk = max(1, WORKERS) * 3
        for i in range(0, len(todo), chunk):
            if not budget(25.0 * len(todo[i:i + chunk])):
                log.warning("%s: live person posts stopped with %d people left", domain, len(todo) - i)
                break
            for c, got, had_mism in pool.map(one, todo[i:i + chunk]):
                if got is None:
                    continue
                n_new = 0
                for x in got:
                    k = deep.post_key(x)
                    have = by_key.get(k)
                    with_eng = "reactors" in x
                    if have is None:
                        if not with_eng:
                            x.pop("reactors", None), x.pop("comments", None)
                        by_key[k] = x
                        posts.append(x)
                        n_new += 1
                    elif with_eng and (have.get("_quote_mismatch") or deep.needs_live(have)):
                        have["reactors"], have["comments"] = x.get("reactors") or [], x.get("comments") or []
                        if x.get("engagement"):
                            have["engagement"] = x["engagement"]
                        have.pop("_quote_mismatch", None)
                        have["_source"] = (have.get("_source") or "index") + "+list"
                        fixed += 1
                added += n_new
                asked[deep.url_key(c.linkedin_url)] = {"name": c.name, "listed": len(got), "added": n_new, "quote_fix": had_mism}
            led_p.write_text(json.dumps(asked, indent=1), encoding="utf-8")
            _posts_path(domain).write_text(json.dumps(posts, ensure_ascii=False), encoding="utf-8")
            log.info("%s: live person posts %d/%d people, %d posts added, %d reshares fixed", domain,
                     min(i + chunk, len(todo)), len(todo), added, fixed)
    n, _ = deep.fill_engagers(cd, domain, [p for p in posts if p.get("_source") == "live_list"], budget, own, workers=WORKERS)
    _posts_path(domain).write_text(json.dumps(posts, ensure_ascii=False), encoding="utf-8")
    return {"people_asked": len(todo), "people_with_new_posts": sum(1 for v in asked.values() if v.get("added")),
            "posts_added": added, "reshares_fixed": fixed, "engager_reads": n}


def _is_employee_fn(acct: Account):
    from ara.researchers.engagers import company_from_headline
    from ara.researchers.warm_paths import _is_account

    def f(person: dict) -> bool:
        return bool(_is_account(person.get("company"), acct) or _is_account(person.get("company_name"), acct)
                    or _is_account(company_from_headline(person.get("headline")), acct))
    return f


def phase_engagers(cd, domain: str, budget: Budget) -> dict:
    acct, cs = _account(domain), _contacts(domain)
    posts = load_posts(domain)
    syn = synthetic_urls()
    cands = [e for e in deep.new_engagers(posts, cs, _is_employee_fn(acct), _owner_fn(cs)) if deep.url_key(e["url"]) not in syn]
    rows: list[dict] = []
    for i in range(0, len(cands), deep.BATCH):
        chunk = cands[i:i + deep.BATCH]
        if not budget(float(len(chunk))):
            log.warning("%s: new-engager enrich stopped with %d left", domain, len(cands) - i)
            break
        try:
            r = cd.person_enrich_batch([e["url"] for e in chunk], fields=deep.PROFILE_FIELDS)
        except Exception as exc:  # noqa: BLE001
            log.warning("%s: engager batch skipped (%s)", domain, exc)
            continue
        deep.dump(domain, f"person_enrich.engagers.{i // deep.BATCH:03d}", r)
        rows += r
    new = deep.contacts_from_profiles(rows, acct, cands)
    known = {c.id for c in cs} | {deep.url_key(c.linkedin_url) for c in cs}
    new = [c for c in new if c.id not in known and deep.url_key(c.linkedin_url) not in known]
    seen: set[str] = set()
    new = [c for c in new if not (c.id in seen or seen.add(c.id))]
    details = load_details(domain)
    todo = [c.linkedin_url for c in new if c.linkedin_url and deep.url_key(c.linkedin_url) not in details]
    details.update(deep.enrich_contact_details(cd, domain, todo, keep_going=budget))
    _details_path(domain).write_text(json.dumps(details, indent=1), encoding="utf-8")
    _save_contacts(domain, cs + new)
    apply_details(domain, details)
    (deep._raw_dir(domain) / "new_engagers.json").write_text(json.dumps(
        [{**e, "authors": sorted(e["authors"])} for e in cands], indent=1, ensure_ascii=False), encoding="utf-8")
    return {"candidates": len(cands), "enriched_rows": len(rows), "added": len(new), "added_names": [c.name for c in new][:60]}


def phase_resolve(cd, domain: str, budget: Budget) -> dict:
    """Every engager on a mapped person's post, whatever their headline says: resolve the current employer with a
    batched person_enrich (full profile fields, same 1 credit), and add the ones currently at the account as fully
    enriched contacts (profile, email and phone; faces come from the faces phase)."""
    from concurrent.futures import ThreadPoolExecutor
    acct, cs = _account(domain), _contacts(domain)
    posts, syn = load_posts(domain), synthetic_urls()
    own = _owner_fn(cs)

    def owner(p: dict) -> Contact | None:  # --scope mapped: only engagement on people mapped before engagement added more
        o = own(p)
        return o if (o and (SCOPE == "all" or not _added_by_engagement(o))) else None
    every = [e for e in deep.new_engagers(posts, cs, lambda _p: True, owner, min_signal=False)
             if deep.url_key(e["url"]) not in syn]
    res_p = deep._raw_dir(domain) / "engager_employers.json"
    resolved = json.loads(res_p.read_text()) if res_p.exists() else {}
    todo = [e for e in every if deep.url_key(e["url"]) not in resolved]
    rows_all: list[dict] = []
    run_tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    chunks = [todo[i:i + deep.BATCH] for i in range(0, len(todo), deep.BATCH)]

    def one(ix_chunk):
        ix, chunk = ix_chunk
        try:
            r = cd.person_enrich_batch([e["url"] for e in chunk], fields=deep.PROFILE_FIELDS)
        except Exception as exc:  # noqa: BLE001
            log.warning("%s: engager resolve batch %d skipped (%s)", domain, ix, exc)
            return chunk, None
        deep.dump(domain, f"person_enrich.resolve.{run_tag}.{ix:04d}", r)
        return chunk, r
    with ThreadPoolExecutor(max_workers=max(1, min(WORKERS, 4))) as pool:
        step = max(1, min(WORKERS, 4)) * 4
        for i in range(0, len(chunks), step):
            group = list(enumerate(chunks))[i:i + step]
            if not budget(float(sum(len(c) for _, c in group))):
                log.warning("%s: engager resolve stopped with %d batches left", domain, len(chunks) - i)
                break
            for chunk, r in pool.map(one, group):
                if r is None:
                    continue
                rows_all += r
                got: dict[str, dict] = {}
                for row in r:
                    pd = deep._person_data(row)
                    for k in deep._row_keys(row, pd):
                        got[k] = {"matched": bool(pd), "at_account": bool(pd and deep.at_account(pd, acct)),
                                  "current": deep.current_employers(pd) if pd else []}
                for e in chunk:
                    resolved[deep.url_key(e["url"])] = got.get(deep.url_key(e["url"]), {"matched": False, "at_account": False, "current": []}) | {"name": e["name"]}
            res_p.write_text(json.dumps(resolved, indent=1, ensure_ascii=False), encoding="utf-8")
            log.info("%s: resolved %d/%d engagers", domain, min(len(resolved), len(every)), len(every))
    # the full rows of everyone at the account (this run's, plus earlier runs' from the raw dumps)
    at = {k for k, v in resolved.items() if v.get("at_account")}
    rows = [row for f in sorted(deep._raw_dir(domain).glob("person_enrich.resolve.*.json"))
            for row in json.loads(f.read_text(encoding="utf-8")) if isinstance(row, dict)]
    rows = [row for row in rows if deep._row_keys(row, deep._person_data(row)) & at]
    # at-account people whose enrich row is not in the dumps (an interrupted run): read them again
    have_rows = set().union(*(deep._row_keys(r, deep._person_data(r)) for r in rows)) if rows else set()
    known0 = {deep.url_key(c.linkedin_url) for c in cs}
    missing = [e["url"] for e in every if deep.url_key(e["url"]) in at and deep.url_key(e["url"]) not in have_rows
               and deep.url_key(e["url"]) not in known0]
    for i in range(0, len(missing), deep.BATCH):
        try:
            r = cd.person_enrich_batch(missing[i:i + deep.BATCH], fields=deep.PROFILE_FIELDS)
        except Exception as exc:  # noqa: BLE001
            log.warning("%s: re-read batch skipped (%s)", domain, exc)
            continue
        deep.dump(domain, f"person_enrich.resolve.{run_tag}.reread.{i // deep.BATCH:04d}", r)
        rows += [row for row in r if deep._row_keys(row, deep._person_data(row)) & at]
    new = deep.contacts_from_profiles(rows, acct, every)
    known = {c.id for c in cs} | {deep.url_key(c.linkedin_url) for c in cs}
    seen: set[str] = set()
    new = [c for c in new if c.id not in known and deep.url_key(c.linkedin_url) not in known
           and not (c.id in seen or seen.add(c.id))]
    details = load_details(domain)
    tod = [c.linkedin_url for c in new if c.linkedin_url and deep.url_key(c.linkedin_url) not in details]
    details.update(deep.enrich_contact_details(cd, domain, tod, keep_going=budget))
    _details_path(domain).write_text(json.dumps(details, indent=1), encoding="utf-8")
    _save_contacts(domain, cs + new)
    apply_details(domain, details)
    return {"engagers": len(every), "resolved_now": len(todo), "matched": sum(1 for v in resolved.values() if v.get("matched")),
            "at_account": len(at), "added": len(new), "added_names": [c.name for c in new][:40]}


def phase_retry(cd, domain: str, budget: Budget) -> dict:
    """Contacts still missing an email, phone or face after person_contact_enrich and person_enrich: every Crustdata
    path not tried yet. Email: personal email (contact.personal_emails, 2 credits when on file), used only when no
    business email exists and labeled in the evidence. Email and phone: person_enrich with the contact add-ons.
    Face: the legacy screener enrich (durable S3 permalink), then person_enrich_live (7 credits)."""
    from ara import people_photos
    from ara.schemas import Evidence, now_iso
    cs, syn = _contacts(domain), synthetic_urls()
    real = [c for c in cs if c.linkedin_url and deep.url_key(c.linkedin_url) not in syn]
    led_p = deep._raw_dir(domain) / "retry_ledger.json"
    led = json.loads(led_p.read_text()) if led_p.exists() else {}
    out = {"personal_email": 0, "enrich_email": 0, "enrich_phone": 0, "screener_face": 0, "live_face": 0}

    def save_led():
        led_p.write_text(json.dumps(led, indent=1, ensure_ascii=False), encoding="utf-8")

    def by_key(rows):
        m = {}
        for row in rows:
            pd = deep._person_data(row)
            for k in deep._row_keys(row, pd):
                m[k] = pd
        return m

    # 1. personal email for people with no business email
    todo = [c for c in real if not c.email and deep.url_key(c.linkedin_url) not in led.get("personal", {})]
    for i in range(0, len(todo), deep.BATCH):
        chunk = todo[i:i + deep.BATCH]
        if not budget(2.0 * len(chunk)):
            break
        try:
            rows = cd.person_contact_enrich([c.linkedin_url for c in chunk], fields=["contact.personal_emails"])
        except Exception as e:  # noqa: BLE001
            log.warning("%s: personal email batch skipped (%s)", domain, e)
            continue
        deep.dump(domain, f"person_contact_enrich.personal.{i // deep.BATCH:03d}", rows)
        m = by_key(rows)
        for c in chunk:
            ct = (m.get(deep.url_key(c.linkedin_url)) or {}).get("contact") or {}
            em = deep.first_email({"business_emails": ct.get("personal_emails") or []})
            led.setdefault("personal", {})[deep.url_key(c.linkedin_url)] = em
            if em and not c.email:
                c.email = em
                out["personal_email"] += 1
                c.evidence.append(Evidence(source="crustdata.person_contact_enrich", tier=2, url=c.linkedin_url,
                                           quote="personal email (no business email on file)", retrieved_at=now_iso(),
                                           extractor="ara.deep_enrich:retry"))
        save_led()
    # 2. person_enrich with the contact add-ons for anyone still missing an email or a phone
    todo = [c for c in real if (not c.email or not c.phone) and deep.url_key(c.linkedin_url) not in led.get("enrich_contact", {})]
    for i in range(0, len(todo), deep.BATCH):
        chunk = todo[i:i + deep.BATCH]
        if not budget(5.0 * len(chunk)):
            break
        try:
            rows = cd.person_enrich_batch([c.linkedin_url for c in chunk],
                                          fields=["crustdata_person_id", "social_handles", "contact.business_emails", "contact.phone_numbers"])
        except Exception as e:  # noqa: BLE001
            log.warning("%s: enrich-contact batch skipped (%s)", domain, e)
            continue
        deep.dump(domain, f"person_enrich.contact_retry.{i // deep.BATCH:03d}", rows)
        m = by_key(rows)
        for c in chunk:
            ct = (m.get(deep.url_key(c.linkedin_url)) or {}).get("contact") or {}
            em, ph = deep.first_email(ct), deep.first_phone(ct)
            led.setdefault("enrich_contact", {})[deep.url_key(c.linkedin_url)] = [em, ph]
            if em and not c.email:
                c.email, out["enrich_email"] = em, out["enrich_email"] + 1
            if ph and not c.phone:
                c.phone, out["enrich_phone"] = ph, out["enrich_phone"] + 1
        save_led()
    # 3. faces: screener enrich, then live enrich
    def faceless():
        return [c for c in real if not (c.photo_url or "").startswith("/faces/")]
    todo = [c for c in faceless() if deep.url_key(c.linkedin_url) not in led.get("screener", {})]
    for i in range(0, len(todo), 25):
        chunk = todo[i:i + 25]
        if not budget(float(len(chunk))):
            break
        try:
            rows = cd.person_photos([c.linkedin_url for c in chunk])
        except Exception as e:  # noqa: BLE001
            log.warning("%s: screener photo batch skipped (%s)", domain, e)
            continue
        deep.dump(domain, f"screener_person_enrich.retry.{i // 25:03d}", rows)
        pics = {}
        for r in rows:
            pic = r.get("profile_picture_permalink") or r.get("profile_picture_url")
            for u in (r.get("linkedin_flagship_url"), r.get("linkedin_profile_url")):
                if u and pic:
                    pics[deep.url_key(u)] = pic
        for c in chunk:
            pic = pics.get(deep.url_key(c.linkedin_url))
            led.setdefault("screener", {})[deep.url_key(c.linkedin_url)] = pic
            s = people_photos.slug_of(c.linkedin_url)
            loc = people_photos.localize(s, pic) if (pic and s) else None
            if loc:
                c.photo_url, out["screener_face"] = loc, out["screener_face"] + 1
        save_led()
    def live_todo(c: Contact) -> bool:
        v = led.get("live", {}).get(deep.url_key(c.linkedin_url), "missing")
        return v == "missing" or (isinstance(v, str) and v.startswith("error"))  # never asked, or the call failed
    for c in [c for c in faceless() if live_todo(c)]:
        if not budget(7.0):
            break
        try:
            r = cd._post("/person/professional_network/enrich/live", {"professional_network_profile_urls": [c.linkedin_url],
                                                  "fields": ["basic_profile", "professional_network", "social_handles"]}, "live", ttl_days=30)
        except Exception as e:  # noqa: BLE001
            log.warning("%s: live enrich for %s skipped (%s)", domain, c.name, e)
            led.setdefault("live", {})[deep.url_key(c.linkedin_url)] = f"error: {str(e)[:120]}"
            save_led()
            continue
        pd = deep._person_data((r or [{}])[0]) if isinstance(r, list) and r else None
        bp, pn = (pd or {}).get("basic_profile") or {}, (pd or {}).get("professional_network") or {}
        pic = bp.get("profile_picture_permalink") or pn.get("profile_picture_permalink") or pn.get("profile_picture_url") or bp.get("profile_picture_url")
        led.setdefault("live", {})[deep.url_key(c.linkedin_url)] = pic
        s = people_photos.slug_of(c.linkedin_url)
        loc = people_photos.localize(s, pic) if (pic and s) else None
        if loc:
            c.photo_url, out["live_face"] = loc, out["live_face"] + 1
        save_led()
    _save_contacts(domain, cs)
    # keep contact_details.json in step so apply_details never blanks what was found here
    details = load_details(domain)
    for c in cs:
        k = deep.url_key(c.linkedin_url)
        if k and (c.email or c.phone):
            e, ph = details.get(k, (None, None))
            details[k] = (e or c.email, ph or c.phone)
    _details_path(domain).write_text(json.dumps(details, indent=1), encoding="utf-8")
    return {**out, "contacts": len(cs), "emails": sum(1 for c in cs if c.email), "phones": sum(1 for c in cs if c.phone),
            "local_faces": sum(1 for c in cs if (c.photo_url or "").startswith("/faces/"))}


def colleague_edges(domain: str) -> list[RelationshipEdge]:
    from ara.researchers.colleagues import _Builder
    acct, cs = _account(domain), _contacts(domain)
    b = _Builder(acct, cs)
    for p in load_posts(domain):
        b.post(p)
    return b.edges


def phase_edges(cd, domain: str, budget: Budget) -> dict:
    from ara.researchers.colleagues import merge_edges, profile_edges
    from ara.researchers.ties import apply_ties, is_strong_tie
    acct, cs = _account(domain), _contacts(domain)
    old = [RelationshipEdge.model_validate(x) for x in _load(domain, "relationships") or []]
    new = colleague_edges(domain)
    prof = profile_edges(cs, acct)
    # edges from the year of posts are rebuilt from the posts as they are now (a re-read can replace a post's engager
    # lists); edges from anything else (other researchers, profiles) are kept
    rebuilt = {deep.post_key({"share_url": p.get("share_url")}) for p in load_posts(domain)}
    old = [e for e in old if not (e.post_url and deep.post_key({"share_url": e.post_url}) in rebuilt)]
    edges = merge_edges(old, new, prof)
    ties = apply_ties(edges, cs)
    _save(domain, "relationships", [e.model_dump(mode="json") for e in edges])
    n = deep.attach_recent_posts(cs, load_posts(domain), _owner_fn(cs))
    _save_contacts(domain, cs)
    eng = [t for t in ties.values() if t.a_to_b or t.b_to_a]
    return {"edges": len(edges), "new_colleague_edges": len(new), "pairs": len(eng),
            "two_way": sum(1 for t in eng if t.reciprocal), "strong": sum(1 for t in eng if is_strong_tie(t)),
            "contacts_with_posts": n}


def phase_faces(cd, domain: str, budget: Budget) -> dict:
    from ara import people_photos
    cs = _contacts(domain)
    done = 0
    for c in cs:
        s = people_photos.slug_of(c.linkedin_url)
        src = c.photo_url if c.photo_url and not c.photo_url.startswith("/faces/") else c.background.photo_url
        if not s or not src or (c.photo_url or "").startswith("/faces/"):
            continue
        loc = people_photos.localize(s, src)
        if loc:
            c.photo_url = loc
            done += 1
    # still faceless: the picture on their own posts or on their reactions and comments (a LinkedIn CDN link that
    # expires, so it is downloaded now and served locally)
    from ara.researchers.ties import _Index
    idx = _Index([c for c in cs if not c.photo_url])
    for p in load_posts(domain):
        people = [p.get("actor") or {}] + [rx.get("reactor") or {} for rx in p.get("reactors") or []]
        people += [cm.get("commenter") or {} for cm in p.get("comments") or []]
        for person in people:
            pic = person.get("profile_picture_url")
            c = idx.find(person.get("name"), person.get("professional_network_url")) if pic else None
            s = people_photos.slug_of(c.linkedin_url) if c else None
            if c and s and not c.photo_url:
                loc = people_photos.localize(s, pic)
                if loc:
                    c.photo_url = loc
                    done += 1
    _save_contacts(domain, cs)
    return {"downloaded": done, "with_local_face": sum(1 for c in cs if (c.photo_url or "").startswith("/faces/")), "contacts": len(cs)}


def phase_routes(cd, domain: str, budget: Budget) -> dict:
    from ara.researchers.colleagues import merge_edges
    from ara.researchers.ties import apply_ties
    from ara.researchers.warm_paths import _merge_paths, find_warm_paths
    acct, cs = _account(domain), _contacts(domain)
    rid = (_load(domain, "summary") or {}).get("run", {}).get("run_id") or f"deep-{domain}"
    sample_edges = [RelationshipEdge.model_validate(x) for x in _load(domain, "relationships") or []]
    old_paths = [WarmPath.model_validate(x) for x in _load(domain, "warm_paths") or []]
    was = settings.offline
    object.__setattr__(settings, "offline", True)  # (frozen settings) replay every researcher from cache: this phase spends nothing on re-derivation
    try:
        paths, edges = find_warm_paths(acct, cs, rid, "full", extra_edges=sample_edges)
    finally:
        object.__setattr__(settings, "offline", was)
    edges = merge_edges(edges, sample_edges)
    apply_ties(edges, cs)
    # colleague routes are rebuilt from the new ties; every other route type is kept (a cache-only rerun can miss
    # researchers whose cached request carried an older date window, and the rep's own routes are not re-derived here)
    merged = _merge_paths(paths + [w for w in old_paths if w.type != "colleague_bridge"])
    syn = synthetic_urls()
    details = load_details(domain)
    todo = [w.via_url for w in merged if w.via_url and "linkedin.com/in/" in w.via_url
            and deep.url_key(w.via_url) not in syn and deep.url_key(w.via_url) not in details]
    if todo:
        details.update(deep.enrich_contact_details(cd, domain, todo, keep_going=budget))
        _details_path(domain).write_text(json.dumps(details, indent=1), encoding="utf-8")
    from ara import people_photos
    from ara.researchers.ties import _Index
    idx = _Index(cs)
    for i, w in enumerate(merged):
        if not w.via_url or deep.url_key(w.via_url) in syn:
            continue
        e, ph = details.get(deep.url_key(w.via_url), (None, None))
        c = idx.find(w.via_name, w.via_url)
        upd = {"via_email": e or (c.email if c else None) or w.via_email, "via_phone": ph or (c.phone if c else None) or w.via_phone}
        face = people_photos.face_path(people_photos.slug_of(w.via_url) or "")
        if (people_photos.FACES_DIR / Path(face).name).exists():
            upd["via_photo_url"] = face  # already downloaded for this person (contact, engager or earlier route)
        elif c and c.photo_url and not (w.via_photo_url or "").startswith("/faces/"):
            upd["via_photo_url"] = c.photo_url
        if c and not w.via_title:
            upd["via_title"] = c.title
        merged[i] = w.model_copy(update=upd)
    _save(domain, "warm_paths", [w.model_dump(mode="json") for w in merged])
    _save(domain, "relationships", [e.model_dump(mode="json") for e in edges])
    people = [w for w in merged if w.via_url and "linkedin.com/in/" in w.via_url and deep.url_key(w.via_url) not in syn]
    return {"routes": len(merged), "person_routes": len(people), "with_email": sum(1 for w in people if w.via_email),
            "with_phone": sum(1 for w in people if w.via_phone), "colleague_routes": sum(1 for w in merged if w.type == "colleague_bridge"),
            "edges": len(edges)}


def phase_domains(cd, domain: str, budget: Budget) -> dict:
    cs = _contacts(domain)
    n = deep.resolve_domains(cd, cs, domain)
    _save_contacts(domain, cs)
    roles = [r for c in cs for r in c.background.roles]
    schools = [s for c in cs for s in c.background.schools]
    return {**n, "roles_with_domain": f"{sum(1 for r in roles if r.domain)}/{len(roles)}",
            "schools_with_domain": f"{sum(1 for s in schools if s.domain)}/{len(schools)}"}


RUNNERS = {"posts_new": phase_posts_new, "retry": phase_retry, "resolve": phase_resolve, "live_people": phase_live_people, "profiles": phase_profiles, "contacts": phase_contacts, "posts": phase_posts, "live": phase_live,
           "engagers": phase_engagers, "edges": phase_edges, "faces": phase_faces, "routes": phase_routes, "domains": phase_domains}


def run(domain: str, phases: list[str], reserve: float = 0.0) -> list[dict]:
    from ara.adapters.crustdata import get_crustdata
    cd = get_crustdata()
    budget = Budget(cd, reserve)
    out = []
    for ph in phases:
        c0, b0 = cd.ledger.crustdata_credits, cd.account_credits()
        detail = RUNNERS[ph](cd, domain, budget)
        spent = cd.ledger.crustdata_credits - c0
        b1 = cd.account_credits()
        if b0 is not None and b1 is not None:
            detail = {**detail, "balance_before": round(b0, 2), "balance_after": round(b1, 2)}
        _record(domain, ph, spent, detail)
        row = {"domain": domain, "phase": ph, "credits": round(spent, 2), **detail}
        log.info(json.dumps(row, default=str))
        out.append(row)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("domain", nargs="+")
    ap.add_argument("--phase", action="append", choices=PHASES, help="default: every phase in order")
    ap.add_argument("--reserve", type=float, default=0.0, help="credits to leave on the balance")
    ap.add_argument("--workers", type=int, default=1, help="concurrent live post reads")
    ap.add_argument("--scope", choices=["all", "mapped"], default="all",
                    help="live and live_people: everyone, or only people not added from engagement")
    args = ap.parse_args(argv)
    global WORKERS, SCOPE
    WORKERS, SCOPE = max(1, args.workers), args.scope
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for d in args.domain:
        for row in run(d, args.phase or PHASES, args.reserve):
            print(json.dumps(row, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
