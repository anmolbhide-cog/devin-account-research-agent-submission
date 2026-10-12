"""Face photos for every person the console shows: buying-map contacts, LinkedIn engagers, warm-route connectors and
the rep's own LinkedIn connections.

Order of sources, cheapest first:
  1. Responses already in .cache (person search/enrich, social-post reactors and commenters). Free.
  2. fixtures/live/person_photos.json: earlier person_enrich results for this module, including "no photo" answers,
     so a person Crustdata has no picture for is never paid for twice.
  3. ONE pass of person_enrich_batch (25 URLs per call, 1 credit per matched profile, a not_found row is free) for
     people never seen in 1 or 2, capped by --budget. Only with --fetch.

Every picture is downloaded once and shrunk to 128 px under web/public/faces/<sha1(slug)[:16]>.jpg, because LinkedIn
CDN links expire within days. The local path ("/faces/....jpg") is written back into samples/<domain>/*.json, the
store (every run of the account, so live mode shows it too) and the rep's network map.

A person keeps the initials avatar only when Crustdata answered and had no picture (empty permalink, null reactor
picture, or a not_found enrich).

CLI:  .venv/bin/python -m ara.people_photos [--fetch] [--budget 150] [--domain ford.com ...] [--rep anmol]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from ara.config import settings

log = logging.getLogger(__name__)

__all__ = ["slug_of", "cached_photos", "face_path", "localize", "main", "run"]

FACES_DIR = settings.root / "web" / "public" / "faces"
LEDGER = settings.fixtures_dir / "live" / "person_photos.json"
SAMPLES = settings.root / "samples"
ENRICH_FIELDS = ["basic_profile.name", "basic_profile.profile_picture_permalink", "professional_network.profile_picture_permalink",
                 "social_handles.professional_network_identifier"]
_PIC_KEYS = ("profile_picture_permalink", "profile_picture_url")
WRONG_PERSON = ("name_mismatch", "different_person")  # ledger statuses: the profile at that URL is someone else


def slug_of(url: str | None) -> str | None:
    m = re.search(r"linkedin\.com/in/([^/?#\s]+)", url or "")
    return m.group(1).strip("/").lower() if m else None


def face_path(slug: str) -> str:
    return f"/faces/{hashlib.sha1(slug.encode()).hexdigest()[:16]}.jpg"


# ---------------------------------------------------------------------------------------------------------------
# 1. what the cache already knows
# ---------------------------------------------------------------------------------------------------------------
def _ids(d: dict[str, Any]) -> set[str]:
    keys: set[str] = set()
    for v in d.values():
        if isinstance(v, str) and "linkedin.com/in/" in v and (s := slug_of(v)):
            keys.add("s:" + s)
    for k in ("crustdata_person_id", "person_id"):
        if isinstance(d.get(k), int):
            keys.add(f"p:{d[k]}")
    return keys


def cached_photos(cache_dir: Path | None = None) -> tuple[dict[str, str], set[str]]:
    """(key -> picture url, keys Crustdata answered for with no picture). Keys are "s:<slug>" and "p:<person id>".
    A permalink (stable Crustdata copy) wins over a LinkedIn CDN link."""
    pics: dict[str, str] = {}
    seen_empty: set[str] = set()

    def take(d: dict[str, Any]) -> None:
        present = [k for k in _PIC_KEYS if k in d]
        if not present:
            return
        ids = _ids(d)
        if not ids:
            return
        url = next((d[k] for k in _PIC_KEYS if isinstance(d.get(k), str) and d[k]), None)
        for k in ids:
            if url:
                if k not in pics or ("crustdata-media" in url and "crustdata-media" not in pics[k]):
                    pics[k] = url
            else:
                seen_empty.add(k)

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            take(x)
            flat: dict[str, Any] = {}  # person_data: ids at the top, pictures one level down
            for k, v in x.items():
                if isinstance(v, dict):
                    flat.update({kk: vv for kk, vv in v.items() if not isinstance(vv, (dict, list))})
                elif not isinstance(v, list):
                    flat[k] = v
            if flat:
                take(flat)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    root = cache_dir or settings.cache_dir
    for f in sorted(Path(root).glob("crustdata.*/*.json")):
        try:
            walk(json.loads(f.read_text(encoding="utf-8")).get("response"))
        except (OSError, ValueError, AttributeError):
            continue
    return pics, seen_empty - set(pics)


# ---------------------------------------------------------------------------------------------------------------
# 2. people the console shows
# ---------------------------------------------------------------------------------------------------------------
def _load(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _people(domains: Iterable[str], rep: str | None) -> dict[str, dict[str, Any]]:
    """slug -> {name, url, pid, where} for every LinkedIn person (/in/ URL) on a sample account and the rep's map."""
    out: dict[str, dict[str, Any]] = {}

    def add(where: str, name: str | None, url: str | None, pid: Any = None) -> None:
        s = slug_of(url)
        if not s:
            return
        p = out.setdefault(s, {"name": name, "url": url, "pid": None, "where": set()})
        p["where"].add(where)
        if pid is not None and str(pid).isdigit():
            p["pid"] = int(pid)

    for dom in domains:
        d = SAMPLES / dom
        for c in _load(d / "contacts.json") or []:
            add("contact", c.get("name"), c.get("linkedin_url"), c.get("id"))
        for e in _load(d / "relationships.json") or []:
            add("engager", e.get("src_name"), e.get("src_url"))
            add("engaged", e.get("dst_name"), e.get("dst_url"))
        for w in _load(d / "warm_paths.json") or []:
            if w.get("connector"):
                add("connector", w["connector"].get("name"), w["connector"].get("url"))
    if rep:
        net = _load(settings.context_dir / "reps" / rep / "network.json") or {}
        for c in net.get("connections") or []:
            add("network", c.get("name"), c.get("url"))
    return out


