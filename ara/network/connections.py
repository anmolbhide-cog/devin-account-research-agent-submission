"""LinkedIn "Connections.csv" parsing, the relationship-map models, grouping keys and persistence.

Port of GTM OS lib/network.ts (parsing, keys, rosterLine) and lib/network-store.ts (the save guard).
Sources: the rep's own LinkedIn data export (Settings -> Data privacy -> Get a copy of your data -> Connections).
Cost: zero. Nothing here is inferred; `enriched` is filled by ara.network.enrich from Crustdata.

Persistence: context/reps/<rep_id>/network.json, written atomically (temp file + rename). The original store's
guard is kept: a read that fails for any reason other than "no map yet" raises (never an empty map by accident),
and nothing but an explicit replace may save a map with no people over one that has people in it. `import_csv`
is the replace; it carries `enriched` over for ids already in the old map so re-dropping the same export costs
no credits.
"""
from __future__ import annotations

import os
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ara.config import settings
from ara.schemas import now_iso

__all__ = ["School", "Job", "Enriched", "Connection", "EnrichStats", "SecondStats", "NetworkMap", "MAX_TRIES",
           "parse_connections_csv", "parse_csv", "linkedin_slug", "norm", "company_key", "school_key",
           "current_company", "current_title", "roster_line", "connected_date", "empty_map", "network_path",
           "load_network", "save_network", "import_csv", "light_connection"]

MAX_TRIES = 6
EnrichStatus = Literal["matched", "not_found", "redacted", "error"]


class School(BaseModel):
    school: str
    degree: str | None = None
    field: str | None = None
    start: int | None = None
    end: int | None = None
    logo: str | None = None


class Job(BaseModel):
    company: str
    title: str | None = None
    domain: str | None = None
    start: str | None = None
    end: str | None = None
    current: bool = False


class Enriched(BaseModel):
    status: EnrichStatus
    pic: str | None = None
    headline: str | None = None
    title: str | None = None
    location: str | None = None
    company: str | None = None
    domain: str | None = None
    summary: str | None = None
    schools: list[School] = Field(default_factory=list)
    jobs: list[Job] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    followers: int | None = None
    at: str = Field(default_factory=now_iso)
    logo: str | None = None
    live: bool | None = None
    tries: int | None = None


class Connection(BaseModel):
    id: str
    name: str
    first: str = ""
    last: str = ""
    url: str | None = None
    email: str | None = None
    company: str | None = None
    position: str | None = None
    connected_on: str | None = None
    degree: Literal[1, 2] = 1
    via: list[str] = Field(default_factory=list, description="2nd degree: ids of the 1st-degree people they share an employer with")
    enriched: Enriched | None = None


class EnrichStats(BaseModel):
    done: int = 0
    total: int = 0
    credits: float = 0.0
    at: str | None = None


class SecondStats(BaseModel):
    at: str | None = None
    question: str | None = None
    count: int = 0


class NetworkMap(BaseModel):
    rep_id: str
    owner: str | None = None
    uploaded_at: str | None = None
    file: str | None = None
    connections: list[Connection] = Field(default_factory=list)
    enrich: EnrichStats = Field(default_factory=EnrichStats)
    second: SecondStats = Field(default_factory=SecondStats)
    logos: dict[str, dict[str, str | None]] = Field(default_factory=dict)
    icp: str | None = None


def empty_map(rep_id: str) -> NetworkMap:
    return NetworkMap(rep_id=rep_id)


# ---------------------------------------------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------------------------------------------
def parse_csv(text: str) -> list[list[str]]:
    """RFC-4180-ish parser matching the TS one character for character (quotes, doubled quotes, CR/LF)."""
    rows: list[list[str]] = []
    row: list[str] = []
    cell: list[str] = []
    q = False
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if q:
            if c == '"':
                if i + 1 < n and text[i + 1] == '"':
                    cell.append('"')
                    i += 1
                else:
                    q = False
            else:
                cell.append(c)
        elif c == '"':
            q = True
        elif c == ",":
            row.append("".join(cell))
            cell = []
        elif c in "\n\r":
            if c == "\r" and i + 1 < n and text[i + 1] == "\n":
                i += 1
            row.append("".join(cell))
            rows.append(row)
            row, cell = [], []
        else:
            cell.append(c)
        i += 1
    if cell or row:
        row.append("".join(cell))
        rows.append(row)
    return rows


