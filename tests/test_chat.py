import json

import pytest
from fastapi.testclient import TestClient
from fc_core.chat import ChatService, TurnFailed
from fc_core.db import Database
from fc_core.llm.base import LlmResult, Usage
from fc_server import app as app_module


def _reply(text="안녕!", emotion="happy", crisis=False):
    return json.dumps(
        {
            "bubbles": [{"emotion": emotion, "text": text}],
            "eval": {"category": "warm", "repetitive": False, "apology": False},
            "flags": {
                "confession": False,
                "confession_reply": "none",
                "goodbye": False,
                "crisis": crisis,
            },
        },
        ensure_ascii=False,
    )


class FakeAdapter:
    model_name = "fake-model"

    def __init__(self, texts):
        self.texts = list(texts)
        self.prompts = []

    async def generate(self, prompt, *, schema=None, seed=None):
        self.prompts.append(prompt)
        return LlmResult(
            text=self.texts.pop(0), latency=0.5, usage=Usage(100, 10, 20, 0), cost=0.001
        )

    async def count_tokens(self, text):
        return len(text)

    async def aclose(self):
        pass


def _service(texts, history_turns=30):
    return ChatService(
        Database(":memory:"), FakeAdapter(texts), history_turns=history_turns
    )


async def test_send_saves_turn_and_history():
    svc = _service([_reply("첫 대답"), _reply("두 번째")])
    out = await svc.send(1, "tia", "안녕")
    assert out["reply"]["bubbles"] == [{"emotion": "happy", "text": "첫 대답"}]
    await svc.send(1, "tia", "또 왔어")

    hist = svc.history(1, "tia")
    assert [m["role"] for m in hist] == ["user", "character", "user", "character"]
    assert hist[2]["text"] == "또 왔어"

    # 두 번째 프롬프트에 첫 턴이 JSON 모양으로 들어간다
    second = svc.adapter.prompts[1]
    assert second.messages[0].text == "안녕"
    assert json.loads(second.messages[1].text)["bubbles"][0]["text"] == "첫 대답"

    logs = svc.dev_turns(1, "tia")
    assert logs[0]["user_text"] == "또 왔어"
    assert logs[0]["eval"]["category"] == "warm"
    assert logs[0]["input_tokens"] == 100 and logs[0]["cached_tokens"] == 10
    assert logs[0]["prompt"]["messages"][-1]["role"] == "user"
    assert svc.today_usage(1)["turns"] == 2
    # 다른 캐릭터와의 대화는 따로
    assert svc.history(1, "rosalyn") == []


async def test_history_limited_to_recent_turns():
    svc = _service([_reply(str(i)) for i in range(4)], history_turns=2)
    for i in range(4):
        await svc.send(1, "tia", f"질문{i}")
    last = svc.adapter.prompts[-1]
    # 최근 2턴(유저+모델 4개) + 새 메시지
    assert len(last.messages) == 5
    assert last.messages[0].text == "질문1"


async def test_failed_turn_is_not_saved():
    svc = _service(["깨진 응답", "또 깨짐"])
    with pytest.raises(TurnFailed):
        await svc.send(1, "tia", "안녕")
    assert svc.history(1, "tia") == []


async def test_crisis_regeneration_logged():
    svc = _service(
        [_reply("흥", crisis=True), _reply("걱정돼. 도움을 받아 줘", emotion="worried")]
    )
    out = await svc.send(1, "rosalyn", "다 그만두고 싶어")
    assert out["reply"]["bubbles"][0]["emotion"] == "worried"
    log = svc.dev_turns(1, "rosalyn")[0]
    assert log["regenerated"] == ["crisis"] and log["calls"] == 2
    assert log["flags"]["crisis"] is True
    assert "[happy] 흥" in log["first_visible"]


async def test_dev_stage_name_and_reset():
    svc = _service([_reply()])
    svc.dev_update(1, "rosalyn", stage="stage4", user_name="민")
    state = svc.dev_state(1, "rosalyn")
    assert state["stage"] == "stage4" and state["user_name"] == "민"
    with pytest.raises(ValueError):
        svc.dev_update(1, "rosalyn", stage="stage9")
    await svc.send(1, "rosalyn", "안녕")
    assert "민" in svc.adapter.prompts[0].system
    svc.dev_reset(1, "rosalyn")
    assert svc.history(1, "rosalyn") == []


def _client(monkeypatch, tmp_path, texts):
    (tmp_path / "config").mkdir(exist_ok=True)
    cfg = tmp_path / "config" / "server.ko.yaml"
    cfg.write_text(
        f"data_dir: {tmp_path / 'data'}\nchat_llm:\n  provider: gemini\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FC_CONFIG", str(cfg))
    monkeypatch.setattr(app_module, "make_adapter", lambda _cfg: FakeAdapter(texts))
    return TestClient(app_module.app)


def test_chat_api_roundtrip(monkeypatch, tmp_path):
    with _client(monkeypatch, tmp_path, [_reply("반가워")]) as client:
        ids = [c["id"] for c in client.get("/api/characters").json()]
        assert ids == ["rosalyn", "tia"]
        r = client.post("/api/chat/tia", json={"text": "안녕"})
        assert r.status_code == 200
        assert r.json()["reply"]["bubbles"][0]["text"] == "반가워"
        assert len(client.get("/api/chat/tia/messages").json()) == 2
        assert client.post("/api/chat/tia", json={"text": "  "}).status_code == 400
        assert client.post("/api/chat/nobody", json={"text": "hi"}).status_code == 404


def test_chat_api_failure_is_in_world_key(monkeypatch, tmp_path):
    with _client(monkeypatch, tmp_path, ["x", "y"]) as client:
        r = client.post("/api/chat/tia", json={"text": "안녕"})
        assert r.status_code == 503 and r.json()["detail"] == "llm_failed"


def test_dev_api_local_only(monkeypatch, tmp_path):
    with _client(monkeypatch, tmp_path, []) as client:
        # TestClient 의 접속 주소는 "testclient" 라 localhost 가 아니다
        assert client.get("/api/dev/tia/state").status_code == 404
        assert (
            client.post("/api/dev/tia/reset", headers={"cf-ray": "x"}).status_code
            == 404
        )


def test_dev_api_from_localhost(monkeypatch, tmp_path):
    _client(monkeypatch, tmp_path, [])
    with TestClient(app_module.app, client=("127.0.0.1", 50000)) as client:
        r = client.put("/api/dev/tia/state", json={"stage": "stage2"})
        assert r.status_code == 200 and r.json()["stage"] == "stage2"
        assert client.get("/api/dev/tia/turns").json() == []
