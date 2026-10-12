"""Inferred reporting tree over the people who matter for the deal: the org chart behind the buying map.

Everything here is computed in code from stored data (titles, Crustdata seniority and department fields, start dates
and the colleague engagement edges). Nothing is a confirmed reporting line, so every line carries a confidence in
0..1 and a one-sentence rationale that says it is inferred. No network calls: `ara hierarchy <domain>` and
GET /accounts/<domain>/org-chart recompute from the run store (or samples/<domain>/) and ARA_OFFLINE=1 works.

Who is in the tree (capped, default MAX_NODES = 100, so the chart stays readable; the cap is explained in `notes`):
  1. the anchors (buying-center contacts, Contact.is_anchor);
  2. their chain of inferred managers up to the most senior technology leader found (CTO / CIO / CDO / CDIO / EVP or
     SVP of technology or engineering) and the CEO when either is among the contacts;
  3. the direct reports of each anchor (up to REPORTS_PER_ANCHOR, best confidence first), then the reports of those
     reports (up to REPORTS_PER_REPORT each) until the cap is reached. People two levels below an anchor let a rep
     cast a wider net without placing all 3,000+ employees.

How "B reports to A" is scored. Candidates A must be strictly above B on the title ladder (a lateral peer is never
made a manager) and no more than MAX_GAP rungs above. Each signal adds to the confidence; weights:

  ladder       title seniority ladder parsed from the title text (C-level > SVP/EVP > VP > Senior Director > Director
               > Senior Manager > Manager > Lead/Staff/Principal > IC; Crustdata seniority_level is the fallback
               for executive levels only): one rung above +0.25, two +0.18, three +0.10, four +0.04.
  unit         same sub_department +0.18, else same department +0.09, else same function_category +0.05; a
               different known department with no title overlap at all -0.04.
  overlap      org.title_overlap (Jaccard on content words): +0.22 x min(1, j / 0.5), so sharing half the words
               saturates; the shared words are quoted in the rationale.
  area         B's title names A's area ("Director, Platform Engineering" under "VP Platform Engineering": A's
               content words all appear in B's title) +0.12; B's title names A's office ("Chief of Staff to the CTO",
               "Office of the CIO") +0.15.
  engagement   two-way post engagement between A and B (ties.compute_ties, reciprocal) +0.08 + 0.07 x min(1,
               strength / 0.5); one-way (one of them engages with the other's posts) +0.03. Only added when the
               ladder AND at least one of unit / overlap / area already say A is plausibly B's manager; engagement
               never makes a line on its own.
  start        A's start date at the account earlier than B's (both known) +0.03; A started after B -0.02.
  uniqueness   exactly one plausible manager at the next level up (best beats the runner-up by >= 0.15 or is the
               only candidate above MIN_CONF) +0.06; two or more candidates within 0.05 of the best -0.05.
  crustdata    the cached person_search / person_enrich responses were checked: Crustdata carries no manager or
               org-structure field for a person (current employment has title, seniority, department, dates only),
               so `crustdata_manager_hint` is a no-op hook returning None. If such a field appears, plug it in there
               (weight 0.50, and it should win over every title signal).

  confidence = min(0.90, sum of the above); a line is drawn at MIN_CONF = 0.35. Heads of chains that no candidate
  explains are placed under the top technology leader when their score reaches WEAK_CONF = 0.15 (the rationale
  says "weakly"); company-wide C-level people are placed under the CEO (structural rule, +0.30) when a CEO is on
  file. Every existing Contact.manager_id whose manager_confidence is higher than the new inference is kept.

Outputs per contact in the tree: manager_id / manager_confidence / manager_rationale, reports_count, and
`closeness` ({other_contact_id: {strength, reciprocal, engagements, last_at}}) for the engagement lines the chart
draws between two drawn people. Persisted like the other contact fields (store + samples/<domain>/contacts.json).
"""
from __future__ import annotations

import json
import logging
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from ara.config import settings
from ara.researchers.org import _content_words
from ara.researchers.ties import ENGAGEMENT_KINDS, Tie, compute_ties, is_strong_tie
from ara.schemas import Account, Contact, RelationshipEdge, now_iso

__all__ = [
    "RANK_NAMES", "title_rank", "score_line", "infer_hierarchy", "apply_hierarchy", "Hierarchy", "Line",
    "org_chart_payload", "load_account_data", "persist_hierarchy", "crustdata_manager_hint",
    "MAX_NODES", "MIN_CONF", "WEAK_CONF", "REPORTS_PER_ANCHOR", "REPORTS_PER_REPORT",
]

log = logging.getLogger(__name__)

MAX_NODES = 100
MAX_GAP = 4
MIN_MANAGER_RANK = 3  # leads, staff and principals are individual contributors: never a manager
MIN_CONF = 0.35
WEAK_CONF = 0.15
CONF_CAP = 0.90
REPORTS_PER_ANCHOR = 6
REPORTS_PER_REPORT = 3
CHAIN_DEPTH = 6

W_LADDER = {1: 0.25, 2: 0.18, 3: 0.10, 4: 0.04}
W_SUBDEPT, W_DEPT, W_FUNCTION, W_OTHER_DEPT = 0.18, 0.09, 0.05, -0.04
W_OVERLAP, OVERLAP_SATURATION = 0.22, 0.5
W_AREA, W_OFFICE = 0.12, 0.15
W_TWO_WAY, W_TWO_WAY_STRENGTH, W_ONE_WAY = 0.08, 0.07, 0.03
W_START_BEFORE, W_START_AFTER = 0.03, -0.02
W_UNIQUE, W_AMBIGUOUS = 0.06, -0.05
W_CEO_RULE, CEO_RULE_CAP = 0.20, 0.45  # a company-wide C-level under the CEO: structural, never above 0.45
W_TOP_RULE, TOP_RULE_CAP = 0.30, 0.60  # the top technology leader under the CEO
W_CRUSTDATA = 0.50

