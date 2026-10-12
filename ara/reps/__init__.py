"""Rep accounts and rep backgrounds.

  accounts    multi-rep login registry (context/reps/registry.json; scrypt hashes shared with the Next.js login route)
  background  LinkedIn-driven rep background (Crustdata person_enrich + live posts + one Claude summary)
  overlap     warm paths from the rep's own past employers and schools (shared_background)
  routes      FastAPI router mounted by ara/api.py
"""
from __future__ import annotations

__all__ = ["accounts", "background", "overlap", "routes"]
