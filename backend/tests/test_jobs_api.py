"""Regression: job-starting routes are sync `def` endpoints that FastAPI runs in a
worker thread, where there is no running event loop (v1.0.0 bug: 'no running event loop')."""
import time

from fastapi.testclient import TestClient

from app.main import create_app


def _client(db_engine, monkeypatch):
    import app.main as m

    monkeypatch.setattr(m, "init_engine", lambda url: db_engine)
    monkeypatch.setattr(m, "migrate", lambda: None)
    return TestClient(create_app())


def _wait(c, jid, statuses=("done", "failed", "cancelled"), timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] in statuses:
            return j
        time.sleep(0.05)
    raise AssertionError(f"job {jid} stuck: {j}")


def test_sync_now_runs_job_from_threadpool_route(db_engine, fake_nd, monkeypatch):
    for i in range(3):
        fake_nd.songs[str(i)] = {"id": str(i), "title": f"t{i}", "artist": "a", "album": "b", "duration": 100, "year": 2001}
    with _client(db_engine, monkeypatch) as c:
        assert c.post("/api/auth/login", json={"username": "alice", "password": "pw"}).status_code == 200
        r = c.post("/api/library/sync")
        assert r.status_code == 200, r.text
        j = _wait(c, r.json()["job_id"])
        assert j["status"] == "done", j
        assert j["result"]["songs"] == 3
        assert c.get("/api/library/status").json()["counts"]["total"] == 3


def test_learn_pause_resume_cancel_from_routes(db_engine, fake_nd, monkeypatch):
    import asyncio

    from app.services import enrich

    gate = {"go": False}

    async def slow_stage1(self, sid):
        while not gate["go"]:
            await asyncio.sleep(0.02)

    monkeypatch.setattr(enrich.Learner, "stage1", slow_stage1)
    for i in range(3):
        fake_nd.songs[str(i)] = {"id": str(i), "title": f"t{i}", "artist": "a", "duration": 100}
    with _client(db_engine, monkeypatch) as c:
        c.post("/api/auth/login", json={"username": "alice", "password": "pw"})
        _wait(c, c.post("/api/library/sync").json()["job_id"])
        r = c.post("/api/library/learn")
        assert r.status_code == 200, r.text
        jid = r.json()["job_id"]
        _wait(c, jid, statuses=("running",))
        assert c.post(f"/api/jobs/{jid}/pause").status_code == 200
        assert c.get(f"/api/jobs/{jid}").json()["status"] == "paused"
        assert c.post(f"/api/jobs/{jid}/resume").status_code == 200
        assert c.post(f"/api/jobs/{jid}/cancel").status_code == 200
        gate["go"] = True
        assert _wait(c, jid)["status"] == "cancelled"


def test_build_and_edit_routes_start_jobs(db_engine, fake_nd, monkeypatch):
    from app.services import builder

    from .conftest import ScriptedLLM

    monkeypatch.setattr(builder, "BACKEND_FACTORY", lambda st: ScriptedLLM(["no tools"] * 5))
    fake_nd.playlists["P"] = {"name": "Mine", "owner": "alice", "entries": [], "comment": ""}
    with _client(db_engine, monkeypatch) as c:
        c.post("/api/auth/login", json={"username": "alice", "password": "pw"})
        for path, body in (("/api/build", {"description": "x", "target_count": 3}),
                           ("/api/extend", {"playlist_id": "P"}),
                           ("/api/edit", {"playlist_id": "P", "instruction": "more"})):
            r = c.post(path, json=body)
            assert r.status_code == 200, (path, r.text)
            # the scripted LLM never submits, so the job must fail *gracefully* (not crash the request)
            assert _wait(c, r.json()["job_id"])["status"] == "failed"
