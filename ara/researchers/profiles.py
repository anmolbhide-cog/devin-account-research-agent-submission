"""Profile enrichment for the buying map and the detail behind each relationship edge.

Two jobs, both built on Crustdata responses the run already pays for or caches:

1. ``enrich_contact_profiles``: person_enrich (1 credit per matched profile, cached 30 days, 25 URLs per call)
   fills ``Contact.photo_url`` (a Crustdata-hosted permalink that does not expire), ``headline``, ``summary``,
   ``followers`` and ``connections``. No contact add-ons are requested, so the per-contact cost stays at the base credit.
2. ``annotate_edges``: re-reads the anchors' live posts (the same call the warm-path researcher makes, so a cache hit
   inside a run) and attaches to every reaction/comment/reply edge the reaction type, the comment text (or the first
   words of the post for a reaction) and the engager's photo. This is what the hierarchy graph shows when an edge is
   clicked: not "A is connected to B" but "A liked B's post about X on date Y".

Photos on edges come from LinkedIn media URLs that expire after a few weeks; the UI falls back to initials.
"""
from __future__ import annotations

import logging
from typing import Any

from ara.adapters.cache import CacheMiss
from ara.adapters.crustdata import Crustdata
from ara.schemas import Contact, Evidence, RelationshipEdge, now_iso

__all__ = ["enrich_contact_profiles", "annotate_edges", "edge_detail", "post_excerpt", "ENRICH_FIELDS"]

log = logging.getLogger(__name__)

ENRICH_FIELDS = [
    "basic_profile.name", "basic_profile.headline", "basic_profile.summary", "basic_profile.profile_picture_permalink",
    "basic_profile.location.raw", "professional_network.profile_picture_permalink",
    "professional_network.followers", "professional_network.connections", "professional_network.headline",
    "professional_network.summary", "social_handles.professional_network_identifier",
]
BATCH = 25
EXCERPT_WORDS = 30


def _slug(url: str | None) -> str:
    u = (url or "").strip().lower().rstrip("/")
    return u.rsplit("/", 1)[-1] if u else ""


def _pic(p: dict[str, Any]) -> str | None:
    bp, pn = p.get("basic_profile") or {}, p.get("professional_network") or {}
    return (bp.get("profile_picture_permalink") or pn.get("profile_picture_permalink")
            or pn.get("profile_picture_url") or bp.get("profile_picture_url") or None)


def _apply(c: Contact, p: dict[str, Any]) -> None:
    bp, pn = p.get("basic_profile") or {}, p.get("professional_network") or {}
    c.photo_url = _pic(p) or c.photo_url
    c.headline = bp.get("headline") or pn.get("headline") or c.headline
    c.summary = bp.get("summary") or pn.get("summary") or c.summary or None
    if isinstance(pn.get("followers"), int):
        c.followers = pn["followers"]
    if isinstance(pn.get("connections"), int):
        c.connections = pn["connections"]
    if not c.location and (bp.get("location") or {}).get("raw"):
        c.location = bp["location"]["raw"]
    c.evidence.append(Evidence(
        source="crustdata.person_enrich", tier=2, url=c.linkedin_url,
        quote=f"profile enriched: photo {'yes' if c.photo_url else 'no'}, {c.followers or 0} followers" + (f"; {c.headline}" if c.headline else ""),
        observed_at=None, retrieved_at=now_iso(), extractor="ara.researchers.profiles:enrich_contact_profiles",
    ))


def enrich_contact_profiles(cd: Crustdata, contacts: list[Contact], only_missing: bool = True) -> int:
    """Fill photo/headline/summary/followers on every contact with a LinkedIn URL. Returns the number updated.
    Offline (cache-only) runs skip batches that are not cached instead of failing the org map."""
    # sorted so the same contact set always forms the same 25-URL batches (stable cache keys across reruns)
    todo = sorted((c for c in contacts if c.linkedin_url and (not only_missing or not c.photo_url)), key=lambda c: c.linkedin_url or "")
    if not todo:
        return 0
    by_slug: dict[str, Contact] = {_slug(c.linkedin_url): c for c in todo}
    updated = 0
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        try:
            rows = cd.person_enrich_batch([c.linkedin_url for c in batch if c.linkedin_url], fields=ENRICH_FIELDS)
        except CacheMiss:
            log.warning("offline: no cached person_enrich for %d contacts", len(batch))
            continue
        for row in rows or []:
            matches = row.get("matches") or []
            p = (matches[0] or {}).get("person_data") if matches else None
            if not p or row.get("match_status") == "not_found":
                continue
            key = _slug(row.get("matched_on")) or _slug(((p.get("social_handles") or {}).get("professional_network_identifier") or {}).get("profile_url"))
            c = by_slug.get(key)
            if c is None:
                continue
            _apply(c, p)
            updated += 1
    log.info("enriched %d/%d contact profiles (%d with a photo)", updated, len(todo), sum(1 for c in todo if c.photo_url))
    return updated