RANK_NAMES = {10: "CEO", 9: "C-level", 8: "SVP/EVP", 7: "VP", 6: "Senior Director", 5: "Director", 4: "Senior Manager",
              3: "Manager", 2: "Lead/Staff/Principal", 1: "Individual contributor", 0: "unknown"}

# Titles where "chief" or "CTO" are part of someone else's office: never the person's own rank.
_OFFICE_OF = re.compile(r"\b(office of the|chief of staff|assistant to|\bea\b to|executive assistant|to the (ceo|cto|cio|cdo|cdio|cdao|ciso))\b", re.I)
_CEO = re.compile(r"^(global )?(chief executive officer|ceo|president)( (&|and) (ceo|chief executive officer))?\s*$", re.I)
CEO_MIN_FOLLOWERS = 500  # "President & CEO" with no following is someone's side business, not the account's chief
_C_OFFICER = re.compile(r"\bchief\b[\w&,./' -]*?\bofficer\b", re.I)
_C_ACRONYM = re.compile(r"\b(cto|cio|ciso|cdo|cdio|cdao|cdaao|cpo|cfo|coo|cmo|chro|cro|cso|cao|ceo)\b", re.I)
_C_CHIEF_X = re.compile(r"^(global |interim |deputy )?chief (digital|technology|information|data|ai|software|product|security|enterprise|scientist|architect|analytics|technical|innovation|strategy|privacy|model risk)\b", re.I)
_NOT_C_LEVEL = re.compile(r"\bchief (program|platform|functional|process|design|vehicle|project|product engineer|engineer|engineering|technology manager|data scientist|of staff)\b|\bchief$", re.I)
_SVP = re.compile(r"\b(evp|svp|executive vice president|senior vice president|managing vice president|mvp|group vice president)\b", re.I)
_VP = re.compile(r"\b(vp|vice president|global head)\b", re.I)
_SR_DIR = re.compile(r"\b(senior director|sr\.? director|executive director|head of|avp|assistant vice president|general manager|\bgm\b)\b", re.I)
_DIR = re.compile(r"\b(director|chief of staff|chief [\w ]*engineer|chief program manager|associate director)\b", re.I)
_SR_MGR = re.compile(r"\b(senior manager|sr\.? manager|group manager|senior engineering manager|manager ii|manager 2)\b", re.I)
_MGR = re.compile(r"\b(manager|supervisor|team leader)\b", re.I)
_IC_MANAGER = re.compile(r"\b(product|program|project|account|relationship|portfolio|release|delivery|technical program|category|brand|marketing|community|content|partner|customer success|sales)\s+manager\b", re.I)
_LEAD = re.compile(r"\b(staff|principal|lead|distinguished|fellow|architect|tech lead|technical lead|senior staff)\b", re.I)
_SENIORITY_RANK = {"CXO": 9, "Vice President": 7, "Director": 5, "Owner / Partner": 5}
_GENERIC_AREA = {"engineering", "technology", "software", "it", "digital", "data", "technical", "systems", "solutions", "product"}
_TECH_LEADER = re.compile(r"\b(cto|cio|cdo|cdio|cdao|cdaao|chief (technology|information|digital|data|software|ai|technical|enterprise technology)|"
                          r"(evp|svp|executive vice president|senior vice president)[^,;|]*(technology|engineering|digital|software|information))\b", re.I)


def title_rank(title: str | None, seniority: str | None = None) -> int:
    """Rung on the title ladder, 10 (CEO) down to 1 (individual contributor); 0 when there is no title at all.
    Parsed from the title text; Crustdata seniority_level fills in only for executive levels when the title has no
    ladder word (an engineer Crustdata calls "Entry Level Manager" stays an IC)."""
    t = (title or "").strip()
    if not t:
        return _SENIORITY_RANK.get(seniority or "", 0)
    # "Chief of Staff to the CTO" / "Office of the CIO, Program Lead": the C-level words belong to someone else's office
    own = _C_ACRONYM.sub(" ", _C_OFFICER.sub(" ", _OFFICE_OF.sub(" ", t))) if _OFFICE_OF.search(t) else t
    ranks: list[int] = []
    if not _OFFICE_OF.search(t) and _CEO.search(own):
        ranks.append(10)
    if (_C_OFFICER.search(own) or _C_ACRONYM.search(own) or _C_CHIEF_X.search(own)) and not (_NOT_C_LEVEL.search(own) and not _C_OFFICER.search(own) and not _C_ACRONYM.search(own)):
        ranks.append(9)
    if _SVP.search(own):
        ranks.append(8)
    if _VP.search(own):
        ranks.append(7)
    if _SR_DIR.search(own):
        ranks.append(6)
    if _DIR.search(t):
        ranks.append(5)
    if _SR_MGR.search(t):
        ranks.append(4)
    if _MGR.search(t) and not _IC_MANAGER.search(t):
        ranks.append(3)
    if _LEAD.search(t) or _IC_MANAGER.search(t):
        ranks.append(2)
    if ranks:
        return max(ranks)
    return _SENIORITY_RANK.get(seniority or "", 1)


def _acronyms(title: str | None) -> set[str]:
    """Acronyms a title can be referred to by: explicit (CTO) and derived from "Chief X Y Officer" -> CXYO."""
    t = title or ""
    out = {m.lower() for m in _C_ACRONYM.findall(t)}
    for m in re.finditer(r"\bchief\b([\w&,./' -]*?)\bofficer\b", t, re.I):
        words = [w for w in re.findall(r"[a-z]+", m.group(1).lower()) if w not in ("and", "of", "the", "interim", "deputy")]
        if words:
            out.add("c" + "".join(w[0] for w in words) + "o")
    return out


