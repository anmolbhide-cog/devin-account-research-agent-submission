"""API tests: fast, offline, against a temporary SQLite store."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import ara.facts.store as store_mod
from ara.render import render_brief_md
from ara.schemas import Account, Contact, Draft, Evidence, Fact, RunSummary, Signal, now_iso


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "test.sqlite"))
    from ara.api import app
    return TestClient(app)


def _seed(store: store_mod.Store) -> str:
    ev = [Evidence(source="crustdata.company_enrich", tier=2, url="https://example.com", quote="186,000", observed_at="2026-09-01")]
    store.put_account(Account(domain="ford.com", name="Ford Motor Company", ticker="F", is_public=True))
    run = RunSummary(run_id="r1", account_domain="ford.com", mode="full", started_at=now_iso(), stage="done", finished_at=now_iso())
    store.put_run(run)
    store.put_facts("r1", [
        Fact.make("ford.com", "company.headcount.total", 186000, ev, confidence=0.9, unit="employees"),
        Fact.make("ford.com", "company.summary", "Ford is modernizing its software stack.", ev, confidence=0.7),
    ])
    store.put_contacts("r1", [Contact(id="c1", account_domain="ford.com", name="Parshuram Limaye", title="SVP", is_anchor=True,
                                      buying_role="champion", persona_fit=0.9, rank_score=1.0, evidence=ev, confidence=0.8)])
    store.put_signals("r1", [Signal(id="s1", account_domain="ford.com", cls="modernization_program", claim="Cloud transformation",
                                    quote="cloud transformation", url="https://example.com/post", strength=4, confidence=0.85,
                                    evidence=ev, quote_verified=True)])
    store.put_drafts("r1", [Draft(id="d1", account_domain="ford.com", contact_id="c1", rep_id="rep1", format="email",
                                  variant="signal_led", subject="Cloud", body="Hello", checks={"banned_words": {"passed": True, "detail": ""}})])
    return "r1"


def test_health(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert "pipeline" in body


def test_accounts_empty(client: TestClient) -> None:
    # An empty store still lists the committed samples (samples/<domain>/) so a fresh clone has something to open.
    r = client.get("/accounts")
    assert r.status_code == 200
    rows = r.json()
    assert {x["account"]["domain"] for x in rows} >= {"ford.com"}
    assert all(x["latest_run"] is None for x in rows)


def test_accounts_with_run(client: TestClient) -> None:
    _seed(store_mod.get_store())
    r = client.get("/accounts")
    assert r.status_code == 200
    rows = [x for x in r.json() if x["account"]["domain"] == "ford.com"]
    assert len(rows) == 1
    assert rows[0]["latest_run"] is not None
    assert rows[0]["latest_run"]["run_id"] == "r1"
    assert rows[0]["latest_run"]["counts"]["signals"] == 1
    assert rows[0]["latest_run"]["counts"]["contacts"] == 1


def test_brief_and_markdown(client: TestClient) -> None:
    _seed(store_mod.get_store())
    r = client.get("/accounts/ford.com/brief")
    assert r.status_code == 200
    brief = r.json()
    assert brief["account"]["name"] == "Ford Motor Company"
    assert len(brief["facts"]) == 2
    assert brief["signals"][0]["quote_verified"] is True
    assert any(m.startswith("company.revenue") for m in brief["missing"])
    md = client.get("/accounts/ford.com/brief.md")
    assert md.status_code == 200
    assert md.headers["content-type"].startswith("text/markdown")
    assert "# Ford Motor Company (ford.com)" in md.text
    assert "modernization_program" in md.text
    assert "Parshuram Limaye" in md.text
    assert render_brief_md(brief) == md.text


def test_brief_404(client: TestClient) -> None:
    assert client.get("/accounts/nope.com/brief").status_code == 404


def test_run_lifecycle(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import ara.api as api_mod
    # Never start the real pipeline from a test: force the demo fallback and make it instant.
    monkeypatch.setattr(api_mod, "PIPELINE_AVAILABLE", False)
    monkeypatch.setattr(api_mod, "DEMO_STEP_SECONDS", 0)
    r = client.post("/runs", json={"domain": "Example.com", "mode": "watch", "rep_id": "rep1"})
    assert r.status_code == 200
    run_id = r.json()["run_id"]
    r = client.get(f"/runs/{run_id}")
    assert r.status_code == 200
    body = r.json()
    assert body["account_domain"] == "example.com"
    assert body["mode"] == "watch"
    assert "counts" in body
    assert client.get("/runs/missing").status_code == 404
    # demo fallback finishes quickly and leaves an event trail + account row
    import time as _t
    for _ in range(100):
        body = client.get(f"/runs/{run_id}").json()
        if body["stage"] in ("done", "failed"):
            break
        _t.sleep(0.05)
    assert body["stage"] == "done"
    assert any("demo" in n for n in body["notes"])
    events = store_mod.get_store().events(run_id)
    assert len(events) >= 3 and events[0]["stage"] == "queued"
    assert any(row["account"]["domain"] == "example.com" for row in client.get("/accounts").json())


def test_draft_feedback_edit(client: TestClient) -> None:
    _seed(store_mod.get_store())
    r = client.get("/drafts/d1")
    assert r.status_code == 200
    r = client.post("/drafts/d1/feedback", json={"rep_id": "rep1", "kind": "edit", "after": "Hello there", "note": "warmer"})
    assert r.status_code == 200
    body = r.json()
    assert body["draft"]["body"] == "Hello there"
    assert body["draft"]["status"] == "approved"
    assert body["feedback"]["before"] == "Hello"
    store = store_mod.get_store()
    assert store.get_draft("d1").body == "Hello there"
    assert len(store.feedback(draft_id="d1")) == 1
    r = client.post("/drafts/d1/feedback", json={"rep_id": "rep1", "kind": "sent"})
    assert r.json()["draft"]["status"] == "sent"
    assert client.get("/drafts/missing").status_code == 404


def test_regenerate_stubbed(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never call the real drafter (LLM spend) from a test: stub it if present, else expect 501."""
    _seed(store_mod.get_store())
    try:
        import ara.drafting.drafter as drafter
    except Exception:
        drafter = None
    if drafter is not None:
        def fake(draft_id: str, note: str, *a, **kw):
            d = store_mod.get_store().get_draft(draft_id)
            assert d is not None
            d.body = f"{d.body} (regenerated: {note})"
            return d
        monkeypatch.setattr(drafter, "regenerate", fake)
    r = client.post("/drafts/d1/regenerate", json={"note": "shorter", "rep_id": "rep1"})
    if drafter is None:
        assert r.status_code == 501
        return
    assert r.status_code == 200
    assert "regenerated: shorter" in r.json()["draft"]["body"]
    assert store_mod.get_store().get_draft("d1").body.endswith("(regenerated: shorter)")
    kinds = [f.kind for f in store_mod.get_store().feedback(draft_id="d1")]
    assert "regenerate" in kinds


