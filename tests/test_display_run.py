"""The account page opens on the newest run unless it stalled; then on the newest finished one."""

from datetime import datetime, timedelta, timezone

from ara.facts.store import Store
from ara.schemas import RunSummary


def _iso(minutes_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()


def _run(rid: str, started: int, finished: int | None) -> RunSummary:
    return RunSummary(run_id=rid, account_domain="acme.com", mode="full", started_at=_iso(started),
                      finished_at=_iso(finished) if finished is not None else None, stage="done" if finished is not None else "org")


def test_no_runs(tmp_path):
    assert Store(tmp_path / "t.sqlite").display_run_id("acme.com") is None


def test_newest_finished_wins(tmp_path):
    s = Store(tmp_path / "t.sqlite")
    s.put_run(_run("old", 120, 100))
    s.put_run(_run("new", 60, 40))
    assert s.display_run_id("acme.com") == "new"


def test_fresh_run_in_progress_is_shown(tmp_path):
    s = Store(tmp_path / "t.sqlite")
    s.put_run(_run("done", 120, 100))
    s.put_run(_run("live", 5, None))
    assert s.display_run_id("acme.com") == "live"


def test_stalled_run_falls_back_to_last_finished(tmp_path):
    s = Store(tmp_path / "t.sqlite")
    s.put_run(_run("done", 180, 160))
    s.put_run(_run("stalled", 90, None))
    assert s.display_run_id("acme.com") == "done"


def test_only_unfinished_runs(tmp_path):
    s = Store(tmp_path / "t.sqlite")
    s.put_run(_run("a", 300, None))
    s.put_run(_run("b", 200, None))
    assert s.display_run_id("acme.com") == "b"
