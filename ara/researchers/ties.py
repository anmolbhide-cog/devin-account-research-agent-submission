"""Tie strength between two people, from the engagement evidence alone. One place, used by the buying-map graph
(through the strength fields it writes onto every RelationshipEdge) and by warm-path scoring (colleague routes).

Rules (all code, nothing inferred by a model):

  raw(A, B)     = sum over every engagement edge between A and B, in either direction, of KIND_WEIGHT[kind] x decay(at)
                  (decay: 0.5 ** (days / 180); an undated edge counts as a year old)
  base          = raw / STRENGTH_SCALE   (five fresh comments, or ten fresh reactions, saturate at 1.0)
  two-way       = A engaged with B's post and B engaged with A's post (reaction, comment or reply) within 180 days of
                  each other, or B replied directly under A's comment (a reply edge is two-way on its own).
                  Two-way multiplies by RECIPROCAL_BOOST (1.5).
  ICP manager   = on a two-way tie, when one side is ICP-fit (persona_fit >= CHAMPION_FIT, or buying role champion or
                  economic buyer) and sits above the other in the other's inferred reporting line, multiply by a further
                  ICP_MANAGER_BOOST (1.25) and label "strong: two-way with <first name>". The reporting line is inferred
                  (Contact.manager_id), so the reason says so.
  strength      = min(1.0, base x boosts)

Profile edges (same_school, worked_together) never add engagement strength. A pair joined only by a profile edge gets
PROFILE_ONLY_STRENGTH so it can be drawn faintly, with its reason.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from ara.schemas import ENGAGEMENT_KINDS, Contact, RelationshipEdge

__all__ = ["decay", "KIND_WEIGHT", "HALF_LIFE_DAYS", "STRENGTH_SCALE", "RECIPROCAL_BOOST", "ICP_MANAGER_BOOST", "CHAMPION_FIT",
           "Tie", "person_key", "compute_ties", "apply_ties", "is_icp", "reporting_chain", "is_strong_tie", "tie_phrase"]

HALF_LIFE_DAYS = 180.0
KIND_WEIGHT = {"reaction": 1.0, "comment": 2.0, "reply": 2.0, "repost": 1.5, "mention": 1.5, "coauthor": 2.0}
STRENGTH_SCALE = 10.0
RECIPROCAL_BOOST = 1.5
ICP_MANAGER_BOOST = 1.25
RECIPROCAL_WINDOW_DAYS = 180
CHAMPION_FIT = 0.6  # the persona_fit org.pick_anchors uses for an anchor (champion threshold)
PROFILE_ONLY_STRENGTH = 0.1
# "show by default" thresholds for the graph (mirrored in web/lib/buying-graph.ts isStrong)
STRONG_STRENGTH = 0.15
STRONG_COMMENTS = 3
STRONG_TOTAL = 5


def decay(at: str | None, half_life: float = HALF_LIFE_DAYS, today: date | None = None) -> float:
    """0.5 ** (days / half_life); unknown date is treated as 365 days old."""
    days = 365.0
    if at:
        try:
            d = date.fromisoformat(at[:10])
            days = max(0.0, ((today or date.today()) - d).days)
        except ValueError:
            pass
    return round(0.5 ** (days / half_life), 4)


def _slug(url: str | None) -> str:
    u = (url or "").strip().lower().split("?")[0].split("#")[0].rstrip("/")
    return u.rsplit("/", 1)[-1] if "/in/" in u else ""


def _name_key(name: str | None) -> str:
    s = unicodedata.normalize("NFD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)|,.*$", " ", s)  # "Jane Doe, PhD" / "Jane (JD) Doe"
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def person_key(name: str | None, url: str | None, contacts: _Index | None = None) -> str:
    """Stable key for a person: the mapped contact id when the URL slug or the name matches a contact, else the
    LinkedIn slug, else the normalized name. Crustdata post endpoints return ACoAA-style URLs for engagers, so the name
    is the only join for many of them."""
    if contacts is not None:
        hit = contacts.find(name, url)
        if hit:
            return hit.id
    s = _slug(url)
    if s and not s.startswith("acoa"):
        return "in:" + s
    return "n:" + _name_key(name)


class _Index:
    def __init__(self, contacts: Iterable[Contact]):
        self.by_id: dict[str, Contact] = {}
        self.by_slug: dict[str, Contact] = {}
        self.by_name: dict[str, Contact] = {}
        for c in contacts:
            self.by_id[c.id] = c
            s = _slug(c.linkedin_url)
            if s:
                self.by_slug[s] = c
            self.by_name.setdefault(_name_key(c.name), c)

    def find(self, name: str | None, url: str | None) -> Contact | None:
        s = _slug(url)
        if s and s in self.by_slug:
            return self.by_slug[s]
        return self.by_name.get(_name_key(name)) if name else None


def is_icp(c: Contact | None) -> bool:
    return bool(c) and (c.persona_fit >= CHAMPION_FIT or c.buying_role in ("champion", "economic_buyer"))


def reporting_chain(c: Contact, by_id: dict[str, Contact], limit: int = 8) -> list[str]:
    """Ids of c's inferred managers, nearest first."""
    out: list[str] = []
    cur = c
    while cur.manager_id and cur.manager_id in by_id and cur.manager_id not in out and cur.manager_id != c.id and len(out) < limit:
        out.append(cur.manager_id)
        cur = by_id[cur.manager_id]
    return out


