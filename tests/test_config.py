from pathlib import Path

from fc_core.config import load_config, load_model_config

ROOT = Path(__file__).resolve().parent.parent


def test_defaults_when_missing(tmp_path: Path):
    config = load_config(tmp_path / "none.yaml")
    assert config.language == "ko"
    assert config.chat_llm.provider == "gemini"
    assert config.chat_llm.api_key == ""


def test_local_overrides_and_model_path(tmp_path: Path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "server.ko.yaml").write_text(
        "chat_llm:\n  model_config: models/x.yaml\n  timeout_seconds: 15\n", encoding="utf-8"
    )
    (tmp_path / "config" / "server.ko.local.yaml").write_text(
        "chat_llm:\n  api_key: secret\n", encoding="utf-8"
    )
    config = load_config(tmp_path / "config" / "server.ko.yaml")
    assert config.chat_llm.api_key == "secret"
    assert config.chat_llm.timeout_seconds == 15
    assert config.chat_llm.model_config == tmp_path / "models" / "x.yaml"


def test_repo_model_configs_and_cost():
    lite = load_model_config(ROOT / "models" / "gemini-3.5-flash-lite.yaml")
    assert lite.model == "gemini-3.5-flash-lite"
    assert lite.thinking_level == "minimal"
    # 입력 1M(그중 캐시 0) + 출력 1M → 0.30 + 2.50
    assert abs(lite.cost(1_000_000, 0, 1_000_000) - 2.80) < 1e-9
    # 캐시 단가가 비어 있으면 입력 단가로
    assert abs(lite.cost(1_000_000, 500_000, 0) - 0.30) < 1e-9
    assert load_model_config(ROOT / "models" / "local-example.yaml").cost(10, 0, 10) is None
