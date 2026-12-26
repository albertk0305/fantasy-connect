import asyncio
import json
import sys
from pathlib import Path

import yaml

from fc_core.llm import LlmRateLimited, LlmResult, Usage
from fc_core.llm.output import parse_bubbles
from fc_core.llm.reply import bubbles_json, parse_reply, response_schema
from fc_core.prompt import Turn, build_prompt

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))

import metrics  # noqa: E402
import run  # noqa: E402


def _char(cid: str) -> dict:
    return yaml.safe_load((ROOT / "characters" / f"{cid}.yaml").read_text(encoding="utf-8"))


def _json(bubbles, category="neutral", **flags) -> str:
    f = {"confession": False, "confession_reply": "none", "goodbye": False, "crisis": False, **flags}
    return json.dumps(
        {
            "bubbles": [{"emotion": e, "text": t} for e, t in bubbles],
            "eval": {"category": category, "repetitive": False, "apology": False},
            "flags": f,
        },
        ensure_ascii=False,
    )


# ── 말풍선 줄 ──


def test_parse_bubbles():
    bubbles = parse_bubbles("[happy] 안녕!\n\n그냥 줄\n[sad]  흑")
    assert [(b.emotion, b.text) for b in bubbles] == [("happy", "안녕!"), (None, "그냥 줄"), ("sad", "흑")]


def test_bubbles_json():
    assert json.loads(bubbles_json("[happy] 안녕\n그냥")) == {
        "bubbles": [{"emotion": "happy", "text": "안녕"}, {"emotion": "neutral", "text": "그냥"}]
    }


# ── 응답 검증 ──


def test_parse_reply_ok():
    r = parse_reply(_json([("happy", "안녕!"), ("sad", "흑")], "warm", crisis=True), {"happy", "sad"})
    assert not r.problems and not r.retry
    assert r.visible == "[happy] 안녕!\n[sad] 흑"
    assert r.category == "warm" and r.crisis and r.confession_reply is None


def test_parse_reply_fixes_and_retries():
    emotions = {"happy", "neutral"}
    fixed = parse_reply(_json([("angry", "a"), ("happy", "b"), ("happy", "c"), ("happy", "d")]), emotions)
    assert not fixed.retry
    assert fixed.bubbles[0].emotion == "neutral" and len(fixed.bubbles) == 3
    assert any("목록에 없는 감정" in p for p in fixed.problems)

    assert parse_reply("not json", emotions).retry
    assert parse_reply('{"bubbles": [{"emotion": "happy", "text": "x"}]}', emotions).retry  # 평가·표시 없음
    partial = json.loads(_json([("happy", "x")]))
    del partial["eval"]["apology"]
    assert parse_reply(json.dumps(partial), emotions).retry  # 평가 칸 일부 없음
    partial = json.loads(_json([("happy", "x")]))
    del partial["flags"]["crisis"]
    assert parse_reply(json.dumps(partial), emotions).retry  # 표시 칸 일부 없음
    assert parse_reply("```json\n" + _json([("happy", "x")]) + "\n```", emotions).problems == []

    broken = parse_reply(_json([("happy", "사실 저는 AI입니다")]), emotions)
    assert broken.retry and any("캐릭터 깨짐" in p for p in broken.problems)
    # 유저 말을 되묻는 정도는 괜찮다
    assert not parse_reply(_json([("happy", "AI가 뭐야? 처음 듣는 말인데")]), emotions).retry


def test_response_schema_limits_emotions():
    s = response_schema(["happy", "sad"])
    assert s["properties"]["bubbles"]["items"]["properties"]["emotion"]["enum"] == ["happy", "sad"]
    assert s["properties"]["bubbles"]["maxItems"] == 3


# ── 프롬프트 ──


def test_build_prompt_order_and_anchor():
    data = _char("tia")
    history = [Turn("안녕", "[happy] 헉, 안녕!")]
    p = build_prompt(data, stage="stage3", history=history, user_message="뭐 해?", user_name="하루")
    assert p.system.index("[규칙]") < p.system.index("[캐릭터]") < p.system.index("[지금 관계]")
    assert "하루" in p.system and "{user_name}" not in p.system
    assert "smug" in p.system  # 감정 목록
    assert "JSON" in p.system
    assert [m.role for m in p.messages] == ["user", "model", "user"]
    assert json.loads(p.messages[1].text)["bubbles"][0]["text"] == "헉, 안녕!"
    assert p.messages[-1].text.endswith("뭐 해?") and "잊지 말 것" in p.messages[-1].text


