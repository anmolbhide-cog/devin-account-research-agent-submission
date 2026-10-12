"""Deep enrichment for a sampled account: full profiles, contact details and a year of colleague engagement.

Three jobs, each a set of batched, cached Crustdata calls whose raw responses are also written to
fixtures/live/<domain>/ (gitignored):

1. ``enrich_full_profiles``: person_enrich (1 credit per matched profile, 25 URLs per call) with the basic profile,
   network, experience, education and skills groups. Fills photo permalink, headline, about, followers, connections,
   every role (company id, website domain, logo permalink), every school (field of study, logo), skills and languages.
2. ``enrich_contact_details``: person_contact_enrich (business email 1, phone 2, billed only when on file) for every
   contact and every person a warm route goes through. Writes Contact.email / Contact.phone and returns a URL map the
   warm routes read their via_email / via_phone from.
3. ``year_of_posts`` + ``fill_engagers``: every own post (original, or a reshare with commentary; pure reposts skipped)
   from the last 365 days. Discovery is the indexed social_post_search (0.5 credit per post, reactors and comments
   included where the index has them); posts whose engager lists are incomplete are then re-read live by post URL
   with max_reactors / max_comments set to the post's own counts (1 credit + 5 per 100 reactors + 5 for comments),
   best value first, until the credit balance runs out.

``new_engagers`` picks account employees who are not on the map yet but commented on a mapped person's post, or
engaged with two or more mapped people; ``contacts_from_profiles`` turns their enrich rows into contacts.
"""
from __future__ import annotations

import json
import logging
import math
import re
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from ara.adapters.cache import CacheMiss
from ara.adapters.crustdata import Crustdata, CrustdataError, and_, gte, in_
from ara.config import settings
from ara.researchers.ties import _Index, _name_key, _slug
from ara.schemas import Account, Contact, Evidence, RecentPost, now_iso

__all__ = ["PROFILE_FIELDS", "WINDOW_DAYS", "apply_full_profile", "enrich_full_profiles", "enrich_contact_details",
           "contact_from_row", "year_of_posts", "needs_live", "live_cost", "fill_engagers", "new_engagers",
           "contacts_from_profiles", "attach_recent_posts", "url_key", "first_email", "first_phone", "resolve_domains",
           "identify_rows"]

log = logging.getLogger(__name__)

WINDOW_DAYS = 365
BATCH = 25
PROFILE_FIELDS = ["crustdata_person_id", "basic_profile", "professional_network", "experience", "education", "skills",
                  "social_handles"]
CONTACT_FIELDS = ["contact.business_emails", "contact.phone_numbers"]
OWN_POST_TYPES = ["original", "repost_quote"]
INDEX_FIELDS = [
    "share_url", "date_posted", "text", "post_type", "engagement",
    "actor.name", "actor.professional_network_url", "actor.company_name", "actor.headline", "actor.profile_picture_url",
    "actor.actor_type", "reposter.name", "reposter.professional_network_url",
    "reactors.reaction_type", "reactors.reactor.name", "reactors.reactor.company", "reactors.reactor.headline",
    "reactors.reactor.title", "reactors.reactor.professional_network_url", "reactors.reactor.profile_picture_url",
    "reactors.reactor.actor_type",
    "comments.comment_text", "comments.created_at", "comments.permalink", "comments.commenter.name",
    "comments.commenter.company", "comments.commenter.headline", "comments.commenter.title",
    "comments.commenter.professional_network_url", "comments.commenter.profile_picture_url", "comments.commenter.actor_type",
]
LIVE_FIELDS = ["share_url", "date_posted", "text", "post_type", "actor", "engagement", "reactors", "comments"]
INDEX_URL_CHUNK = 60


# ---------------------------------------------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------------------------------------------
def url_key(u: str | None) -> str:
    """LinkedIn profile key: the /in/ slug, lowercased (ACoA ids keep their case-insensitive form)."""
    return _slug(u)


def _raw_dir(domain: str) -> Path:
    p = settings.root / "fixtures" / "live" / domain
    p.mkdir(parents=True, exist_ok=True)
    return p


