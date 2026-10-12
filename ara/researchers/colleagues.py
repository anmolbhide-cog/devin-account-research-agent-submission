"""Colleague-to-colleague ties inside an account, from Crustdata. These are the lines the buying-map graph draws over
the org chart: who reacts to, comments on and replies to whose posts, across branches and levels.

Sources and costs (Crustdata, this key):
  (a) social_post_search (indexed, 0.5 cr per post returned): posts by people at the account whose reactors, or whose
      commenters, include people at the account. Reactors and comments come back in full with each post, so this one
      query catches engagement on posts by people not yet on the map too. `limit: 0` gives the count for free, which is
      what `estimate_colleague_cost` uses.
  (b) social_post_list_live by post URL with reactors and comments (1 cr + 5 for reactors + 5 for commenters per post):
      the mapped buyers' own recent posts that the index did not return. Picked by engagement, capped by budget.
  (c) profile edges (free, from Contact.background): two mapped people who studied at the same school in overlapping
      years, or worked at the same earlier employer for at least a year at the same time. Drawn faintly; never counted as engagement.

Only edges where BOTH ends work at the account are kept: the engager's company field or headline names the account (or
they are a mapped contact), and so does the post author's. Every raw response is also written to
fixtures/live/<domain>/ (gitignored) so the cleaned edges in samples/<domain>/relationships.json can be re-derived.
"""
from __future__ import annotations

import json
import logging
import math
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from ara.adapters.cache import CacheMiss
from ara.adapters.crustdata import Crustdata, CrustdataError, and_, eq, gte
from ara.config import settings
from ara.researchers.engagers import classify_engager, company_from_headline
from ara.researchers.org import fetch_anchor_posts
from ara.researchers.profiles import edge_detail
from ara.researchers.ties import _Index, _name_key, person_key
from ara.schemas import Account, Contact, RelationshipEdge

__all__ = ["fetch_colleague_edges", "estimate_colleague_cost", "profile_edges", "merge_edges", "SEARCH_FIELDS"]

log = logging.getLogger(__name__)

WINDOW_DAYS = 180
SEARCH_LIMIT = 100
LIVE_MAX_REACTORS = 100
LIVE_MAX_COMMENTS = 50
SEARCH_FIELDS = [
    "share_url", "date_posted", "text", "post_type",
    "actor.name", "actor.professional_network_url", "actor.company_name", "actor.headline", "actor.profile_picture_url",
    "reactors.reaction_type", "reactors.reactor.name", "reactors.reactor.company", "reactors.reactor.headline",
    "reactors.reactor.title", "reactors.reactor.professional_network_url", "reactors.reactor.profile_picture_url",
    "reactors.reactor.actor_type",
    "comments.comment_text", "comments.created_at", "comments.permalink", "comments.commenter.name",
    "comments.commenter.company", "comments.commenter.headline", "comments.commenter.title",
    "comments.commenter.professional_network_url", "comments.commenter.profile_picture_url", "comments.commenter.actor_type",
]
LIVE_FIELDS = ["share_url", "date_posted", "text", "actor", "engagement", "reactors", "comments"]


def _since(today: date | None = None) -> str:
    return ((today or date.today()) - timedelta(days=WINDOW_DAYS)).isoformat()


def _queries(account: Account, today: date | None = None) -> list[tuple[str, dict]]:
    name = account.name or account.domain
    base = [eq("actor.actor_type", "person"), eq("actor.company_name", name), gte("date_posted", _since(today))]
    return [("colleague_reactors", and_(*base, eq("reactors.company", name))),
            ("colleague_commenters", and_(*base, eq("comments.company", name)))]


def _raw_dir(domain: str) -> Path:
    p = settings.root / "fixtures" / "live" / domain
    p.mkdir(parents=True, exist_ok=True)
    return p