def crustdata_manager_hint(contact: Contact) -> str | None:
    """Signal 7, Crustdata org data. The cached person_search and person_enrich responses hold no manager, reports_to
    or org-structure field (checked on the Ford and Capital One caches), so this returns None. If Crustdata adds one,
    read it from Contact.evidence / background here and score_line gives it W_CRUSTDATA."""
    return None


def _first(name: str) -> str:
    w = re.sub(r"\(.*?\)", " ", name or "").strip().split()
    w = [x for x in w if not re.fullmatch(r"(dr|mr|ms|mrs|prof)\.?", x, re.I)]
    return (w[0] if w else name).rstrip(",")


@dataclass
class Line:
    manager_id: str
    confidence: float
    rationale: str
    parts: dict[str, float] = field(default_factory=dict)
    weak: bool = False


@dataclass
class Hierarchy:
    """What infer_hierarchy returns: the tree (ordered ids), the inferred lines, the engagement ties among drawn people."""
    tree: list[str]
    roots: list[str]
    lines: dict[str, Line]
    ranks: dict[str, int]
    ties: dict[tuple[str, str], Tie]
    top_leader_id: str | None
    ceo_id: str | None
    anchors: list[str]
    notes: list[str]
    reports: dict[str, list[str]] = field(default_factory=dict)

    def closeness(self, cid: str) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for (a, b), t in self.ties.items():
            if cid not in (a, b) or not (t.a_to_b or t.b_to_a):
                continue
            other = b if a == cid else a
            if other in self.lines or other in self.tree:
                out[other] = {"strength": t.strength, "reciprocal": t.reciprocal, "engagements": t.total, "last_at": t.latest}
        return out


class _Ctx:
    """Precomputed per-contact facts and the rank-sorted indexes candidate managers and reports are drawn from."""

    def __init__(self, contacts: list[Contact], edges: list[RelationshipEdge], today: date | None):
        self.by_id = {c.id: c for c in contacts}
        self.rank = {c.id: title_rank(c.title, c.seniority) for c in contacts}
        self.words = {c.id: _content_words(c.title) for c in contacts}
        self.acr = {c.id: _acronyms(c.title) for c in contacts}
        self.office = {c.id: bool(c.title and _OFFICE_OF.search(c.title)) for c in contacts}
        self.lower = {c.id: (c.title or "").lower() for c in contacts}
        self._relevant: dict[str, bool] = {}
        self.best: dict[str, tuple[Line | None, list[tuple[float, str]]]] = {}
        self.ties: dict[tuple[str, str], Tie] = {}
        self.tie_of: dict[str, dict[str, Tie]] = defaultdict(dict)
        if edges:
            for key, t in compute_ties(edges, contacts, today).items():
                if key[0] in self.by_id and key[1] in self.by_id:
                    self.ties[key] = t
                    self.tie_of[key[0]][key[1]] = t
                    self.tie_of[key[1]][key[0]] = t
        # every index list is sorted by rank, descending, with a parallel list of ranks for bisecting a rung window
        by_sub: dict[str, list[str]] = defaultdict(list)
        by_dept: dict[str, list[str]] = defaultdict(list)
        by_word: dict[str, list[str]] = defaultdict(list)
        for c in sorted(contacts, key=lambda c: -self.rank[c.id]):
            if not c.title:
                continue
            if c.sub_department:
                by_sub[c.sub_department].append(c.id)
            if c.department:
                by_dept[c.department].append(c.id)
            for w in self.words[c.id]:
                by_word[w].append(c.id)
        self.by_sub = {k: (v, [-self.rank[x] for x in v]) for k, v in by_sub.items()}
        self.by_dept = {k: (v, [-self.rank[x] for x in v]) for k, v in by_dept.items()}
        self.by_word = {k: (v, [-self.rank[x] for x in v]) for k, v in by_word.items()}

    def relevant(self, cid: str) -> bool:
        r = self._relevant.get(cid)
        if r is None:
            r = self._relevant[cid] = relevant(self.by_id[cid])
        return r

    def _window(self, cid: str, lo: int, hi: int) -> set[str]:
        """Ids in the neighbourhood of cid (same sub-department, department, a shared title word, or a tie) whose rank
        is in [lo, hi]."""
        c = self.by_id[cid]
        out: set[str] = set()
        lists = []
        if c.sub_department and c.sub_department in self.by_sub:
            lists.append(self.by_sub[c.sub_department])
        if c.department and c.department in self.by_dept:
            lists.append(self.by_dept[c.department])
        for w in self.words[cid]:
            if w in self.by_word:
                lists.append(self.by_word[w])
        for ids, neg in lists:
            i, j = bisect_left(neg, -hi), bisect_right(neg, -lo)
            out.update(ids[i:j])
        for other in self.tie_of.get(cid, {}):
            if lo <= self.rank[other] <= hi and self.by_id[other].title:
                out.add(other)
        out.discard(cid)
        return out

    def candidates_above(self, cid: str) -> list[str]:
        r = self.rank[cid]
        tech = bool(_TECH_WORDS.search(self.by_id[cid].title or ""))
        # a CFO, HR or marketing executive is never the inferred manager of someone with a technology title
        return sorted(a for a in self._window(cid, max(r + 1, MIN_MANAGER_RANK), r + MAX_GAP) if not (tech and _NON_TECH_MANAGER.search(self.lower[a])))

    def candidates_below(self, cid: str) -> list[str]:
        r = self.rank[cid]
        return [b for b in sorted(self._window(cid, r - MAX_GAP, r - 1)) if self.relevant(b)]


