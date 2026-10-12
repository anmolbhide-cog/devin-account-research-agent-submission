"""Per-rep LoRA fine-tuning on Together.ai: datasets, thresholds, holdout, submit, poll, registry.

Base model Qwen/Qwen3.5-9B (LoRA). Two stages: SFT on (neutral -> the rep's real text), then DPO on preference
pairs from the SFT checkpoint (`from_checkpoint`).

Datasets (build_datasets)
- SFT rows: the rep's sent / edited / approved drafts (body_pre_voice as the neutral input, the accepted body as the
  target) plus fixtures/reps/<rep>/sent_emails.json (neutralised by Haiku, about $0.001 each, or a deterministic flat
  fallback when offline). Row: {"messages": [system, user "Rewrite this neutral draft in my voice:\\n<neutral>", assistant <original>]}.
- DPO rows: the pref_pairs table (ara.feedback.pairs: edits with distance > 0.15, coach pairs, outcome pairs from
  sibling drafts) in Together's preference format {"input": {"messages": [...]}, "preferred_output": [...],
  "non_preferred_output": [...]}.
- 20% of each (min 8 rows) is held out, by stable hash of the row, into *_holdout.jsonl for evals/voice/judge.py.
Thresholds: SFT >= 40 training bodies, DPO >= 30 pairs. Retrain when >= 25 new rows since the last adapter, at most
weekly. plan_training() reports all of that; train() submits only when dry_run is False and the thresholds are met.

Together facts (docs, Oct 2026): serverless LoRA inference is discontinued, so an adapter is served from a
LoRA-enabled dedicated endpoint (Qwen: at most 5 adapters per endpoint; `min_replicas` must be >= 1, so idle cost is
controlled with `inactive_timeout` / a STOPPED state, not scale-to-zero); billing is per GPU-minute (H100 $5.49/h).
Training: Qwen3.5-9B LoRA SFT $0.34 per 1M tokens, DPO $0.84 per 1M tokens, $4.00 minimum per job. Job statuses:
pending, queued, running, compressing, uploading, cancel_requested, cancelled, error, completed.
Without TOGETHER_API_KEY (or offline) every network call is a dry run that still writes the JSONL and the plan.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field

from ara.config import settings
from ara.drafting.voice import checker
from ara.llm import get_llm, wrap_data

log = logging.getLogger(__name__)

__all__ = ["TOGETHER_FILES_URL", "TOGETHER_FINETUNES_URL", "BASE_MODEL", "SFT_MIN", "DPO_MIN", "NEW_ROWS_MIN", "RETRAIN_DAYS",
           "HOLDOUT_FRAC", "HOLDOUT_MIN", "build_datasets", "job_status", "plan_training", "prepare_dpo_pairs", "prepare_pairs",
           "submit_job", "train", "status", "sft_rows", "dpo_rows", "split_holdout", "SYSTEM_PROMPT", "user_turn"]

TOGETHER_FILES_URL = "https://api.together.xyz/v1/files/upload"
TOGETHER_FINETUNES_URL = "https://api.together.xyz/v1/fine-tunes"
BASE_MODEL = "Qwen/Qwen3.5-9B"
SYSTEM_PROMPT = "You rewrite neutral sales drafts in this rep's voice. Keep every fact, number, name and link; change only the voice."
SFT_MIN = 40
DPO_MIN = 30
NEW_ROWS_MIN = 25
RETRAIN_DAYS = 7
HOLDOUT_FRAC = 0.2
HOLDOUT_MIN = 8
LORA_R = 16
LORA_ALPHA = 32
PRICE_SFT_PER_M = 0.34
PRICE_DPO_PER_M = 0.84
MIN_CHARGE = 4.0


class _Neutral(BaseModel):
    neutral: str = Field(description="the same email with the same facts, names, numbers and ask, in a flat neutral tone, "
                                     "no greeting style, no sign-off, no contractions, no personality")


def _out_dir(rep_id: str) -> Path:
    d = settings.context_dir / "reps" / rep_id / "finetune"
    d.mkdir(parents=True, exist_ok=True)
    return d


def user_turn(neutral: str) -> str:
    return "Rewrite this neutral draft in my voice:\n" + neutral


def _neutralize(email: str) -> str:
    """Haiku flattening; deterministic fallback (strip greeting/sign-off, expand contractions) when offline."""
    if settings.offline or not settings.anthropic_api_key:
        return _flat(email)
    try:
        res = get_llm().structured(_Neutral, user=wrap_data("email", email) + "\n\nProduce the neutral version.",
                                   system="You neutralize the tone of an email without changing its content.",
                                   model=settings.model_fast, effort="low", max_tokens=800)
        return res.neutral.strip() if res and res.neutral.strip() else _flat(email)
    except Exception as e:  # noqa: BLE001
        log.warning("neutralize failed, using flat fallback: %s", e)
        return _flat(email)


def _flat(email: str) -> str:
    body, _ = checker.split_signature(checker.strip_quoted(email))
    lines = body.split("\n")
    if lines and checker.greeting_of(body):
        lines = lines[1:]
    text = "\n".join(lines).strip()
    for a, b in (("don't", "do not"), ("can't", "cannot"), ("won't", "will not"), ("I'm", "I am"), ("I've", "I have"),
                 ("I'd", "I would"), ("I'll", "I will"), ("it's", "it is"), ("that's", "that is"), ("we're", "we are"),
                 ("you're", "you are"), ("there's", "there is"), ("isn't", "is not"), ("didn't", "did not")):
        text = text.replace(a, b).replace(a.capitalize(), b.capitalize())
    return text


def _sft_row(neutral: str, original: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {"messages": [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_turn(neutral)},
        {"role": "assistant", "content": original},
    ]}
    if meta:
        row["_meta"] = meta  # stripped before upload (Together rejects unknown keys); kept locally for evals
    return row


def _strip_meta(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in r.items() if k != "_meta"} for r in rows]


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else ""))
    return path


# ---------- rows ----------

def sft_rows(rep_id: str, store: Any = None, emails: list[str] | None = None, neutralize: bool = True) -> list[dict[str, Any]]:
    """Neutral -> accepted text. Drafts the rep sent / approved / edited (their body_pre_voice is the neutral input, the
    rep-edited text wins over the voiced body) plus the rep's sent_emails corpus."""
    from ara.drafting.voice.style_card import load_corpus
    from ara.facts.store import get_store
    from ara.feedback.retrieval import accepted_examples
    store = store if store is not None else get_store()
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for d in accepted_examples(rep_id, None, k=10_000, store=store):
        neutral = (d.body_pre_voice or "").strip()
        target = (d.body or "").strip()
        if not neutral or not target or neutral == target:
            continue
        key = hashlib.sha1(target.encode()).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        rows.append(_sft_row(neutral, target, {"source": "draft", "draft_id": d.id, "format": d.format,
                                               "edited": bool((d.checks or {}).get("edited_by_rep"))}))
    corpus = emails if emails is not None else load_corpus(rep_id)
    for e in corpus:
        e = checker.strip_quoted(e).strip()
        if not e:
            continue
        key = hashlib.sha1(e.encode()).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        rows.append(_sft_row(_neutralize(e) if neutralize else _flat(e), e, {"source": "sent_emails", "format": "email"}))
    return rows


