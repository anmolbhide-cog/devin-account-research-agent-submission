"""Rep login registry shared with the Next.js console.

Registry file: context/reps/registry.json  ->  {"reps": [{id, name, email, salt, hash, created_at}]}
The web console reads the same entries from the env var COG_REPS (a JSON array); `ara reps env` prints it and
`ara reps vercel-sync` pushes it to the Vercel project without printing it.

Hashing: scrypt(password, salt) with N=16384, r=8, p=1, keylen=32, hex output. The salt is 16 random bytes stored as
hex; Node computes the same digest with crypto.scryptSync(password, Buffer.from(salt, "hex"), 32, {N, r, p}).
Nothing here is inferred; passwords are never stored or printed.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

import typer

from ara.config import settings
from ara.schemas import now_iso

log = logging.getLogger(__name__)

__all__ = [
    "SCRYPT_N", "SCRYPT_R", "SCRYPT_P", "SCRYPT_KEYLEN",
    "REGISTRY_PATH", "VERCEL_SCOPE",
    "scrypt_hex", "add_rep", "list_reps", "public_reps", "verify_password", "registry_env_json", "vercel_sync",
    "reps_app",
]

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_KEYLEN = 32

REGISTRY_PATH: Path = settings.context_dir / "reps" / "registry.json"
VERCEL_SCOPE = "anmol-s-projects23"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")


def scrypt_hex(password: str, salt_hex: str) -> str:
    """scrypt digest as hex; identical parameters to web/app/api/login/route.ts."""
    return hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex), n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
                          dklen=SCRYPT_KEYLEN, maxmem=64 * 1024 * 1024).hex()


def _load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"reps": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"registry {path} is not valid JSON: {e}") from e
    if isinstance(data, list):  # tolerate the bare COG_REPS array shape
        data = {"reps": data}
    data.setdefault("reps", [])
    return data


def _save(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def list_reps(path: Path | None = None) -> list[dict[str, Any]]:
    """Full registry entries (including salt and hash). Use public_reps() for anything that leaves the process."""
    return list(_load(path or REGISTRY_PATH)["reps"])


def public_reps(path: Path | None = None) -> list[dict[str, Any]]:
    """Registry without secrets: id, name, email, created_at."""
    return [{"id": r.get("id"), "name": r.get("name"), "email": r.get("email"), "created_at": r.get("created_at")}
            for r in list_reps(path)]


def add_rep(rep_id: str, name: str, password: str, email: str | None = None, path: Path | None = None) -> dict[str, Any]:
    """Create or replace a rep. Returns the stored entry (with salt and hash, never the password)."""
    rep_id = rep_id.strip().lower()
    if not _ID_RE.match(rep_id):
        raise ValueError("rep id must be 1-40 chars of [a-z0-9_.-], starting with a letter or digit")
    if not password or len(password) < 8:
        raise ValueError("password must be at least 8 characters")
    path = path or REGISTRY_PATH
    data = _load(path)
    salt = secrets.token_hex(16)
    entry = {"id": rep_id, "name": name.strip() or rep_id, "email": (email or "").strip().lower() or None,
             "salt": salt, "hash": scrypt_hex(password, salt), "created_at": now_iso()}
    data["reps"] = [r for r in data["reps"] if r.get("id") != rep_id] + [entry]
    _save(path, data)
    log.info("rep %s registered in %s", rep_id, path)
    return entry


def verify_password(entry: dict[str, Any], password: str) -> bool:
    try:
        return hmac.compare_digest(scrypt_hex(password, entry["salt"]), entry["hash"])
    except (KeyError, ValueError):
        return False


def registry_env_json(path: Path | None = None) -> str:
    """The COG_REPS value: a compact JSON array of {id, name, email, salt, hash}."""
    rows = [{k: r.get(k) for k in ("id", "name", "email", "salt", "hash")} for r in list_reps(path)]
    return json.dumps(rows, separators=(",", ":"))


def vercel_sync(path: Path | None = None, scope: str = VERCEL_SCOPE, env: str = "production",
                web_dir: Path | None = None) -> int:
    """Replace COG_REPS on the Vercel project with the registry. Never prints the JSON."""
    value = registry_env_json(path)
    cwd = str(web_dir or settings.root / "web")
    rm = subprocess.run(["npx", "vercel", "env", "rm", "COG_REPS", env, "--yes", "--scope", scope],
                        cwd=cwd, capture_output=True, text=True)
    if rm.returncode != 0:
        log.info("vercel env rm COG_REPS: %s", (rm.stderr or rm.stdout).strip()[-200:])
    add = subprocess.run(["npx", "vercel", "env", "add", "COG_REPS", env, "--scope", scope],
                         cwd=cwd, input=value, capture_output=True, text=True)
    if add.returncode != 0:
        raise RuntimeError(f"vercel env add COG_REPS failed: {(add.stderr or add.stdout).strip()[-400:]}")
    log.info("COG_REPS synced to Vercel (%s, %s): %d reps", scope, env, len(list_reps(path)))
    return len(list_reps(path))


# ---------------------------------------------------------------------------------------------------------------
# CLI: ara reps add | list | env | vercel-sync
# ---------------------------------------------------------------------------------------------------------------
reps_app = typer.Typer(help="Rep logins for the Cog console (registry: context/reps/registry.json)")


@reps_app.command("add")
def reps_add(rep_id: str, name: str = typer.Option(..., help="display name"),
             email: Optional[str] = typer.Option(None, help="optional login alias"),
             password_stdin: bool = typer.Option(False, "--password-stdin", help="read the password from stdin"),
             password: Optional[str] = typer.Option(None, help="password (prefer --password-stdin)")) -> None:
    if password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    if not password:
        password = typer.prompt("Password", hide_input=True, confirmation_prompt=True)
    entry = add_rep(rep_id, name, password, email=email)
    typer.echo(f"registered {entry['id']} ({entry['name']}) in {REGISTRY_PATH}")


@reps_app.command("list")
def reps_list() -> None:
    rows = public_reps()
    if not rows:
        typer.echo("no reps registered")
        return
    for r in rows:
        typer.echo(f"{r['id']:<16} {r.get('name') or '':<24} {r.get('email') or '':<30} {r.get('created_at') or ''}")


@reps_app.command("env")
def reps_env() -> None:
    """Print the COG_REPS JSON to paste into Vercel (contains salted hashes, not passwords)."""
    typer.echo(registry_env_json())


@reps_app.command("vercel-sync")
def reps_vercel_sync(scope: str = typer.Option(VERCEL_SCOPE), env: str = typer.Option("production")) -> None:
    n = vercel_sync(scope=scope, env=env)
    typer.echo(f"COG_REPS synced to Vercel ({env}, scope {scope}): {n} reps. Redeploy to apply.")