_NON_TECH_MANAGER = re.compile(r"\b(cfo|chief financial|finance|financial officer|treasur\w*|\bhr\b|human resources|people officer|marketing|sales|"
                               r"legal|counsel|communications|public affairs|procurement|supplier management|facilities|real estate)\b", re.I)
_TECH_WORDS = re.compile(r"\b(engineer\w*|software|platform\w*|cloud|data|ai|ml|architect\w*|devops|sre|technology|digital|security|"
                         r"developer|infrastructure|analytics|machine learning|it|information|systems?|applications?|automation)\b", re.I)


def relevant(c: Contact) -> bool:
    """Worth a place in the chart as someone's report: a buyer role, a persona match, the technology department, or a
    technology title; never an off-domain title (HR, marketing, plant, vehicle hardware) per personas.yaml."""
    from ara.researchers.org import load_personas, off_domain_multiplier
    try:
        if off_domain_multiplier(c.title, c.sub_department, load_personas()) <= 0.3:
            return False
    except Exception:  # noqa: BLE001 - a missing personas file must not break the chart
        pass
    return (c.buying_role not in ("wider_net", "unknown") or c.persona_fit >= 0.4 or c.department == "Engineering & Technology"
            or bool(_TECH_WORDS.search(c.title or "")))


def score_line(b: Contact, a: Contact, ctx: _Ctx | None = None, ties: dict[tuple[str, str], Tie] | None = None) -> tuple[float, dict[str, float], list[tuple]]:
    """Raw score for "b reports to a" before the uniqueness term: (score, parts, rationale clauses). 0 when a is not
    strictly above b on the ladder. The clauses are cheap tuples; `_sentence` turns them into words for the winning
    candidate only (this runs ~10^6 times on a 6,000-person account). `ties` may be given instead of a context (tests)."""
    ra, rb = (ctx.rank[a.id], ctx.rank[b.id]) if ctx else (title_rank(a.title, a.seniority), title_rank(b.title, b.seniority))
    gap = ra - rb
    if gap <= 0 or gap > MAX_GAP or not a.title or ra < MIN_MANAGER_RANK:
        return 0.0, {}, []
    parts: dict[str, float] = {"ladder": W_LADDER[gap]}
    why: list[tuple] = [("ladder", gap, rb, ra)]
    wa = ctx.words[a.id] if ctx else _content_words(a.title)
    wb = ctx.words[b.id] if ctx else _content_words(b.title)
    shared = wa & wb
    j = round(len(shared) / len(wa | wb), 3) if (wa and wb) else 0.0  # == org.title_overlap(a.title, b.title)
    if a.sub_department and a.sub_department == b.sub_department:
        parts["unit"] = W_SUBDEPT
        why.append(("subdept", a.sub_department))
    elif a.department and a.department == b.department:
        parts["unit"] = W_DEPT
        why.append(("dept", a.department))
    elif a.function_category and a.function_category == b.function_category:
        parts["unit"] = W_FUNCTION
        why.append(("function", a.function_category))
    elif a.department and b.department and a.department != b.department and not shared:
        parts["unit"] = W_OTHER_DEPT
        why.append(("other_dept", b.department, a.department))
    if j > 0:
        parts["overlap"] = round(W_OVERLAP * min(1.0, j / OVERLAP_SATURATION), 3)
        why.append(("overlap", ", ".join(sorted(shared))))
    if len(wa) >= 2 and wa <= wb:  # "Director, Platform Engineering" names everything in "VP Platform Engineering"
        parts["area"] = W_AREA
        why.append(("area",))
    acr_a = ctx.acr[a.id] if ctx else _acronyms(a.title)
    if acr_a and (ctx.office[b.id] if ctx else bool(b.title and _OFFICE_OF.search(b.title))):
        tb = ctx.lower[b.id] if ctx else (b.title or "").lower()
        if any(re.search(rf"\b{re.escape(x)}\b", tb) for x in acr_a):
            parts["office"] = W_OFFICE
            why.append(("office",))
    hint = crustdata_manager_hint(b)
    if hint and hint == a.id:
        parts["crustdata"] = W_CRUSTDATA
        why.append(("crustdata",))
    org_signal = any(k in parts for k in ("unit", "overlap", "area", "office", "crustdata")) and parts.get("unit", 0) >= 0
    tie = (ctx.tie_of.get(a.id, {}).get(b.id) if ctx else (ties or {}).get(tuple(sorted((a.id, b.id)))))
    if tie and (tie.a_to_b or tie.b_to_a) and org_signal:
        if tie.reciprocal:
            parts["engagement"] = round(W_TWO_WAY + W_TWO_WAY_STRENGTH * min(1.0, tie.strength / 0.5), 3)
            why.append(("two_way", tie.total, tie.latest))
        else:
            parts["engagement"] = W_ONE_WAY
            b_engages = (tie.a == b.id and tie.a_to_b) or (tie.b == b.id and tie.b_to_a)
            why.append(("one_way", "b" if b_engages else "a", tie.total))
    if a.start_date and b.start_date:
        if a.start_date[:10] < b.start_date[:10]:
            parts["start"] = W_START_BEFORE
            why.append(("start", a.start_date[:7], b.start_date[:7]))
        elif a.start_date[:10] > b.start_date[:10]:
            parts["start"] = W_START_AFTER
    return round(sum(parts.values()), 3), parts, why