# ---------------------------------------------------------------------------------------------------------------
# edge detail
# ---------------------------------------------------------------------------------------------------------------
def post_excerpt(text: str | None, n: int = EXCERPT_WORDS) -> str | None:
    words = (text or "").split()
    if not words:
        return None
    return " ".join(words[:n]) + (" …" if len(words) > n else "")


def edge_detail(person: dict[str, Any], kind: str, comment_text: str | None, post_text: str | None,
                reaction_type: str | None = None) -> dict[str, Any]:
    """The RelationshipEdge fields that explain an engagement, from a live-post reactor/commenter entry."""
    return {
        "reaction_type": (reaction_type or None) if kind == "reaction" else None,
        "text": (comment_text or "").strip()[:600] or (post_excerpt(post_text) if kind == "reaction" else None),
        "src_photo_url": person.get("profile_picture_url") or None,
    }


def _same_person(p: dict[str, Any], e: RelationshipEdge) -> bool:
    purl = _slug(p.get("professional_network_url"))
    if purl and _slug(e.src_url):
        return purl == _slug(e.src_url)
    return (p.get("name") or "").strip().lower() == e.src_name.strip().lower()


def annotate_edges(cd: Crustdata, anchors: list[Contact], edges: list[RelationshipEdge], posts_per_anchor: int,
                   fields: list[str], max_reactors: int, max_comments: int, anchors_limit: int) -> int:
    """Attach reaction_type/text/src_photo_url to edges built from the anchors' live posts. Same call signature as the
    warm-path researcher so every call is a cache hit within the run. Returns the number of edges annotated."""
    want = [e for e in edges if e.kind in ("reaction", "comment", "reply") and e.post_url and (e.text is None or e.src_photo_url is None)]
    if not want:
        return 0
    by_post: dict[str, list[RelationshipEdge]] = {}
    for e in want:
        by_post.setdefault(e.post_url or "", []).append(e)
    done = 0
    for a in anchors[:anchors_limit]:
        if not a.linkedin_url:
            continue
        try:
            r = cd.social_post_list_live(a.linkedin_url, limit=posts_per_anchor, fields=fields, max_reactors=max_reactors, max_comments=max_comments)
        except CacheMiss:
            log.warning("offline: no cached engagement posts for %s; edges stay unannotated", a.name)
            continue
        a_as_src = RelationshipEdge(src_name=a.name, src_url=a.linkedin_url, dst_name="", kind="reply")
        for post in (r.get("posts") or []) if isinstance(r, dict) else []:
            targets = by_post.get(post.get("share_url") or "")
            if not targets:
                continue
            text = post.get("text")
            reactors = [(rx.get("reactor") or {}, rx.get("reaction_type")) for rx in post.get("reactors") or []]
            comments = [(cm.get("commenter") or {}, cm.get("comment_text")) for cm in post.get("comments") or []]
            for e in targets:
                if e.kind == "reply":
                    # src is the anchor replying to dst's comment; the reply text is the anchor's own comment on the post
                    own = [t for p, t in comments if _same_person(p, a_as_src)]
                    if own:
                        e.text = e.text or " ".join(t or "" for t in own).strip()[:600] or None
                    e.src_photo_url = e.src_photo_url or a.photo_url
                    done += 1
                    continue
                hit: tuple[dict[str, Any], str | None, str | None] | None = None
                if e.kind == "reaction":
                    for p, rtype in reactors:
                        if _same_person(p, e):
                            hit = (p, None, rtype)
                            break
                else:
                    for p, ctext in comments:
                        if _same_person(p, e):
                            hit = (p, ctext, None)
                            break
                if not hit:
                    continue
                p, ctext, rtype = hit
                d = edge_detail(p, e.kind, ctext, text, rtype)
                e.reaction_type = e.reaction_type or d["reaction_type"]
                e.text = e.text or d["text"]
                e.src_photo_url = e.src_photo_url or d["src_photo_url"]
                done += 1
    log.info("annotated %d/%d engagement edges", done, len(want))
    return done
