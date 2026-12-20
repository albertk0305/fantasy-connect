"""실행 설정 로드.

설정 파일은 config/server.<언어>.yaml 을 기본으로 읽고,
같은 이름의 .local.yaml 이 있으면 그 값으로 덮어쓴다 (비밀값, PC별 경로용).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class LlmConfig:
    base_url: str = "http://127.0.0.1:8080"
    timeout_seconds: float = 120.0


@dataclass(frozen=True)
class Config:
    language: str = "ko"
    character_timezone: str = "Asia/Seoul"
    default_user_timezone: str = "Asia/Seoul"
    data_dir: Path = Path("./data")
    chat_llm: LlmConfig = field(default_factory=LlmConfig)
    embed_llm: LlmConfig = field(default_factory=lambda: LlmConfig(base_url="http://127.0.0.1:8081"))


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
    """설정 파일과 (있으면) 같은 이름의 .local.yaml 을 합쳐 Config를 만든다."""
    path = Path(path)
    local = path.with_name(path.stem + ".local" + path.suffix)
    raw = _deep_merge(_read_yaml(path), _read_yaml(local))

    def llm(key: str, default: LlmConfig) -> LlmConfig:
        section = raw.get(key) or {}
        return LlmConfig(
            base_url=section.get("base_url", default.base_url),
            timeout_seconds=float(section.get("timeout_seconds", default.timeout_seconds)),
        )

    defaults = Config()
    return Config(
        language=raw.get("language", defaults.language),
        character_timezone=raw.get("character_timezone", defaults.character_timezone),
        default_user_timezone=raw.get("default_user_timezone", defaults.default_user_timezone),
        data_dir=Path(raw.get("data_dir", defaults.data_dir)),
        chat_llm=llm("chat_llm", defaults.chat_llm),
        embed_llm=llm("embed_llm", defaults.embed_llm),
    )