def _clause(b: Contact, a: Contact, w: tuple) -> str:
    fa, fb = _first(a.name), _first(b.name)
    k = w[0]
    if k == "ladder":
        _, gap, rb, ra = w
        return f"{fb} is {'one rung' if gap == 1 else f'{gap} rungs'} below {fa} on the title ladder ({RANK_NAMES[rb]} vs {RANK_NAMES[ra]})"
    if k == "subdept":
        return f"both sit in {w[1]}"
    if k == "dept":
        return f"both are in {w[1]}"
    if k == "function":
        return f"same function ({w[1]})"
    if k == "other_dept":
        return f"different departments ({w[1]} vs {w[2]})"
    if k == "overlap":
        return f"the titles share '{w[1]}'"
    if k == "area":
        return f"{fb}'s title names {fa}'s area"
    if k == "office":
        return f"{fb}'s title names {fa}'s office"
    if k == "crustdata":
        return "Crustdata lists this reporting line"
    if k == "two_way":
        return f"they engage with each other's posts (two-way, {w[1]} interaction{'s' if w[1] != 1 else ''}" + (f", latest {w[2]}" if w[2] else "") + ")"
    if k == "one_way":
        src, dst = (fb, fa) if w[1] == "b" else (fa, fb)
        return f"{src} engages with {dst}'s posts ({w[2]} interaction{'s' if w[2] != 1 else ''})"
    if k == "start":
        return f"{fa} started earlier ({w[1]} vs {w[2]})"
    if k == "unique":
        return f"{fa} is the only plausible manager at that level"
    if k == "ambiguous":
        return f"{w[1]} candidates score about the same"
    if k == "text":
        return str(w[1])
    return ""


def _sentence(b: Contact, a: Contact, why: list[tuple], conf: float, weak: bool = False) -> str:
    """One plain sentence, always opening with the word inferred."""
    head = "INFERRED, not a confirmed reporting line" + (" (weak evidence)" if weak else "")
    clauses = [c for c in (_clause(b, a, w) for w in why) if c]
    body = "; ".join(clauses) if clauses else f"{_first(a.name)} is the most senior technology leader on file"
    return f"{head}: {body}."


def _best_manager(ctx: _Ctx, bid: str) -> tuple[Line | None, list[tuple[float, str]]]:
    """Best candidate manager for bid with the uniqueness term applied. Returns (line or None, ranked candidates).
    Memoized per context: the same person is weighed under several possible managers."""
    if bid in ctx.best:
        return ctx.best[bid]
    b = ctx.by_id[bid]
    scored: list[tuple[float, str, dict[str, float], list[str]]] = []
    for aid in ctx.candidates_above(bid):
        s, parts, why = score_line(b, ctx.by_id[aid], ctx)
        if s > 0:
            scored.append((s, aid, parts, why))
    if not scored:
        ctx.best[bid] = (None, [])
        return None, []
    scored.sort(key=lambda x: (-x[0], -ctx.rank[x[1]], -(ctx.by_id[x[1]].followers or 0), x[1]))
    best_s, best_id, parts, why = scored[0]
    plausible = [x for x in scored if x[0] >= MIN_CONF]
    runner = scored[1][0] if len(scored) > 1 else 0.0
    close = sum(1 for x in scored[1:] if best_s - x[0] <= 0.05)
    parts = dict(parts)
    why = list(why)
    if best_s >= MIN_CONF and (len(plausible) == 1 or best_s - runner >= 0.15):
        parts["uniqueness"] = W_UNIQUE
        why.append(("unique",))
    elif close:
        parts["uniqueness"] = W_AMBIGUOUS
        why.append(("ambiguous", close + 1))
    conf = round(min(CONF_CAP, sum(parts.values())), 3)
    line = Line(best_id, conf, _sentence(b, ctx.by_id[best_id], why, conf), parts)
    ctx.best[bid] = (line, [(x[0], x[1]) for x in scored])
    return ctx.best[bid]


def _pick_top_leader(ctx: _Ctx) -> tuple[str | None, str | None]:
    """(top technology leader id, CEO id). The leader: highest rung, then the title with the fewest qualifying words
    after the role ("Chief Digital & Information Officer" beats "CTO, Integrated Services"), then followers."""
    ceo = None
    ceos = [c for c in ctx.by_id.values() if ctx.rank[c.id] == 10 and (c.followers or 0) >= CEO_MIN_FOLLOWERS]
    if ceos:
        ceo = max(ceos, key=lambda c: (c.followers or 0, c.name)).id
    leaders = [c for c in ctx.by_id.values() if ctx.rank[c.id] >= 8 and c.title and _TECH_LEADER.search(c.title) and not _OFFICE_OF.search(c.title)]
    if not leaders:
        return None, ceo

    def key(c: Contact) -> tuple:
        t = c.title or ""
        qualifier = len(re.split(r"[,|;:/()\-–—]|\bfor\b|\bof\b", t)) - 1 + (1 if re.search(r"\b(divisional|deputy|regional|interim|segment|india|china|europe|uk|emea|apac)\b", t, re.I) else 0)
        officer = 1 if (_C_OFFICER.search(t) or _C_ACRONYM.search(t)) else 0  # a C-suite officer over an architect or scientist
        return (ctx.rank[c.id], officer, -qualifier, c.followers or 0, c.persona_fit, -len(t))

    return max(leaders, key=key).id, ceo


def _approach_order(contacts: list[Contact]) -> list[Contact]:
    order = {"champion": 0, "economic_buyer": 1, "technical_evaluator": 2, "blocker": 3, "adjacent": 4, "wider_net": 5, "unknown": 6}
    return sorted(contacts, key=lambda c: (order.get(c.buying_role, 6), -c.rank_score, c.name))