def _clean(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


_SLUG_RX = re.compile(r"linkedin\.com/in/([^/?#]+)", re.I)


def linkedin_slug(url: str | None) -> str | None:
    m = _SLUG_RX.search(url or "")
    if not m:
        return None
    from urllib.parse import unquote
    return unquote(m.group(1)).lower()


def parse_connections_csv(text: str) -> tuple[list[Connection], int]:
    """LinkedIn export -> (connections, skipped). The file starts with a "Notes:" paragraph, then the header
    First Name, Last Name, URL, Email Address, Company, Position, Connected On. Header detection and id rules
    match the TS: `in/<slug>` when the URL has one, else `nm/<name-slug>-<row>`; duplicates are skipped."""
    rows = parse_csv(text.lstrip("﻿"))
    hi = -1
    for k, r in enumerate(rows):
        low = [x.lower().strip() for x in r]
        if "first name" in low and "last name" in low:
            hi = k
            break
    if hi < 0:
        raise ValueError("Not a LinkedIn connections export (no 'First Name / Last Name' header).")
    head = [x.lower().strip() for x in rows[hi]]

    def col(name: str) -> int:
        return head.index(name) if name in head else -1

    iF, iL, iU, iE, iC, iP, iD = (col(x) for x in ("first name", "last name", "url", "email address", "company", "position", "connected on"))

    def cell(r: list[str], idx: int) -> str | None:
        if idx < 0 or idx >= len(r):
            return None
        v = _clean(r[idx])
        return v or None

    out: list[Connection] = []
    seen: set[str] = set()
    skipped = 0
    for n, r in enumerate(rows[hi + 1:]):
        first, last = cell(r, iF) or "", cell(r, iL) or ""
        if not first and not last:
            skipped += 1
            continue
        url = cell(r, iU)
        slug = linkedin_slug(url)
        name = f"{first} {last}".strip()
        cid = f"in/{slug}" if slug else "nm/" + re.sub(r"[^a-z0-9]+", "-", name.lower()) + f"-{n}"
        if cid in seen:
            skipped += 1
            continue
        seen.add(cid)
        out.append(Connection(id=cid, name=name, first=first, last=last,
                              url=f"https://www.linkedin.com/in/{slug}/" if slug else url, email=cell(r, iE),
                              company=cell(r, iC), position=cell(r, iP), connected_on=cell(r, iD)))
    return out, skipped


def connected_date(s: str | None) -> date | None:
    """LinkedIn writes Connected On as '15 Mar 2024'; ISO dates are accepted too."""
    if not s:
        return None
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s.strip()[:20], fmt).date()
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------------------------------------------
# keys
# ---------------------------------------------------------------------------------------------------------------
_SUFFIX_RX = re.compile(r"\b(inc|llc|ltd|limited|corp|corporation|co|company|gmbh|plc|the|pbc|holdings|group)\b")
_SCHOOL_RX = re.compile(r"\b(university|college|school|of|the|at|institute|technology)\b")


