"""Likely mutual connections between the rep and a target, as warm paths of type "mutual_connection".

Crustdata has no connections graph: person data carries only a connection COUNT (professional_network.connections);
no endpoint or field lists a person's connections or the mutual connections of two people (checked against the
API docs and the account's endpoint list). So every route here is an evidence-based PROXY, labelled as such in
`proxy_label`, and the text says "likely knows", never "is connected to".

Proxies, strongest first (scores computed in code):
  engaged_with_target   one of the rep's 1st-degree connections (imported Connections.csv) reacted to or commented on
                        the target's recent LinkedIn post. Matched by LinkedIn slug, else by full name (labelled).
                        score = 0.56 + 0.35 x strength (0.25 for a name-only match); x1.25 when the target replied
                        under their own post naming the connector (two-way).
  shared_engager        someone who engages with the rep's own posts also engaged with the target's post: in both
                        orbits, though not a confirmed connection of either. score = 0.56 + 0.20 x strength.
  colleague_at_account  a 1st-degree connection works at the account now: 0.50 when enriched dates overlap the
                        target's tenure, else 0.30 + 0.15 x overlap of the
                        functional words in the two titles (cloud, platform, developer experience; rank words ignored),
                        only when they share one, and only for the best-matching target per connection.
  shared_employer/school  an enriched connection worked (0.35 overlapping dates, 0.20 otherwise) or studied (0.20)
                        where the target did.
strength = (0.9 comment, 0.7 reaction) x (0.5 + 0.5 x decay(post date, 180-day half-life)).
Engagement-backed routes never score below 0.56, so they always rank above similarity-only routes (capped 0.55).

Sources: social_post_list_live with reactors/comments on the target's latest post (cached; the warm-path run
already fetched it for the top anchors) and on the rep's own latest posts; the rep's network.json; person_enrich
profiles of the targets (ara.reps.similarity.enrich_targets). Tier 2 evidence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from ara.network.connections import (
    Connection,
    NetworkMap,
    company_key,
    current_company,
    current_title,
    linkedin_slug,
)
from ara.schemas import Account, Connector, Contact, Evidence, WarmPath, stable_id

__all__ = [
    "ENGAGEMENT_FLOOR",
    "PROXY_LABEL",
    "Engager",
    "area_overlap",
    "area_words",
    "engagement_strength",
    "match_connection",
    "mutual_paths",
    "name_key",
    "post_engagers",
]

ENGAGEMENT_FLOOR = 0.56
HALF_LIFE_DAYS = 180.0
PROXY_LABEL = {
    "engaged_with_target": "Likely mutual: your connection engaged with their post. Not a confirmed LinkedIn connection.",
    "engaged_with_target_name": "Likely mutual, matched by name only: someone with your connection's name engaged with their post.",
    "shared_engager": "Likely mutual: engages with both your posts and theirs. Not a confirmed connection of either.",
    "colleague_at_account": "Likely mutual: your connection works there too. Not a confirmed connection.",
    "shared_employer": "Likely mutual: your connection worked where they did. Not a confirmed connection.",
    "shared_school": "Likely mutual: your connection studied where they did. Not a confirmed connection.",
}


@dataclass
class Engager:
    name: str
    url: str | None
    headline: str | None
    photo: str | None
    kind: str          # reaction | comment
    text: str | None
    post_url: str | None
    at: str | None
    replied: bool = False


def _decay(at: str | None) -> float:
    try:
        days = max(0, (date.today() - date.fromisoformat((at or "")[:10])).days)
    except ValueError:
        days = 365
    return 0.5 ** (days / HALF_LIFE_DAYS)


def engagement_strength(kind: str, at: str | None) -> float:
    return round((0.9 if kind == "comment" else 0.7) * (0.5 + 0.5 * _decay(at)), 3)


def name_key(name: str | None) -> str:
    """'Dr. Jane Q. Doe, PhD' -> 'jane doe': first and last alphabetic tokens, lower case."""
    toks = [t for t in re.sub(r"[^a-z ]", " ", (name or "").lower()).split() if t not in {"dr", "mr", "ms", "mrs", "phd", "mba", "jr", "sr"}]
    toks = [t for t in toks if len(t) > 1]
    return f"{toks[0]} {toks[-1]}" if len(toks) >= 2 else ""


def _first(name: str) -> str:
    return re.sub(r"[^a-z]", "", (name.split() or [""])[0].lower())


def post_engagers(post: dict[str, Any], owner_name: str | None = None) -> list[Engager]:
    """Reactors and commenters of one post (people only). The owner's own comments are dropped; a commenter the
    owner replied to by first name is marked `replied`."""
    at = (post.get("date_posted") or "")[:10] or None
    url = post.get("share_url")
    owner = _first(owner_name or "")
    comments = post.get("comments") or []
    reply_text = " ".join((c.get("comment_text") or "") for c in comments
                          if owner and _first((c.get("commenter") or {}).get("name") or "") == owner).lower()
    out: list[Engager] = []
    for rx in post.get("reactors") or []:
        p = rx.get("reactor") or {}
        if (p.get("actor_type") or "person") != "person" or not p.get("name"):
            continue
        out.append(Engager(p["name"], p.get("professional_network_url"), p.get("headline"), p.get("profile_picture_url"),
                           "reaction", None, url, at))
    for cm in comments:
        p = cm.get("commenter") or {}
        if (p.get("actor_type") or "person") != "person" or not p.get("name"):
            continue
        if owner and _first(p["name"]) == owner:
            continue
        f = _first(p["name"])
        out.append(Engager(p["name"], p.get("professional_network_url"), p.get("headline"), p.get("profile_picture_url"),
                           "comment", cm.get("comment_text"), url, (cm.get("created_at") or "")[:10] or at,
                           replied=bool(f) and f in reply_text))
    return out


def match_connection(e: Engager, by_slug: dict[str, Connection], by_name: dict[str, list[Connection]]) -> tuple[Connection | None, str]:
    """(connection, how): 'slug' when the LinkedIn vanity slug matches, 'name' on a unique full-name match, else None.
    Reactor URLs are often opaque member ids (ACoAA...), so the name fallback matters; it is labelled as weaker."""
    s = linkedin_slug(e.url)
    if s and s in by_slug:
        return by_slug[s], "slug"
    hits = by_name.get(name_key(e.name)) or []
    if len(hits) == 1:
        return hits[0], "name"
    return None, ""


def _ask(connector: str, target: Contact, account: Account, how: str, topic: str | None = None) -> str:
    first = (connector.split() or ["there"])[0]
    acct = account.name or account.domain
    tf = (target.name.split() or [target.name])[0]
    seen = (f"I saw you {how} {tf}'s post" + (f" from {topic}" if topic else "") + ".") if how else f"I think you may know {tf} at {acct}."
    return (f"Hi {first}, {seen} Would you be open to a short intro to {target.name}? I am working with "
            f"{acct} engineering leaders on autonomous coding agents and think 20 minutes comparing notes would be useful to them.")


def _topic(post: dict[str, Any] | None) -> str | None:
    """'September 2026' for the post date, used as 'your post from September 2026'."""
    try:
        return date.fromisoformat(((post or {}).get("date_posted") or "")[:10]).strftime("%B %Y")
    except ValueError:
        return None


def _ev(source: str, url: str | None, quote: str, at: str | None) -> Evidence:
    return Evidence(source=source, tier=2, url=url, quote=quote[:400], observed_at=at, extractor="ara.reps.mutuals")


def _job_span(profile: dict[str, Any] | None, account: Account) -> tuple[str | None, str | None]:
    """The target's tenure at the account from their Crustdata profile (start, end-or-None)."""
    keys = {company_key(account.name), company_key(account.domain.split(".")[0])}
    keys.discard("")
    emp = (((profile or {}).get("experience") or {}).get("employment_details")) or {}
    for j in (emp.get("current") or []) + (emp.get("past") or []):
        k = company_key(j.get("name"))
        if k and any(k == x or k.startswith(x + " ") for x in keys):
            return (str(j.get("start_date") or "")[:10] or None, str(j.get("end_date") or "")[:10] or None)
    return None, None


