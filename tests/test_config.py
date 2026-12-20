from pathlib import Path

from fc_core.config import load_config


def test_defaults_when_missing(tmp_path: Path):
    config = load_config(tmp_path / "none.yaml")
    assert config.language == "ko"
    assert config.chat_llm.base_url == "http://127.0.0.1:8080"


def test_local_overrides(tmp_path: Path):
    (tmp_path / "server.ko.yaml").write_text(
        "chat_llm:\n  base_url: http://127.0.0.1:8080\n  timeout_seconds: 60\n", encoding="utf-8"
    )
    (tmp_path / "server.ko.local.yaml").write_text(
        "chat_llm:\n  base_url: http://127.0.0.1:9999\n", encoding="utf-8"
    )
    config = load_config(tmp_path / "server.ko.yaml")
    assert config.chat_llm.base_url == "http://127.0.0.1:9999"
    assert config.chat_llm.timeout_seconds == 60
