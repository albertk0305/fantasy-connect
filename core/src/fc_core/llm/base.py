"""LLM 어댑터 공통 형식 (architecture.md 1절 3번: 모델 연결부는 바꿔 끼울 수 있게)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class LlmUnavailable(RuntimeError):
    """모델에 연결할 수 없거나 응답이 비정상일 때. 화면에는 세계관 안의 문구로 보여준다."""


class LlmRateLimited(LlmUnavailable):
    """요청 한도에 걸렸을 때 (HTTP 429)."""


class LlmBusy(LlmUnavailable):
    """서버 쪽 일시 오류 (HTTP 5xx, 과부하). 잠시 뒤 다시 하면 되는 경우가 많다."""


class LlmNotConfigured(LlmUnavailable):
    """API 키나 모델 설정이 없을 때."""


@dataclass(frozen=True)
class Message:
    role: str  # "user" | "model"
    text: str


@dataclass(frozen=True)
class Prompt:
    """공급자와 무관한 프롬프트. 어댑터가 각자의 형식으로 바꾼다."""

    system: str
    messages: list[Message]  # 마지막은 항상 user


@dataclass
class Usage:
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    thoughts_tokens: int = 0


@dataclass
class LlmResult:
    text: str
    latency: float  # 요청부터 응답 전체를 받을 때까지 (초)
    usage: Usage = field(default_factory=Usage)
    finish_reason: str | None = None
    blocked: bool = False  # 안전 필터 등으로 막힘
    cost: float | None = None  # 추정 비용 (달러)


class LlmAdapter(Protocol):
    model_name: str

    async def generate(
        self,
        prompt: Prompt,
        *,
        schema: dict[str, Any] | None = None,
        seed: int | None = None,
    ) -> LlmResult: ...

    async def count_tokens(self, text: str) -> int: ...

    async def aclose(self) -> None: ...