def _dump(domain: str, name: str, payload: Any) -> None:
    try:
        (_raw_dir(domain) / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', name)[:120]}.json").write_text(
            json.dumps(payload, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    except OSError as e:  # a read-only checkout must not break a run
        log.warning("could not write raw response %s: %s", name, e)


def _live_cost(post: dict) -> float:
    eng = post.get("engagement") or {}
    r, c = int(eng.get("total_reactions") or 0), int(eng.get("total_comments") or 0)
    return 1.0 + (5.0 * math.ceil(min(r, LIVE_MAX_REACTORS) / 100) if r else 0.0) + (5.0 if c else 0.0)


def _candidate_posts(cd: Crustdata, contacts: list[Contact], seen: set[str], today: date | None = None) -> list[tuple[Contact, dict]]:
    """Mapped people's own recent posts (already cached by the org researcher), most engaged first, minus any the index
    already returned with their reactors."""
    since = _since(today)
    out: list[tuple[Contact, dict]] = []
    for c in contacts:
        if not (c.is_anchor and c.linkedin_url):
            continue
        for p in fetch_anchor_posts(cd, c.linkedin_url):
            url = p.get("share_url") or ""
            eng = p.get("engagement") or {}
            if not url or url in seen or (p.get("date_posted") or "")[:10] < since:
                continue
            if not (eng.get("total_reactions") or eng.get("total_comments")):
                continue
            out.append((c, p))
    out.sort(key=lambda x: (3 * ((x[1].get("engagement") or {}).get("total_comments") or 0)
                            + ((x[1].get("engagement") or {}).get("total_reactions") or 0) / 10), reverse=True)
    return out


def estimate_colleague_cost(cd: Crustdata, account: Account, contacts: list[Contact], live_posts: int,
                            today: date | None = None) -> dict[str, float]:
    """Free counts for the indexed queries (limit 0) plus the live per-post price of the posts we would fetch."""
    search = 0.0
    for label, f in _queries(account, today):
        try:
            r = cd._post("/social_post/search", {"filters": f, "limit": 0}, "search", ttl_days=1)
            n = min(int(r.get("total_count") or 0), SEARCH_LIMIT)
        except (CacheMiss, CrustdataError) as e:
            log.warning("count %s failed (%s); assuming the cap", label, e)
            n = SEARCH_LIMIT
        search += 0.5 * n
    live = sum(_live_cost(p) for _, p in _candidate_posts(cd, contacts, set(), today)[:live_posts])
    return {"search": search, "live": live, "total": search + live}


class _Builder:
    def __init__(self, account: Account, contacts: list[Contact], known: set[str] | None = None):
        """`known`: LinkedIn slugs of people the reps are connected to. Their engagement with the account's people is
        kept too (any employer), so the plan can ask "do you know them?"; everyone else must work at the account."""
        from ara.researchers.warm_paths import _is_account
        self.account, self.idx, self._is_account = account, _Index(contacts), _is_account
        self.known = {k for k in (known or set()) if k}
        self.edges: list[RelationshipEdge] = []
        self.keys: set[tuple[str, str, str, str]] = set()

    def connected(self, person: dict) -> bool:
        from ara.network.connections import linkedin_slug
        return bool(self.known) and (linkedin_slug(person.get("professional_network_url")) or "") in self.known

    def keep(self, person: dict) -> bool:
        return bool(self.employee(person)) or self.connected(person)

    def employee(self, person: dict) -> Contact | bool:
        c = self.idx.find(person.get("name"), person.get("professional_network_url"))
        if c:
            return c
        return bool(self._is_account(person.get("company"), self.account)
                    or self._is_account(person.get("company_name"), self.account)
                    or self._is_account(company_from_headline(person.get("headline")), self.account))

    def add(self, src: dict, dst: dict, kind: str, post: dict, text: str | None, when: str | None, rtype: str | None) -> None:
        s = person_key(src.get("name"), src.get("professional_network_url"), self.idx)
        d = person_key(dst.get("name"), dst.get("professional_network_url"), self.idx)
        url = post.get("share_url") or ""
        if s == d or (s, d, kind, url) in self.keys:
            return
        self.keys.add((s, d, kind, url))
        acct = self.account.name or self.account.domain
        sc, dc = self.idx.find(src.get("name"), src.get("professional_network_url")), self.idx.find(dst.get("name"), dst.get("professional_network_url"))
        detail = edge_detail(src, kind, text, post.get("text"), rtype) if kind != "reply" else {
            "reaction_type": None, "text": (text or "").strip()[:600] or None, "src_photo_url": src.get("profile_picture_url") or None}
        if sc and sc.photo_url:
            detail["src_photo_url"] = sc.photo_url
        src_company = acct if (sc or self.employee(src)) else (src.get("company") or src.get("company_name") or company_from_headline(src.get("headline")) or None)
        self.edges.append(RelationshipEdge(
            src_name=sc.name if sc else (src.get("name") or "?"), src_url=(sc.linkedin_url if sc else None) or src.get("professional_network_url"),
            src_company=src_company, src_role_class=classify_engager(src.get("name") or "", src.get("headline"), src.get("title"), acct),
            dst_name=dc.name if dc else (dst.get("name") or "?"), dst_url=(dc.linkedin_url if dc else None) or dst.get("professional_network_url"),
            dst_company=acct, kind=kind, post_url=url or None, at=when, **detail))

    def post(self, post: dict) -> None:
        actor = post.get("actor") or {}
        if (actor.get("actor_type") or "person") != "person" or not self.employee(actor):
            return
        at = (post.get("date_posted") or "")[:10] or None
        author_first = _name_key(actor.get("name")).split(" ")[0] if actor.get("name") else ""
        own_comments: list[dict] = []
        for rx in post.get("reactors") or []:
            p = rx.get("reactor") or {}
            if (p.get("actor_type") or "person") == "person" and self.keep(p):
                self.add(p, actor, "reaction", post, None, at, rx.get("reaction_type"))
        commenters: list[tuple[dict, dict]] = []
        for cm in post.get("comments") or []:
            p = cm.get("commenter") or {}
            if (p.get("actor_type") or "person") != "person":
                continue
            if _name_key(p.get("name")) == _name_key(actor.get("name")):
                own_comments.append(cm)
                continue
            if self.keep(p):
                commenters.append((p, cm))
                self.add(p, actor, "comment", post, cm.get("comment_text"), (cm.get("created_at") or "")[:10] or at, None)
        # The author answering a colleague under their own post, naming them: a reply edge (author -> commenter), which
        # ties.py counts as two-way on its own. The index has no thread ids, so the first-name mention is the test.
        for p, cm in commenters:
            first = _name_key(p.get("name")).split(" ")[0]
            if not first or first == author_first:
                continue
            for own in own_comments:
                txt = own.get("comment_text") or ""
                if re.search(rf"\b{re.escape(first)}\b", _name_key(txt)) and (own.get("created_at") or "") >= (cm.get("created_at") or ""):
                    self.add(actor, p, "reply", post, txt, (own.get("created_at") or "")[:10] or at, None)
                    break


def fetch_colleague_edges(cd: Crustdata, account: Account, contacts: list[Contact], live_posts: int = 0,
                          budget: float | None = None, today: date | None = None) -> list[RelationshipEdge]:
    """Edges between people at the account, both ends employees. `live_posts` caps the live per-post fetches (default 0:
    a normal run uses only the indexed search); `budget` stops live fetches once the next one would exceed it."""
    b = _Builder(account, contacts)
    start = cd.ledger.crustdata_credits
    seen: set[str] = set()
    for label, f in _queries(account, today):
        try:
            r = cd.social_post_search(f, fields=SEARCH_FIELDS, limit=SEARCH_LIMIT, sorts=[{"field": "date_posted", "order": "desc"}])
        except (CacheMiss, CrustdataError) as e:
            log.warning("%s: %s skipped (%s)", account.domain, label, e)
            continue
        _dump(account.domain, f"social_post_search.{label}", r)
        posts = r.get("posts") or []
        log.info("%s: %s -> %d posts (total %s)", account.domain, label, len(posts), r.get("total_count"))
        for p in posts:
            seen.add(p.get("share_url") or "")
            b.post(p)
    fetched = 0
    for c, p in _candidate_posts(cd, contacts, seen, today):
        if fetched >= live_posts:
            break
        cost = _live_cost(p)
        if budget is not None and cd.ledger.crustdata_credits - start + cost > budget:
            log.warning("%s: live post fetch stopped at the %.0f credit budget", account.domain, budget)
            break
        try:
            r = cd.social_post_list_live(post_url=p.get("share_url"), fields=LIVE_FIELDS,
                                         max_reactors=LIVE_MAX_REACTORS, max_comments=LIVE_MAX_COMMENTS)
        except (CacheMiss, CrustdataError) as e:
            log.warning("%s: live post %s skipped (%s)", account.domain, p.get("share_url"), e)
            continue
        fetched += 1
        _dump(account.domain, f"live_post.{(p.get('share_url') or '').rstrip('/').rsplit('/', 1)[-1]}", r)
        for post in (r.get("posts") or []) if isinstance(r, dict) else []:
            post.setdefault("actor", {"name": c.name, "professional_network_url": c.linkedin_url, "actor_type": "person"})
            b.post(post)
    log.info("%s: %d colleague edges; %.1f credits", account.domain, len(b.edges), cd.ledger.crustdata_credits - start)
    return b.edges


# ---------------------------------------------------------------------------------------------------------------
# profile edges
# ---------------------------------------------------------------------------------------------------------------
def _norm_co(s: str | None) -> str:
    return " ".join(re.sub(r"\b(inc|llc|ltd|corp|corporation|company|co|the)\b|[^a-z0-9 ]", " ", (s or "").lower()).split())


def _days(x: str | None) -> date | None:
    try:
        return date.fromisoformat((x or "")[:10])
    except ValueError:
        return None


def profile_edges(contacts: list[Contact], account: Account, max_edges: int = 150, today: date | None = None) -> list[RelationshipEdge]:
    """Same school in overlapping years, or the same earlier employer at the same time (a year or more), between two
    mapped contacts. Read from Contact.background (raw profile data)."""
    from ara.researchers.warm_paths import _is_account
    acct = account.name or account.domain
    today = today or date.today()
    found: list[tuple[float, RelationshipEdge]] = []
    people = [c for c in contacts if c.background.filled]
    for i, x in enumerate(people):
        for y in people[i + 1:]:
            best_job: tuple[int, str] | None = None
            for rx in x.background.roles:
                if (rx.company_id and rx.company_id == account.crustdata_company_id) or _is_account(rx.company, account):
                    continue
                for ry in y.background.roles:
                    same = (rx.company_id and rx.company_id == ry.company_id) or (not rx.company_id and _norm_co(rx.company) == _norm_co(ry.company))
                    if not same:
                        continue
                    a0, a1, b0, b1 = _days(rx.start), _days(rx.end) or today, _days(ry.start), _days(ry.end) or today
                    if not (a0 and b0):
                        continue
                    ov = (min(a1, b1) - max(a0, b0)).days
                    if ov >= 365 and (best_job is None or ov > best_job[0]):
                        best_job = (ov, f"both at {rx.company}, {max(a0, b0).year}-{min(a1, b1).year}")
            if best_job:
                found.append((best_job[0] / 365, RelationshipEdge(
                    src_name=x.name, src_url=x.linkedin_url, src_company=acct, dst_name=y.name, dst_url=y.linkedin_url,
                    dst_company=acct, kind="worked_together", text=best_job[1], src_photo_url=x.photo_url)))
            best_school: tuple[int, str] | None = None
            for sx in x.background.schools:
                for sy in y.background.schools:
                    if _name_key(sx.school) != _name_key(sy.school):
                        continue
                    x0, x1 = sx.start_year or sx.end_year, sx.end_year or sx.start_year
                    y0, y1 = sy.start_year or sy.end_year, sy.end_year or sy.start_year
                    if not (x0 and y0):
                        continue
                    ov = min(x1, y1) - max(x0, y0)
                    if ov >= 0 and (best_school is None or ov > best_school[0]):
                        best_school = (ov, f"both at {sx.school}, {max(x0, y0)}-{min(x1, y1)}")
            if best_school:
                found.append((best_school[0] + 0.5, RelationshipEdge(
                    src_name=x.name, src_url=x.linkedin_url, src_company=acct, dst_name=y.name, dst_url=y.linkedin_url,
                    dst_company=acct, kind="same_school", text=best_school[1], src_photo_url=x.photo_url)))
    found.sort(key=lambda t: -t[0])
    return [e for _, e in found[:max_edges]]


def merge_edges(*groups: list[RelationshipEdge]) -> list[RelationshipEdge]:
    """Concatenate, dropping exact repeats (same people by name, kind and post)."""
    out: list[RelationshipEdge] = []
    seen: set[tuple[str, str, str, str]] = set()
    for g in groups:
        for e in g:
            k = (_name_key(e.src_name), _name_key(e.dst_name), e.kind, e.post_url or e.text or "")
            if k in seen:
                continue
            seen.add(k)
            out.append(e)
    return out
