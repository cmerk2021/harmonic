from fastapi.testclient import TestClient

from app.main import create_app


def test_login_settings_masking(db_engine, fake_nd, monkeypatch):
    import app.main as m

    monkeypatch.setattr(m, "init_engine", lambda url: db_engine)
    monkeypatch.setattr(m, "migrate", lambda: None)
    with TestClient(create_app()) as c:
        assert c.get("/healthz").json()["status"] == "ok"
        assert c.get("/api/library/status").status_code == 401
        assert c.post("/api/auth/login", json={"username": "alice", "password": "bad"}).status_code == 401
        r = c.post("/api/auth/login", json={"username": "alice", "password": "pw"})
        assert r.status_code == 200 and r.json()["is_admin"] is True
        c.put("/api/settings", json={"llm_api_key": "sk-supersecretkey1234", "llm_model": "gpt"})
        s = c.get("/api/settings").json()
        assert "supersecret" not in s["llm_api_key"] and s["llm_api_key"].endswith("1234")
        # echoing the masked value back doesn't overwrite the secret
        c.put("/api/settings", json={"llm_api_key": s["llm_api_key"]})
        from app.db import session_scope
        from app.services import settings as st
        with session_scope() as db:
            assert st.get(db, "llm_api_key") == "sk-supersecretkey1234"
        assert c.get("/api/presets").status_code == 200
    with TestClient(create_app()) as c2:
        assert c2.post("/api/auth/login", json={"username": "bob", "password": "pw2"}).json()["is_admin"] is False
        assert c2.get("/api/settings").status_code == 403