def test_static_pages(client: TestClient) -> None:
    for path in ("/signals/hierarchy", "/reps/rep1", "/positioning"):
        r = client.get(path)
        assert r.status_code == 200, path
    assert "summary_markdown" in client.get("/reps/rep1").json()
    assert "files" in client.get("/positioning").json()


def test_crustdata_budget_guard_blocks_uncached_paid_calls(monkeypatch):
    import httpx
    from ara.adapters import crustdata as cmod
    from dataclasses import replace
    monkeypatch.setattr(cmod, "settings", replace(cmod.settings, credit_budget_per_run=5.0))
    cd = cmod.Crustdata(api_key="k")
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        return httpx.Response(200, json={"ok": 1}, headers={"X-Credits-Used": "0" if "account" in req.url.path else "4"})
    cd._http = httpx.Client(base_url=cmod.BASE, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(cd, "cache", type("C", (), {"hits": 0, "through": staticmethod(lambda ns, body, fetch, ttl: fetch())})())
    cd.start_budget_window()
    cd._post("/screener/person/search", {"a": 1}, "search")       # 4 credits: under budget
    cd._post("/screener/person/search", {"a": 2}, "search")       # 8 credits: allowed (checked before the call)
    with pytest.raises(cmod.CrustdataError, match="credit budget reached"):
        cd._post("/screener/person/search", {"a": 3}, "search")   # over budget: refused before any request
    cd._post("/account/credits", {}, "free")                       # free endpoints are never blocked
    assert len(calls) == 3 and cd.spent_in_window() == 8.0


def test_brief_falls_back_to_the_committed_sample(tmp_path, monkeypatch):
    """A fresh install has no run in the store; the brief must still answer from samples/<domain>/ like the plan does."""
    import ara.facts.store as store_mod
    from fastapi.testclient import TestClient
    import ara.api as a
    monkeypatch.setattr(store_mod, "_store", store_mod.Store(tmp_path / "empty.sqlite"))
    r = TestClient(a.app).get("/accounts/ford.com/brief")
    assert r.status_code == 200
    b = r.json()
    assert len(b["facts"]) > 10 and b["account"]["name"] == "Ford Motor Company"
    assert b["company_card"]["answered"], "the company card should answer from sample facts"


def test_settings_roundtrip_masks_secrets_and_applies(tmp_path, monkeypatch):
    import ara.settings_api as sa
    from fastapi.testclient import TestClient
    import ara.api as a
    monkeypatch.setattr(sa, "SECRETS_PATH", tmp_path / "secrets.env")
    monkeypatch.delenv("HEYREACH_API_KEY", raising=False)
    c = TestClient(a.app)
    before = {k["key"]: k for k in c.get("/settings").json()["keys"]}
    assert before["HEYREACH_API_KEY"]["set"] is False and before["HEYREACH_API_KEY"]["masked"] is None
    r = c.put("/settings", json={"values": {"HEYREACH_API_KEY": "hr_live_abcdef123456", "ARA_SEND_ALLOWLIST": "https://www.linkedin.com/in/me\nhttps://www.linkedin.com/in/you", "ARA_SEND_LIVE": "on"}})
    assert r.status_code == 200 and set(r.json()["changed"]) == {"HEYREACH_API_KEY", "ARA_SEND_ALLOWLIST", "ARA_SEND_LIVE"}
    after = {k["key"]: k for k in r.json()["keys"]}
    assert after["HEYREACH_API_KEY"]["set"] and after["HEYREACH_API_KEY"]["masked"].endswith("3456") and "abcdef" not in after["HEYREACH_API_KEY"]["masked"]
    assert after["HEYREACH_API_KEY"]["source"] == "console"
    import os
    assert os.environ["HEYREACH_API_KEY"] == "hr_live_abcdef123456" and os.environ["ARA_SEND_ALLOWLIST"] == "https://www.linkedin.com/in/me,https://www.linkedin.com/in/you" and os.environ["ARA_SEND_LIVE"] == "1"
    text = (tmp_path / "secrets.env").read_text()
    assert "HEYREACH_API_KEY=hr_live_abcdef123456" in text
    assert c.put("/settings", json={"values": {"NOT_A_KEY": "x"}}).status_code == 400
    assert c.post("/settings/test/nope").status_code == 404