def dump(domain: str, name: str, payload: Any) -> None:
    try:
        (_raw_dir(domain) / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', name)[:140]}.json").write_text(
            json.dumps(payload, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    except OSError as e:  # a read-only checkout must not break a run
        log.warning("could not write raw response %s: %s", name, e)


def first_email(contact: dict) -> str | None:
    for e in contact.get("business_emails") or []:
        v = e if isinstance(e, str) else (e.get("email") or e.get("value") or e.get("address")) if isinstance(e, dict) else None
        if isinstance(v, str) and "@" in v:
            return v.strip()
    return None


def first_phone(contact: dict) -> str | None:
    for ph in contact.get("phone_numbers") or []:
        v = ph if isinstance(ph, str) else (ph.get("number") or ph.get("value") or ph.get("phone")) if isinstance(ph, dict) else None
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _person_data(row: dict) -> dict | None:
    if row.get("match_status") not in (None, "matched"):
        return None
    m = row.get("matches") or []
    return (m[0] or {}).get("person_data") if m else None


def _row_keys(row: dict, pd: dict | None) -> set[str]:
    keys = {url_key(row.get("matched_on"))}
    if pd:
        ident = ((pd.get("social_handles") or {}).get("professional_network_identifier") or {})
        keys.add(url_key(ident.get("profile_url")))
    return keys - {""}


# ---------------------------------------------------------------------------------------------------------------
# 1. full profiles
# ---------------------------------------------------------------------------------------------------------------
def apply_full_profile(c: Contact, pd: dict, account: Account) -> None:
    """Write a person_enrich profile onto a contact. Never blanks a field the profile does not carry."""
    from ara.researchers.org import background_from_profile
    bp, pn = pd.get("basic_profile") or {}, pd.get("professional_network") or {}
    pic = bp.get("profile_picture_permalink") or pn.get("profile_picture_permalink") or None
    if pic and not (c.photo_url or "").startswith("/faces/"):
        c.photo_url = pic
    c.headline = pn.get("headline") or bp.get("headline") or c.headline
    c.summary = bp.get("summary") or pn.get("summary") or c.summary
    if isinstance(pn.get("followers"), int):
        c.followers = pn["followers"]
    if isinstance(pn.get("connections"), int):
        c.connections = pn["connections"]
    loc = (bp.get("location") or {}).get("raw") or (pn.get("location") or {}).get("raw")
    c.location = c.location or loc or None
    ident = ((pd.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url")
    if ident and (not c.linkedin_url or "/in/acoa" in (c.linkedin_url or "").lower()):
        c.linkedin_url = ident
    bg = background_from_profile(pd, account)
    old = c.background
    if not bg.roles:
        bg.roles = old.roles
    if not bg.schools:
        bg.schools = old.schools
    bg.years_at_company = bg.years_at_company if bg.years_at_company is not None else old.years_at_company
    bg.photo_url = pic or old.photo_url
    bg.skills = [s for s in ((pd.get("skills") or {}).get("professional_network_skills") or []) if isinstance(s, str)] or old.skills
    bg.languages = [s for s in (bp.get("languages") or []) if isinstance(s, str)] or old.languages
    bg.retrieved_at = now_iso()
    c.background = bg
    c.evidence = [e for e in c.evidence if e.extractor != "ara.researchers.deep:enrich_full_profiles"]
    c.evidence.append(Evidence(
        source="crustdata.person_enrich", tier=2, url=c.linkedin_url,
        quote=f"profile: {len(bg.roles)} roles, {len(bg.schools)} schools, {len(bg.skills)} skills"
              + (f", {c.followers} followers" if c.followers else ""),
        retrieved_at=now_iso(), extractor="ara.researchers.deep:enrich_full_profiles"))


def enrich_full_profiles(cd: Crustdata, account: Account, contacts: list[Contact],
                         keep_going: Callable[[float], bool] | None = None) -> dict[str, dict]:
    """person_enrich every contact with a LinkedIn URL. Returns url key -> person_data for every matched row.
    `keep_going(next_cost)` lets the caller stop when the credit balance is gone."""
    todo = sorted((c for c in contacts if c.linkedin_url), key=lambda c: c.linkedin_url or "")
    by_key = {url_key(c.linkedin_url): c for c in todo}
    out: dict[str, dict] = {}
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        if keep_going and not keep_going(float(len(batch))):
            log.warning("%s: profile enrich stopped with %d contacts left", account.domain, len(todo) - i)
            break
        try:
            rows = cd.person_enrich_batch([c.linkedin_url or "" for c in batch], fields=PROFILE_FIELDS)
        except (CacheMiss, CrustdataError) as e:
            log.warning("%s: profile batch %d skipped (%s)", account.domain, i // BATCH, e)
            continue
        dump(account.domain, f"person_enrich.full.{i // BATCH:03d}", rows)
        for row in rows:
            pd = _person_data(row)
            if not pd:
                continue
            for k in _row_keys(row, pd):
                out[k] = pd
                if k in by_key:
                    apply_full_profile(by_key[k], pd, account)
    log.info("%s: %d/%d full profiles", account.domain, sum(1 for c in todo if url_key(c.linkedin_url) in out), len(todo))
    return out


# ---------------------------------------------------------------------------------------------------------------
# 2. contact details
# ---------------------------------------------------------------------------------------------------------------
def contact_from_row(row: dict) -> tuple[str | None, str | None]:
    pd = _person_data(row) or {}
    ct = pd.get("contact") or {}
    return first_email(ct), first_phone(ct)


def enrich_contact_details(cd: Crustdata, domain: str, urls: Iterable[str],
                           keep_going: Callable[[float], bool] | None = None) -> dict[str, tuple[str | None, str | None]]:
    """person_contact_enrich for every URL (deduplicated by slug). Returns url key -> (email, phone), including
    (None, None) for people Crustdata matched with nothing on file, so callers can tell 'asked' from 'not asked'."""
    seen: dict[str, str] = {}
    for u in urls:
        k = url_key(u)
        if k and k not in seen:
            seen[k] = u
    ordered = sorted(seen.values())
    out: dict[str, tuple[str | None, str | None]] = {}
    for i in range(0, len(ordered), BATCH):
        chunk = ordered[i:i + BATCH]
        if keep_going and not keep_going(3.0 * len(chunk)):
            log.warning("%s: contact enrich stopped with %d people left", domain, len(ordered) - i)
            break
        try:
            rows = cd.person_contact_enrich(chunk, fields=CONTACT_FIELDS)
        except (CacheMiss, CrustdataError) as e:
            log.warning("%s: contact batch %d skipped (%s)", domain, i // BATCH, e)
            continue
        dump(domain, f"person_contact_enrich.{i // BATCH:03d}", rows)
        for row in rows:
            email, phone = contact_from_row(row)
            for k in _row_keys(row, _person_data(row)):
                prev = out.get(k, (None, None))
                out[k] = (email or prev[0], phone or prev[1])
        for u in chunk:
            out.setdefault(url_key(u), (None, None))
    return out


# ---------------------------------------------------------------------------------------------------------------
# 3. a year of posts and their engagers
# ---------------------------------------------------------------------------------------------------------------
def since(today: date | None = None) -> str:
    return ((today or date.today()) - timedelta(days=WINDOW_DAYS)).isoformat()


def _url_variants(u: str) -> list[str]:
    base = (u or "").strip().split("?")[0].rstrip("/")
    if not base:
        return []
    base = re.sub(r"^https?://(www\.)?", "https://www.", base)
    return [base, base + "/"]


def year_of_posts(cd: Crustdata, account: Account, contacts: list[Contact], today: date | None = None,
                  keep_going: Callable[[float], bool] | None = None, tag: str = "") -> list[dict]:
    """Every own post (original or reshare with commentary) of every contact since `since()`, from the index, with
    the reactors and comments the index holds. Cursor-paginated, 100 per page."""
    urls = sorted({v for c in contacts if c.linkedin_url for v in _url_variants(c.linkedin_url)})
    out: dict[str, dict] = {}
    for i in range(0, len(urls), INDEX_URL_CHUNK):
        chunk = urls[i:i + INDEX_URL_CHUNK]
        f = and_(in_("actor.professional_network_url", chunk), gte("date_posted", since(today)), in_("post_type", OWN_POST_TYPES))
        cursor: str | None = None
        page = 0
        while True:
            body: dict[str, Any] = {"filters": f, "limit": 100, "fields": INDEX_FIELDS,
                                    "sorts": [{"field": "date_posted", "order": "desc"}]}
            if cursor:
                body["cursor"] = cursor
            if keep_going and not keep_going(50.0):
                log.warning("%s: index discovery stopped", account.domain)
                return list(out.values())
            try:
                r = cd._post("/social_post/search", body, "search", ttl_days=30)
            except (CacheMiss, CrustdataError) as e:
                log.warning("%s: index page skipped (%s)", account.domain, e)
                break
            dump(account.domain, f"social_post_search.year{'.' + tag if tag else ''}.{i // INDEX_URL_CHUNK:02d}.{page:02d}", r)
            posts = r.get("posts") or []
            for p in posts:
                if p.get("share_url"):
                    p["_source"] = "index"
                    out.setdefault(p["share_url"], p)
            cursor = r.get("next_cursor")
            page += 1
            if not posts or not cursor:
                break
    log.info("%s: %d own posts in the last %d days from the index", account.domain, len(out), WINDOW_DAYS)
    return sorted(out.values(), key=lambda p: p.get("date_posted") or "", reverse=True)


def _counts(p: dict) -> tuple[int, int]:
    eng = p.get("engagement") or {}
    return int(eng.get("total_reactions") or 0), int(eng.get("total_comments") or 0)


def needs_live(p: dict) -> bool:
    """True when the post has engagement the stored reactor / comment lists do not cover (90% tolerance)."""
    r, c = _counts(p)
    have_r, have_c = len(p.get("reactors") or []), len(p.get("comments") or [])
    return (r > 0 and have_r < 0.9 * r) or (c > 0 and have_c < 0.9 * c)


def live_cost(p: dict) -> float:
    """Worst-case live price for re-reading the post with every reactor and comment."""
    r, c = _counts(p)
    return 1.0 + (5.0 * math.ceil(r / 100) if r else 0.0) + (5.0 if c else 0.0)


def _value(p: dict) -> float:
    r, c = _counts(p)
    have_r, have_c = len(p.get("reactors") or []), len(p.get("comments") or [])
    return (max(0, r - have_r) + 3 * max(0, c - have_c)) / live_cost(p)


def _apply_live(p: dict, out: Any) -> None:
    got = (out.get("posts") or []) if isinstance(out, dict) else []
    if not got:
        p["_live_empty"] = True
        return
    lp = got[0]
    if post_key(lp).isdigit() and post_key(p).isdigit() and post_key(lp) != post_key(p):
        # a reshare with commentary read by URL comes back as the post it quotes, with THAT post's engagers:
        # keep the reshare as it was; its own engagers come from the author's live post list (live_person_posts)
        p["_quote_mismatch"] = True
        return
    if lp.get("reactors") is not None and len(lp.get("reactors") or []) >= len(p.get("reactors") or []):
        p["reactors"] = lp.get("reactors") or []
    if lp.get("comments") is not None and len(lp.get("comments") or []) >= len(p.get("comments") or []):
        p["comments"] = lp.get("comments") or []
    if lp.get("engagement"):
        p["engagement"] = lp["engagement"]
    if not (p.get("actor") or {}).get("name") and lp.get("actor"):
        p["actor"] = lp["actor"]
    p.pop("_live_empty", None)
    p["_source"] = "index+live" if p.get("_source", "index").startswith("index") else p["_source"]


def _live_urls(share_url: str | None) -> list[str]:
    """The post URL as stored, then its activity-id form: the live endpoint rejects some short /posts/ URLs
    ("Invalid social_post_url format") that it reads fine as /feed/update/urn:li:activity:<id>/."""
    u = (share_url or "").strip()
    m = re.search(r"activity[-:](\d{15,})", u)
    alt = f"https://www.linkedin.com/feed/update/urn:li:activity:{m.group(1)}/" if m else None
    return [x for i, x in enumerate((u, alt)) if x and x.rstrip("/") not in [y.rstrip("/") for y in (u, alt)[:i] if y]]


def fill_engagers(cd: Crustdata, domain: str, posts: list[dict], keep_going: Callable[[float], bool],
                  owner_of: Callable[[dict], Contact | None], workers: int = 1) -> tuple[int, float]:
    """Re-read live, best value per credit first, every post whose engager lists are incomplete. Replaces the post's
    reactors / comments / engagement in place. Stops when `keep_going(cost)` says the balance is gone. `workers` > 1
    overlaps slow live reads (the adapter's rate limiter still spaces the requests). Returns (posts fetched, credits spent)."""
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    todo = sorted((p for p in posts if needs_live(p) and not p.get("_live_empty") and not p.get("_quote_mismatch")),
                  key=_value, reverse=True)
    start = cd.ledger.crustdata_credits
    n = 0

    def one(p: dict) -> bool:
        r, c = _counts(p)
        out = None
        for u in _live_urls(p.get("share_url")):
            try:
                out = cd.social_post_list_live(post_url=u, fields=LIVE_FIELDS, max_reactors=max(r, 1), max_comments=max(c, 1))
                break
            except Exception as e:  # noqa: BLE001  (an HTTP timeout on one post must not stop the rest)
                log.warning("%s: live post %s skipped (%s)", domain, u, e)
        if out is None:
            return False
        dump(domain, f"live_post.{(p.get('share_url') or '').rstrip('/').rsplit('/', 1)[-1]}", out)
        _apply_live(p, out)
        return True

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        running: set = set()
        for i, p in enumerate(todo):
            if not keep_going(live_cost(p)):
                log.warning("%s: live engager fetch stopped after %d of %d posts", domain, i, len(todo))
                break
            running.add(pool.submit(one, p))
            if len(running) >= max(1, workers):
                done, running = wait(running, return_when=FIRST_COMPLETED)
                n += sum(1 for f in done if f.result())
            if i and i % 25 == 0:
                log.info("%s: live engagers %d/%d", domain, i, len(todo))
        done, _ = wait(running)
        n += sum(1 for f in done if f.result())
    return n, cd.ledger.crustdata_credits - start


LIST_FIELDS = ["share_url", "date_posted", "text", "post_type", "actor", "reposter", "engagement"]


def post_key(p: dict) -> str:
    """One key per post whatever URL form it came in (index /posts/ slug URL, live /feed/update/ URN)."""
    u = p.get("share_url") or ""
    m = re.search(r"activity[-:](\d{15,})", u) or re.search(r"(\d{18,})", p.get("backend_urn") or "")
    return m.group(1) if m else u


def live_person_posts(cd: Crustdata, url: str, name: str | None, today: date | None = None,
                      engagers: tuple[int, int] | None = None, reach: str | None = None) -> list[dict]:
    """A person's own posts (original, or a reshare with commentary) from the last WINDOW_DAYS, read live.
    1 credit per post returned; asks for 25, then 100 when 25 do not reach back a year (or back to `reach`, a date).
    Without `engagers` the reactors and comments are fetched per post afterwards (fill_engagers). With
    `engagers=(max_reactors, max_comments)` they come with the list: the only way to get a reshare's OWN engagers,
    since reading a reshare by its URL returns the quoted post."""
    got = _list_raw(cd, url, today, engagers, reach)
    return _own_recent(got, url, name, today)


def _list_raw(cd: Crustdata, url: str, today: date | None = None, engagers: tuple[int, int] | None = None,
              reach: str | None = None) -> list[dict]:
    start = since(today)
    lim, got = 25, []
    kw: dict[str, Any] = {"fields": LIST_FIELDS}
    if engagers:
        kw = {"fields": LIST_FIELDS + ["backend_urn", "reactors", "comments"],
              "max_reactors": max(1, engagers[0]), "max_comments": max(1, engagers[1])}
    stop = max(start, (reach or start)[:10])
    while True:
        out = cd.social_post_list_live(linkedin_url=url, limit=lim, **kw)
        got = (out.get("posts") or []) if isinstance(out, dict) else []
        dates = [(x.get("date_posted") or "")[:10] for x in got if x.get("date_posted")]
        if len(got) < lim or lim >= 100 or (dates and min(dates) < stop):
            break
        lim = 100
    return got


def _own_recent(got: list[dict], url: str, name: str | None, today: date | None = None) -> list[dict]:
    start = since(today)
    me_slug, me_name = url_key(url), _name_key(name)

    def mine(person: dict | None) -> bool:
        person = person or {}
        return bool((me_slug and url_key(person.get("professional_network_url")) == me_slug)
                    or (me_name and _name_key(person.get("name")) == me_name))

    keep = []
    for x in got:
        kind = x.get("post_type")
        if (x.get("date_posted") or "")[:10] < start or not x.get("share_url"):
            continue
        if kind == "original" and mine(x.get("actor")):
            pass
        elif kind == "repost_quote" and (mine(x.get("reposter")) or mine(x.get("actor"))):
            pass
        else:
            continue
        x["_source"] = "live_list"
        keep.append(x)
    return keep


def quote_engagers(cd: Crustdata, url: str, name: str | None, targets: list[dict], today: date | None = None) -> list[dict]:
    """Own engagers for reshares-with-commentary whose URL read returned the quoted post. Finds each target's place
    in the person's post list (the cached plain list read) and reads only that 5-post page with reactors and
    comments, so the engager fee is paid for 5 posts, not the whole list. Returns the target posts as read."""
    raw = _list_raw(cd, url, today, reach=min((t.get("date_posted") or "")[:10] for t in targets) if targets else None)
    pos = {post_key(x): i for i, x in enumerate(raw)}
    want = {post_key(t): t for t in targets}
    pages: dict[int, tuple[int, int]] = {}
    for k, t in want.items():
        if k not in pos or pos[k] >= 100:
            continue
        pg = pos[k] // 5 + 1
        r, c = _counts(t)
        pr, pc = pages.get(pg, (0, 0))
        pages[pg] = (max(pr, r), max(pc, c))
    found: dict[str, dict] = {}
    tried: set[int] = set()
    for pg, (r, c) in sorted(pages.items()):
        for p in (pg, pg - 1, pg + 1):  # the list can shift by a post or two between reads
            if p < 1 or p > 20 or p in tried or all(k in found for k in want):
                continue
            tried.add(p)
            out = cd.social_post_list_live(linkedin_url=url, page=p, fields=LIST_FIELDS + ["backend_urn", "reactors", "comments"],
                                           max_reactors=max(1, r), max_comments=max(1, c))
            for x in (out.get("posts") or []) if isinstance(out, dict) else []:
                if post_key(x) in want and "reactors" in x:
                    found[post_key(x)] = x
            if all(k in found for k, t in want.items() if pos.get(k, 999) // 5 + 1 == pg):
                break
    return list(found.values())


def attach_recent_posts(contacts: list[Contact], posts: list[dict], owner_of: Callable[[dict], Contact | None]) -> int:
    """Contact.recent_posts, last_post_at and engagement_summary from the year of posts."""
    by: dict[str, list[dict]] = {}
    for p in posts:
        c = owner_of(p)
        if c:
            by.setdefault(c.id, []).append(p)
    n = 0
    for c in contacts:
        mine = sorted(by.get(c.id, []), key=lambda p: p.get("date_posted") or "", reverse=True)
        if not mine:
            continue
        n += 1
        c.recent_posts = []
        for p in mine:
            r, cm = _counts(p)
            words = (p.get("text") or "").split()
            c.recent_posts.append(RecentPost(url=p["share_url"], at=(p.get("date_posted") or "")[:10] or None,
                                             kind=p.get("post_type") or None,
                                             text=" ".join(words[:40]) + (" ..." if len(words) > 40 else "") if words else None,
                                             reactions=r, comments=cm))
        dates = [x.at for x in c.recent_posts if x.at]
        if dates and (not c.last_post_at or dates[0] > c.last_post_at):
            c.last_post_at = dates[0]
        tr = sum(x.reactions for x in c.recent_posts)
        tc = sum(x.comments for x in c.recent_posts)
        c.engagement_summary = (f"{len(c.recent_posts)} posts in the last year; {tr} reactions, {tc} comments"
                                + (f"; last {c.last_post_at}" if c.last_post_at else ""))
    return n


def new_engagers(posts: list[dict], contacts: list[Contact], is_employee: Callable[[dict], bool],
                 owner_of: Callable[[dict], Contact | None], min_signal: bool = True) -> list[dict]:
    """Account employees not on the map who commented on a mapped person's post, or engaged with 2+ mapped people.
    Returns [{name, url, headline, photo, authors: set, comments: int, reactions: int}] strongest first."""
    idx = _Index(contacts)
    found: dict[str, dict] = {}
    for p in posts:
        owner = owner_of(p)
        if not owner:
            continue
        people = [(rx.get("reactor") or {}, "reaction") for rx in p.get("reactors") or []]
        people += [(cm.get("commenter") or {}, "comment") for cm in p.get("comments") or []]
        for person, kind in people:
            if (person.get("actor_type") or "person") != "person" or not person.get("name"):
                continue
            if idx.find(person.get("name"), person.get("professional_network_url")):
                continue
            if not is_employee(person):
                continue
            key = url_key(person.get("professional_network_url")) or "n:" + _name_key(person.get("name"))
            e = found.setdefault(key, {"name": person.get("name"), "url": person.get("professional_network_url"),
                                       "headline": person.get("headline"), "photo": person.get("profile_picture_url"),
                                       "authors": set(), "comments": 0, "reactions": 0})
            e["authors"].add(owner.id)
            e["comments" if kind == "comment" else "reactions"] += 1
    keep = [e for e in found.values() if e["url"] and (not min_signal or e["comments"] >= 1 or len(e["authors"]) >= 2)]
    keep.sort(key=lambda e: (len(e["authors"]), e["comments"], e["reactions"]), reverse=True)
    return keep


def at_account(pd: dict, account: Account) -> bool:
    """A CURRENT role at the account: same Crustdata company id, the account's website domain, or its name / alias."""
    from ara.researchers.warm_paths import _is_account
    cur = ((pd.get("experience") or {}).get("employment_details") or {}).get("current") or []
    for j in cur:
        if account.crustdata_company_id and j.get("crustdata_company_id") == account.crustdata_company_id:
            return True
        dom = _norm_domain(j.get("company_website_domain") or j.get("company_website"))
        if dom and (dom == account.domain or dom.endswith("." + account.domain)):
            return True
        if _is_account(j.get("name") or j.get("company_name"), account):
            return True
    return False


def current_employers(pd: dict) -> list[dict]:
    cur = ((pd.get("experience") or {}).get("employment_details") or {}).get("current") or []
    return [{"name": j.get("name"), "id": j.get("crustdata_company_id"), "title": j.get("title"),
             "domain": _norm_domain(j.get("company_website_domain") or j.get("company_website"))} for j in cur]


def contacts_from_profiles(rows: list[dict], account: Account, engagers: list[dict]) -> list[Contact]:
    """Contacts for new engagers whose enrich row shows a CURRENT role at the account."""
    from ara.researchers.org import _confidence, profile_to_contact, rank_contact, score_persona
    by_key = {url_key(e["url"]): e for e in engagers}
    out: list[Contact] = []
    for row in rows:
        pd = _person_data(row)
        if not pd:
            continue
        if not at_account(pd, account):
            continue
        c = profile_to_contact(pd, account, source_query="colleague_engagement")
        if not c:
            continue
        e = next((by_key[k] for k in _row_keys(row, pd) if k in by_key), None)
        if c.linkedin_url is None and e:
            c.linkedin_url = e["url"]
        apply_full_profile(c, pd, account)
        role, fit, _ = score_persona(c.title, c.seniority, c.department, c.sub_department)
        c.buying_role, c.persona_fit = (role if fit >= 0.45 else "wider_net"), fit
        c.rank_score = round(rank_contact(c, account) * 0.5, 4)
        if e:
            c.evidence.append(Evidence(
                source="crustdata.social_post", tier=1, url=c.linkedin_url,
                quote=f"engaged with {len(e['authors'])} mapped colleague(s): {e['comments']} comments, {e['reactions']} reactions",
                retrieved_at=now_iso(), extractor="ara.researchers.deep:new_engagers"))
        c.confidence = _confidence(c)
        out.append(c)
    return out


# ---------------------------------------------------------------------------------------------------------------
# 4. employer and school domains (free company identify), for logos
# ---------------------------------------------------------------------------------------------------------------
def _norm_domain(d: str | None) -> str | None:
    d = (d or "").strip().lower()
    d = re.sub(r"^https?://", "", d)
    d = re.sub(r"^www\.", "", d).split("/")[0]
    return d or None


def identify_rows(rows: list[dict]) -> dict[str, dict]:
    """matched_on -> basic_info of the best match, from company identify rows."""
    out: dict[str, dict] = {}
    for row in rows or []:
        m = sorted(row.get("matches") or [], key=lambda x: -(x.get("confidence_score") or 0))
        bi = ((m[0].get("company_data") or {}).get("basic_info") or {}) if m else {}
        if bi and row.get("matched_on") is not None:
            out[str(row["matched_on"])] = bi
    return out


def resolve_domains(cd: Crustdata, contacts: list[Contact], domain: str = "") -> dict[str, int]:
    """Fill PersonRole.domain / logo_url (by Crustdata company id, then LinkedIn company URL) and PersonSchool.domain /
    logo_url (by the school's LinkedIn id, then an exact-name match) with the free company identify."""
    roles = [r for c in contacts for r in c.background.roles]
    schools = [s for c in contacts for s in c.background.schools]
    ids = sorted({r.company_id for r in roles if r.company_id and not (r.domain and r.logo_url)})
    urls = sorted({r.company_url for r in roles if not r.company_id and r.company_url and not r.domain})
    sids = sorted({s.linkedin_id for s in schools if s.linkedin_id and not s.domain})
    snames = sorted({s.school for s in schools if not s.linkedin_id and not s.domain})

    def run(kind: str, values: list, key: Callable[[Any], str]) -> dict[str, dict]:
        got: dict[str, dict] = {}
        for i in range(0, len(values), 20):
            chunk = values[i:i + 20]
            try:
                rows = cd.identify_by(kind, chunk)
            except (CacheMiss, CrustdataError) as e:
                log.warning("identify %s batch skipped (%s)", kind, e)
                continue
            if domain:
                dump(domain, f"company_identify.{kind}.{i // 20:03d}", rows)
            got.update(identify_rows(rows))
        return {key(k): v for k, v in got.items()}

    by_id = run("crustdata_company_ids", ids, str)
    by_url = run("professional_network_profile_urls", urls, lambda u: u.rstrip("/").lower())
    by_sid = run("professional_network_profile_urls", [f"https://www.linkedin.com/company/{x}" for x in sids],
                 lambda u: u.rstrip("/").rsplit("/", 1)[-1])
    by_name = run("names", snames, lambda n: n.strip().lower())
    n = {"roles": 0, "schools": 0}
    for r in roles:
        bi = by_id.get(str(r.company_id)) if r.company_id else by_url.get((r.company_url or "").rstrip("/").lower())
        if not bi:
            continue
        r.domain = r.domain or _norm_domain(bi.get("primary_domain") or bi.get("website"))
        r.logo_url = r.logo_url or bi.get("logo_permalink") or None
        n["roles"] += 1
    for s in schools:
        bi = by_sid.get(s.linkedin_id or "") if s.linkedin_id else by_name.get(s.school.strip().lower())
        if not bi:
            continue
        if not s.linkedin_id and (bi.get("name") or "").strip().lower() != s.school.strip().lower():
            continue  # a fuzzy name match could put another school's logo on this one
        s.domain = _norm_domain(bi.get("primary_domain") or bi.get("website"))
        s.logo_url = s.logo_url or bi.get("logo_permalink") or None
        n["schools"] += 1
    return n
