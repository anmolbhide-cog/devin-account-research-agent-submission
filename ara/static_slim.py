"""Trim account data for the static (Vercel) console.

After the deep enrichment an account can hold thousands of people and tens of thousands of engagement rows, which
makes brief.json and warm-paths.json too large to load in a browser. The live API keeps everything; the static export
keeps full detail for the people a rep acts on (anchors, anyone in a route, touch, draft or the plan
queue, and the top of the ranking) and a short card for the wider net. Engagement rows between people not on the
map at either end are dropped and long post URLs lose their tracking query.
"""
from __future__ import annotations

import json
from typing import Any

CORE_TOP_N = 300
LEAN_KEYS = (
    "id", "account_domain", "name", "title", "headline", "linkedin_url", "photo_url", "email", "phone", "seniority",
    "department", "sub_department", "function_category", "start_date", "location", "buying_role", "persona_fit",
    "rank_score", "manager_id", "manager_confidence", "is_anchor", "last_post_at", "engagement_summary", "confidence",
    "followers", "connections",
)
ROLE_KEYS = ("company", "title", "domain", "logo_url", "start", "end", "current")


def _url(u: Any) -> Any:
    return u.split("?", 1)[0] if isinstance(u, str) else u


def _cut(s: Any, n: int) -> Any:
    return s[: n - 1].rstrip() + "…" if isinstance(s, str) and len(s) > n else s


def core_ids(brief: dict[str, Any]) -> set[str]:
    contacts = brief.get("contacts") or []
    ids = {c["id"] for c in contacts}
    plan = brief.get("plan") or {}
    refs = json.dumps([brief.get(k) for k in ("warm_paths", "touches", "drafts", "next_step", "utterances", "interactions")]
                      + [plan.get("queue")], default=str)
    core = {i for i in ids if f'"{i}"' in refs}
    for c in contacts:
        if c.get("is_anchor"):
            core.add(c["id"])
    for c in sorted(contacts, key=lambda c: -(c.get("rank_score") or 0))[:CORE_TOP_N]:
        core.add(c["id"])
    by_id = {c["id"]: c for c in contacts}
    for i in list(core):  # keep each core person's reporting line so the org chart stays connected
        seen, m = set(), (by_id.get(i) or {}).get("manager_id")
        while m and m in by_id and m not in seen:
            seen.add(m)
            core.add(m)
            m = by_id[m].get("manager_id")
    return core


def _slim_contact(c: dict[str, Any], core: bool) -> dict[str, Any]:
    if core:
        out = dict(c)
        out["summary"] = _cut(c.get("summary"), 900)
        out["recent_posts"] = [{**p, "url": _url(p.get("url")), "text": _cut(p.get("text"), 400)} if isinstance(p, dict) else p
                               for p in (c.get("recent_posts") or [])[:4]]
        out["evidence"] = [{**e, "url": _url(e.get("url")), "quote": _cut(e.get("quote"), 300)} if isinstance(e, dict) else e
                           for e in (c.get("evidence") or [])[:6]]
        bg = c.get("background")
        if isinstance(bg, dict):
            out["background"] = {**bg, "roles": (bg.get("roles") or [])[:10], "skills": (bg.get("skills") or [])[:15]}
        return out
    out = {k: c.get(k) for k in LEAN_KEYS if k in c}
    bg = c.get("background")
    if isinstance(bg, dict):
        out["background"] = {
            "roles": [{k: r.get(k) for k in ROLE_KEYS} for r in (bg.get("roles") or [])[:4] if isinstance(r, dict)],
            "schools": (bg.get("schools") or [])[:2],
            "years_at_company": bg.get("years_at_company"),
        }
    return out


def _slim_rels(rels: list[dict[str, Any]], contacts: list[dict[str, Any]], core: set[str]) -> list[dict[str, Any]]:
    """One or two rows per pair of people. Pairs that touch a core person or are strong keep two rows (comments
    first); weak one-way likes between two wider-net people are dropped. Photo and company are left off ends that are
    contacts, since the console looks those up from the contact."""
    urls = {c.get("linkedin_url") for c in contacts if c.get("linkedin_url")}
    core_urls = {c.get("linkedin_url") for c in contacts if c["id"] in core and c.get("linkedin_url")}
    pairs: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in rels:
        su, du = r.get("src_url") or "", r.get("dst_url") or ""
        if su in urls or du in urls:
            pairs.setdefault((min(su, du), max(su, du)), []).append(r)
    out: list[dict[str, Any]] = []
    for (a, b), rows in pairs.items():
        strong = any(r.get("reciprocal") or (r.get("strength") or 0) >= 0.3 or r.get("kind") != "reaction" for r in rows)
        if not strong and a not in core_urls and b not in core_urls:
            continue
        rows.sort(key=lambda r: (r.get("kind") == "reaction", -(r.get("strength") or 0)))
        for r in rows[:2]:
            r = {**r, "post_url": _url(r.get("post_url")), "text": _cut(r.get("text"), 120)}
            for side in ("src", "dst"):
                if r.get(f"{side}_url") in urls:
                    r.pop(f"{side}_photo_url", None)
                    r.pop(f"{side}_company", None)
            out.append(r)
    return out


def slim_brief(brief: dict[str, Any]) -> dict[str, Any]:
    contacts = brief.get("contacts") or []
    core = core_ids(brief)
    slim = [_slim_contact(c, c["id"] in core) for c in contacts]
    out = {**brief, "contacts": slim, "relationships": _slim_rels(brief.get("relationships") or [], contacts, core)}
    plan = brief.get("plan")
    if isinstance(plan, dict) and isinstance(plan.get("contacts"), dict):
        out["plan"] = {**plan, "contacts": {k: {**v, "why": _cut(v.get("why"), 300)} if isinstance(v, dict) else v
                                            for k, v in plan["contacts"].items()}}
    return out


def slim_warm(payload: dict[str, Any], brief: dict[str, Any] | None = None) -> dict[str, Any]:
    if not isinstance(payload, dict) or not payload.get("contacts"):
        return payload
    contacts = payload["contacts"]
    core = core_ids({**(brief or {}), "contacts": contacts, "warm_paths": payload.get("warm_paths"),
                     "touches": [payload.get("network_paths"), payload.get("edges")]})
    return {**payload, "contacts": [_slim_contact(c, c["id"] in core) for c in contacts]}


def dumps(payload: Any) -> str:
    return json.dumps(payload, default=str, ensure_ascii=False, separators=(",", ":"))
