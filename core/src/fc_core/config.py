"""실행 설정 로드.

설정 파일은 config/server.<언어>.yaml 을 기본으로 읽고,
같은 이름의 .local.yaml 이 있으면 그 값으로 덮어쓴다 (API 키 같은 비밀값, PC별 값).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class LlmConfig:
    provider: str = "gemini"  # gemini | llama
    model_config: Path | None = None  # models/<모델>.yaml
    api_key: str = ""  # 로컬 설정에만 둔다
    base_url: str = "http://127.0.0.1:8080"  # llama 어댑터용
    timeout_seconds: float = 20.0


@dataclass(frozen=True)
class ModelConfig:
    """모델별 설정 (architecture.md 12절)."""

    name: str
    provider: str = "gemini"
    model: str = ""  # API의 모델 이름
    thinking_level: str | None = None  # minimal | low | medium | high
    max_output_tokens: int = 800
    sampling: dict[str, Any] = field(default_factory=dict)
    # 1M 토큰당 달러. cached_input 이 비어 있으면 input 단가로 계산한다 (보수적으로)
    price: dict[str, float | None] = field(default_factory=dict)

    def cost(self, input_tokens: int, cached_tokens: int, output_tokens: int) -> float | None:
        """추정 비용(달러). 단가가 없으면 None. output_tokens 에는 추론 토큰도 포함한다."""
        p_in, p_out = self.price.get("input"), self.price.get("output")
        if p_in is None or p_out is None:
            return None
        p_cached = self.price.get("cached_input")
        p_cached = p_in if p_cached is None else p_cached
        uncached = max(0, input_tokens - cached_tokens)
        return (uncached * p_in + cached_tokens * p_cached + output_tokens * p_out) / 1_000_000


@dataclass(frozen=True)
class Config:
    language: str = "ko"
    character_timezone: str = "Asia/Seoul"
    default_user_timezone: str = "Asia/Seoul"
    data_dir: Path = Path("./data")  # 상대 경로는 저장소 루트 기준
    chat_llm: LlmConfig = field(default_factory=LlmConfig)
    history_turns: int = 30  # 프롬프트에 넣는 최근 대화 턴 수 (D46, 잠정)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError(f"설정 파일의 최상위는 매핑이어야 합니다: {path}")
    return data


def load_config(path: str | Path) -> Config:
    """설정 파일과 (있으면) 같은 이름의 .local.yaml 을 합쳐 Config를 만든다.

    상대 경로(model_config 등)는 저장소 루트(설정 폴더의 상위) 기준이다.
    """
    path = Path(path)
    local = path.with_name(path.stem + ".local" + path.suffix)
    raw = _deep_merge(_read_yaml(path), _read_yaml(local))
    root = path.resolve().parent.parent

    section = raw.get("chat_llm") or {}
    d = LlmConfig()
    model_config = section.get("model_config")
    if model_config:
        model_config = Path(model_config)
        if not model_config.is_absolute():
            model_config = root / model_config
    chat_llm = LlmConfig(
        provider=section.get("provider", d.provider),
        model_config=model_config,
        api_key=str(section.get("api_key") or ""),
        base_url=section.get("base_url", d.base_url),
        timeout_seconds=float(section.get("timeout_seconds", d.timeout_seconds)),
    )

    defaults = Config()
    data_dir = Path(raw.get("data_dir", defaults.data_dir))
    if not data_dir.is_absolute():
        data_dir = root / data_dir
    chat = raw.get("chat") or {}
    return Config(
        language=raw.get("language", defaults.language),
        character_timezone=raw.get("character_timezone", defaults.character_timezone),
        default_user_timezone=raw.get("default_user_timezone", defaults.default_user_timezone),
        data_dir=data_dir,
        chat_llm=chat_llm,
        history_turns=int(chat.get("history_turns", defaults.history_turns)),
    )


def load_model_config(path: str | Path) -> ModelConfig:
    raw = _read_yaml(Path(path))
    if not raw:
        raise FileNotFoundError(f"모델 설정을 읽을 수 없습니다: {path}")
    return ModelConfig(
        name=raw.get("name") or Path(path).stem,
        provider=raw.get("provider", "gemini"),
        model=raw.get("model", ""),
        thinking_level=raw.get("thinking_level"),
        max_output_tokens=int(raw.get("max_output_tokens", 800)),
        sampling=dict(raw.get("sampling") or {}),
        price=dict(raw.get("price") or {}),
    )
