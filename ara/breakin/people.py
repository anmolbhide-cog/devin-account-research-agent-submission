"""People block for the break-in plan: one card per person the plan names, so a rep hovering "Andrew Foong" in a step
sees who that is, how Cognition knows them and why they matter for THIS account.

Everything here is templated from data already in the plan's inputs; no model writes a sentence:
  - the rep's and every colleague's uploaded LinkedIn network (the connection row, connected_on, enriched jobs/schools)
  - the account's buying-map contacts (title, photo, career history, inferred manager)
  - the stored warm paths and their evidence
  - relationship edges between two plan people (post engagement, counts both ways, latest date; worked_together,
    same_school from the two profiles)
  - Devin customers and partners (context/customers.yaml, ara.network.paths.PARTNERS)
  - CRM touch owners and sequence owners (Cognition colleagues)

Shape (plan["people"][key]):
  {name, title, company, linkedin, photo, kind: target|connector|colleague|bridge|other, contact_id,
   known_by: {rep, name}|null, connected_since: "YYYY-MM"|null, how_known, why_relevant,
   relations: [{to, kind, text, count, last_at}], evidence: [{text, url, date, source}]}
plan["mentions"] is [{text, key}]: every string the UI should wrap (full names, and first names when unique), so the
console never fuzzy-matches prose. Keys: the contact id for account contacts, in/<slug> for LinkedIn people,
rep/<id> for Cognition reps, nm/<name> otherwise.
"""
from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from datetime import date
from typing import Any

from ara.config import settings
from ara.schemas import Account, Contact, RelationshipEdge, WarmPath

log = logging.getLogger(__name__)

__all__ = ["ROLE_LABEL", "build_people", "person_key"]

ROLE_LABEL: dict[str, str] = {"economic_buyer": "economic buyer", "champion": "champion", "technical_evaluator": "technical evaluator",
                              "blocker": "blocker", "adjacent": "adjacent contact", "wider_net": "wider-net contact", "unknown": "contact"}
ENGAGE_VERB: dict[str, str] = {"comment": "Comments on", "reply": "Replies on", "reaction": "Reacts to", "repost": "Reposts",
                               "mention": "Mentions", "coauthor": "Co-authors with"}
ENGAGE_NOUN: dict[str, str] = {"comment": "comment", "reply": "reply", "reaction": "reaction", "repost": "repost", "mention": "mention",
                               "coauthor": "co-authored post"}
MAX_EVIDENCE = 6
_DASH = re.compile(r"\s*[—–]\s*")


# ---------------------------------------------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------------------------------------------
def _slug(url: str | None) -> str | None:
    from ara.network.connections import linkedin_slug
    return linkedin_slug(url)


def _nk(name: str | None) -> str:
    return re.sub(r"[^a-z]", "", (name or "").lower())


def _first(name: str | None) -> str:
    return (name or "").split()[0] if name else "them"


def _clean(text: str | None) -> str:
    return _DASH.sub(", ", (text or "")).strip()


def _month(iso: str | None) -> str:
    """'2025-03-14' -> 'Mar 2025'."""
    if not iso:
        return "an unknown date"
    try:
        return date.fromisoformat(iso[:10] if len(iso) >= 10 else iso[:7] + "-01").strftime("%b %Y")
    except ValueError:
        return iso[:7]


def _basis(row: dict[str, Any]) -> str:
    """'case study publish date' -> 'case study'; the customers.yaml date_basis in two words."""
    b = (row.get("date_basis") or "").lower()
    if "case study" in b:
        return "case study"
    if "partnership" in b:
        return "partnership announcement"
    if "logo" in b:
        return "logo page"
    return b.split(";")[0].strip()


def _ym(iso: str | None) -> str | None:
    return iso[:7] if iso and len(iso) >= 7 else None


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _noun(kind: str, n: int) -> str:
    one = ENGAGE_NOUN.get(kind, kind)
    return _plural(n, one, "replies" if kind == "reply" else None)


