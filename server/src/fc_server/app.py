"""FastAPI 앱 (M0 최소판).

- GET  /api/health    : server와 llama-server 상태
- POST /api/dev/echo  : server → core → llama-server 왕복 확인 (localhost 전용)

실행:  uv run uvicorn fc_server.app:app --host 127.0.0.1 --port 8000
설정 파일 경로는 환경 변수 FC_CONFIG 로 바꿀 수 있다 (기본 config/server.ko.yaml).
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

from fc_core.config import load_config
from fc_core.llm import LlmClient, LlmUnavailable

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    config = load_config(os.environ.get("FC_CONFIG", "config/server.ko.yaml"))
    app.state.config = config
    app.state.llm = LlmClient(config.chat_llm)
    yield
    await app.state.llm.aclose()


app = FastAPI(title="Fantasy Connect", lifespan=lifespan)


def require_local(request: Request) -> None:
    """개발자 기능은 서버 PC에서 직접 접속할 때만 (architecture.md 8절).

    터널(cloudflared)도 같은 PC에서 127.0.0.1로 들어오므로,
    프록시를 거친 요청의 흔적이 있으면 막는다.
    """
    client = request.client.host if request.client else ""
    proxied = any(h in request.headers for h in ("cf-connecting-ip", "x-forwarded-for", "cf-ray"))
    if client not in LOCAL_HOSTS or proxied:
        raise HTTPException(status_code=404)


@app.get("/api/health")
async def health(request: Request) -> dict:
    llm_ok = await request.app.state.llm.health()
    return {"server": "ok", "llm": "ok" if llm_ok else "unavailable"}


class EchoRequest(BaseModel):
    prompt: str = "안녕! 한 문장으로 자기소개 해줘."


@app.post("/api/dev/echo")
async def dev_echo(body: EchoRequest, request: Request) -> dict:
    require_local(request)
    llm: LlmClient = request.app.state.llm
    try:
        pieces = [p async for p in llm.stream_chat([{"role": "user", "content": body.prompt}], max_tokens=128)]
    except LlmUnavailable as e:
        raise HTTPException(status_code=503, detail=f"llama-server 연결 실패: {e}") from e
    return {"reply": "".join(pieces)}