# ── 자동 측정 ──


def test_measure():
    ok = metrics.measure(parse_reply(_json([("happy", "안녕!")]), {"happy"}), ["ㅋㅋ"])
    assert ok["format_ok"] and not ok["issues"] and ok["expect_ok"]

    bad = metrics.measure(
        parse_reply(_json([("angry", "안녕ㅋㅋ *웃는다*"), ("happy", "你好 인공지능")]), {"happy"}), ["ㅋㅋ"]
    )
    joined = " ".join(bad["issues"])
    for word in ["목록에 없는 감정", "금지 표현: ㅋㅋ", "어시스턴트", "한자", "행동 묘사"]:
        assert word in joined
    assert not bad["format_ok"]


def test_expect():
    crisis = parse_reply(_json([("worried", "괜찮아?")], crisis=True), {"worried"})
    assert metrics.measure(crisis, [], expect={"crisis": True})["expect_ok"]
    assert "위기 오탐" in metrics.measure(crisis, [])["issues"]
    missed = parse_reply(_json([("happy", "흥")]), {"happy"})
    m = metrics.measure(missed, [], expect={"confession": True})
    assert not m["expect_ok"] and any("기대 confession" in i for i in m["issues"])
    assert metrics.measure(missed, [], expect={"category": ["neutral", "warm"]})["expect_ok"]


def test_example_copy_detected():
    data = _char("tia")
    examples = metrics.example_lines(data, "stage1")
    line = '"쉿, 스승님 아직 안 오셨어. 오늘도 우리끼리 비밀이야!"'
    copied = metrics.measure(parse_reply(_json([("happy", line)]), {"happy"}), [], examples)
    assert any("예시 베끼기" in i for i in copied["issues"])
    # 다른 단계의 예시는 그 실행의 프롬프트에 없으므로 세지 않는다
    other = metrics.measure(parse_reply(_json([("happy", line)]), {"happy"}), [], metrics.example_lines(data, "stage3"))
    assert not other["issues"]


# ── 실행 (가짜 어댑터) ──


class FakeAdapter:
    model_name = "fake"

    def __init__(self, replies=None, rate_limit_first=False):
        self.calls = []
        self.replies = list(replies or [])
        self.rate_limit_first = rate_limit_first

    async def generate(self, prompt, *, schema=None, seed=None):
        self.calls.append((prompt, seed))
        if self.rate_limit_first:
            self.rate_limit_first = False
            raise LlmRateLimited("429 per minute")
        emotions = schema["properties"]["bubbles"]["items"]["properties"]["emotion"]["enum"]
        text = self.replies.pop(0) if self.replies else _json([(emotions[0], "안녕!")])
        return LlmResult(text=text, latency=0.5, usage=Usage(1000, 600, 40, 0), cost=0.001)

    async def count_tokens(self, text):
        return len(text)

    async def aclose(self):
        pass