def person_key(name: str | None, url: str | None = None, contact_id: str | None = None, rep_id: str | None = None) -> str:
    if contact_id:
        return contact_id
    if rep_id:
        return f"rep/{rep_id}"
    s = _slug(url)
    return f"in/{s}" if s else f"nm/{_nk(name)}"


def _add_rel(p: dict[str, Any], to: str | None, kind: str, text: str, count: int | None = None, last_at: str | None = None) -> None:
    if any(r["to"] == to and r["kind"] == kind and r["text"] == text for r in p["relations"]):
        return
    p["relations"].append({"to": to, "kind": kind, "text": _clean(text), "count": count, "last_at": last_at})


def _add_ev(p: dict[str, Any], text: str | None, url: str | None, when: str | None, source: str | None) -> None:
    text = _clean(text)[:220]
    if not text or len(p["evidence"]) >= MAX_EVIDENCE:
        return
    if any(e["text"] == text or (url and e["url"] == url) for e in p["evidence"]):
        return
    p["evidence"].append({"text": text, "url": url, "date": (when or "")[:10] or None, "source": source})


# ---------------------------------------------------------------------------------------------------------------
# data lookups
# ---------------------------------------------------------------------------------------------------------------
def _edges(domain: str, run_id: str | None) -> list[RelationshipEdge]:
    try:
        if run_id:
            from ara.facts.store import get_store
            rows = get_store().relationships(run_id)
            if rows:
                return rows
    except Exception as exc:  # noqa: BLE001
        log.warning("relationships for %s unreadable: %s", run_id, exc)
    import json
    p = settings.root / "samples" / domain / "relationships.json"
    try:
        return [RelationshipEdge(**e) for e in json.loads(p.read_text(encoding="utf-8"))] if p.exists() else []
    except Exception as exc:  # noqa: BLE001
        log.warning("samples relationships for %s unreadable: %s", domain, exc)
        return []


def _customer_rows() -> dict[str, dict[str, Any]]:
    """company_key -> customers.yaml row (name, domain, industry, conversion_date_proxy, date_basis, source_url)."""
    import yaml

    from ara.network.connections import company_key
    out: dict[str, dict[str, Any]] = {}
    p = settings.context_dir / "customers.yaml"
    if not p.exists():
        return out
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return out
    for row in (data.get("customers") or []):
        if not isinstance(row, dict):
            continue
        name = row.get("name") or (row.get("domain") or "").split(".")[0].title()
        for k in (company_key(name), company_key((row.get("domain") or "").split(".")[0]), company_key(row.get("search_name"))):
            if k:
                out.setdefault(k, {**row, "name": name})
    return out


