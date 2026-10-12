"""SQLite fact store. dbt-shaped tables (one row per entity, typed key columns + JSON payload) so it ports to a warehouse.

Append-only per run for facts/signals/contacts (run_id column); 'latest' views pick the newest run per account.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, TypeVar

from pydantic import BaseModel

from ara.config import settings
from ara.schemas import (Account, Contact, Draft, Fact, Feedback, Interaction, Outcome, PrefPair, RelationshipEdge,
                         RunSummary, Signal, Touch, Utterance, WarmPath)

T = TypeVar("T", bound=BaseModel)

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (domain TEXT PRIMARY KEY, name TEXT, crustdata_company_id INTEGER, updated_at TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, account_domain TEXT, mode TEXT, rep_id TEXT, started_at TEXT, finished_at TEXT, stage TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS facts (id TEXT, run_id TEXT, entity_id TEXT, field TEXT, value_json TEXT, confidence REAL, as_of TEXT, agreement TEXT, json TEXT NOT NULL, PRIMARY KEY (id, run_id));
CREATE TABLE IF NOT EXISTS contacts (id TEXT, run_id TEXT, account_domain TEXT, name TEXT, title TEXT, buying_role TEXT, rank_score REAL, is_anchor INTEGER, json TEXT NOT NULL, PRIMARY KEY (id, run_id));
CREATE TABLE IF NOT EXISTS signals (id TEXT, run_id TEXT, account_domain TEXT, cls TEXT, strength INTEGER, confidence REAL, published_at TEXT, contact_id TEXT, json TEXT NOT NULL, PRIMARY KEY (id, run_id));
CREATE TABLE IF NOT EXISTS warm_paths (id TEXT, run_id TEXT, account_domain TEXT, type TEXT, score REAL, target_contact_id TEXT, json TEXT NOT NULL, PRIMARY KEY (id, run_id));
CREATE TABLE IF NOT EXISTS relationships (run_id TEXT, account_domain TEXT, src_url TEXT, dst_url TEXT, kind TEXT, post_url TEXT, at TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS touches (run_id TEXT, account_domain TEXT, contact_id TEXT, source TEXT, kind TEXT, status TEXT, owner TEXT, at TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS drafts (id TEXT PRIMARY KEY, run_id TEXT, account_domain TEXT, contact_id TEXT, rep_id TEXT, format TEXT, variant TEXT, status TEXT, passed_all_checks INTEGER, created_at TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feedback (id TEXT PRIMARY KEY, draft_id TEXT, rep_id TEXT, kind TEXT, at TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS interactions (id TEXT PRIMARY KEY, account_domain TEXT, kind TEXT, at TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS utterances (id TEXT PRIMARY KEY, interaction_id TEXT, speaker_side TEXT, t_seconds REAL, text TEXT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, at TEXT, stage TEXT, kind TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS outcomes (id TEXT PRIMARY KEY, draft_id TEXT, rep_id TEXT, kind TEXT, at TEXT, source TEXT, channel TEXT, external_id TEXT, raw_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pref_pairs (id TEXT PRIMARY KEY, rep_id TEXT, draft_id TEXT, source TEXT, prompt_json TEXT NOT NULL, preferred TEXT NOT NULL, non_preferred TEXT NOT NULL, created_at TEXT);
CREATE INDEX IF NOT EXISTS idx_outcomes_draft ON outcomes(draft_id, kind);
CREATE INDEX IF NOT EXISTS idx_pref_pairs_rep ON pref_pairs(rep_id, created_at);
CREATE INDEX IF NOT EXISTS idx_facts_entity ON facts(entity_id, field);
CREATE INDEX IF NOT EXISTS idx_contacts_acct ON contacts(account_domain, run_id);
CREATE INDEX IF NOT EXISTS idx_signals_acct ON signals(account_domain, run_id);
CREATE INDEX IF NOT EXISTS idx_drafts_acct ON drafts(account_domain, run_id);
CREATE INDEX IF NOT EXISTS idx_runs_acct ON runs(account_domain, started_at);
"""

_lock = threading.Lock()