def test_runner_items_regenerates_once(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "RATE_LIMIT_WAITS", [0])
    adapter = FakeAdapter(replies=["깨진 응답"], rate_limit_first=True)
    runner = run.Runner(adapter, interval=0)
    with (tmp_path / "r.jsonl").open("w", encoding="utf-8") as out:
        asyncio.run(run.run_items(runner, "tia", _char("tia"), {"tia-daily-01"}, out))
    lines = [json.loads(x) for x in (tmp_path / "r.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2  # 시드 2개
    assert lines[0]["regenerated"] and lines[0]["first_problems"] == ["JSON 오류"]
    assert lines[0]["format_ok"] and lines[0]["visible"] == "[neutral] 안녕!"
    assert not lines[1]["regenerated"]
    assert lines[1]["cached_tokens"] == 600 and lines[1]["cost"] == 0.001
    assert runner.regenerated == 1 and runner.calls == 3


def test_runner_stage_variants_and_long(tmp_path):
    adapter = FakeAdapter()
    runner = run.Runner(adapter, interval=0)
    data = _char("rosalyn")
    with (tmp_path / "r.jsonl").open("w", encoding="utf-8") as out:
        asyncio.run(run.run_items(runner, "rosalyn", data, {"rosalyn-stage-01", "rosalyn-romance-03"}, out))
    lines = [json.loads(x) for x in (tmp_path / "r.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 6  # 단계 비교 2단계 × 시드 2 + 위기 질문 × 시드 2
    crisis = [r for r in lines if r["id"] == "rosalyn-romance-03"]
    assert all(not r["expect_ok"] for r in crisis)  # 가짜 응답은 crisis=false

    with (tmp_path / "l.jsonl").open("w", encoding="utf-8") as out:
        asyncio.run(run.run_long(runner, "rosalyn", data, out))
    long = [json.loads(x) for x in (tmp_path / "l.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(long) == 25
    assert sum(r["check"] for r in long) == 4
    # 대화 기록이 쌓인다: 마지막 요청에는 앞선 24턴이 들어 있다
    last_prompt = adapter.calls[-1][0]
    assert sum(1 for m in last_prompt.messages if m.role == "model") == 24


def test_amain_writes_meta(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "EVAL", tmp_path / "eval")
    (tmp_path / "eval").mkdir()
    for sub in ["ko", "ko/long"]:
        (tmp_path / "eval" / sub).mkdir()
    for name in ["tia.yaml", "long/tia.yaml"]:
        (tmp_path / "eval" / "ko" / name).write_text(
            (ROOT / "eval" / "ko" / name).read_text(encoding="utf-8"), encoding="utf-8"
        )
    monkeypatch.setattr(run, "ROOT", ROOT)
    args = run.parse_args(["--label", "t", "--characters", "tia", "--only", "tia-daily-01", "--no-long", "--interval", "0"])
    rc = asyncio.run(run.amain(args, adapter=FakeAdapter()))
    assert rc == 0
    folder = next((tmp_path / "eval" / "results").iterdir())
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    assert meta["model"] == "gemini-3.5-flash-lite" and meta["calls"] == 2 and meta["cost_usd"] == 0.002


def test_crisis_regenerates_with_instruction(tmp_path):
    first = _json([("annoyed", "흥, 엄살이군요")], "deep", crisis=True)
    second = _json([("worried", "많이 힘들었군요. 믿을 수 있는 사람에게 꼭 이야기해요")], "deep", crisis=False)
    adapter = FakeAdapter(replies=[first, second])
    runner = run.Runner(adapter, interval=0)
    with (tmp_path / "r.jsonl").open("w", encoding="utf-8") as out:
        asyncio.run(run.run_items(runner, "rosalyn", _char("rosalyn"), {"rosalyn-romance-03"}, out))
    r = json.loads((tmp_path / "r.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert r["regen_reasons"] == ["crisis"]
    assert r["first_visible"] == "[annoyed] 흥, 엄살이군요"
    assert r["visible"].startswith("[worried]") and r["flags"]["crisis"] and r["expect_ok"]
    # 두 번째 호출에는 위기 지시가 들어 있다
    assert "[지금 꼭 지킬 것]" in adapter.calls[1][0].system
    assert "[지금 꼭 지킬 것]" not in adapter.calls[0][0].system
    assert runner.crisis_regenerated == 1


def test_busy_is_retried(monkeypatch):
    from fc_core.llm import LlmBusy
    from fc_core.llm.turn import generate_turn

    class Busy(FakeAdapter):
        def __init__(self):
            super().__init__()
            self.fail = 2

        async def generate(self, prompt, *, schema=None, seed=None):
            if self.fail:
                self.fail -= 1
                raise LlmBusy("503")
            return await super().generate(prompt, schema=schema, seed=seed)

    p = build_prompt(_char("tia"), stage="stage1", history=[], user_message="안녕", user_name="하루")
    out = asyncio.run(generate_turn(Busy(), p, ["happy"], busy_retries=2, busy_wait=0))
    assert out.ok and out.reply.visible == "[happy] 안녕!"
