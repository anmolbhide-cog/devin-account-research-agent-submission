"""Break-in plan: per account and rep, who to reach, through whom, what was already tried, and what to say.

  plan    build_breakin_plan / get_plan (cached) / render_plan_text
  routes  FastAPI router: GET /accounts/{domain}/plan, POST /accounts/{domain}/plan/regenerate
  cli     `ara plan <domain> --rep <id>`
"""
from __future__ import annotations

__all__ = ["plan", "routes", "cli"]