def infer_hierarchy(contacts: list[Contact], edges: list[RelationshipEdge], account: Account | None = None, *,
                    max_nodes: int = MAX_NODES, reports_per_anchor: int = REPORTS_PER_ANCHOR,
                    reports_per_report: int = REPORTS_PER_REPORT, today: date | None = None) -> Hierarchy:
    """Build the tree. Pure: contacts are not modified (apply_hierarchy writes the result onto them)."""
    ctx = _Ctx(contacts, edges, today)
    anchors = _approach_order([c for c in contacts if c.is_anchor])
    if not anchors:  # a run without anchors: the best-ranked buyer roles stand in
        anchors = _approach_order(sorted([c for c in contacts if c.buying_role not in ("wider_net", "unknown")], key=lambda c: -c.rank_score)[:12])
    lines: dict[str, Line] = {}
    tree: list[str] = []
    notes: list[str] = []

    def add(cid: str) -> bool:
        if cid in tree:
            return True
        if len(tree) >= max_nodes:
            return False
        tree.append(cid)
        return True

    top_id, ceo_id = _pick_top_leader(ctx)
    for a in anchors:
        add(a.id)
    for cid in (top_id, ceo_id):
        if cid:
            add(cid)

    # existing lines (attach_wider_net) are kept when they beat the new inference
    def keep_existing(c: Contact, new: Line | None) -> Line | None:
        if c.manager_id and c.manager_id in ctx.by_id and c.manager_id != c.id and ctx.rank[c.manager_id] > ctx.rank[c.id]:
            if new is None or c.manager_confidence > new.confidence:
                return Line(c.manager_id, c.manager_confidence, c.manager_rationale or "INFERRED earlier from title and sub-department.", {"existing": c.manager_confidence})
        return new

    # 2. chains up from every anchor
    chain_ids: list[str] = []
    for a in anchors:
        cur = a.id
        for _ in range(CHAIN_DEPTH):
            if cur in lines or cur in (top_id, ceo_id):
                break
            line, _cands = _best_manager(ctx, cur)
            line = keep_existing(ctx.by_id[cur], line)
            if line is None or line.confidence < MIN_CONF:
                break
            lines[cur] = line
            if not add(line.manager_id):
                break
            if line.manager_id not in chain_ids and not ctx.by_id[line.manager_id].is_anchor:
                chain_ids.append(line.manager_id)
            cur = line.manager_id

    # heads of chains: under the top technology leader (weakly) or the CEO (structural rule)
    def place_head(cid: str) -> None:
        if cid in lines or cid in (top_id, ceo_id):
            return
        c = ctx.by_id[cid]
        if top_id and ctx.rank[top_id] > ctx.rank[cid]:
            s, parts, why = score_line(c, ctx.by_id[top_id], ctx)
            if s >= WEAK_CONF:
                weak = s < MIN_CONF
                why.append(("text", f"{_first(ctx.by_id[top_id].name)} is the most senior technology leader on file"))
                lines[cid] = Line(top_id, round(min(CONF_CAP, s), 3), _sentence(c, ctx.by_id[top_id], why, s, weak=weak), parts, weak=weak)
                return
        if ceo_id and ctx.rank[cid] >= 9 and cid != ceo_id:
            s, parts, why = score_line(c, ctx.by_id[ceo_id], ctx)
            parts = dict(parts, ceo_rule=W_CEO_RULE)
            why.append(("text", "a C-level title is placed under the CEO (structural rule, weak evidence)"))
            lines[cid] = Line(ceo_id, round(min(CEO_RULE_CAP, sum(parts.values())), 3), _sentence(c, ctx.by_id[ceo_id], why, s, weak=True), parts, weak=True)

    for cid in list(tree):
        place_head(cid)
    if top_id and ceo_id and top_id not in lines:
        s, parts, why = score_line(ctx.by_id[top_id], ctx.by_id[ceo_id], ctx)
        parts = dict(parts, top_rule=W_TOP_RULE)
        why.append(("text", "the company-wide technology chief is placed under the CEO (structural rule)"))
        lines[top_id] = Line(ceo_id, round(min(TOP_RULE_CAP, sum(parts.values())), 3), _sentence(ctx.by_id[top_id], ctx.by_id[ceo_id], why, s), parts, weak=True)

    # 3. direct reports of anchors, then of those reports
    dropped = 0

    def reports_of(nid: str, limit: int) -> list[str]:
        nonlocal dropped
        n = ctx.by_id[nid]
        picked: list[tuple[float, str, Line]] = []
        direct_scores: list[tuple[float, str]] = []
        for bid in ctx.candidates_below(nid):
            if bid in tree or bid in lines:
                continue
            b = ctx.by_id[bid]
            direct, _p, _w = score_line(b, n, ctx)
            existing_ok = b.manager_id == nid and b.manager_confidence >= MIN_CONF
            if direct < MIN_CONF and not existing_ok:
                continue
            direct_scores.append((max(direct, b.manager_confidence if existing_ok else 0.0) + 0.2 * b.persona_fit, bid))
        direct_scores.sort(key=lambda x: (-x[0], x[1]))
        for _d, bid in direct_scores[:limit * 3 + 6]:  # the full best-manager check only for the likeliest reports
            b = ctx.by_id[bid]
            line, _cands = _best_manager(ctx, bid)
            line = keep_existing(b, line)
            if line is None or line.manager_id != nid or line.confidence < MIN_CONF:
                continue
            picked.append((line.confidence + 0.2 * b.persona_fit, bid, line))
        picked.sort(key=lambda x: (-x[0], x[1]))
        out: list[str] = []
        for _s, bid, line in picked:
            if len(out) >= limit:
                dropped += 1
                continue
            if not add(bid):
                dropped += 1
                continue
            lines[bid] = line
            out.append(bid)
        return out

    level1: list[str] = []
    for a in anchors:
        level1 += reports_of(a.id, reports_per_anchor)
    for rid in level1:
        reports_of(rid, reports_per_report)

    # roots, reports map, closeness
    reports: dict[str, list[str]] = defaultdict(list)
    for cid in tree:
        ln = lines.get(cid)
        if ln and ln.manager_id in tree:
            reports[ln.manager_id].append(cid)
    for mid in reports:
        reports[mid].sort(key=lambda x: (-ctx.rank[x], -ctx.by_id[x].rank_score, ctx.by_id[x].name))
    roots = [cid for cid in tree if not (lines.get(cid) and lines[cid].manager_id in tree)]
    roots.sort(key=lambda x: (-ctx.rank[x], -ctx.by_id[x].rank_score))
    n_anchor = sum(1 for c in anchors if c.id in tree)
    notes.append(f"Tree capped at {max_nodes} people: {n_anchor} anchors, {len(chain_ids)} in their reporting chains, "
                 f"then direct reports (up to {reports_per_anchor} per anchor, {reports_per_report} per report) in confidence order; "
                 f"{dropped} further candidates left out; {len(contacts)} people at the account in total.")
    if top_id:
        notes.append(f"Most senior technology leader on file: {ctx.by_id[top_id].name} ({ctx.by_id[top_id].title}).")
    tree_ties = {k: t for k, t in ctx.ties.items() if k[0] in tree and k[1] in tree}
    return Hierarchy(tree=tree, roots=roots, lines={k: v for k, v in lines.items() if k in tree}, ranks={cid: ctx.rank[cid] for cid in tree},
                     ties=tree_ties, top_leader_id=top_id, ceo_id=ceo_id, anchors=[a.id for a in anchors if a.id in tree], notes=notes,
                     reports=dict(reports))


