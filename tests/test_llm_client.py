import httpx

from fc_core.config import LlmConfig
from fc_core.llm import LlmClient


def _handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/health":
        return httpx.Response(200, json={"status": "ok"})
    if request.url.path == "/tokenize":
        return httpx.Response(200, json={"tokens": [1, 2, 3]})
    if request.url.path == "/v1/chat/completions":
        body = (
            'data: {"choices":[{"delta":{"content":"안녕"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"하세요"}}]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    return httpx.Response(404)


async def test_client_roundtrip():
    client = LlmClient(LlmConfig(base_url="http://llm"), transport=httpx.MockTransport(_handler))
    assert await client.health()
    assert await client.tokenize("x") == 3
    pieces = [p async for p in client.stream_chat([{"role": "user", "content": "hi"}])]
    assert "".join(pieces) == "안녕하세요"
    await client.aclose()
