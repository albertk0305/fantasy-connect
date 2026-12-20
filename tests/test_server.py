from fastapi.testclient import TestClient

from fc_server.app import app


def test_health_without_llm(monkeypatch, tmp_path):
    cfg = tmp_path / "server.ko.yaml"
    cfg.write_text("chat_llm:\n  base_url: http://127.0.0.1:9\n  timeout_seconds: 1\n", encoding="utf-8")
    monkeypatch.setenv("FC_CONFIG", str(cfg))
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json() == {"server": "ok", "llm": "unavailable"}


def test_dev_echo_blocked_through_tunnel(monkeypatch, tmp_path):
    cfg = tmp_path / "server.ko.yaml"
    cfg.write_text("chat_llm:\n  base_url: http://127.0.0.1:9\n  timeout_seconds: 1\n", encoding="utf-8")
    monkeypatch.setenv("FC_CONFIG", str(cfg))
    with TestClient(app) as client:
        r = client.post("/api/dev/echo", json={}, headers={"cf-connecting-ip": "1.2.3.4"})
        assert r.status_code == 404
