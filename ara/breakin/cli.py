"""`ara plan <domain> --rep <id>`: print the break-in plan (cached unless --regenerate). Registered by ara/cli.py."""
from __future__ import annotations

import json
import logging
from typing import Any

import typer
from rich.console import Console

__all__ = ["plan_command"]


def plan_command(domain: str = typer.Argument(..., help="account domain, e.g. ford.com"),
                 rep: str = typer.Option(..., "--rep", help="rep id whose network and voice to use"),
                 regenerate: bool = typer.Option(False, "--regenerate", help="recompute (CRM touches, model calls) instead of the cache"),
                 no_llm: bool = typer.Option(False, "--no-llm", help="template copy and no voice rewrite (free, offline-safe)"),
                 as_json: bool = typer.Option(False, "--json", help="print the API JSON instead of text"),
                 verbose: bool = typer.Option(False, "-v")) -> None:
    """How to break into one account: targets, warm routes through your network, prior CRM touches, drafts, steps."""
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    from ara.breakin.plan import build_breakin_plan, get_plan, render_plan_text
    kw: dict[str, Any] = {"use_llm": False, "voice": False} if no_llm else {}
    if no_llm:
        plan = build_breakin_plan(domain.strip().lower(), rep, persist=False, **kw)
    else:
        plan = get_plan(domain, rep, regenerate=regenerate)
    if as_json:
        typer.echo(json.dumps(plan, indent=1, ensure_ascii=False))
    else:
        Console(soft_wrap=True).print(render_plan_text(plan), markup=False, highlight=False)
