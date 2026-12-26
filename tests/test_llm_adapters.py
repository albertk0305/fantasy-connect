import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from google.genai import errors

from fc_core.config import LlmConfig, ModelConfig
from fc_core.llm import LlmNotConfigured, LlmRateLimited, Message, Prompt, make_adapter
from fc_core.llm.gemini import GeminiAdapter
from fc_core.llm.llama import LlamaAdapter

MODEL = ModelConfig(
    name="lite", model="gemini-3.5-flash-lite", thinking_level="minimal",
    price={"input": 0.30, "output": 2.50},
)
PROMPT = Prompt(system="시스템", messages=[Message("user", "안녕"), Message("model", "{}"), Message("user", "뭐 해?")])


class FakeModels:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.kwargs = response, error, None

    async def generate_content(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.response

    async def count_tokens(self, **kwargs):
        return SimpleNamespace(total_tokens=42)


def _client(models):
    return SimpleNamespace(aio=SimpleNamespace(models=models))


def _response(text="{}", finish="STOP"):
    return SimpleNamespace(
        text=text,
        candidates=[SimpleNamespace(finish_reason=SimpleNamespace(value=finish))],
        prompt_feedback=None,
        usage_metadata=SimpleNamespace(
            prompt_token_count=2000, cached_content_token_count=1000,
            candidates_token_count=100, thoughts_token_count=20,
        ),
    )


def test_gemini_generate_builds_request_and_usage():
    models = FakeModels(_response('{"a": 1}'))
    adapter = GeminiAdapter("k", MODEL, client=_client(models))
    result = asyncio.run(adapter.generate(PROMPT, schema={"type": "object"}, seed=3))
    assert result.text == '{"a": 1}' and not result.blocked
    assert result.usage.cached_tokens == 1000 and result.usage.thoughts_tokens == 20
    # (2000-1000)*0.30 + 1000*0.30 + (100+20)*2.50, 1M당
    assert abs(result.cost - (2000 * 0.30 + 120 * 2.50) / 1e6) < 1e-12
    cfg = models.kwargs["config"]
    assert models.kwargs["model"] == "gemini-3.5-flash-lite"
    assert cfg.system_instruction == "시스템" and cfg.seed == 3
    assert cfg.response_mime_type == "application/json"
    assert cfg.thinking_config.thinking_level.value.lower() == "minimal"
    assert [c.role for c in models.kwargs["contents"]] == ["user", "model", "user"]
    assert asyncio.run(adapter.count_tokens("x")) == 42


def test_gemini_blocked_and_errors():
    adapter = GeminiAdapter("k", MODEL, client=_client(FakeModels(_response("", "SAFETY"))))
    assert asyncio.run(adapter.generate(PROMPT)).blocked

    err = errors.ClientError(429, {"error": {"message": "quota", "status": "RESOURCE_EXHAUSTED"}})
    adapter = GeminiAdapter("k", MODEL, client=_client(FakeModels(error=err)))
    with pytest.raises(LlmRateLimited):
        asyncio.run(adapter.generate(PROMPT))


def test_make_adapter_requires_key(tmp_path):
    mc = tmp_path / "m.yaml"
    mc.write_text("provider: gemini\nmodel: gemini-3.5-flash-lite\n", encoding="utf-8")
    with pytest.raises(LlmNotConfigured):
        make_adapter(LlmConfig(model_config=mc))
    with pytest.raises(LlmNotConfigured):
        make_adapter(LlmConfig(api_key="k"))
    assert make_adapter(LlmConfig(model_config=mc, api_key="k")).model_name == "gemini-3.5-flash-lite"


def test_llama_adapter_roundtrip():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/tokenize":
            return httpx.Response(200, json={"tokens": [1, 2, 3]})
        body = json.loads(request.content)
        assert body["messages"][0]["role"] == "system"
        assert [m["role"] for m in body["messages"][1:]] == ["user", "assistant", "user"]
        stream = 'data: {"choices":[{"delta":{"content":"안녕"}}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, text=stream, headers={"content-type": "text/event-stream"})

    adapter = LlamaAdapter("http://llm", ModelConfig(name="x", provider="llama"), transport=httpx.MockTransport(handler))
    assert asyncio.run(adapter.generate(PROMPT)).text == "안녕"
    assert asyncio.run(adapter.count_tokens("x")) == 3


def test_gemini_server_error_is_busy():
    from fc_core.llm import LlmBusy

    err = errors.ServerError(503, {"error": {"message": "high demand", "status": "UNAVAILABLE"}})
    adapter = GeminiAdapter("k", MODEL, client=_client(FakeModels(error=err)))
    with pytest.raises(LlmBusy):
        asyncio.run(adapter.generate(PROMPT))