# ---------------------------------------------------------------------------------------------------------------
# 3. person_enrich for the never-seen
# ---------------------------------------------------------------------------------------------------------------
def _ledger() -> dict[str, Any]:
    return _load(LEDGER) or {"people": {}, "calls": []}


def _same_person(a: str | None, b: str | None) -> bool:
    """Loose name check so a recycled or mistyped profile URL never puts a stranger's face on someone."""
    def toks(s: str | None) -> set[str]:
        return {t for t in re.findall(r"[a-z]+", (s or "").lower()) if len(t) > 1}
    ta, tb = toks(a), toks(b)
    return bool(ta and tb and len(ta & tb) >= min(2, len(ta), len(tb)))


def fetch(people: dict[str, dict[str, Any]], slugs: list[str], budget: float) -> float:
    """person_enrich_batch for `slugs` (25 per call), stopping before the worst case (1 credit per URL) passes
    `budget`. Results, including no-photo and not_found answers, go to the ledger. Returns credits spent."""
    from ara.adapters.crustdata import get_crustdata
    cd = get_crustdata()
    led = _ledger()
    spent = 0.0
    for i in range(0, len(slugs), 25):
        batch = slugs[i:i + 25]
        if spent + len(batch) > budget:
            log.warning("people_photos: budget %.0f reached; %d people left unfetched", budget, len(slugs) - i)
            break
        before = cd.ledger.crustdata_credits
        rows = cd.person_enrich_batch([people[s]["url"] for s in batch], fields=ENRICH_FIELDS)
        cost = round(cd.ledger.crustdata_credits - before, 2)
        spent += cost
        got: dict[str, dict[str, Any]] = {}
        for row in rows:
            s = slug_of(row.get("matched_on"))
            m = (row.get("matches") or [{}])[0].get("person_data") if row.get("matches") else None
            if not s:
                continue
            if not m or row.get("match_status") == "not_found":
                got[s] = {"status": row.get("match_status") or "not_found", "pic": None}
                continue
            bp, pn = m.get("basic_profile") or {}, m.get("professional_network") or {}
            pic = bp.get("profile_picture_permalink") or pn.get("profile_picture_permalink") or None
            got[s] = {"status": row.get("match_status") or "matched", "pic": pic, "crustdata_name": bp.get("name")}
        now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        for s in batch:
            r = got.get(s, {"status": "not_found", "pic": None})
            if r.get("pic") and not _same_person(people[s]["name"], r.get("crustdata_name")):
                r = {**r, "status": "name_mismatch", "pic": None}
            led["people"][s] = {**r, "name": people[s]["name"], "at": now}
        led["calls"].append({"at": now, "endpoint": "/person/enrich", "urls": len(batch), "credits": cost})
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        LEDGER.write_text(json.dumps(led, indent=1, ensure_ascii=False), encoding="utf-8")
    return spent


