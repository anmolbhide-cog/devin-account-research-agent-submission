"""Deterministic layout of the relationship map: orb at (0,0), employer clusters (phyllotaxis discs with a name
pill), rings of singles, and 2nd-degree groups orbiting the person they come through. Port of layoutNetwork,
assignGroups, viewCounts and autoSelect from GTM OS lib/network.ts; the numbers match the TS to two decimals so
the API payload and the browser's own layout agree. Cost: zero. Nothing inferred.
"""
from __future__ import annotations

import math
import re
from typing import Any, Literal

from ara.network.connections import Connection, company_key, current_company, school_key

__all__ = ["View", "VIEWS", "NODE", "ORB_R", "AUTO_LIMIT", "assign_groups", "layout_network", "view_counts", "auto_select", "pill_text"]

View = Literal["companies", "schools", "past", "second", "all"]
VIEWS: list[dict[str, str]] = [{"id": "companies", "label": "Companies"}, {"id": "schools", "label": "Schools"},
                               {"id": "past", "label": "Ex-colleagues"}, {"id": "second", "label": "2nd degree"}, {"id": "all", "label": "Everyone"}]
NODE = 44
ORB_R = 150
PILL_H, PILL_GAP = 28, 6
GOLD = 2.399963229728653
PHY = 30
AUTO_LIMIT = 300


def pill_text(label: str) -> str:
    return re.sub(r"\s*\(.*?\)\s*", " ", label).strip()


def _pill_w(label: str) -> float:
    return min(250.0, 58 + len(pill_text(label)) * 6.7)


def _clamp(v: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, v))


def _candidates(c: Connection, view: str) -> list[dict[str, Any]]:
    e = c.enriched
    if view == "schools":
        out = [{"key": "s:" + school_key(s.school), "label": s.school, "logo": s.logo} for s in (e.schools if e else [])]
        return [x for x in out if x["key"] != "s:"]
    if view == "past":
        cur = company_key(current_company(c))
        return [{"key": company_key(j.company), "label": j.company, "logo": None} for j in (e.jobs if e else [])
                if not j.current and company_key(j.company) and company_key(j.company) != cur]
    co = current_company(c)
    k = company_key(co)
    return [{"key": k, "label": co, "logo": e.logo if e else None}] if k else []


def assign_groups(people: list[Connection], view: str) -> dict[str, dict[str, Any]]:
    """key -> {label, logo, ids}. Each person joins the biggest group they qualify for; groups of one are dropped."""
    v = "companies" if view in ("all", "second") else view
    count: dict[str, int] = {}
    cands: dict[str, list[dict[str, Any]]] = {}
    for c in people:
        uniq: dict[str, dict[str, Any]] = {}
        for x in _candidates(c, v):
            uniq[x["key"]] = x
        cs = list(uniq.values())
        cands[c.id] = cs
        for x in cs:
            count[x["key"]] = count.get(x["key"], 0) + 1
    groups: dict[str, dict[str, Any]] = {}
    for c in people:
        ok = [x for x in cands.get(c.id, []) if count.get(x["key"], 0) >= 2]
        if not ok:
            continue
        best = sorted(ok, key=lambda x: (-count[x["key"]], x["key"]))[0]
        g = groups.setdefault(best["key"], {"label": best["label"], "logo": None, "ids": []})
        g["ids"].append(c.id)
        if g["logo"] is None:
            g["logo"] = best["logo"]
    return {k: g for k, g in groups.items() if len(g["ids"]) >= 2}


def _r2(v: float) -> float:
    return round(v * 100) / 100


