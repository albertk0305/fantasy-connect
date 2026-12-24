"""llama-server 어댑터 (로컬 LLM, 지금은 쓰지 않음. D37).

로컬 LLM을 다시 검토할 때를 위해 같은 형식(LlmAdapter)으로 남겨 둔다.
OpenAI 호환 /v1/chat/completions 를 스트리밍으로 받아 모은다.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ..config import ModelConfig
from .base import LlmResult, LlmUnavailable, Prompt, Usage


def to_openai_messages(prompt: Prompt) -> list[dict[str, str]]:
    messages = [{"role": "system", "content": prompt.system}]
    for m in prompt.messages:
        messages.append({"role": "assistant" if m.role == "model" else "user", "content": m.text})
    return messages


class LlamaAdapter:
    def __init__(
        self,
        base_url: str,
        model: ModelConfig,
        timeout_seconds: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model = model
        self.model_name = model.name
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout_seconds, transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def health(self) -> bool:
        try:
            response = await self._client.get("/health")
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    async def count_tokens(self, text: str) -> int:
        try:
            response = await self._client.post("/tokenize", json={"content": text})
            response.raise_for_status()
        except httpx.HTTPError as e:
            raise LlmUnavailable(str(e)) from e
        return len(response.json().get("tokens", []))

    async def _stream(self, payload: dict[str, Any]) -> AsyncIterator[str]:
        try:
            async with self._client.stream("POST", "/v1/chat/completions", json=payload) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if data == "[DONE]":
                        break
                    for choice in json.loads(data).get("choices") or []:
                        piece = (choice.get("delta") or {}).get("content")
                        if piece:
                            yield piece
        except httpx.HTTPError as e:
            raise LlmUnavailable(str(e)) from e

    async def generate(
        self,
        prompt: Prompt,
        *,
        schema: dict[str, Any] | None = None,
        seed: int | None = None,
    ) -> LlmResult:
        payload: dict[str, Any] = {
            "messages": to_openai_messages(prompt),
            "stream": True,
            "max_tokens": self.model.max_output_tokens,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
            **self.model.sampling,
        }
        if schema is not None:
            payload["json_schema"] = schema
        if seed is not None:
            payload["seed"] = seed
        start = time.perf_counter()
        text = "".join([p async for p in self._stream(payload)])
        return LlmResult(text=text, latency=round(time.perf_counter() - start, 3), usage=Usage(), cost=0.0)