# ---------------------------------------------------------------------------------------------------------------
# download + write back
# ---------------------------------------------------------------------------------------------------------------
def localize(slug: str, src: str) -> str | None:
    """Download `src` once into web/public/faces and return its public path, or None when it cannot be fetched."""
    rel = face_path(slug)
    dest = FACES_DIR / Path(rel).name
    if dest.exists() and dest.stat().st_size > 200:
        return rel
    import httpx
    try:
        r = httpx.get(src, timeout=20, follow_redirects=True, headers={"user-agent": "Mozilla/5.0 (cog-faces)"})
    except httpx.HTTPError:
        return None
    body = r.content
    # Crustdata's S3 copies are served as binary/octet-stream, so trust the bytes (JPEG, PNG, WebP, GIF), not the header
    is_image = body[:3] == b"\xff\xd8\xff" or body[:8] == b"\x89PNG\r\n\x1a\n" or body[8:12] == b"WEBP" or body[:4] == b"GIF8"
    if r.status_code != 200 or not is_image or len(body) < 200:
        return None
    FACES_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        raw = Path(td) / "in"
        raw.write_bytes(body)
        out = Path(td) / "out.jpg"
        if shutil.which("sips"):  # macOS: shrink to 128 px and re-encode as JPEG
            subprocess.run(["sips", "-Z", "128", "-s", "format", "jpeg", "-s", "formatOptions", "80", str(raw), "--out", str(out)],
                           check=False, capture_output=True)
        shutil.copyfile(out if out.exists() and out.stat().st_size > 200 else raw, dest)
    return rel


def _patch_contacts(rows: list[dict[str, Any]], photo: dict[str, str]) -> int:
    n = 0
    for c in rows:
        p = photo.get(slug_of(c.get("linkedin_url")) or "")
        if p and c.get("photo_url") != p:
            c["photo_url"] = p
            n += 1
    return n


def _patch_edges(rows: list[dict[str, Any]], photo: dict[str, str]) -> int:
    n = 0
    for e in rows:
        for side in ("src", "dst"):
            p = photo.get(slug_of(e.get(f"{side}_url")) or "")
            if p and e.get(f"{side}_photo_url") != p:
                e[f"{side}_photo_url"] = p
                n += 1
    return n


def _patch_paths(rows: list[dict[str, Any]], photo: dict[str, str]) -> int:
    n = 0
    for w in rows:
        c = w.get("connector")
        p = photo.get(slug_of((c or {}).get("url")) or "") if c else None
        if c and p and c.get("photo_url") != p:
            c["photo_url"] = p
            n += 1
    return n


PATCHERS = {"contacts": _patch_contacts, "relationships": _patch_edges, "warm_paths": _patch_paths}