def _customer_for(company: str | None, customers: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    from ara.network.connections import company_key
    k = company_key(company)
    if not k:
        return None
    if k in customers:
        return customers[k]
    return next((v for ck, v in customers.items() if len(ck) > 3 and k.startswith(ck + " ")), None)


def _partner_for(company: str | None) -> bool:
    from ara.network.connections import company_key
    from ara.network.paths import PARTNERS
    k = company_key(company)
    return bool(k) and any(k == p or k.startswith(p + " ") for p in PARTNERS)


def _rep_registry() -> dict[str, dict[str, Any]]:
    """email -> {id, name} for reps with a login."""
    try:
        from ara.reps.accounts import public_reps
        return {(r.get("email") or "").lower(): r for r in public_reps() if r.get("email")}
    except Exception:  # noqa: BLE001
        return {}


def _photo_fallback(slug: str | None) -> str | None:
    if not slug:
        return None
    try:
        from ara.people_photos import cached_photos
        pics, _ = cached_photos()
        return pics.get(f"s:{slug}")
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------------------------------------------
# the build
# ---------------------------------------------------------------------------------------------------------------
class _Index:
    """Finds a person's contact row and network connection by LinkedIn slug, else by name."""

    def __init__(self, contacts: list[Contact], nets: list[tuple[str, str, Any]]) -> None:
        self.contacts = contacts
        self.c_by_slug = {_slug(c.linkedin_url): c for c in contacts if _slug(c.linkedin_url)}
        self.c_by_name = {_nk(c.name): c for c in contacts if _nk(c.name)}
        self.c_by_id = {c.id: c for c in contacts}
        self.nets = nets  # (rep_id, rep name, NetworkMap), the rep's own first
        self.n_by_slug: dict[str, tuple[Any, str, str]] = {}
        self.n_by_name: dict[str, tuple[Any, str, str]] = {}
        for rep_id, rep_name, net in nets:
            for c in getattr(net, "connections", []) or []:
                if c.degree != 1:
                    continue
                s = _slug(c.url)
                if s:
                    self.n_by_slug.setdefault(s, (c, rep_id, rep_name))
                if _nk(c.name):
                    self.n_by_name.setdefault(_nk(c.name), (c, rep_id, rep_name))

    def contact(self, name: str | None, url: str | None, cid: str | None = None) -> Contact | None:
        if cid and cid in self.c_by_id:
            return self.c_by_id[cid]
        s = _slug(url)
        if s and s in self.c_by_slug:
            return self.c_by_slug[s]
        return self.c_by_name.get(_nk(name))

    def connection(self, name: str | None, url: str | None) -> tuple[Any, str, str] | None:
        s = _slug(url)
        if s and s in self.n_by_slug:
            return self.n_by_slug[s]
        return self.n_by_name.get(_nk(name))


def build_people(*, account: Account, rep: str, rep_name: str, contacts: list[Contact], existing: list[WarmPath], network: Any,
                 colleague_nets: list[tuple[str, str, Any]], targets: list[dict[str, Any]], bridge: dict[str, Any] | None,
                 run_id: str | None, sumble_ev: dict[str, str] | None = None) -> dict[str, Any]:
    """{"people": {key: card}, "mentions": [{text, key}]} for everyone the plan names (see module docstring).
    `targets` are the planner's internal target dicts (route internals included); `bridge` the chosen bridge."""
    from ara.network.connections import company_key, connected_date, current_company, current_title
    acct = account.name or account.domain
    acct_keys = {company_key(account.name), company_key(account.domain.split(".")[0])} | {company_key(a) for a in account.aliases}
    acct_keys.discard("")
    idx = _Index(contacts, [(rep, rep_name, network)] + list(colleague_nets))
    customers = _customer_rows()
    registry = _rep_registry()
    sumble_ev = sumble_ev or {}
    people: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    def at_account(company: str | None) -> bool:
        k = company_key(company)
        return bool(k) and any(k == x or k.startswith(x + " ") or x.startswith(k + " ") for x in acct_keys)

    def card(key: str, name: str, kind: str, **kw: Any) -> dict[str, Any]:
        p = people.get(key)
        if p is None:
            p = {"name": name, "title": None, "company": None, "linkedin": None, "photo": None, "kind": kind, "contact_id": None,
                 "known_by": None, "connected_since": None, "how_known": "", "why_relevant": "", "relations": [], "evidence": [],
                 "_targets": [], "_connectors": [], "_seq_for": [], "_touches": Counter(), "_conn": None, "_contact": None, "_bridge": None}
            people[key] = p
            order.append(key)
        for k, v in kw.items():
            if v is not None and not p.get(k):
                p[k] = v
        return p

    def attach(p: dict[str, Any], name: str, url: str | None, cid: str | None = None) -> None:
        """Fill identity fields from the contact row and the network row, whichever exist."""
        c = idx.contact(name, url, cid)
        if c is not None:
            p["_contact"] = c
            p["contact_id"] = c.id
            p["title"] = p["title"] or c.title
            p["company"] = p["company"] or acct
            p["linkedin"] = p["linkedin"] or c.linkedin_url
            p["photo"] = p["photo"] or c.photo_url
        hit = idx.connection(name, url or p.get("linkedin"))
        if hit:
            conn, net_rep, net_name = hit
            p["_conn"] = (conn, net_rep, net_name)
            p["title"] = p["title"] or current_title(conn)
            p["company"] = p["company"] or current_company(conn)
            p["linkedin"] = p["linkedin"] or conn.url
            p["photo"] = p["photo"] or (conn.enriched.pic if conn.enriched else None)
            d = connected_date(conn.connected_on)
            p["connected_since"] = d.isoformat()[:7] if d else None
            p["known_by"] = {"rep": net_rep, "name": net_name}

    def key_for(name: str, url: str | None, cid: str | None = None) -> str:
        c = idx.contact(name, url, cid)
        if c is not None:
            return c.id
        hit = idx.connection(name, url)
        return person_key(name, (hit[0].url if hit else None) or url)

    rep_by_name = {_nk(n): r for r, n, _ in [(rep, rep_name, None)] + list(colleague_nets)}

    def colleague(rep_id: str | None, name: str, email: str | None = None) -> dict[str, Any]:
        """A Cognition person: by rep id, else the login registry (email), else a rep whose profile name matches."""
        if not rep_id and email and email.lower() in registry:
            rep_id = registry[email.lower()].get("id")
            name = registry[email.lower()].get("name") or name
        rep_id = rep_id or rep_by_name.get(_nk(name))
        key = person_key(name, rep_id=rep_id)
        p = card(key, name, "colleague", company="Cognition")
        if email:
            p["_email"] = email
        return p

    # ---- 1. who the plan names ------------------------------------------------------------------------------
    for t in targets:
        p = card(t["contact_id"], t["name"], "target", title=t.get("title"), company=acct, linkedin=t.get("linkedin"), photo=t.get("photo"))
        attach(p, t["name"], t.get("linkedin"), t["contact_id"])
        p["_target"] = t
        r = t["route"]
        if r.get("type") == "warm" and r.get("via_name") and not r.get("_direct"):
            vk = key_for(r["via_name"], r.get("via_linkedin"))
            kind = "colleague" if r.get("_kind") == "alumni_bridge" else "connector"
            v = card(vk, r["via_name"], kind, title=r.get("via_title"), company=r.get("via_company"), linkedin=r.get("via_linkedin"))
            attach(v, r["via_name"], r.get("via_linkedin"))
            v["_targets"].append(t["contact_id"])
            v["_route_kind"] = r.get("_kind")
            p["_connectors"].append(vk)
            if r.get("through_rep"):
                tr = r["through_rep"]
                cp = colleague(tr.get("rep"), tr.get("name") or "a colleague")
                cp["_connectors"].append(vk)
                v["_through"] = person_key(tr.get("name"), rep_id=tr.get("rep"))
        if t.get("_seq_owner"):
            from ara.plan import _person
            cp = colleague(None, _person(t["_seq_owner"]), t["_seq_owner"])
            cp["_seq_for"].append(t["contact_id"])
        for x in t.get("prior_touches") or []:
            owner = x.get("owner")
            if owner and "@" in owner:
                from ara.plan import _person
                cp = colleague(None, _person(owner), owner)
                cp["_touches"][x.get("channel") or "touch"] += 1
    if bridge:
        bk = key_for(bridge["name"], bridge.get("linkedin"))
        b = card(bk, bridge["name"], "bridge", title=bridge.get("title"), company=bridge.get("company"), linkedin=bridge.get("linkedin"))
        attach(b, bridge["name"], bridge.get("linkedin"))
        b["_bridge"] = bridge

    # ---- 2. relations from the network, the org chart, customers and profiles ---------------------------------
    for key, p in people.items():
        conn = p.get("_conn")
        if conn and conn[1] != rep:
            ck = person_key(conn[2], rep_id=conn[1])
            if ck in people:
                since = p["connected_since"]
                _add_rel(p, ck, "connected_to", f"Connected to {conn[2]} on LinkedIn since {_month(since)}" if since else f"Connected to {conn[2]} on LinkedIn", None, since)
                _add_rel(people[ck], key, "connected_to", f"Connected to {p['name']} on LinkedIn since {_month(since)}" if since else f"Connected to {p['name']} on LinkedIn", None, since)
        for tid in p["_targets"]:
            t = people.get(tid)
            if not t:
                continue
            if at_account(p["company"]):
                _add_rel(p, tid, "works_with", f"Works at {acct} with {_first(t['name'])}" + (f" ({t['title']})" if t.get("title") else ""))
                _add_rel(t, key, "works_with", f"Works at {acct} with {p['name']}, who can introduce you")
            elif p.get("_route_kind") in ("connection_alumni", "alumni_bridge"):
                _add_rel(p, tid, "former_colleague", f"Used to work at {acct}, where {_first(t['name'])} is now")
        for tid in p["_seq_for"]:
            t = people.get(tid)
            if t:
                _add_rel(p, tid, "engages_with", f"Owns the active CRM sequence on {_first(t['name'])}")
        c = p.get("_contact")
        if c is not None and c.manager_id and c.manager_id in people:
            m = people[c.manager_id]
            conf = f" (inferred, {c.manager_confidence:.0%})" if c.manager_confidence else " (inferred)"
            _add_rel(p, c.manager_id, "reports_to", f"Reports to {_first(m['name'])}{conf}")
            _add_rel(m, key, "reports_to", f"{_first(p['name'])} reports to them{conf}")
        cust = _customer_for(p["company"], customers) if p["kind"] != "target" else None
        if cust:
            when = cust.get("conversion_date_proxy")
            basis = _basis(cust)
            _add_rel(p, None, "customer_of_devin", f"{cust['name']} is a Devin customer" + (f" ({basis}, {_month(when)})" if when and basis else (f" since {_month(when)}" if when else "")),
                     None, _ym(when))
            _add_ev(p, f"{cust['name']} is a Devin customer" + (f" ({cust.get('industry')})" if cust.get("industry") else ""), cust.get("source_url"), when, "context/customers.yaml")
        elif p["kind"] != "target" and _partner_for(p["company"]):
            _add_rel(p, None, "partner_of_cognition", f"{p['company']} is a Cognition partner")

    # profile overlap: past employers and schools shared by two plan people (contact background or enriched connection)
    def jobs_of(p: dict[str, Any]) -> list[tuple[str, str | None, str | None, bool]]:
        out: list[tuple[str, str | None, str | None, bool]] = []
        c = p.get("_contact")
        if c is not None:
            out += [(r.company, r.start, r.end, r.current) for r in c.background.roles]
        conn = p.get("_conn")
        if conn and conn[0].enriched:
            out += [(j.company, j.start, j.end, j.current) for j in conn[0].enriched.jobs]
        return out

    def schools_of(p: dict[str, Any]) -> list[str]:
        out: list[str] = []
        c = p.get("_contact")
        if c is not None:
            out += [s.school for s in c.background.schools]
        conn = p.get("_conn")
        if conn and conn[0].enriched:
            out += [s.school for s in conn[0].enriched.schools]
        return out

    from ara.network.connections import school_key
    keys = list(people)
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            pa, pb = people[a], people[b]
            ja, jb = jobs_of(pa), jobs_of(pb)
            if ja and jb:
                shared = [(x, y) for x in ja for y in jb if company_key(x[0]) and company_key(x[0]) == company_key(y[0]) and not at_account(x[0])]
                if shared:
                    x, y = shared[0]
                    when = max((d for d in (x[2], y[2]) if d), default=None)
                    both_past = not x[3] and not y[3]
                    text_a = f"{'Both worked' if both_past else 'Both have worked'} at {x[0]}" + (f" (until {_month(when)})" if when and both_past else "")
                    _add_rel(pa, b, "former_colleague", text_a + f": {_first(pb['name'])}", None, _ym(when))
                    _add_rel(pb, a, "former_colleague", text_a + f": {_first(pa['name'])}", None, _ym(when))
            sa, sb = schools_of(pa), schools_of(pb)
            if sa and sb:
                hit = next((x for x in sa for y in sb if school_key(x) and school_key(x) == school_key(y)), None)
                if hit:
                    _add_rel(pa, b, "same_school", f"Both went to {hit}: {_first(pb['name'])}")
                    _add_rel(pb, a, "same_school", f"Both went to {hit}: {_first(pa['name'])}")

    # ---- 3. relationship edges between plan people (engagement, both directions) -----------------------------
    by_slug = {_slug(p["linkedin"]): k for k, p in people.items() if _slug(p["linkedin"])}
    by_name = {_nk(p["name"]): k for k, p in people.items() if _nk(p["name"])}

    def who(url: str | None, name: str | None) -> str | None:
        s = _slug(url)
        return by_slug.get(s) if s and s in by_slug else by_name.get(_nk(name))

    pair_kinds: dict[tuple[str, str], Counter] = defaultdict(Counter)
    pair_last: dict[tuple[str, str], str] = {}
    pair_posts: dict[tuple[str, str], list[RelationshipEdge]] = defaultdict(list)
    photos: dict[str, str] = {}
    for e in _edges(account.domain, run_id):
        a, b = who(e.src_url, e.src_name), who(e.dst_url, e.dst_name)
        if a and e.src_photo_url:
            photos.setdefault(a, e.src_photo_url)
        if b and e.dst_photo_url:
            photos.setdefault(b, e.dst_photo_url)
        if not a or not b or a == b:
            continue
        pair_kinds[(a, b)][e.kind] += 1
        if e.at and e.at > pair_last.get((a, b), ""):
            pair_last[(a, b)] = e.at
        if e.post_url and len(pair_posts[(a, b)]) < 3:
            pair_posts[(a, b)].append(e)
    from ara.schemas import ENGAGEMENT_KINDS
    for (a, b), kinds in pair_kinds.items():
        pa, pb = people[a], people[b]
        eng = {k: n for k, n in kinds.items() if k in ENGAGEMENT_KINDS}
        last = pair_last.get((a, b))
        if eng:
            n = sum(eng.values())
            top = max(eng, key=lambda k: eng[k])
            verb = ENGAGE_VERB[top] if len(eng) == 1 else "Engages with"
            detail = "" if len(eng) == 1 else " (" + ", ".join(_noun(k, c) for k, c in sorted(eng.items(), key=lambda kv: -kv[1])) + ")"
            tail = f", latest {_month(last)}" if last else ""
            _add_rel(pa, b, "engages_with", f"{verb} {_first(pb['name'])}'s posts: {n}{detail}{tail}", n, _ym(last))
            _add_rel(pb, a, "engages_with", f"{_first(pa['name'])} {verb.lower()} their posts: {n}{detail}{tail}", n, _ym(last))
            for e in pair_posts.get((a, b), []):
                _add_ev(pa, f"{e.src_name} {ENGAGE_NOUN.get(e.kind, e.kind)} on {e.dst_name}'s post" + (f": {e.text[:90]}" if e.text else ""), e.post_url, e.at, "crustdata.social_post")
                _add_ev(pb, f"{e.src_name} {ENGAGE_NOUN.get(e.kind, e.kind)} on {e.dst_name}'s post" + (f": {e.text[:90]}" if e.text else ""), e.post_url, e.at, "crustdata.social_post")
        if kinds.get("worked_together") and not any(r["kind"] == "former_colleague" and r["to"] == b for r in pa["relations"]):
            _add_rel(pa, b, "former_colleague", f"Worked with {_first(pb['name'])} before {acct} (from both profiles)")
            _add_rel(pb, a, "former_colleague", f"Worked with {_first(pa['name'])} before {acct} (from both profiles)")
        if kinds.get("same_school") and not any(r["kind"] == "same_school" and r["to"] == b for r in pa["relations"]):
            _add_rel(pa, b, "same_school", f"Went to the same school as {_first(pb['name'])}")
            _add_rel(pb, a, "same_school", f"Went to the same school as {_first(pa['name'])}")

    # ---- 4. evidence: the connection row, stored warm paths, contact evidence, Sumble ---------------------------
    for key, p in people.items():
        conn = p.get("_conn")
        if conn:
            c, net_rep, net_name = conn
            whose = "your" if net_rep == rep else f"{net_name}'s"
            _add_ev(p, f"In {whose} LinkedIn connections: {current_title(c) or 'title unknown'} at {current_company(c) or 'company unknown'}, connected {c.connected_on or 'date unknown'}",
                    c.url, (connected_date(c.connected_on) or date.min).isoformat() if connected_date(c.connected_on) else None, f"rep_network:{net_rep}")
        for w in existing:
            if w.type in ("vendor_cluster", "shared_community", "profile_similarity", "prior_exposure"):
                continue
            via_hit = (w.via_url and _slug(w.via_url) == _slug(p["linkedin"]) and _slug(w.via_url)) or (_nk(w.via_name or w.via.split(" (")[0]) == _nk(p["name"]))
            tgt_hit = w.target_contact_id and w.target_contact_id == p.get("contact_id")
            if not (via_hit or tgt_hit):
                continue
            if via_hit and w.via_photo_url and not p["photo"]:
                p["photo"] = w.via_photo_url
            for ev in w.evidence[:3]:  # only the lines about this person, not the other end of the path
                if _nk(_first(p["name"])) in _nk(ev.quote) or (ev.url and _slug(ev.url) and _slug(ev.url) == _slug(p["linkedin"])):
                    _add_ev(p, ev.quote, ev.url, ev.observed_at, ev.source)
        c = p.get("_contact")
        if c is not None:
            if sumble_ev.get(c.id):
                _add_ev(p, sumble_ev[c.id], None, None, "sumble")
            for ev in c.evidence[:2]:
                _add_ev(p, ev.quote, ev.url, ev.observed_at, ev.source)
        if not p["photo"]:
            p["photo"] = photos.get(key) or _photo_fallback(_slug(p["linkedin"]))

    # ---- 5. sentences ------------------------------------------------------------------------------------------
    for key, p in people.items():
        first = _first(p["name"])
        where = f"{p['title']} at {p['company']}" if p["title"] and p["company"] else (p["title"] or (f"at {p['company']}" if p["company"] else ""))
        conn = p.get("_conn")
        if p["kind"] == "colleague" and not conn:
            p["how_known"] = f"{p['name']} is your colleague at Cognition" + (f" ({p['_email']})." if p.get("_email") else ".")
        elif conn and conn[1] == rep:
            p["how_known"] = f"You have been connected on LinkedIn since {_month(p['connected_since'])}" + (f"; {first} is {where}." if where else ".")
        elif conn:
            p["how_known"] = (f"Your colleague {conn[2]} has been connected to {first} on LinkedIn since {_month(p['connected_since'])}"
                              + (f"; {first} is {where}." if where else "."))
        else:
            p["how_known"] = f"No one at Cognition is connected to {first} on LinkedIn yet" + (f"; {first} is {where}." if where else ".")

        t = p.get("_target")
        if p["kind"] == "target" and t:
            role = ROLE_LABEL.get(t.get("role") or "unknown", "contact")
            r = t["route"]
            if r.get("type") == "warm" and r.get("_direct"):
                route = "you are already connected, so message them directly"
            elif r.get("type") == "warm" and r.get("via_name"):
                route = f"the way in is through {r['via_name']}"
            else:
                route = "no one at Cognition knows them yet, so this one starts cold"
            p["why_relevant"] = f"{first} is {p['title'] or 'a contact'} at {acct}, the {role} this plan targets; {route}."
        elif p["kind"] == "connector":
            names = [_first(people[x]["name"]) for x in p["_targets"] if x in people]
            if at_account(p["company"]):
                p["why_relevant"] = f"{first} works at {acct} as {p['title'] or 'an employee'} and can introduce you to {_join(names)}."
            elif p.get("_route_kind") in ("connection_alumni",):
                p["why_relevant"] = f"{first} used to work at {acct} and may still know who is close to {_join(names)} there."
            else:
                p["why_relevant"] = f"{first} is {where or 'in the network'} and can get you to {_join(names)} at {acct}."
        elif p["kind"] == "colleague":
            bits: list[str] = []
            if p.get("_route_kind") == "alumni_bridge":
                bits.append(f"{first} used to work at {acct} and can say who still owes them a favour there")
            if p["_connectors"]:
                cn = [people[x]["name"] for x in p["_connectors"] if x in people]
                bits.append(f"{first} is connected on LinkedIn to {_join(cn)} at {acct}, so the intro requests go through {first}")
            if p["_seq_for"]:
                sn = [_first(people[x]["name"]) for x in p["_seq_for"] if x in people]
                bits.append(f"{first} owns the active CRM sequence on {_join(sn)}; check with {first} before adding a touch")
            if p["_touches"] and not bits:
                n = sum(p["_touches"].values())
                bits.append(f"{first} made {_plural(n, 'of the prior touches on this account', 'of the prior touches on this account')}".replace("1 of the prior touches", "one of the prior touches"))
            p["why_relevant"] = (bits[0] if bits else f"{first} is named in this plan") + "."
        elif p["kind"] == "bridge" and p.get("_bridge"):
            b = p["_bridge"]
            cust = _customer_for(p["company"], customers)
            if b.get("kind") == "customer" and cust:
                when = cust.get("conversion_date_proxy")
                basis = _basis(cust)
                tag = f"a Devin customer ({basis}, {_month(when)})" if when and basis else (f"a Devin customer since {_month(when)}" if when else "a Devin customer")
                p["why_relevant"] = (f"{first} is {where or 'at ' + (p['company'] or 'a customer')}, {tag}; {first} can speak to Devin first-hand and may know "
                                     f"someone on {acct}'s engineering side.")
            elif b.get("kind") == "partner":
                p["why_relevant"] = f"{first} is {where}, a Cognition partner; partner teams often cover {acct} and can say who runs engineering there."
            else:
                p["why_relevant"] = f"{first} is {where}, a vendor whose people already engage with {acct}'s engineering leaders; ask who they know there."
        else:
            p["why_relevant"] = f"{p['name']} is named in this plan."
        p["how_known"] = _clean(p["how_known"])
        p["why_relevant"] = _clean(p["why_relevant"])

    # ---- 6. mentions and the public shape ----------------------------------------------------------------------
    firsts = Counter(_first(p["name"]).lower() for p in people.values())
    mentions: list[dict[str, str]] = []
    seen: set[str] = set()
    for key in order:
        p = people[key]
        for text in (p["name"], _first(p["name"])):
            if len(text) < 3 or text.lower() in seen or (text == _first(p["name"]) and firsts[text.lower()] > 1):
                continue
            seen.add(text.lower())
            mentions.append({"text": text, "key": key})
    mentions.sort(key=lambda m: -len(m["text"]))
    public = {k: {f: v for f, v in p.items() if not f.startswith("_")} for k, p in people.items()}
    return {"people": public, "mentions": mentions}


def _join(names: list[str]) -> str:
    names = [n for n in dict.fromkeys(names) if n]
    if not names:
        return "the right people"
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]