def norm(s: str | None) -> str:
    t = unicodedata.normalize("NFD", (s or "").lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = re.sub(r"[^a-z0-9 ]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def company_key(name: str | None) -> str:
    return re.sub(r"\s+", " ", _SUFFIX_RX.sub(" ", norm(name))).strip()


def school_key(name: str | None) -> str:
    return re.sub(r"\s+", " ", _SCHOOL_RX.sub(" ", norm(name))).strip()


def current_company(c: Connection) -> str | None:
    if c.company:
        return c.company
    return c.enriched.company if c.enriched else None


def current_title(c: Connection) -> str | None:
    if c.enriched and c.enriched.title:
        return c.enriched.title
    return c.position


def roster_line(c: Connection) -> str:
    """One compact line per person, for the model (same format as the TS rosterLine)."""
    e = c.enriched
    parts = [c.id, c.name, f"{current_title(c) or '?'} @ {current_company(c) or '?'}"]
    if e and e.location:
        parts.append(e.location)
    if e and e.schools:
        parts.append("edu: " + "; ".join(s.school + (f" ({s.field})" if s.field else "") for s in e.schools[:3]))
    past = [f"{j.title or '?'} @ {j.company}" for j in (e.jobs if e else []) if not j.current][:4]
    if past:
        parts.append("past: " + "; ".join(past))
    if e and e.headline and e.headline != current_title(c):
        parts.append(f'"{e.headline[:90]}"')
    if c.degree == 2:
        parts.append("2nd-degree")
    return " | ".join(parts)


def light_connection(c: Connection) -> Connection:
    """What the browser needs to draw and hover a person; summary, skills and followers stay on the server."""
    if not c.enriched:
        return c
    e = c.enriched
    return c.model_copy(update={"enriched": Enriched(
        status=e.status, pic=e.pic, logo=e.logo, live=e.live, headline=None, title=e.title, location=e.location,
        company=e.company, domain=e.domain, summary=None, followers=None, at=e.at,
        schools=[School(school=s.school, logo=s.logo) for s in e.schools[:4]],
        jobs=[Job(company=j.company, title=j.title if j.current else None, current=j.current) for j in e.jobs[:8]], skills=[])})


# ---------------------------------------------------------------------------------------------------------------
# persistence
# ---------------------------------------------------------------------------------------------------------------
def network_path(rep_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9_.-]{1,40}", rep_id or ""):
        raise ValueError(f"invalid rep id {rep_id!r}")
    return settings.context_dir / "reps" / rep_id / "network.json"


def load_network(rep_id: str) -> NetworkMap:
    """The rep's map, or an empty one when none was imported. A corrupt file raises; it never becomes an empty map."""
    p = network_path(rep_id)
    if not p.exists():
        return empty_map(rep_id)
    m = NetworkMap.model_validate_json(p.read_text(encoding="utf-8"))
    m.rep_id = rep_id
    return m


def save_network(m: NetworkMap, replace: bool = False) -> Path:
    """Atomic write. Refuses to save a map with no people over one that has people unless `replace=True`."""
    p = network_path(m.rep_id)
    if not replace and not m.connections and p.exists():
        try:
            before = NetworkMap.model_validate_json(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            before = None
        if before and before.connections:
            raise RuntimeError("refusing to save an empty map over a populated one")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(m.model_dump_json(), encoding="utf-8")
    os.replace(tmp, p)
    return p


def import_csv(rep_id: str, path: str | Path, owner: str | None = None, text: str | None = None) -> NetworkMap:
    """Replace the rep's map with a fresh parse of the export. Enrichment already paid for is carried over by id.
    A file that yields no people raises instead of wiping an existing map."""
    raw = text if text is not None else Path(path).read_text(encoding="utf-8", errors="replace")
    conns, skipped = parse_connections_csv(raw)
    if not conns:
        raise ValueError("No connections found in that file.")
    try:
        old = load_network(rep_id)
    except Exception:  # noqa: BLE001
        old = empty_map(rep_id)
    prior = {c.id: c.enriched for c in old.connections if c.degree == 1 and c.enriched and c.enriched.status != "error"}
    for c in conns:
        if c.id in prior:
            c.enriched = prior[c.id]
    m = NetworkMap(rep_id=rep_id, owner=owner or old.owner or rep_id, uploaded_at=now_iso(), file=Path(path).name if path else old.file,
                   connections=conns, icp=old.icp, logos=old.logos)
    done = sum(1 for c in conns if c.enriched is not None)
    m.enrich = EnrichStats(done=done, total=len(conns), credits=old.enrich.credits if prior else 0.0, at=old.enrich.at if prior else None)
    save_network(m, replace=True)
    return m
