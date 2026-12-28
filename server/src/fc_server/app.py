"""FastAPI 앱 (M2 최소 채팅). API 목록은 docs/api.md.

- GET  /api/health, /api/characters
- GET  /api/chat/{character_id}/messages, POST /api/chat/{character_id}
- /api/dev/* : 개발자 기능 (localhost 전용)

로그인은 M7에서 생긴다. 그 전까지 모든 요청은 개발용 유저(DEV_USER_ID) 하나로 처리한다.

실행:  uv run uvicorn fc_server.app:app --host 127.0.0.1 --port 8000
설정 파일 경로는 환경 변수 FC_CONFIG 로 바꿀 수 있다 (기본 config/server.ko.yaml).
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fc_core.chat import ChatService, TurnFailed, UnknownCharacter
from fc_core.config import load_config
from fc_core.db import Database
from fc_core.llm import LlmRateLimited, LlmUnavailable, Message, Prompt, make_adapter
from pydantic import BaseModel

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}
DEV_USER_ID = 1


@asynccontextmanager
async def lifespan(app: FastAPI):
    config = load_config(os.environ.get("FC_CONFIG", "config/server.ko.yaml"))
    app.state.config = config
    try:
        app.state.llm = make_adapter(config.chat_llm)
        app.state.llm_error = None
    except LlmUnavailable as e:
        app.state.llm = None
        app.state.llm_error = str(e)
    app.state.db = Database(config.data_dir / "fantasy-connect.db")
    app.state.chat = ChatService(
        app.state.db,
        app.state.llm,
        lang=config.language,
        history_turns=config.history_turns,
        user_timezone=config.default_user_timezone,
    )
    yield
    app.state.db.close()
    if app.state.llm:
        await app.state.llm.aclose()


app = FastAPI(title="Fantasy Connect", lifespan=lifespan)


def require_local(request: Request) -> None:
    """개발자 기능은 서버에서 직접 접속할 때만 (architecture.md 8절).

    터널(cloudflared)도 같은 기기에서 127.0.0.1로 들어오므로,
    프록시를 거친 요청의 흔적이 있으면 막는다.
    """
    client = request.client.host if request.client else ""
    proxied = any(
        h in request.headers for h in ("cf-connecting-ip", "x-forwarded-for", "cf-ray")
    )
    if client not in LOCAL_HOSTS or proxied:
        raise HTTPException(status_code=404)


@app.get("/api/health")
async def health(request: Request) -> dict:
    return {
        "server": "ok",
        "llm": "configured" if request.app.state.llm else "unavailable",
    }


def chat_service(request: Request) -> ChatService:
    return request.app.state.chat


@app.get("/api/characters")
async def characters(request: Request) -> list[dict]:
    return chat_service(request).list_characters()


@app.get("/api/chat/{character_id}/messages")
async def messages(character_id: str, request: Request) -> list[dict]:
    try:
        return chat_service(request).history(DEV_USER_ID, character_id)
    except UnknownCharacter:
        raise HTTPException(status_code=404, detail="unknown_character") from None


class SendRequest(BaseModel):
    text: str


MAX_MESSAGE_CHARS = 1000


@app.post("/api/chat/{character_id}")
async def send(character_id: str, body: SendRequest, request: Request) -> dict:
    """한 턴. 오류의 detail 은 UI 문구 키 (frontend/src/locales)."""
    text = body.text.strip()
    if not text or len(text) > MAX_MESSAGE_CHARS:
        raise HTTPException(status_code=400, detail="bad_message")
    try:
        return await chat_service(request).send(DEV_USER_ID, character_id, text)
    except UnknownCharacter:
        raise HTTPException(status_code=404, detail="unknown_character") from None
    except LlmRateLimited:
        raise HTTPException(status_code=429, detail="rate_limited") from None
    except (LlmUnavailable, TurnFailed):
        raise HTTPException(status_code=503, detail="llm_failed") from None


# 개발자 기능 (localhost 전용) -------------------------------------------


@app.get("/api/dev/{character_id}/state")
async def dev_state(character_id: str, request: Request) -> dict:
    require_local(request)
    try:
        return chat_service(request).dev_state(DEV_USER_ID, character_id)
    except UnknownCharacter:
        raise HTTPException(status_code=404) from None


class DevUpdate(BaseModel):
    stage: str | None = None
    user_name: str | None = None


@app.put("/api/dev/{character_id}/state")
async def dev_update(character_id: str, body: DevUpdate, request: Request) -> dict:
    require_local(request)
    svc = chat_service(request)
    try:
        svc.dev_update(
            DEV_USER_ID, character_id, stage=body.stage, user_name=body.user_name
        )
    except UnknownCharacter:
        raise HTTPException(status_code=404) from None
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    return svc.dev_state(DEV_USER_ID, character_id)


@app.post("/api/dev/{character_id}/reset")
async def dev_reset(character_id: str, request: Request) -> dict:
    require_local(request)
    try:
        chat_service(request).dev_reset(DEV_USER_ID, character_id)
    except UnknownCharacter:
        raise HTTPException(status_code=404) from None
    return {"ok": True}


@app.get("/api/dev/{character_id}/turns")
async def dev_turns(character_id: str, request: Request, limit: int = 20) -> list[dict]:
    require_local(request)
    try:
        return chat_service(request).dev_turns(
            DEV_USER_ID, character_id, min(max(limit, 1), 100)
        )
    except UnknownCharacter:
        raise HTTPException(status_code=404) from None


class EchoRequest(BaseModel):
    prompt: str = "안녕! 한 문장으로 자기소개 해줘."


@app.post("/api/dev/echo")
async def dev_echo(body: EchoRequest, request: Request) -> dict:
    require_local(request)
    llm = request.app.state.llm
    if llm is None:
        raise HTTPException(status_code=503, detail=request.app.state.llm_error)
    try:
        result = await llm.generate(
            Prompt(system="짧게 답한다.", messages=[Message("user", body.prompt)])
        )
    except LlmUnavailable as e:
        raise HTTPException(status_code=503, detail=f"LLM 호출 실패: {e}") from e
    return {"reply": result.text, "latency": result.latency}