_GENERIC_TITLE = {"engineering", "engineer", "engineers", "software", "technology", "technologies", "tech", "senior", "sr", "staff", "principal", "manager", "managers", "management", "director", "directors", "head", "vp", "svp", "evp", "avp", "vice", "president", "chief", "lead", "global", "managing", "divisional", "officer", "distinguished", "associate", "team", "teams", "services", "integrated", "operations", "group", "of", "and", "the", "for", "ii", "iii", "iv"}


def area_words(title: str | None) -> set[str]:
    """The functional area of a title ('Director, Cloud Platform Engineering' -> {cloud, platform}); rank and generic
    engineering words are dropped so two titles only match on what the people actually work on."""
    return {w for w in re.findall(r"[a-z]{2,}", (title or "").lower()) if w not in _GENERIC_TITLE}


def area_overlap(a: str | None, b: str | None) -> float:
    wa, wb = area_words(a), area_words(b)
    if not wa or not wb:
        return 0.0
    return round(len(wa & wb) / len(wa | wb), 3)


def _overlap(a: tuple[str | None, str | None], b: tuple[str | None, str | None]) -> bool | None:
    if not a[0] or not b[0]:
        return None
    today = date.today().isoformat()
    return max(a[0], b[0]) <= min(a[1] or today, b[1] or today)


