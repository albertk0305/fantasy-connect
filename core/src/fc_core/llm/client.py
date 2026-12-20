"""llama-server 클라이언트 (최소판).

M0에서는 상태 확인, 스트리밍 채팅, 토큰 수 세기만 제공한다.
GPU 작업 대기열과 GBNF 문법은 M2~M3에서 추가한다.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ..config import LlmConfig


class LlmUnavailable(RuntimeError):
    """llama-server에 연결할 수 없거나 응답이 비정상일 때."""


class LlmClient:
    def __init__(self, config: LlmConfig, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = httpx.AsyncClient(
            base_url=config.base_url,
            timeout=config.timeout_seconds,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def health(self) -> bool:
        """llama-server가 모델을 올리고 요청을 받을 준비가 됐는지."""
        try:
            response = await self._client.get("/health")
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    async def tokenize(self, text: str) -> int:
        """실제 토크나이저 기준 토큰 수."""
        try:
            response = await self._client.post("/tokenize", json={"content": text})
            response.raise_for_status()
        except httpx.HTTPError as e:
            raise LlmUnavailable(str(e)) from e
        return len(response.json().get("tokens", []))

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 512,
        temperature: float = 0.8,
        extra: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        """OpenAI 호환 /v1/chat/completions 를 스트리밍으로 호출해 텍스트 조각을 낸다."""
        payload: dict[str, Any] = {
            "messages": messages,
            "stream": True,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "cache_prompt": True,
            # 추론 모드를 지원하는 모델(Qwen 계열 등)에서 thinking을 끈다
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if extra:
            payload.update(extra)
        try:
            async with self._client.stream("POST", "/v1/chat/completions", json=payload) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    piece = (choices[0].get("delta") or {}).get("content")
                    if piece:
                        yield piece
        except httpx.HTTPError as e:
            raise LlmUnavailable(str(e)) from e
