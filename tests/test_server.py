from fastapi.testclient import TestClient

from fc_server.app import app


def _cfg(tmp_path):
    (tmp_path / "config").mkdir(exist_ok=True)
    cfg = tmp_path / "config" / "server.ko.yaml"
    cfg.write_text("chat_llm:\n  provider: gemini\n  timeout_seconds: 1\n", encoding="utf-8")
    return cfg


def test_health_without_key(monkeypatch, tmp_path):
    monkeypatch.setenv("FC_CONFIG", str(_cfg(tmp_path)))
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json() == {"server": "ok", "llm": "unavailable"}


def test_dev_echo_blocked_through_tunnel(monkeypatch, tmp_path):
    monkeypatch.setenv("FC_CONFIG", str(_cfg(tmp_path)))
    with TestClient(app) as client:
        r = client.post("/api/dev/echo", json={}, headers={"cf-connecting-ip": "1.2.3.4"})
        assert r.status_code == 404