def mutual_paths(account: Account, targets: list[Contact], rep_id: str, network: NetworkMap | None,
                 target_posts: dict[str, list[dict[str, Any]]], rep_posts: list[dict[str, Any]],
                 profiles: dict[str, dict[str, Any]] | None = None, rep_name: str | None = None,
                 rep_url: str | None = None) -> list[WarmPath]:
    """WarmPaths of type mutual_connection for the given targets. Pure over its inputs (no Crustdata calls)."""
    from ara.researchers.engagers import classify_engager
    profiles = profiles or {}
    conns = [c for c in (network.connections if network else []) if c.degree == 1]
    by_slug = {s: c for c in conns if (s := linkedin_slug(c.url))}
    by_name: dict[str, list[Connection]] = {}
    for c in conns:
        if (k := name_key(c.name)):
            by_name.setdefault(k, []).append(c)
    rep_slug = linkedin_slug(rep_url)
    rep_audience: dict[str, Engager] = {}
    for post in rep_posts:
        for e in post_engagers(post, rep_name):
            k = linkedin_slug(e.url) or name_key(e.name)
            if k and k not in rep_audience:
                rep_audience[k] = e
    acct = account.name or account.domain
    best: dict[str, WarmPath] = {}

    def keep(wp: WarmPath) -> None:
        if wp.id not in best or wp.score > best[wp.id].score:
            best[wp.id] = wp

    # ---- b and c: engagement on the target's posts
    for t in targets:
        tslug = linkedin_slug(t.linkedin_url)
        for post in target_posts.get(t.id, []):
            for e in post_engagers(post, t.name):
                eslug = linkedin_slug(e.url)
                if (eslug and eslug in (tslug, rep_slug)) or name_key(e.name) == name_key(t.name):
                    continue
                strength = engagement_strength(e.kind, e.at)
                verb = "commented on" if e.kind == "comment" else "reacted to"
                when = f" on {e.at}" if e.at else ""
                conn, how = match_connection(e, by_slug, by_name)
                if conn is not None:
                    basis_key = "engaged_with_target" if how == "slug" else "engaged_with_target_name"
                    base = ENGAGEMENT_FLOOR + (0.35 if how == "slug" else 0.25) * strength
                    score = round(min(1.0, base * (1.25 if e.replied else 1.0)), 3)
                    why = f"{conn.name} {verb} {t.name}'s post{when}" + (f", and {t.name.split()[0]} replied" if e.replied else "")
                    quote = (e.text or f"{e.name} {verb} {t.name}'s post: " + " ".join((post.get("text") or "").split()[:25]))
                    keep(WarmPath(
                        id=stable_id(account.domain, "mutual_connection", rep_id, conn.id, t.id), account_domain=account.domain,
                        type="mutual_connection", target_contact_id=t.id,
                        via=f"{conn.name} ({current_title(conn) or '?'}, {current_company(conn) or '?'})"[:160], via_url=conn.url,
                        route=f"Ask {conn.first or conn.name}, one of your connections, for an intro to {t.name}: {why}.",
                        suggested_ask=_ask(conn.name, t, account, verb, _topic(post)),
                        score=score, reciprocity=e.replied,
                        connector=Connector(name=conn.name, url=conn.url, photo_url=(conn.enriched.pic if conn.enriched else None) or e.photo,
                                            headline=e.headline or current_title(conn), basis="engaged_with_target",
                                            in_rep_network=True, why=why, post_url=e.post_url, at=e.at),
                        proxy_label=PROXY_LABEL[basis_key],
                        evidence=[_ev("crustdata.social_post_list_live", e.post_url, quote, e.at),
                                  _ev(f"rep_network:{rep_id}", conn.url, f"{conn.name}, {current_title(conn) or '?'} at {current_company(conn) or '?'}, connected {conn.connected_on or 'unknown'}", None)]))
                    continue
                k = linkedin_slug(e.url) or name_key(e.name)
                aud = rep_audience.get(k) if k else None
                if aud is None or classify_engager(e.name, e.headline, None, None) in ("recruiter", "media"):
                    continue
                score = round(min(1.0, ENGAGEMENT_FLOOR + 0.20 * strength), 3)
                why = f"{e.name} {verb} {t.name}'s post{when} and also engages with your posts ({'commented' if aud.kind == 'comment' else 'reacted'}{' on ' + aud.at if aud.at else ''})"
                keep(WarmPath(
                    id=stable_id(account.domain, "mutual_connection", rep_id, k, t.id), account_domain=account.domain,
                    type="mutual_connection", target_contact_id=t.id, via=f"{e.name} ({(e.headline or '')[:80]})"[:160], via_url=e.url,
                    route=f"{e.name} is in both your orbit and {t.name}'s: {why}. Worth a note asking whether they know {t.name.split()[0]}.",
                    suggested_ask=_ask(e.name, t, account, verb, _topic(post)),
                    score=score, reciprocity=e.replied,
                    connector=Connector(name=e.name, url=e.url, photo_url=e.photo or aud.photo, headline=e.headline, basis="shared_engager",
                                        in_rep_network=False, why=why, post_url=e.post_url, at=e.at),
                    proxy_label=PROXY_LABEL["shared_engager"],
                    evidence=[_ev("crustdata.social_post_list_live", e.post_url, e.text or f"{e.name} {verb} {t.name}'s post", e.at),
                              _ev("crustdata.social_post_list_live", aud.post_url, aud.text or f"{aud.name} {'commented on' if aud.kind == 'comment' else 'reacted to'} your post", aud.at)]))

    # ---- a: connections at the account, or sharing an employer/school with the target
    keys = {company_key(account.name), company_key(account.domain.split(".")[0])} | {company_key(a) for a in account.aliases}
    keys.discard("")
    for conn in conns:
        k = company_key(current_company(conn))
        at_account = bool(k) and any(k == x or k.startswith(x + " ") or x.startswith(k + " ") for x in keys)
        if at_account:
            pool = [t for t in targets if name_key(t.name) != name_key(conn.name) and linkedin_slug(t.linkedin_url) != linkedin_slug(conn.url)]
            scored = []
            for t in pool:
                ov_title = area_overlap(current_title(conn), t.title)
                cj = next((j for j in (conn.enriched.jobs if conn.enriched else []) if company_key(j.company) in keys), None)
                ov_dates = _overlap((cj.start, cj.end), _job_span(profiles.get(t.id), account)) if cj else None
                if ov_dates or ov_title > 0:
                    scored.append((0.50 if ov_dates else round(0.30 + 0.15 * ov_title, 3), ov_dates, ov_title, t))
            if not scored:
                continue
            score, ov_dates, ov_title, t = max(scored, key=lambda x: (x[0], x[3].rank_score))
            why = (f"{conn.name} and {t.name} have both been at {acct} at the same time" if ov_dates
                   else f"{conn.name} ({current_title(conn) or '?'}) works at {acct} in a similar area to {t.name} ({t.title or '?'})")
            keep(WarmPath(
                id=stable_id(account.domain, "mutual_connection", rep_id, conn.id, t.id), account_domain=account.domain,
                type="mutual_connection", target_contact_id=t.id, via=f"{conn.name} ({current_title(conn) or '?'}, {acct})"[:160], via_url=conn.url,
                route=f"Ask {conn.first or conn.name}, one of your connections, whether they work with {t.name}: {why}.",
                suggested_ask=_ask(conn.name, t, account, ""), score=score,
                connector=Connector(name=conn.name, url=conn.url, photo_url=conn.enriched.pic if conn.enriched else None,
                                    headline=current_title(conn), basis="colleague_at_account", in_rep_network=True, why=why),
                proxy_label=PROXY_LABEL["colleague_at_account"],
                evidence=[_ev(f"rep_network:{rep_id}", conn.url, f"{conn.name}, {current_title(conn) or '?'} at {current_company(conn) or '?'}, connected {conn.connected_on or 'unknown'}", None),
                          _ev("crustdata.person_enrich", t.linkedin_url, f"{t.name}: {t.title or '?'} at {acct}" + (f" since {t.start_date}" if t.start_date else ""), t.start_date)]))
            continue
        if not conn.enriched or conn.enriched.status != "matched":
            continue
        for t in targets:
            prof = profiles.get(t.id)
            if not prof:
                continue
            emp = ((prof.get("experience") or {}).get("employment_details")) or {}
            tjobs = (emp.get("current") or []) + (emp.get("past") or [])
            hit = None
            for cj in conn.enriched.jobs:
                ck = company_key(cj.company)
                tj = next((j for j in tjobs if ck and company_key(j.get("name")) == ck and ck not in keys), None)
                if tj:
                    ov = _overlap((cj.start, cj.end), (str(tj.get("start_date") or "")[:10] or None, str(tj.get("end_date") or "")[:10] or None))
                    cand = (0.35 if ov else 0.20, "shared_employer", cj.company, ov)
                    hit = cand if hit is None or cand[0] > hit[0] else hit
            if hit is None:
                tschools = {re.sub(r"[^a-z]", "", (s.get("school") or "").lower()) for s in ((prof.get("education") or {}).get("schools") or [])}
                sc = next((s for s in conn.enriched.schools if re.sub(r"[^a-z]", "", s.school.lower()) in tschools), None)
                if sc:
                    hit = (0.20, "shared_school", sc.school, None)
            if hit is None:
                continue
            score, basis, where, ov = hit
            why = (f"{conn.name} and {t.name} both {'studied' if basis == 'shared_school' else 'worked'} at {where}"
                   + (" at the same time" if ov else ""))
            keep(WarmPath(
                id=stable_id(account.domain, "mutual_connection", rep_id, conn.id, t.id), account_domain=account.domain,
                type="mutual_connection", target_contact_id=t.id, via=f"{conn.name} ({current_title(conn) or '?'}, {current_company(conn) or '?'})"[:160],
                via_url=conn.url, route=f"Ask {conn.first or conn.name}, one of your connections, whether they know {t.name}: {why}.",
                suggested_ask=_ask(conn.name, t, account, ""), score=score,
                connector=Connector(name=conn.name, url=conn.url, photo_url=conn.enriched.pic, headline=current_title(conn), basis=basis,
                                    in_rep_network=True, why=why),
                proxy_label=PROXY_LABEL[basis],
                evidence=[_ev("crustdata.person_enrich", conn.url, why, None)]))
    return sorted(best.values(), key=lambda w: w.score, reverse=True)
