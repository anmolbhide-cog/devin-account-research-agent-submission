"""Questions about the relationship map. Port of GTM OS lib/network-ask.ts.

Source: the roster (one compact line per person, see connections.roster_line) and the rep's ICP wording.
Cost: one structured call per 350-line chunk (four chunks in flight at a time) plus one short call for the
reply, on settings.model_reason through ara.llm (cached, so the same question on the same map is free). The
roster goes to the model as DATA inside wrap_data, never as instructions. The model only picks ids; the match
list is then filtered against the real roster (ids that are not in it are dropped, an id missing its "in/"
prefix is matched on the tail). Inferred: which people match the question; nothing is written back.
"""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from pydantic import BaseModel, Field

from ara.adapters.cache import CacheMiss
from ara.llm import get_llm, wrap_data
from ara.network.connections import Connection, NetworkMap, roster_line

__all__ = ["ask_network", "DEFAULT_ICP", "CHUNK", "PARALLEL"]

log = logging.getLogger(__name__)
CHUNK = 350
PARALLEL = 4

DEFAULT_ICP = ("Engineering leaders who own developer productivity, platform engineering, cloud transformation, SRE or applied AI "
               "at large enterprises (CTO, CIO, SVP/VP/Director of Engineering, Platform, DevEx, AI Engineering) and the senior "
               "engineers who would evaluate an autonomous coding agent for backlog, migrations and test coverage.")

RULES = """You answer questions about one person's LinkedIn network for a GTM (go-to-market) team.
Each line is one person: id | name | title @ company | location | edu: schools | past: earlier jobs | "headline" | 2nd-degree.
Match only on evidence in the lines. Company, title, school, location and past employers are reliable; guess nothing.
"ICP" means the ideal customer profile described under ICP. Someone fits the ICP when their current title and company plausibly match a buyer or champion in it.
Return every matching id exactly as written at the start of its line (including the "in/" prefix); if nothing matches, return none."""

ANSWER_RULES = ("You write the one-paragraph reply for a network search. Crisp, no filler, no adjectives, under 45 words. "
                "State the count, then the one pattern that matters (companies, titles or cities). Name at most 4 people, "
                "first name + company. Never invent anything not in the sample. No em dashes.")


class _Ids(BaseModel):
    ids: list[str] = Field(default_factory=list)


class _Answer(BaseModel):
    answer: str


def _match_chunk(icp: str, lines: list[str], question: str) -> list[str]:
    llm = get_llm()
    system = f"{RULES}\n\nICP:\n{icp}"
    user = (wrap_data("network", "\n".join(lines)) + f"\n\nRequest: {question}\nReturn the ids of everyone in the network above who matches.")
    try:
        out = llm.structured(_Ids, user, system, effort="low", max_tokens=8000)
    except CacheMiss:
        log.warning("offline: no cached answer for this chunk")
        return []
    valid: set[str] = set()
    by_tail: dict[str, str] = {}
    for line in lines:
        cid = line.split(" | ")[0]
        valid.add(cid)
        by_tail[re.sub(r"^[a-z]+/", "", cid).lower()] = cid
    kept: list[str] = []
    for cid in (out.ids if out else []):
        hit = cid if cid in valid else by_tail.get(re.sub(r"^[a-z]+/", "", cid).lower())
        if hit and hit not in kept:
            kept.append(hit)
    log.info("network match: %d lines -> %d ids", len(lines), len(kept))
    return kept


def ask_network(m: NetworkMap, question: str, icp_text: str | None = None, pool: list[Connection] | None = None) -> dict[str, Any]:
    """Filter the network by a question ("everyone at Ford", "my 1st-degree ICP") -> {answer, ids}."""
    people = pool if pool is not None else m.connections
    icp = (icp_text or m.icp or DEFAULT_ICP).strip()[:3000]
    lines = [roster_line(c) for c in people]
    chunks = [lines[i:i + CHUNK] for i in range(0, len(lines), CHUNK)]
    ids: list[str] = []
    for i in range(0, len(chunks), PARALLEL):
        group = chunks[i:i + PARALLEL]
        with ThreadPoolExecutor(max_workers=PARALLEL) as ex:
            for found in ex.map(lambda ch: _match_chunk(icp, ch, question), group):
                ids += found
    idset = set(ids)
    matched = [c for c in people if c.id in idset]
    sample = "\n".join(roster_line(c) for c in matched[:60]) or "(none)"
    user = f"Question: {question}\nMatches: {len(matched)} of {len(people)} people.\n" + wrap_data("sample of matches", sample)
    try:
        ans = get_llm().structured(_Answer, user, ANSWER_RULES, effort="low", max_tokens=600)
        answer = ans.answer if ans else f"{len(matched)} of {len(people)} people match."
    except CacheMiss:
        answer = f"{len(matched)} of {len(people)} people match."
    return {"answer": answer.replace("—", ",").replace("–", ","), "ids": [c.id for c in matched]}
