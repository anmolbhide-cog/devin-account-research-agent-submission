"""The outreach loop: plan -> checked drafts -> HeyReach (dry run by default) -> replies -> report -> what to change.

Modules: store (status docs under context/outreach/), loop (run_outreach), replies (classification, outcomes),
sync (poll HeyReach conversations), report (per-loop and per-rep numbers plus one grounded paragraph), routes (API),
cli (`ara outreach ...`). The HeyReach client and its guard live in ara.adapters.heyreach.
"""
from __future__ import annotations

from ara.outreach.loop import run_outreach
from ara.outreach.replies import classify_reply, record_reply
from ara.outreach.report import build_report
from ara.outreach.store import list_docs, load_doc, save_doc

__all__ = ["build_report", "classify_reply", "list_docs", "load_doc", "record_reply", "run_outreach", "save_doc"]