def layout_network(all_conns: list[Connection], view: str = "companies") -> dict[str, Any]:
    pos: dict[str, dict[str, float]] = {}
    first = [c for c in all_conns if c.degree == 1]
    groups = assign_groups(first, view)
    clusters = [{"key": k, "label": g["label"], "ids": g["ids"], "logo": g["logo"], "x": 0.0, "y": 0.0,
                 "r": PHY * math.sqrt(len(g["ids"])) + NODE / 2 + 6} for k, g in groups.items()]
    clusters.sort(key=lambda c: (-len(c["ids"]), c["key"]))
    clustered = {i for c in clusters for i in c["ids"]}
    singles = [c for c in first if c.id not in clustered]

    PAD = 18
    placed_discs: list[tuple[float, float, float]] = []
    placed_pills: list[tuple[float, float, float, float]] = []

    def pill_of(x: float, y: float, r: float, w: float) -> tuple[float, float, float, float]:
        return (x - w / 2, y + r + PILL_GAP, x + w / 2, y + r + PILL_GAP + PILL_H)

    def rect_hits_circle(b: tuple[float, float, float, float], cx: float, cy: float, cr: float) -> bool:
        dx = cx - _clamp(cx, b[0], b[2])
        dy = cy - _clamp(cy, b[1], b[3])
        return dx * dx + dy * dy < cr * cr

    def rects_hit(p: tuple[float, ...], q: tuple[float, ...], m: float = 8) -> bool:
        return p[0] < q[2] + m and q[0] < p[2] + m and p[1] < q[3] + m and q[1] < p[3] + m

    max_r = float(ORB_R)
    for cl in clusters:
        w = _pill_w(cl["label"])
        r = cl["r"]

        def fits(x: float, y: float) -> bool:
            pill = pill_of(x, y, r, w)
            if math.hypot(x, y) < ORB_R + r + 36 or rect_hits_circle(pill, 0, 0, ORB_R + 24):
                return False
            for dx, dy, dr in placed_discs:
                if math.hypot(dx - x, dy - y) < dr + r + PAD or rect_hits_circle(pill, dx, dy, dr + 6):
                    return False
            for q in placed_pills:
                if rects_hit(pill, q) or rect_hits_circle(q, x, y, r + 6):
                    return False
            return True

        done = False
        R = ORB_R + r + 40
        while not done:
            steps = max(12, math.floor((2 * math.pi * R) / 22))
            start = 0.7 + R / 211
            for i in range(steps):
                a = start + (i / steps) * math.pi * 2
                x, y = math.cos(a) * R, math.sin(a) * R
                if fits(x, y):
                    cl["x"], cl["y"] = x, y
                    done = True
                    break
            R += 16
        placed_discs.append((cl["x"], cl["y"], r))
        placed_pills.append(pill_of(cl["x"], cl["y"], r, w))
        max_r = max(max_r, math.hypot(cl["x"], cl["y"]) + r + PILL_GAP + PILL_H)
        for k, cid in enumerate(cl["ids"]):
            rr, t = PHY * math.sqrt(k), k * GOLD
            pos[cid] = {"x": cl["x"] + math.cos(t) * rr, "y": cl["y"] + math.sin(t) * rr}
    # rings of singles
    Rs = max_r + NODE / 2 + 24 if clusters else ORB_R + NODE + 40
    i = 0
    while i < len(singles):
        slots = max(8, math.floor((2 * math.pi * Rs) / (NODE + 14)))
        offset = (Rs / 37) % (math.pi * 2)
        s = 0
        while s < slots and i < len(singles):
            a = offset + (s / slots) * math.pi * 2
            pos[singles[i].id] = {"x": math.cos(a) * Rs, "y": math.sin(a) * Rs}
            s += 1
            i += 1
        Rs += NODE + 18
    # 2nd degree groups
    by_via: dict[str, list[Connection]] = {}
    for c in all_conns:
        if c.degree == 2:
            v = next((x for x in c.via if x in pos), "?")
            by_via.setdefault(v, []).append(c)
    outer = Rs + 10
    sec = []
    for via, lst in by_via.items():
        p = pos.get(via, {"x": 0.0, "y": outer})
        sec.append({"via": via, "list": lst, "a": math.atan2(p["y"], p["x"]), "r": PHY * math.sqrt(len(lst)) + NODE / 2 + 6})
    sec.sort(key=lambda g: g["a"])
    placed: list[tuple[float, float, float]] = []
    spokes: list[dict[str, Any]] = []
    for g in sec:
        d, a, tries = outer + g["r"] + 8, g["a"], 0
        while True:
            x, y = math.cos(a) * d, math.sin(a) * d
            if not any(math.hypot(qx - x, qy - y) < qr + g["r"] + 10 for qx, qy, qr in placed) or tries > 60:
                placed.append((x, y, g["r"]))
                if g["via"] in pos:
                    spokes.append({"via": g["via"], "x": x, "y": y, "n": len(g["list"])})
                for k, c in enumerate(g["list"]):
                    rr, t = PHY * math.sqrt(k), k * GOLD
                    pos[c.id] = {"x": x + math.cos(t if rr else 0) * rr, "y": y + math.sin(t if rr else 0) * rr}
                break
            tries += 1
            a = g["a"] + (1 if tries % 2 else -1) * math.ceil(tries / 2) * 0.12
            if tries % 10 == 0:
                d += g["r"]
    extent = float(ORB_R + 60)
    for p in pos.values():
        extent = max(extent, math.hypot(p["x"], p["y"]) + NODE)
    for p in pos.values():
        p["x"], p["y"] = _r2(p["x"]), _r2(p["y"])
    for c in clusters:
        c["x"], c["y"], c["r"] = _r2(c["x"]), _r2(c["y"]), _r2(c["r"])
    for sp in spokes:
        sp["x"], sp["y"] = _r2(sp["x"]), _r2(sp["y"])
    bx = {"x0": -ORB_R, "y0": -ORB_R, "x1": ORB_R, "y1": ORB_R}
    for p in pos.values():
        bx["x0"] = min(bx["x0"], p["x"] - NODE)
        bx["x1"] = max(bx["x1"], p["x"] + NODE)
        bx["y0"] = min(bx["y0"], p["y"] - NODE)
        bx["y1"] = max(bx["y1"], p["y"] + NODE)
    for c in clusters:
        w = _pill_w(c["label"]) / 2
        bx["x0"] = min(bx["x0"], c["x"] - w)
        bx["x1"] = max(bx["x1"], c["x"] + w)
        bx["y1"] = max(bx["y1"], c["y"] + c["r"] + PILL_GAP + PILL_H)
    return {"pos": pos, "clusters": clusters, "spokes": spokes, "extent": _r2(extent),
            "bounds": {k: _r2(v) for k, v in bx.items()}}