def apply_hierarchy(contacts: list[Contact], edges: list[RelationshipEdge], account: Account | None = None, **kw: Any) -> Hierarchy:
    """infer_hierarchy, then write manager_id / manager_confidence / manager_rationale, reports_count and closeness onto
    the contacts in the tree. Existing lines with a higher confidence are kept (infer_hierarchy already honours them)."""
    h = infer_hierarchy(contacts, edges, account, **kw)
    by_id = {c.id: c for c in contacts}
    for cid in h.tree:
        c = by_id[cid]
        ln = h.lines.get(cid)
        if ln and (not c.manager_id or ln.confidence >= c.manager_confidence or c.manager_id == ln.manager_id):
            c.manager_id, c.manager_confidence, c.manager_rationale = ln.manager_id, ln.confidence, ln.rationale
        c.reports_count = len(h.reports.get(cid, []))
        c.closeness = h.closeness(cid)
    return h


# ---------------------------------------------------------------------------------------------------------------
# loading, payload, persistence
# ---------------------------------------------------------------------------------------------------------------
SAMPLES = settings.root / "samples"


def _sample(domain: str, name: str) -> Any:
    p = SAMPLES / domain / name
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def load_account_data(domain: str, run_id: str | None = None) -> tuple[Account, list[Contact], list[RelationshipEdge], str | None, bool]:
    """(account, contacts, edges, run_id, from_store): the run's rows from the store, else samples/<domain>/."""
    from ara.facts.store import get_store
    store = get_store()
    domain = domain.lower().strip()
    acct = store.get_account(domain)
    if not run_id:
        summ = _sample(domain, "summary.json") or {}
        run_id = ((summ.get("run") or {}).get("run_id")) or store.display_run_id(domain)
    contacts = store.contacts(run_id) if run_id else []
    edges = store.relationships(run_id) if (run_id and contacts) else []
    from_store = bool(contacts)
    if acct is None:
        summ = _sample(domain, "summary.json") or {}
        acct = Account(**summ["account"]) if summ.get("account") else Account(domain=domain, name=domain.split(".")[0].title())
    if not contacts:
        contacts = [Contact(**c) for c in (_sample(domain, "contacts.json") or [])]
        edges = [RelationshipEdge(**e) for e in (_sample(domain, "relationships.json") or [])]
    return acct, contacts, edges, run_id, from_store


def _edge_item(e: RelationshipEdge, by_url: dict[str, str], by_name: dict[str, str]) -> dict[str, Any]:
    src = by_url.get((e.src_url or "").rstrip("/").lower()) or by_name.get(e.src_name.lower())
    dst = by_url.get((e.dst_url or "").rstrip("/").lower()) or by_name.get(e.dst_name.lower())
    return {"kind": e.kind, "src": src, "dst": dst, "src_name": e.src_name, "dst_name": e.dst_name, "at": e.at,
            "post_url": (e.post_url or "").split("?")[0] or None, "text": (e.text or "")[:280] or None, "reaction_type": e.reaction_type}