class Store:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or settings.db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        with _lock:
            conn = sqlite3.connect(self.path, timeout=30)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    # ---- generic helpers ----
    @staticmethod
    def _j(m: BaseModel) -> str:
        return m.model_dump_json()

    @staticmethod
    def _load(cls: type[T], rows: list[sqlite3.Row]) -> list[T]:
        return [cls.model_validate_json(r["json"]) for r in rows]

    # ---- accounts & runs ----
    def put_account(self, a: Account) -> None:
        from ara.schemas import now_iso
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO accounts VALUES (?,?,?,?,?)",
                      (a.domain, a.name, a.crustdata_company_id, now_iso(), self._j(a)))

    def get_account(self, domain: str) -> Account | None:
        with self._conn() as c:
            r = c.execute("SELECT json FROM accounts WHERE domain=?", (domain,)).fetchone()
        return Account.model_validate_json(r["json"]) if r else None

    def list_accounts(self) -> list[Account]:
        with self._conn() as c:
            return self._load(Account, c.execute("SELECT json FROM accounts ORDER BY updated_at DESC").fetchall())

    def put_run(self, r: RunSummary) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?,?)",
                      (r.run_id, r.account_domain, r.mode, r.rep_id, r.started_at, r.finished_at, r.stage, self._j(r)))

    def get_run(self, run_id: str) -> RunSummary | None:
        with self._conn() as c:
            r = c.execute("SELECT json FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return RunSummary.model_validate_json(r["json"]) if r else None

    def latest_run_id(self, domain: str) -> str | None:
        with self._conn() as c:
            r = c.execute("SELECT run_id FROM runs WHERE account_domain=? ORDER BY started_at DESC LIMIT 1", (domain,)).fetchone()
        return r["run_id"] if r else None

    def display_run_id(self, domain: str, stale_after_s: float = 30 * 60) -> str | None:
        """The run an account page opens on: the newest one while it is fresh (a run in progress streams in),
        otherwise the newest finished run, so a run that stalled part-way does not hide the last complete brief."""
        from datetime import datetime, timezone

        runs = self.list_runs(domain)
        if not runs:
            return None
        newest = runs[0]
        if newest.finished_at:
            return newest.run_id
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(newest.started_at.replace("Z", "+00:00"))).total_seconds()
        except (AttributeError, TypeError, ValueError):
            age = 0.0
        if age < stale_after_s:
            return newest.run_id
        done = next((r for r in runs if r.finished_at), None)
        return done.run_id if done else newest.run_id

    def list_runs(self, domain: str | None = None) -> list[RunSummary]:
        with self._conn() as c:
            if domain:
                rows = c.execute("SELECT json FROM runs WHERE account_domain=? ORDER BY started_at DESC", (domain,)).fetchall()
            else:
                rows = c.execute("SELECT json FROM runs ORDER BY started_at DESC").fetchall()
        return self._load(RunSummary, rows)

    def event(self, run_id: str, stage: str, kind: str, detail: Any = "") -> None:
        from ara.schemas import now_iso
        with self._conn() as c:
            c.execute("INSERT INTO events (run_id, at, stage, kind, detail) VALUES (?,?,?,?,?)",
                      (run_id, now_iso(), stage, kind, detail if isinstance(detail, str) else json.dumps(detail)))

    def events(self, run_id: str) -> list[dict[str, Any]]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM events WHERE run_id=? ORDER BY id", (run_id,)).fetchall()]

    # ---- facts ----
    def put_facts(self, run_id: str, facts: list[Fact]) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM facts WHERE run_id=?", (run_id,))
            c.executemany("INSERT OR REPLACE INTO facts VALUES (?,?,?,?,?,?,?,?,?)",
                          [(f.id, run_id, f.entity_id, f.field, json.dumps(f.value), f.confidence, f.as_of, f.agreement, self._j(f)) for f in facts])

    def facts(self, run_id: str, entity_id: str | None = None) -> list[Fact]:
        with self._conn() as c:
            if entity_id:
                rows = c.execute("SELECT json FROM facts WHERE run_id=? AND entity_id=? ORDER BY field", (run_id, entity_id)).fetchall()
            else:
                rows = c.execute("SELECT json FROM facts WHERE run_id=? ORDER BY entity_id, field", (run_id,)).fetchall()
        return self._load(Fact, rows)

    def fact(self, run_id: str, entity_id: str, field: str) -> Fact | None:
        with self._conn() as c:
            r = c.execute("SELECT json FROM facts WHERE run_id=? AND entity_id=? AND field=?", (run_id, entity_id, field)).fetchone()
        return Fact.model_validate_json(r["json"]) if r else None

    # ---- contacts / signals / warm paths / relationships / touches ----
    def put_contacts(self, run_id: str, items: list[Contact]) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM contacts WHERE run_id=?", (run_id,))
            c.executemany("INSERT OR REPLACE INTO contacts VALUES (?,?,?,?,?,?,?,?,?)",
                          [(x.id, run_id, x.account_domain, x.name, x.title, x.buying_role, x.rank_score, int(x.is_anchor), self._j(x)) for x in items])

    def contacts(self, run_id: str) -> list[Contact]:
        with self._conn() as c:
            rows = c.execute("SELECT json FROM contacts WHERE run_id=? ORDER BY rank_score DESC", (run_id,)).fetchall()
        return self._load(Contact, rows)

    def get_contact(self, contact_id: str) -> Contact | None:
        """Latest row for a contact across runs."""
        with self._conn() as c:
            r = c.execute("SELECT json FROM contacts WHERE id=? ORDER BY run_id DESC LIMIT 1", (contact_id,)).fetchone()
        return Contact.model_validate_json(r["json"]) if r else None

    def put_signals(self, run_id: str, items: list[Signal]) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM signals WHERE run_id=?", (run_id,))
            c.executemany("INSERT OR REPLACE INTO signals VALUES (?,?,?,?,?,?,?,?,?)",
                          [(x.id, run_id, x.account_domain, x.cls, x.strength, x.confidence, x.published_at, x.contact_id, self._j(x)) for x in items])

    def signals(self, run_id: str) -> list[Signal]:
        with self._conn() as c:
            rows = c.execute("SELECT json FROM signals WHERE run_id=? ORDER BY strength DESC, confidence DESC", (run_id,)).fetchall()
        return self._load(Signal, rows)

    def put_warm_paths(self, run_id: str, items: list[WarmPath]) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM warm_paths WHERE run_id=?", (run_id,))
            c.executemany("INSERT OR REPLACE INTO warm_paths VALUES (?,?,?,?,?,?,?)",
                          [(x.id, run_id, x.account_domain, x.type, x.score, x.target_contact_id, self._j(x)) for x in items])

    def warm_paths(self, run_id: str) -> list[WarmPath]:
        with self._conn() as c:
            rows = c.execute("SELECT json FROM warm_paths WHERE run_id=? ORDER BY score DESC", (run_id,)).fetchall()
        return self._load(WarmPath, rows)

    def put_relationships(self, run_id: str, domain: str, items: list[RelationshipEdge]) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM relationships WHERE run_id=?", (run_id,))
            c.executemany("INSERT INTO relationships VALUES (?,?,?,?,?,?,?,?)",
                          [(run_id, domain, x.src_url, x.dst_url, x.kind, x.post_url, x.at, self._j(x)) for x in items])

    def relationships(self, run_id: str) -> list[RelationshipEdge]:
        with self._conn() as c:
            rows = c.execute("SELECT json FROM relationships WHERE run_id=?", (run_id,)).fetchall()
        return self._load(RelationshipEdge, rows)

    def put_touches(self, run_id: str, items: list[Touch]) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM touches WHERE run_id=?", (run_id,))
            c.executemany("INSERT INTO touches VALUES (?,?,?,?,?,?,?,?,?)",
                          [(run_id, x.account_domain, x.contact_id, x.source, x.kind, x.status, x.owner, x.at, self._j(x)) for x in items])

    def touches(self, run_id: str) -> list[Touch]:
        with self._conn() as c:
            rows = c.execute("SELECT json FROM touches WHERE run_id=?", (run_id,)).fetchall()
        return self._load(Touch, rows)

    # ---- drafts & feedback ----
    def put_drafts(self, run_id: str, items: list[Draft]) -> None:
        """Upsert by draft id. Drafts accumulate within a run (the API updates one at a time), so no run-scoped delete."""
        with self._conn() as c:
            c.executemany("INSERT OR REPLACE INTO drafts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          [(x.id, run_id, x.account_domain, x.contact_id, x.rep_id, x.format, x.variant, x.status, int(x.passed_all_checks), x.created_at, self._j(x)) for x in items])

    def drafts(self, run_id: str | None = None, account_domain: str | None = None, rep_id: str | None = None) -> list[Draft]:
        q, args = "SELECT json FROM drafts WHERE 1=1", []
        if run_id:
            q += " AND run_id=?"; args.append(run_id)
        if account_domain:
            q += " AND account_domain=?"; args.append(account_domain)
        if rep_id:
            q += " AND rep_id=?"; args.append(rep_id)
        with self._conn() as c:
            rows = c.execute(q + " ORDER BY created_at DESC", args).fetchall()
        return self._load(Draft, rows)

    def get_draft(self, draft_id: str) -> Draft | None:
        with self._conn() as c:
            r = c.execute("SELECT json FROM drafts WHERE id=?", (draft_id,)).fetchone()
        if not r:
            return None
        d = Draft.model_validate_json(r["json"])
        return d

    def draft_run_id(self, draft_id: str) -> str | None:
        """The run a draft was stored under (the drafts table column; Draft.run_id in the JSON is often unset)."""
        with self._conn() as c:
            r = c.execute("SELECT run_id FROM drafts WHERE id=?", (draft_id,)).fetchone()
        return r["run_id"] if r else None

    def put_feedback(self, fb: Feedback) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO feedback VALUES (?,?,?,?,?,?)", (fb.id, fb.draft_id, fb.rep_id, fb.kind, fb.at, self._j(fb)))

    def feedback(self, rep_id: str | None = None, draft_id: str | None = None) -> list[Feedback]:
        q, args = "SELECT json FROM feedback WHERE 1=1", []
        if rep_id:
            q += " AND rep_id=?"; args.append(rep_id)
        if draft_id:
            q += " AND draft_id=?"; args.append(draft_id)
        with self._conn() as c:
            rows = c.execute(q + " ORDER BY at DESC", args).fetchall()
        return self._load(Feedback, rows)

    # ---- outcomes and preference pairs (the learning loop) ----
    def put_outcome(self, o: Outcome) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO outcomes VALUES (?,?,?,?,?,?,?,?,?)",
                      (o.id, o.draft_id, o.rep_id, o.kind, o.at, o.source, o.channel, o.external_id, json.dumps(o.raw_json, default=str)))

    def outcomes(self, rep_id: str | None = None, draft_id: str | None = None, kind: str | None = None) -> list[Outcome]:
        q, args = "SELECT * FROM outcomes WHERE 1=1", []
        if rep_id:
            q += " AND rep_id=?"; args.append(rep_id)
        if draft_id:
            q += " AND draft_id=?"; args.append(draft_id)
        if kind:
            q += " AND kind=?"; args.append(kind)
        with self._conn() as c:
            rows = c.execute(q + " ORDER BY at DESC", args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["raw_json"] = json.loads(d.get("raw_json") or "{}")
            except json.JSONDecodeError:
                d["raw_json"] = {}
            out.append(Outcome.model_validate(d))
        return out

    def put_pref_pair(self, p: PrefPair) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO pref_pairs VALUES (?,?,?,?,?,?,?,?)",
                      (p.id, p.rep_id, p.draft_id, p.source, json.dumps(p.prompt_json, default=str), p.preferred, p.non_preferred, p.created_at))

    def pref_pairs(self, rep_id: str | None = None, source: str | None = None) -> list[PrefPair]:
        q, args = "SELECT * FROM pref_pairs WHERE 1=1", []
        if rep_id:
            q += " AND rep_id=?"; args.append(rep_id)
        if source:
            q += " AND source=?"; args.append(source)
        with self._conn() as c:
            rows = c.execute(q + " ORDER BY created_at DESC", args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["prompt_json"] = json.loads(d.get("prompt_json") or "{}")
            except json.JSONDecodeError:
                d["prompt_json"] = {}
            out.append(PrefPair.model_validate(d))
        return out

    # ---- conversations ----
    def put_interaction(self, it: Interaction, utterances: list[Utterance]) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO interactions VALUES (?,?,?,?,?)", (it.id, it.account_domain, it.kind, it.at, self._j(it)))
            c.execute("DELETE FROM utterances WHERE interaction_id=?", (it.id,))
            c.executemany("INSERT INTO utterances VALUES (?,?,?,?,?,?)",
                          [(u.id, u.interaction_id, u.speaker_side, u.t_seconds, u.text, self._j(u)) for u in utterances])

    def interactions(self, account_domain: str) -> list[Interaction]:
        with self._conn() as c:
            rows = c.execute("SELECT json FROM interactions WHERE account_domain=? ORDER BY at DESC", (account_domain,)).fetchall()
        return self._load(Interaction, rows)

    def utterances(self, interaction_id: str) -> list[Utterance]:
        with self._conn() as c:
            rows = c.execute("SELECT json FROM utterances WHERE interaction_id=? ORDER BY t_seconds", (interaction_id,)).fetchall()
        return self._load(Utterance, rows)


_store: Store | None = None


def get_store() -> Store:
    global _store
    if _store is None:
        _store = Store()
    return _store