@dataclass
class Tie:
    a: str
    b: str
    a_name: str
    b_name: str
    edges: list[RelationshipEdge] = field(default_factory=list)
    a_to_b: int = 0
    b_to_a: int = 0
    comments: int = 0
    reactions: int = 0
    replies: int = 0
    other: int = 0
    profile: list[str] = field(default_factory=list)
    latest: str | None = None
    raw: float = 0.0
    reciprocal: bool = False
    icp_manager: str | None = None
    strength: float = 0.0
    reason: str = ""

    @property
    def total(self) -> int:
        return self.comments + self.reactions + self.replies + self.other


def _days_apart(x: str | None, y: str | None) -> float:
    try:
        return abs((date.fromisoformat((x or "")[:10]) - date.fromisoformat((y or "")[:10])).days)
    except ValueError:
        return float("inf") if (x and y) else 0.0  # an undated side cannot disprove the window; dated garbage can


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def tie_phrase(t: Tie) -> str:
    bits = []
    if t.comments:
        bits.append(_plural(t.comments, "comment"))
    if t.replies:
        bits.append(_plural(t.replies, "reply") if t.replies == 1 else f"{t.replies} replies")
    if t.reactions:
        bits.append(_plural(t.reactions, "reaction"))
    if t.other:
        bits.append(_plural(t.other, "repost or mention"))
    return ", ".join(bits)


def compute_ties(edges: list[RelationshipEdge], contacts: list[Contact], today: date | None = None) -> dict[tuple[str, str], Tie]:
    idx = _Index(contacts)
    ties: dict[tuple[str, str], Tie] = {}
    directed: dict[tuple[str, str], list[RelationshipEdge]] = {}
    for e in edges:
        s = person_key(e.src_name, e.src_url, idx)
        d = person_key(e.dst_name, e.dst_url, idx)
        if s == d:
            continue
        a, b = sorted((s, d))
        names = {s: e.src_name, d: e.dst_name}
        t = ties.setdefault((a, b), Tie(a=a, b=b, a_name=names[a], b_name=names[b]))
        t.edges.append(e)
        if e.kind not in ENGAGEMENT_KINDS:
            label = "same school" if e.kind == "same_school" else "worked together"
            t.profile.append(f"{label}: {e.text}" if e.text else label)
            continue
        directed.setdefault((s, d), []).append(e)
        if s == a:
            t.a_to_b += 1
        else:
            t.b_to_a += 1
        if e.kind == "comment":
            t.comments += 1
        elif e.kind == "reply":
            t.replies += 1
        elif e.kind == "reaction":
            t.reactions += 1
        else:
            t.other += 1
        t.raw += KIND_WEIGHT.get(e.kind, 1.0) * decay(e.at, today=today)
        if e.at and (t.latest is None or e.at[:10] > t.latest):
            t.latest = e.at[:10]
    for (a, b), t in ties.items():
        if not (t.a_to_b or t.b_to_a):
            t.strength = PROFILE_ONLY_STRENGTH
            t.reason = "; ".join(sorted(set(t.profile)))[:300] + " (from both profiles, no engagement seen)"
            continue
        ab, ba = directed.get((a, b), []), directed.get((b, a), [])
        t.reciprocal = any(e.kind == "reply" for e in ab + ba) or any(
            _days_apart(x.at, y.at) <= RECIPROCAL_WINDOW_DAYS for x in ab for y in ba)
        mult = RECIPROCAL_BOOST if t.reciprocal else 1.0
        if t.reciprocal:
            ca, cb = idx.by_id.get(a), idx.by_id.get(b)
            for hi, lo in ((ca, cb), (cb, ca)):
                if hi and lo and is_icp(hi) and hi.id in reporting_chain(lo, idx.by_id):
                    t.icp_manager = hi.id
                    mult *= ICP_MANAGER_BOOST
                    break
        t.strength = round(min(1.0, t.raw / STRENGTH_SCALE * mult), 3)
        what = tie_phrase(t)
        when = f", latest {t.latest}" if t.latest else ""
        if t.icp_manager:
            mgr = idx.by_id[t.icp_manager]
            first = (mgr.name.split() or [mgr.name])[0]
            t.reason = (f"strong: two-way with {first} ({what}{when}); {first} is ICP-fit and above the other in the inferred "
                        f"reporting line; x{RECIPROCAL_BOOST} two-way x{ICP_MANAGER_BOOST} ICP manager")
        elif t.reciprocal:
            t.reason = f"two-way: they engage with each other's posts ({what}{when}); x{RECIPROCAL_BOOST}"
        else:
            src = t.a_name if t.a_to_b else t.b_name
            t.reason = f"one-way: {src} engages with the other's posts ({what}{when})"
        if t.profile:
            t.reason += "; also " + "; ".join(sorted(set(t.profile)))[:200]
    return ties


def apply_ties(edges: list[RelationshipEdge], contacts: list[Contact], today: date | None = None) -> dict[tuple[str, str], Tie]:
    """Compute ties and write reciprocal / strength / strength_reason onto every edge of each pair."""
    ties = compute_ties(edges, contacts, today)
    for t in ties.values():
        for e in t.edges:
            e.reciprocal, e.strength, e.strength_reason = t.reciprocal, t.strength, t.reason
    return ties


def is_strong_tie(t: Tie, today: date | None = None) -> bool:
    """Shown by default on the map: strength over STRONG_STRENGTH, two-way, or 3+ comments / 5+ engagements in 180 days."""
    recent = [e for e in t.edges if e.kind in ENGAGEMENT_KINDS and decay(e.at, today=today) >= 0.5]
    rc = sum(1 for e in recent if e.kind in ("comment", "reply"))
    return t.reciprocal or t.strength >= STRONG_STRENGTH or rc >= STRONG_COMMENTS or len(recent) >= STRONG_TOTAL