def chart_payload(h: Hierarchy, contacts: list[Contact], domain: str, run_id: str | None, items_per_edge: int = 12) -> dict[str, Any]:
    """The GET /accounts/<domain>/org-chart body."""
    by_id = {c.id: c for c in contacts}
    by_url = {(c.linkedin_url or "").rstrip("/").lower(): c.id for c in contacts if c.linkedin_url}
    by_name = {c.name.lower(): c.id for c in contacts}
    order = {cid: i for i, cid in enumerate(h.anchors)}
    ids = sorted(h.tree, key=lambda x: (0 if x in order else 1, order.get(x, 0), -h.ranks[x], -by_id[x].rank_score))
    nodes = []
    for cid in ids:
        c = by_id[cid]
        ln = h.lines.get(cid)
        nodes.append({
            "id": c.id, "name": c.name, "title": c.title, "role": c.buying_role, "photo_url": c.photo_url or c.background.photo_url,
            "linkedin_url": c.linkedin_url, "seniority": c.seniority, "department": c.department, "sub_department": c.sub_department,
            "persona_fit": c.persona_fit, "is_anchor": c.is_anchor, "manager_id": ln.manager_id if ln and ln.manager_id in h.tree else None,
            "manager_confidence": ln.confidence if ln and ln.manager_id in h.tree else 0.0,
            "manager_rationale": ln.rationale if ln and ln.manager_id in h.tree else "",
            "reports": list(h.reports.get(cid, [])), "email_known": bool(c.email), "phone_known": bool(c.phone),
            "rank": h.ranks[cid], "rank_label": RANK_NAMES[h.ranks[cid]],
        })
    edges: list[dict[str, Any]] = []
    for cid in h.tree:
        ln = h.lines.get(cid)
        if ln and ln.manager_id in h.tree:
            edges.append({"src": ln.manager_id, "dst": cid, "kind": "reports_to", "strength": ln.confidence, "reciprocal": False,
                          "count": 0, "last_at": None, "reason": ln.rationale})
    strong = 0
    for (a, b), t in sorted(h.ties.items(), key=lambda kv: -kv[1].strength):
        if not (t.a_to_b or t.b_to_a):
            continue
        if is_strong_tie(t):
            strong += 1
        items = sorted((e for e in t.edges if e.kind in ENGAGEMENT_KINDS), key=lambda e: e.at or "", reverse=True)
        edges.append({"src": a, "dst": b, "kind": "engagement", "strength": t.strength, "reciprocal": t.reciprocal, "count": t.total,
                      "last_at": t.latest, "reason": t.reason, "a_to_b": t.a_to_b, "b_to_a": t.b_to_a,
                      "items": [_edge_item(e, by_url, by_name) for e in items[:items_per_edge]]})
    return {
        "domain": domain, "run_id": run_id, "generated_at": now_iso(), "roots": h.roots, "nodes": nodes, "edges": edges,
        "stats": {"nodes": len(nodes), "inferred_lines": sum(1 for e in edges if e["kind"] == "reports_to"), "strong_ties": strong,
                  "people_in_account": len(contacts)},
        "notes": h.notes,
    }


_CACHE: dict[tuple[str, str | None, int], dict[str, Any]] = {}


def org_chart_payload(domain: str, run_id: str | None = None, **kw: Any) -> dict[str, Any]:
    """Compute (and memoize per process) the org chart for an account from stored data; no network."""
    domain = domain.lower().strip()
    # the memo is keyed by the store file's mtime too, so a deepen or a new run invalidates it without a restart
    try:
        from ara.config import settings
        stamp = settings.db_path.stat().st_mtime_ns if settings.db_path.exists() else 0
    except OSError:
        stamp = 0
    key = (domain, run_id, stamp)
    if key in _CACHE:
        return _CACHE[key]
    acct, contacts, edges, rid, _ = load_account_data(domain, run_id)
    if not contacts:
        raise LookupError(f"no contacts for {domain}")
    h = infer_hierarchy(contacts, edges, acct, **kw)
    payload = chart_payload(h, contacts, domain, rid)
    _CACHE.clear()  # one chart per process is plenty; a stale one must never outlive the data
    _CACHE[key] = payload
    _CACHE[(domain, rid, stamp)] = payload
    return payload


def _dump_json(path: Path, items: list[dict[str, Any]]) -> None:
    """Rewrite a samples file keeping its indent and escaping (so the diff is the changed fields, not the whole file);
    the two new per-contact fields are left out while they are empty."""
    head = path.read_text(encoding="utf-8")[:4000] if path.exists() else ""
    m = re.search(r"\n( +)\{", head)
    indent = len(m.group(1)) if m else 1
    ascii_only = bool(re.search(r"\\u[0-9a-f]{4}", head))
    slim = []
    for it in items:
        d = dict(it)
        if not d.get("reports_count"):
            d.pop("reports_count", None)
        if not d.get("closeness"):
            d.pop("closeness", None)
        slim.append(d)
    path.write_text(json.dumps(slim, indent=indent, default=str, ensure_ascii=ascii_only), encoding="utf-8")


def persist_hierarchy(domain: str, run_id: str | None = None, write_samples: bool = True, out_dir: Path | None = None, **kw: Any) -> dict[str, Any]:
    """`ara hierarchy <domain>`: recompute from stored data, write the contact fields back (store when the run is there,
    samples/<domain>/contacts.json when it exists) and web/public/data/accounts/<domain>/org-chart.json."""
    from ara.facts.store import get_store
    acct, contacts, edges, rid, from_store = load_account_data(domain, run_id)
    if not contacts:
        raise LookupError(f"no contacts for {domain}")
    h = apply_hierarchy(contacts, edges, acct, **kw)
    payload = chart_payload(h, contacts, domain, rid)
    _CACHE[(domain, rid)] = payload
    _CACHE[(domain, None)] = payload
    written: dict[str, Any] = {"store": False, "samples": None, "static": None}
    if from_store and rid:
        get_store().put_contacts(rid, contacts)
        written["store"] = True
    sample = SAMPLES / domain / "contacts.json"
    if write_samples and sample.exists():
        _dump_json(sample, [c.model_dump() for c in contacts])
        written["samples"] = str(sample)
    out = (out_dir or settings.root / "web" / "public" / "data") / "accounts" / domain / "org-chart.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, default=str, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    written["static"] = str(out)
    return {"hierarchy": h, "payload": payload, "written": written, "contacts": contacts}