def view_counts(all_conns: list[Connection]) -> dict[str, int]:
    first = [c for c in all_conns if c.degree == 1]

    def n(v: str) -> int:
        return sum(len(g["ids"]) for g in assign_groups(first, v).values())

    return {"companies": n("companies"), "schools": n("schools"), "past": n("past"),
            "second": sum(1 for c in all_conns if c.degree == 2), "all": len(all_conns)}


def auto_select(all_conns: list[Connection], limit: int = AUTO_LIMIT, view: str = "companies") -> dict[str, Any] | None:
    """Above the limit the map opens on whole groups, biggest first, each capped at a fifth of the room."""
    if view == "all":
        return None
    first = [c for c in all_conns if c.degree == 1]
    if view == "second":
        second = [c for c in all_conns if c.degree == 2]
        ids: list[str] = []
        for x in [c.id for c in second] + [v for c in second for v in c.via]:
            if x not in ids:
                ids.append(x)
        return {"ids": ids[:limit], "label": "2nd degree"}
    cap = max(20, limit // 5)
    groups = sorted(assign_groups(first, view).values(), key=lambda g: -len(g["ids"]))
    out: list[str] = []
    for g in groups:
        ids = g["ids"][:cap]
        if len(out) >= limit:
            break
        if len(out) + len(ids) > limit:
            continue
        out += ids
    return {"ids": out, "label": next(v["label"] for v in VIEWS if v["id"] == view)}
