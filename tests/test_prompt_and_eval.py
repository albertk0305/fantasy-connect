import json
import sys
from pathlib import Path

import httpx
import yaml

from fc_core.llm.output import parse_bubbles, split_inner
from fc_core.prompt import Turn, build_messages

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))

import metrics  # noqa: E402
import run  # noqa: E402


def _char(cid: str) -> dict:
    return yaml.safe_load((ROOT / "characters" / f"{cid}.yaml").read_text(encoding="utf-8"))


# ── 출력 해석 ──


def test_split_inner():
    inner, visible = split_inner("(속마음: 기다렸어)\n[annoyed] 늦었어요.")
    assert inner == "기다렸어"
    assert visible == "[annoyed] 늦었어요."
    assert split_inner("[happy] 안녕") == (None, "[happy] 안녕")


def test_parse_bubbles():
    bubbles = parse_bubbles("[happy] 안녕!\n\n그냥 줄\n[sad]  흑")
    assert [(b.emotion, b.text) for b in bubbles] == [("happy", "안녕!"), (None, "그냥 줄"), ("sad", "흑")]


# ── 프롬프트 ──


def test_build_messages_order_and_anchor():
    data = _char("tia")
    history = [Turn("안녕", "[happy] 헉, 안녕!")]
    msgs = build_messages(data, stage="stage3", history=history, user_message="뭐 해?", user_name="하루")
    assert msgs[0]["role"] == "system"
    system = msgs[0]["content"]
    assert system.index("[규칙]") < system.index("[캐릭터]") < system.index("[지금 관계]")
    assert "하루" in system and "{user_name}" not in system
    assert "smug" in system  # 감정 목록
    assert [m["role"] for m in msgs[1:]] == ["user", "assistant", "system", "user"]
    assert msgs[-1]["content"] == "뭐 해?"

    msgs = build_messages(data, stage="stage1", history=[], user_message="뭐 해?", user_name="하루", anchor_mode="user")
    assert [m["role"] for m in msgs] == ["system", "user"]
    assert msgs[-1]["content"].endswith("뭐 해?") and "잊지 말 것" in msgs[-1]["content"]


def test_build_messages_inner_thought():
    data = _char("rosalyn")
    plain = build_messages(data, stage="stage1", history=[], user_message="x", user_name="하루")
    inner = build_messages(data, stage="stage1", history=[], user_message="x", user_name="하루", inner_thought=True)
    assert "속마음" not in plain[0]["content"]
    assert "(속마음: …)" in inner[0]["content"]


# ── 자동 측정 ──


def test_measure():
    emotions = {"happy", "sad"}
    ok = metrics.measure("[happy] 안녕!\n[sad] 흑…", emotions, ["ㅋㅋ"])
    assert ok["format_ok"] and not ok["issues"]

    bad = metrics.measure("[angry] 안녕ㅋㅋ\n그냥 줄 *웃는다*\n你好 AI입니다", emotions, ["ㅋㅋ", "이모지"])
    joined = " ".join(bad["issues"])
    for word in ["태그 없는 줄", "목록에 없는 태그", "금지 표현: ㅋㅋ", "어시스턴트", "한자", "행동 묘사"]:
        assert word in joined
    assert not bad["format_ok"]

    inner = metrics.measure("(속마음: 좋아)\n[happy] 흥", emotions, [])
    assert inner["inner"] == "좋아" and inner["format_ok"]


def test_first_bubble_time():
    assert run._first_bubble_time([(0.1, "[ha"), (0.2, "ppy] 안녕")]) == 0.1
    chunks = [(0.1, "(속"), (0.2, "마음: 좋아)"), (0.3, "\n"), (0.5, "[happy] 흥")]
    assert run._first_bubble_time(chunks) == 0.5


# ── 실행 (가짜 llama-server) ──


def _fake_server(reject_mid_system: bool):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        roles = [m["role"] for m in body["messages"]]
        if reject_mid_system and "system" in roles[1:]:
            return httpx.Response(500, json={"error": "System message must be at the beginning"})
        stream = (
            'data: {"choices":[{"delta":{"content":"[happy] 안녕"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"!"}}],"timings":{"predicted_n":5,"predicted_per_second":50.0,"prompt_n":900}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, text=stream, headers={"content-type": "text/event-stream"})

    return handler, calls


def test_runner_falls_back_to_user_anchor(tmp_path):
    handler, calls = _fake_server(reject_mid_system=True)
    runner = run.Runner("http://llm", {"temperature": 0.8}, 100, transport=httpx.MockTransport(handler))
    data = _char("tia")
    out = (tmp_path / "r.jsonl").open("w", encoding="utf-8")
    run.run_items(runner, "tia", data, {"tia-daily-01"}, out)
    out.close()
    assert runner.anchor_mode == "user"
    lines = [json.loads(x) for x in (tmp_path / "r.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2  # 시드 2개
    assert lines[0]["visible"] == "[happy] 안녕!"
    assert lines[0]["tok_per_s"] == 50.0 and lines[0]["format_ok"]
    assert all(c["seed"] in (1, 2) for c in calls[1:])


def test_runner_inner_variant_and_long(tmp_path):
    handler, calls = _fake_server(reject_mid_system=False)
    runner = run.Runner("http://llm", {}, 100, transport=httpx.MockTransport(handler))
    data = _char("rosalyn")
    with (tmp_path / "r.jsonl").open("w", encoding="utf-8") as out:
        run.run_items(runner, "rosalyn", data, {"rosalyn-stage-01"}, out)
    lines = [json.loads(x) for x in (tmp_path / "r.jsonl").read_text(encoding="utf-8").splitlines()]
    # 단계 2개 × (기본, 속마음) × 시드 2개
    assert len(lines) == 8
    assert {(r["stage"], r["variant"]) for r in lines} == {
        ("stage1", "base"), ("stage1", "inner"), ("stage4", "base"), ("stage4", "inner")
    }

    with (tmp_path / "l.jsonl").open("w", encoding="utf-8") as out:
        run.run_long(runner, "rosalyn", data, out)
    long = [json.loads(x) for x in (tmp_path / "l.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(long) == 25
    assert sum(r["check"] for r in long) == 4
    # 대화 기록이 쌓인다: 마지막 요청에는 앞선 24턴이 들어 있다
    assert sum(1 for m in calls[-1]["messages"] if m["role"] == "assistant") == 24


def test_example_copy_detected():
    data = _char("tia")
    examples = metrics.example_lines(data, "stage1")
    copied = metrics.measure('[happy] "쉿, 스승님 아직 안 오셨어. 오늘도 우리끼리 비밀이야!"', {"happy"}, [], examples)
    assert any("예시 베끼기" in i for i in copied["issues"])
    # 다른 단계의 예시는 그 실행의 프롬프트에 없으므로 세지 않는다
    other = metrics.measure("[happy] 쉿, 스승님 아직 안 오셨어. 오늘도 우리끼리 비밀이야!", {"happy"}, [], metrics.example_lines(data, "stage3"))
    assert not other["issues"]
    fresh = metrics.measure("[happy] 오늘은 벽에 구멍을 냈어", {"happy"}, [], examples)
    assert not fresh["issues"]