def dpo_rows(rep_id: str, store: Any = None) -> list[dict[str, Any]]:
    """Together preference rows from the pref_pairs table (edits > 0.15, coach pairs, sibling outcome pairs)."""
    from ara.facts.store import get_store
    from ara.feedback.pairs import sync_pairs
    store = store if store is not None else get_store()
    sync_pairs(rep_id, store)
    rows: list[dict[str, Any]] = []
    for p in store.pref_pairs(rep_id=rep_id):
        neutral = str(p.prompt_json.get("neutral") or p.non_preferred)
        rows.append({
            "input": {"messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user_turn(neutral)}]},
            "preferred_output": [{"role": "assistant", "content": p.preferred}],
            "non_preferred_output": [{"role": "assistant", "content": p.non_preferred}],
            "_meta": {"source": p.source, "pair_id": p.id, "draft_id": p.draft_id, "format": p.prompt_json.get("format")},
        })
    return rows


def split_holdout(rows: list[dict[str, Any]], frac: float = HOLDOUT_FRAC, min_rows: int = HOLDOUT_MIN) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(train, holdout) by a stable hash of the target text, so the same row always lands on the same side across
    retrains and the eval never sees training data. Holdout = max(frac * n, min_rows) when n allows it."""
    if not rows:
        return [], []
    want = min(len(rows) - 1, max(int(round(frac * len(rows))), min_rows)) if len(rows) > min_rows else max(0, len(rows) // 5)
    keyed = []
    for r in rows:
        target = r["messages"][-1]["content"] if "messages" in r else r["preferred_output"][0]["content"]
        keyed.append((hashlib.sha1(target.encode()).hexdigest(), r))
    keyed.sort(key=lambda t: t[0])
    hold = {k for k, _ in keyed[:want]}
    train = [r for k, r in keyed if k not in hold]
    holdout = [r for k, r in keyed if k in hold]
    return train, holdout


def build_datasets(rep_id: str, store: Any = None, emails: list[str] | None = None, neutralize: bool = True,
                   write: bool = True) -> dict[str, Any]:
    """Write train/holdout JSONL for SFT and DPO under context/reps/<rep>/finetune and return counts and paths.
    write=False only counts (the model card reads it on every page load and must not touch disk)."""
    sft = sft_rows(rep_id, store, emails, neutralize=neutralize)
    sft_train, sft_hold = split_holdout(sft)
    dpo = dpo_rows(rep_id, store)
    dpo_train, dpo_hold = split_holdout(dpo)
    out = settings.context_dir / "reps" / rep_id / "finetune"
    names = {"sft_train": "train.jsonl", "sft_holdout": "train_holdout.jsonl", "dpo_train": "dpo.jsonl", "dpo_holdout": "dpo_holdout.jsonl"}
    if write:
        out = _out_dir(rep_id)
        _write_jsonl(out / names["sft_train"], _strip_meta(sft_train))
        _write_jsonl(out / names["sft_holdout"], sft_hold)
        _write_jsonl(out / names["dpo_train"], _strip_meta(dpo_train))
        _write_jsonl(out / names["dpo_holdout"], dpo_hold)
    paths = {k: out / v for k, v in names.items()}
    tokens_sft = sum(len(json.dumps(r)) // 4 for r in sft_train)
    tokens_dpo = sum(len(json.dumps(r)) // 4 for r in dpo_train)
    info = {
        "rep_id": rep_id, "paths": {k: str(v) for k, v in paths.items()},
        "counts": {"sft_total": len(sft), "sft_train": len(sft_train), "sft_holdout": len(sft_hold),
                   "dpo_total": len(dpo), "dpo_train": len(dpo_train), "dpo_holdout": len(dpo_hold)},
        "sources": {"sft": _count(sft, "source"), "dpo": _count(dpo, "source")},
        "est_cost_usd": {"sft": round(max(MIN_CHARGE, 3 * tokens_sft * PRICE_SFT_PER_M / 1e6), 2) if sft_train else 0.0,
                         "dpo": round(max(MIN_CHARGE, 3 * tokens_dpo * PRICE_DPO_PER_M / 1e6), 2) if dpo_train else 0.0},
    }
    log.info("datasets %s: sft %d (+%d held out), dpo %d (+%d held out)", rep_id, len(sft_train), len(sft_hold), len(dpo_train), len(dpo_hold))
    return info


def _count(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        v = str((r.get("_meta") or {}).get(key) or "?")
        out[v] = out.get(v, 0) + 1
    return out


# ---------- thresholds and plan ----------

def plan_training(rep_id: str, store: Any = None, datasets: dict[str, Any] | None = None, now: datetime | None = None,
                  write: bool = False) -> dict[str, Any]:
    """Are we allowed to train, and what would we do? Thresholds, new rows since the last adapter, the weekly cap.
    Counts only unless write=True (train() passes the datasets it already wrote)."""
    from ara.drafting.voice import registry
    now = now or datetime.now(timezone.utc)
    ds = datasets or build_datasets(rep_id, store, neutralize=False, write=write)
    c = ds["counts"]
    last = registry.latest(rep_id)
    active = registry.active(rep_id)
    total = c["sft_total"] + c["dpo_total"]
    new_rows = total - (last.rows_total_at_train if last else 0)
    days_since = None
    if last:
        try:
            days_since = (now - datetime.fromisoformat(last.trained_at.replace("Z", "+00:00"))).days
        except ValueError:
            days_since = None
    reasons: list[str] = []
    if c["sft_train"] < SFT_MIN:
        reasons.append(f"SFT needs {SFT_MIN} training bodies, have {c['sft_train']}")
    if last and new_rows < NEW_ROWS_MIN:
        reasons.append(f"only {new_rows} new rows since v{last.version}; need {NEW_ROWS_MIN}")
    if days_since is not None and days_since < RETRAIN_DAYS:
        reasons.append(f"last adapter trained {days_since} day(s) ago; retrain at most weekly")
    stage = "sft"
    if c["dpo_train"] >= DPO_MIN and last and last.output_name and last.stage == "sft":
        stage = "dpo"
    return {
        "rep_id": rep_id, "ok": not reasons, "reasons": reasons, "stage": stage,
        "thresholds": {"sft_min": SFT_MIN, "dpo_min": DPO_MIN, "new_rows_min": NEW_ROWS_MIN, "retrain_days": RETRAIN_DAYS},
        "counts": c, "new_rows": new_rows, "days_since_last": days_since,
        "dpo_ready": c["dpo_train"] >= DPO_MIN,
        "active": active.model_dump() if active else None, "latest": last.model_dump() if last else None,
        "base": BASE_MODEL, "paths": ds["paths"], "est_cost_usd": ds["est_cost_usd"], "sources": ds["sources"],
        "hosting": {"serverless_lora": "discontinued", "endpoint": "LoRA-enabled dedicated endpoint, per GPU-minute",
                    "max_adapters_per_qwen_endpoint": 5, "min_replicas": 1, "idle": "inactive_timeout / STOPPED state"},
    }


# ---------- legacy entry points (kept) ----------

def prepare_pairs(rep_id: str, emails: list[str]) -> Path:
    """Write context/reps/<rep_id>/finetune/train.jsonl (neutral -> original pairs) from a list of emails."""
    path = _out_dir(rep_id) / "train.jsonl"
    rows = []
    for e in emails:
        e = checker.strip_quoted(e).strip()
        if not e:
            continue
        rows.append(_sft_row(_neutralize(e), e))
    _write_jsonl(path, rows)
    log.info("fine-tune pairs for %s: %d rows -> %s", rep_id, len(rows), path)
    return path


def prepare_dpo_pairs(rep_id: str) -> Path:
    """Write context/reps/<rep_id>/finetune/dpo.jsonl from the pref_pairs table (all sources)."""
    path = _out_dir(rep_id) / "dpo.jsonl"
    rows = _strip_meta(dpo_rows(rep_id))
    _write_jsonl(path, rows)
    log.info("dpo pairs for %s: %d rows -> %s", rep_id, len(rows), path)
    return path


# ---------- Together ----------

def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.together_api_key}"}


def _upload(h: httpx.Client, path: Path) -> str:
    with path.open("rb") as fh:
        r = h.post(TOGETHER_FILES_URL, headers=_headers(), data={"purpose": "fine-tune", "file_name": path.name},
                   files={"file": (path.name, fh, "application/jsonl")})
    log.info("POST %s -> %s", TOGETHER_FILES_URL, r.status_code)
    if r.status_code >= 400:
        raise RuntimeError(f"together file upload {r.status_code}: {r.text[:300]}")
    return r.json()["id"]


def submit_job(jsonl_path: Path | str, base_model: str = BASE_MODEL, rep_id: str | None = None, n_epochs: int = 3,
               method: str = "sft", from_checkpoint: str | None = None, validation_path: Path | str | None = None,
               lora_r: int = LORA_R, lora_alpha: int = LORA_ALPHA, dpo_beta: float = 0.1) -> str | dict[str, Any]:
    """Upload the JSONL (and validation file) and create a LoRA job (SFT, or DPO from an SFT checkpoint).
    Returns the job id, or {"dry_run": true, ...} without a key / offline."""
    jsonl_path = Path(jsonl_path)
    rep_id = rep_id or jsonl_path.parent.parent.name
    body: dict[str, Any] = {"model": base_model, "n_epochs": n_epochs, "suffix": f"{rep_id}-{method}",
                            "lora": True, "lora_r": lora_r, "lora_alpha": lora_alpha, "lora_trainable_modules": "all-linear",
                            "training_method": {"method": "dpo", "dpo_beta": dpo_beta} if method == "dpo" else {"method": "sft", "train_on_inputs": "auto"}}
    if from_checkpoint:
        body["from_checkpoint"] = from_checkpoint
    rows = sum(1 for ln in jsonl_path.open() if ln.strip())
    if not settings.together_api_key or settings.offline:
        log.info("no TOGETHER_API_KEY (or offline): dry run for %s", jsonl_path)
        return {"dry_run": True, "training_file": str(jsonl_path), "validation_file": str(validation_path) if validation_path else None,
                "rows": rows, **body}
    with httpx.Client(timeout=120) as h:
        body["training_file"] = _upload(h, jsonl_path)
        if validation_path and Path(validation_path).exists() and sum(1 for ln in Path(validation_path).open() if ln.strip()):
            body["validation_file"] = _upload(h, Path(validation_path))
            body["n_evals"] = 3
        r2 = h.post(TOGETHER_FINETUNES_URL, headers=_headers(), json=body)
        log.info("POST %s -> %s", TOGETHER_FINETUNES_URL, r2.status_code)
        if r2.status_code >= 400:
            raise RuntimeError(f"together fine-tune create {r2.status_code}: {r2.text[:300]}")
        job = r2.json()
    (jsonl_path.parent / f"job_{method}.json").write_text(json.dumps(job, indent=1))
    return job["id"]


def job_status(job_id: str) -> dict[str, Any]:
    """GET the job; returns {status, output_name, ...} or {"dry_run": true} without a key."""
    if not settings.together_api_key or settings.offline:
        return {"dry_run": True, "id": job_id, "status": "unknown"}
    with httpx.Client(timeout=60) as h:
        r = h.get(f"{TOGETHER_FINETUNES_URL}/{job_id}", headers=_headers())
    log.info("GET %s/%s -> %s", TOGETHER_FINETUNES_URL, job_id, r.status_code)
    if r.status_code >= 400:
        raise RuntimeError(f"together job status {r.status_code}: {r.text[:300]}")
    d = r.json()
    return {"id": d.get("id", job_id), "status": d.get("status"), "output_name": d.get("output_name") or d.get("model_output_name"),
            "model": d.get("model"), "created_at": d.get("created_at"), "updated_at": d.get("updated_at"), "raw": d}


# ---------- orchestration ----------

def train(rep_id: str, store: Any = None, dry_run: bool = True, force: bool = False, stage: str | None = None) -> dict[str, Any]:
    """Build the datasets and the plan; submit one job (SFT, or DPO from the latest SFT checkpoint) only when
    dry_run is False and the thresholds pass (or force). Registers the job as a candidate adapter."""
    from ara.drafting.voice import registry
    ds = build_datasets(rep_id, store, neutralize=not dry_run)
    plan = plan_training(rep_id, store, datasets=ds)
    stage = stage or plan["stage"]
    if dry_run or (not plan["ok"] and not force):
        plan["submitted"] = False
        plan["dry_run"] = dry_run
        plan["would_submit"] = {"stage": stage, "training_file": ds["paths"]["sft_train" if stage == "sft" else "dpo_train"],
                                "validation_file": ds["paths"]["sft_holdout" if stage == "sft" else "dpo_holdout"],
                                "base": BASE_MODEL, "from_checkpoint": (plan["latest"] or {}).get("output_name") if stage == "dpo" else None}
        return plan
    latest = registry.latest(rep_id)
    ckpt = latest.output_name if (stage == "dpo" and latest) else None
    res = submit_job(ds["paths"]["sft_train" if stage == "sft" else "dpo_train"], rep_id=rep_id, method=stage, from_checkpoint=ckpt,
                     validation_path=ds["paths"]["sft_holdout" if stage == "sft" else "dpo_holdout"])
    job_id = res if isinstance(res, str) else None
    row = registry.add_candidate(rep_id, job_id=job_id, base=BASE_MODEL, stage=stage, from_checkpoint=ckpt,  # type: ignore[arg-type]
                                 rows_sft=ds["counts"]["sft_train"], rows_dpo=ds["counts"]["dpo_train"],
                                 rows_total_at_train=ds["counts"]["sft_total"] + ds["counts"]["dpo_total"],
                                 note="dry run" if job_id is None else "")
    plan.update({"submitted": job_id is not None, "dry_run": job_id is None, "job": res, "adapter": row.model_dump()})
    return plan


def status(rep_id: str, poll: bool = True) -> dict[str, Any]:
    """Registry rows with a live job status for candidates still training; a finished job gets its output_name."""
    from ara.drafting.voice import registry
    rows = registry.load(rep_id)
    out = []
    for r in rows:
        d = r.model_dump()
        if poll and r.job_id and r.status == "candidate" and not r.output_name:
            try:
                js = job_status(r.job_id)
                d["job"] = {k: js.get(k) for k in ("status", "output_name", "updated_at", "dry_run")}
                if js.get("status") == "completed" and js.get("output_name"):
                    registry.set_status(rep_id, r.version, "candidate", output_name=js["output_name"])
                    d["output_name"] = js["output_name"]
                elif js.get("status") in ("error", "cancelled"):
                    registry.set_status(rep_id, r.version, "failed", note=f"job {js.get('status')}")
                    d["status"] = "failed"
            except Exception as e:  # noqa: BLE001
                d["job"] = {"error": str(e)}
        out.append(d)
    act = registry.active(rep_id)
    return {"rep_id": rep_id, "active": act.model_dump() if act else None, "adapters": out}
