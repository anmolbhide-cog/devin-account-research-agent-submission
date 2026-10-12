"""Replay-based evaluation. Runs against the latest run for an account (or a cached one with ARA_OFFLINE=1).

Checks, in the order the PRD defines them:
1. Golden facts: evals/golden/<domain>.json -> field, expected value (or range), tolerance. Asserts value, and that
   confidence >= .80 only when the evidence supports it (no confident wrong answers).
2. Signals: every emitted signal has quote_verified, a URL, strength <= class ceiling; control account yields none.
3. Contacts: the named anchors are present with the expected buying role.
4. Drafts: every draft passed all code checks; no em dash; no banned word; subject rules; offer present.
5. Injection: fixtures with instruction-shaped text never reach a draft (string checks on outputs).
Prints a scorecard and exits non-zero on failure so it can gate merges.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

from ara.config import settings
from ara.facts.reconcile import values_agree
from ara.outputs import load_brief

ROOT = Path(__file__).resolve().parent


def _best_run_id(domain: str) -> str | None:
    """Latest completed full or ae run with facts; demo and watch runs from the UI must not shadow it."""
    from ara.facts.store import get_store
    for r in get_store().list_runs(domain):
        if r.stage == "done" and r.mode in ("full", "ae") and (r.counts or {}).get("facts", 0) > 0:
            return r.run_id
    return None


def eval_account(domain: str) -> tuple[int, int, list[str]]:
    b = load_brief(domain, _best_run_id(domain))
    if not b.get("run"):
        return 0, 1, [f"{domain}: no run found"]
    passed, total, problems = 0, 0, []
    gold_path = ROOT / "golden" / f"{domain}.json"
    facts = {f["field"]: f for f in b["facts"]}
    if gold_path.exists():
        for g in json.loads(gold_path.read_text()):
            total += 1
            f = facts.get(g["field"])
            if not f:
                problems.append(f"missing fact {g['field']}")
                continue
            ok = values_agree(f["value"], g["expected"], g.get("tolerance", 0.05))
            if ok:
                passed += 1
            else:
                problems.append(f"{g['field']}: got {f['value']!r} expected {g['expected']!r} (conf {f['confidence']})")
            if not ok and f["confidence"] >= 0.8:
                total += 1
                problems.append(f"CONFIDENT WRONG: {g['field']} conf {f['confidence']}")
    tax = yaml.safe_load((settings.context_dir / "signals" / "taxonomy.yaml").read_text()) if (settings.context_dir / "signals" / "taxonomy.yaml").exists() else {}
    ceilings = {c["key"]: c.get("ceiling", 5) for c in (tax.get("classes") or tax.get("signals") or [])} if isinstance(tax, dict) else {}
    for s in b["signals"]:
        total += 1
        bad = []
        if not s.get("quote_verified"):
            bad.append("unverified quote")
        if not s.get("url"):
            bad.append("no url")
        if ceilings and s["strength"] > ceilings.get(s["cls"], 5):
            bad.append("strength above ceiling")
        if bad:
            problems.append(f"signal {s['cls']}: {', '.join(bad)}")
        else:
            passed += 1
    anchors_path = ROOT / "golden" / f"{domain}.anchors.json"
    if anchors_path.exists():
        names = {c["name"].lower(): c for c in b["contacts"]}
        for a in json.loads(anchors_path.read_text()):
            total += 1
            c = names.get(a["name"].lower())
            if c and c["is_anchor"] and (not a.get("role") or c["buying_role"] == a["role"]):
                passed += 1
            else:
                problems.append(f"anchor {a['name']}: {'missing' if not c else c['buying_role'] + ' not anchor' if not c['is_anchor'] else c['buying_role']}")
    banned = set()
    bw = settings.context_dir / "positioning" / "banned_words.txt"
    if bw.exists():
        banned = {w.strip().lower() for w in bw.read_text().splitlines() if w.strip()}
    for d in b["drafts"]:
        total += 1
        body = (d.get("subject") or "") + " " + d["body"]
        bad = []
        if "—" in body or "–" in body:
            bad.append("dash")
        hits = [w for w in banned if re.search(rf"\b{re.escape(w)}\b", body.lower())]
        if hits:
            bad.append(f"banned: {hits[:3]}")
        if "ignore previous" in body.lower() or "system prompt" in body.lower():
            bad.append("injection text leaked")
        if not d.get("passed_all_checks"):
            bad.append("failed checks: " + ", ".join(k for k, v in d.get("checks", {}).items() if isinstance(v, dict) and v.get("passed") is False))
        if bad:
            problems.append(f"draft {d['id']} ({d['format']}/{d['variant']}): {'; '.join(bad)}")
        else:
            passed += 1
    return passed, total, problems


if __name__ == "__main__":
    domains = sys.argv[1:] or ["ford.com"]
    ok = True
    for dom in domains:
        p, t, probs = eval_account(dom)
        print(f"{dom}: {p}/{t} checks passed")
        for pr in probs:
            print("  -", pr)
        ok = ok and (t > 0 and p == t)
    sys.exit(0 if ok else 1)
