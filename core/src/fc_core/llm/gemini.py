"""Gemini API 어댑터 (llm.md 1절).

- 턴당 호출 한 번, 스트리밍 없음.
- schema 를 주면 구조화 출력(JSON 스키마)으로 형식을 강제한다.
- 추론(thinking) 수준과 단가는 models/<모델>.yaml 에서 읽는다.
"""

from __future__ import annotations

import time
from typing import Any

from google import genai
from google.genai import errors, types

from ..config import ModelConfig
from .base import LlmBusy, LlmRateLimited, LlmResult, LlmUnavailable, Prompt, Usage

BLOCK_REASONS = {"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "RECITATION"}


class GeminiAdapter:
    def __init__(
        self,
        api_key: str,
        model: ModelConfig,
        timeout_seconds: float = 20.0,
        client: Any | None = None,
    ) -> None:
        self.model = model
        self.model_name = model.model
        self._client = client or genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=int(timeout_seconds * 1000)),
        )

    def _config(self, prompt: Prompt, schema: dict[str, Any] | None, seed: int | None):
        kwargs: dict[str, Any] = {
            "system_instruction": prompt.system,
            "max_output_tokens": self.model.max_output_tokens,
            **self.model.sampling,
        }
        if self.model.thinking_level:
            kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=self.model.thinking_level)
        if schema is not None:
            kwargs["response_mime_type"] = "application/json"
            kwargs["response_json_schema"] = schema
        if seed is not None:
            kwargs["seed"] = seed
        return types.GenerateContentConfig(**kwargs)

    async def generate(
        self,
        prompt: Prompt,
        *,
        schema: dict[str, Any] | None = None,
        seed: int | None = None,
    ) -> LlmResult:
        contents = [
            types.Content(role=m.role, parts=[types.Part(text=m.text)]) for m in prompt.messages
        ]
        start = time.perf_counter()
        try:
            response = await self._client.aio.models.generate_content(
                model=self.model.model,
                contents=contents,
                config=self._config(prompt, schema, seed),
            )
        except errors.APIError as e:
            if e.code == 429:
                raise LlmRateLimited(str(e)) from e
            if e.code is not None and e.code >= 500:
                raise LlmBusy(f"Gemini 서버 오류 {e.code}: {e}") from e
            raise LlmUnavailable(f"Gemini API 오류 {e.code}: {e}") from e
        except Exception as e:  # 네트워크, 시간 초과
            raise LlmUnavailable(f"Gemini 연결 실패: {e}") from e
        latency = time.perf_counter() - start

        meta = response.usage_metadata
        usage = Usage(
            input_tokens=(meta.prompt_token_count or 0) if meta else 0,
            cached_tokens=(meta.cached_content_token_count or 0) if meta else 0,
            output_tokens=(meta.candidates_token_count or 0) if meta else 0,
            thoughts_tokens=(meta.thoughts_token_count or 0) if meta else 0,
        )
        finish = None
        if response.candidates:
            reason = response.candidates[0].finish_reason
            finish = getattr(reason, "value", reason)
        prompt_blocked = bool(response.prompt_feedback and response.prompt_feedback.block_reason)
        try:
            text = response.text or ""
        except ValueError:
            text = ""
        return LlmResult(
            text=text,
            latency=round(latency, 3),
            usage=usage,
            finish_reason=finish,
            blocked=prompt_blocked or finish in BLOCK_REASONS,
            cost=self.model.cost(
                usage.input_tokens, usage.cached_tokens, usage.output_tokens + usage.thoughts_tokens
            ),
        )

    async def count_tokens(self, text: str) -> int:
        try:
            r = await self._client.aio.models.count_tokens(model=self.model.model, contents=text)
        except errors.APIError as e:
            raise LlmUnavailable(f"Gemini 토큰 세기 실패 {e.code}: {e}") from e
        return r.total_tokens or 0

    async def aclose(self) -> None:
        aclose = getattr(self._client.aio, "aclose", None)
        if aclose:
            await aclose()