def _write_back(domains: list[str], photo: dict[str, str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for dom in domains:
        for name, fn in PATCHERS.items():
            p = SAMPLES / dom / f"{name}.json"
            rows = _load(p)
            if rows is None:
                continue
            n = fn(rows, photo)
            if n:
                p.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            counts[f"samples/{dom}/{name}.json"] = n
    # the store: every run of these accounts, so live mode and the per-account export read the same faces
    from ara.facts.store import get_store
    db = get_store().path
    conn = sqlite3.connect(db, timeout=30)
    try:
        for table, fn in PATCHERS.items():
            rows = conn.execute(f"SELECT rowid, json FROM {table} WHERE account_domain IN ({','.join('?' * len(domains))})", domains).fetchall()
            changed = []
            for rowid, js in rows:
                obj = json.loads(js)
                if fn([obj], photo):
                    changed.append((json.dumps(obj, ensure_ascii=False), rowid))
            conn.executemany(f"UPDATE {table} SET json=? WHERE rowid=?", changed)
            counts[f"store.{table}"] = len(changed)
        conn.commit()
    finally:
        conn.close()
    return counts


def _patch_network(rep: str, photo: dict[str, str], led: dict[str, Any]) -> int:
    """Put the face on each connection's `enriched.pic`; record Crustdata's not_found/no-photo answer as the status."""
    from ara.network.connections import Enriched, load_network, save_network
    m = load_network(rep)
    n = 0
    for c in m.connections:
        s = slug_of(c.url)
        if not s:
            continue
        p = photo.get(s)
        ans = (led.get("people") or {}).get(s) or {}
        if ans.get("status") in WRONG_PERSON:
            # the URL belongs to someone else (different employer or name): no face, and say Crustdata had no match
            if c.enriched is None or c.enriched.pic:
                c.enriched = Enriched(status="not_found")
                n += 1
            continue
        if c.enriched is None:
            if p:
                c.enriched = Enriched(status="matched", pic=p)
                n += 1
            elif ans:
                c.enriched = Enriched(status="not_found" if ans.get("status") == "not_found" else "matched")
                n += 1
        elif p and c.enriched.pic != p:
            c.enriched.pic = p
            n += 1
    if n:
        save_network(m)
    return n


def run(domains: list[str], rep: str | None, do_fetch: bool, budget: float) -> dict[str, Any]:
    people = _people(domains, rep)
    pics, empty = cached_photos()
    led = _ledger()

    def source(s: str) -> str | None:
        p = people[s]
        ans = (led.get("people") or {}).get(s)
        if ans:  # a direct enrich answer beats older cached rows (expired links, a stranger at a recycled URL)
            return ans.get("pic") or None
        for k in (f"p:{p['pid']}" if p["pid"] else None, f"s:{s}"):
            if k and k in pics:
                return pics[k]
        return None

    def answered(s: str) -> bool:
        p = people[s]
        return s in (led.get("people") or {}) or f"s:{s}" in empty or (p["pid"] is not None and f"p:{p['pid']}" in empty)

    # "engaged" rows that are only companies have no /in/ URL and never reach here
    unseen = sorted(s for s in people if not source(s) and not answered(s))
    spent = 0.0
    if do_fetch and unseen:
        spent = fetch(people, unseen, budget)
        led = _ledger()
    photo: dict[str, str] = {}
    failed: list[str] = []
    for s in people:
        src = source(s)
        if src:
            loc = localize(s, src)
            if loc:
                photo[s] = loc
            else:
                failed.append(s)
    counts = _write_back(domains, photo)
    if rep:
        counts[f"network.{rep}"] = _patch_network(rep, photo, led)
    by_where: dict[str, list[int]] = {}
    for s, p in people.items():
        for w in p["where"]:
            t = by_where.setdefault(w, [0, 0])
            t[0] += 1
            t[1] += s in photo
    return {"people": len(people), "with_photo": len(photo), "unseen_before_fetch": len(unseen), "credits": round(spent, 2),
            "download_failed": len(failed), "coverage": {w: f"{h}/{t}" for w, (t, h) in sorted(by_where.items())}, "written": counts}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--domain", action="append", help="sample account (default: every samples/<domain>)")
    ap.add_argument("--rep", default="anmol", help="rep whose LinkedIn map gets faces ('' to skip)")
    ap.add_argument("--fetch", action="store_true", help="person_enrich the people no cached response covers")
    ap.add_argument("--budget", type=float, default=150.0, help="credit cap for --fetch (worst case 1 per URL)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    domains = args.domain or sorted(p.parent.name for p in SAMPLES.glob("*/summary.json"))
    print(json.dumps(run(domains, args.rep or None, args.fetch, args.budget), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
