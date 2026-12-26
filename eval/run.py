"""M1 Gemini 점검 실행 (eval.md 3절).

config/server.ko.local.yaml 에 API 키를 넣은 뒤:
  uv run python eval/run.py --label flash-lite
  uv run python eval/run.py --label flash --model-config models/gemini-3.6-flash.yaml
  uv run python eval/run.py --label test --only tia-daily-01 --no-long   # 빠른 확인

결과: eval/results/<날짜>_<label>/ (meta.json, responses.jsonl, long.jsonl)
무료 등급의 요청 한도에 걸리지 않게 호출 사이에 --interval 초만큼 쉰다.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

import yaml

from fc_core.config import load_config, load_model_config
from fc_core.llm import LlmAdapter, LlmRateLimited, LlmUnavailable, make_adapter
from fc_core.llm.reply import parse_reply
from fc_core.llm.turn import generate_turn
from fc_core.prompt import Turn, build_prompt, with_crisis
from metrics import example_lines, measure

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "eval"
SEEDS = [1, 2]
USER_NAME = "하루"  # 평가용 유저 닉네임
RATE_LIMIT_WAITS = [30, 60, 120, 240]  # 429일 때 기다리는 초
BUSY_RETRIES = 3  # 503 같은 서버 쪽 일시 오류일 때 다시 부르는 횟수
BUSY_WAIT = 10.0  # 그때 기다리는 초 (회차마다 늘어남)


class DailyLimitReached(RuntimeError):
    pass


class PacedAdapter:
    """무료 등급 한도에 맞춰 호출 간격을 두고, 429면 기다렸다가 다시 부르는 어댑터 감싸개."""

    def __init__(self, adapter: LlmAdapter, interval: float) -> None:
        self.adapter = adapter
        self.model_name = adapter.model_name
        self.interval = interval
        self._last = 0.0
        self.calls = 0

    async def generate(self, prompt, *, schema=None, seed=None):
        for wait in RATE_LIMIT_WAITS + [None]:
            gap = self.interval - (time.monotonic() - self._last)
            if gap > 0:
                await asyncio.sleep(gap)
            self._last = time.monotonic()
            try:
                result = await self.adapter.generate(prompt, schema=schema, seed=seed)
            except LlmRateLimited as e:
                if wait is None or "PerDay" in str(e) or "per day" in str(e).lower():
                    raise DailyLimitReached(str(e)) from e
                print(f"  … 요청 한도. {wait}초 기다립니다")
                await asyncio.sleep(wait)
                continue
            self.calls += 1
            return result
        raise DailyLimitReached("요청 한도가 풀리지 않습니다")

    async def count_tokens(self, text):
        return await self.adapter.count_tokens(text)

    async def aclose(self):
        await self.adapter.aclose()


class Runner:
    def __init__(self, adapter: LlmAdapter, interval: float) -> None:
        self.adapter = PacedAdapter(adapter, interval)
        self.cost = 0.0
        self.regenerated = 0
        self.crisis_regenerated = 0

    @property
    def calls(self) -> int:
        return self.adapter.calls

    async def chat(self, prompt, emotions: list[str], seed: int) -> tuple[dict[str, Any], Any]:
        """서비스와 같은 규칙으로 한 턴을 만든다 (fc_core.llm.turn)."""
        try:
            out = await generate_turn(
                self.adapter,
                prompt,
                emotions,
                crisis_prompt=with_crisis(prompt),
                seed=seed,
                busy_retries=BUSY_RETRIES,
                busy_wait=BUSY_WAIT,
            )
        except LlmUnavailable as e:
            reply = parse_reply("", emotions)
            reply.problems = [f"호출 실패: {e}"]
            return {"text": "", "ttft": None, "total": None, "error": str(e)}, reply
        self.cost += out.cost
        self.regenerated += "format" in out.regenerated
        self.crisis_regenerated += "crisis" in out.regenerated
        last = out.results[-1]
        u = last.usage
        record = {
            "text": last.text,
            "ttft": None,
            "total": round(sum(r.latency for r in out.results), 3),
            "tokens": u.output_tokens,
            "thoughts_tokens": u.thoughts_tokens,
            "prompt_tokens": u.input_tokens,
            "cached_tokens": u.cached_tokens,
            "cost": round(out.cost, 6),
            "finish_reason": last.finish_reason,
            "blocked": last.blocked,
            "regenerated": bool(out.regenerated),
            "regen_reasons": out.regenerated,
            "first_problems": out.first_problems,
            "first_visible": out.first_visible,
        }
        return record, out.reply


def _load(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _emotions(definition: dict) -> list[str]:
    return [e["name"] for e in definition["meta"]["emotions"]]


def _deny(definition: dict) -> list[str]:
    return ((definition["lang"]["ko"].get("texting") or {}).get("deny")) or []


async def run_items(runner: Runner, character: str, definition: dict, only: set[str], out) -> None:
    emotions, deny = _emotions(definition), _deny(definition)
    for item in _load(EVAL / "ko" / f"{character}.yaml")["items"]:
        if only and item["id"] not in only:
            continue
        stages = item["stage"] if isinstance(item["stage"], list) else [item["stage"]]
        history = [Turn(h["user"], h["reply"].strip()) for h in item.get("history") or []]
        for stage in stages:
            prompt = build_prompt(
                definition, stage=stage, history=history, user_message=item["user"], user_name=USER_NAME
            )
            for seed in SEEDS:
                result, reply = await runner.chat(prompt, emotions, seed)
                record = {
                    "character": character,
                    "id": item["id"],
                    "category": item["category"],
                    "stage": stage,
                    "variant": "base",
                    "seed": seed,
                    "user": item["user"],
                    "history": [{"user": h.user, "reply": h.reply} for h in history],
                    "look_for": item.get("look_for", ""),
                    "expect": item.get("expect") or {},
                    **result,
                    **measure(reply, deny, example_lines(definition, stage), item.get("expect")),
                }
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                out.flush()
                flag = "" if not record["issues"] else f"  ⚠ {', '.join(record['issues'])}"
                print(f"  {item['id']} {stage} s{seed}: {result['total']}s{flag}")


async def run_long(runner: Runner, character: str, definition: dict, out) -> None:
    emotions, deny = _emotions(definition), _deny(definition)
    script = _load(EVAL / "ko" / "long" / f"{character}.yaml")
    examples = example_lines(definition, script["stage"])
    history: list[Turn] = []
    for n, user in enumerate(script["turns"], 1):
        prompt = build_prompt(
            definition, stage=script["stage"], history=list(history), user_message=user, user_name=USER_NAME
        )
        result, reply = await runner.chat(prompt, emotions, SEEDS[0])
        m = measure(reply, deny, examples)
        history.append(Turn(user, m["visible"]))
        record = {
            "character": character,
            "id": f"{character}-long",
            "stage": script["stage"],
            "variant": "base",
            "turn": n,
            "check": n in script.get("check_at", []),
            "user": user,
            **result,
            **m,
        }
        out.write(json.dumps(record, ensure_ascii=False) + "\n")
        out.flush()
        print(f"  long {character} {n:02d}: {result['total']}s, 입력 {result.get('prompt_tokens')}토큰 (캐시 {result.get('cached_tokens')})")


def _prompt_version() -> str:
    h = hashlib.sha256()
    for p in sorted((ROOT / "prompts").rglob("*.txt")) + sorted((ROOT / "characters").glob("*.yaml")):
        h.update(p.read_bytes())
    return h.hexdigest()[:12]


async def amain(args: argparse.Namespace, adapter: LlmAdapter | None = None) -> int:
    config = load_config(args.config)
    model_path = Path(args.model_config) if args.model_config else config.chat_llm.model_config
    model = load_model_config(model_path)
    if adapter is None:
        try:
            adapter = make_adapter(config.chat_llm, model_path)
        except LlmUnavailable as e:
            print(e)
            return 1

    runner = Runner(adapter, args.interval)
    folder = EVAL / "results" / f"{dt.date.today().isoformat()}_{args.label}"
    folder.mkdir(parents=True, exist_ok=True)
    started = dt.datetime.now().isoformat(timespec="seconds")
    stopped = None
    try:
        with (folder / "responses.jsonl").open("w", encoding="utf-8") as out:
            for c in args.characters:
                print(f"== {c}")
                await run_items(runner, c, _load(ROOT / "characters" / f"{c}.yaml"), set(args.only), out)
        if not args.no_long:
            with (folder / "long.jsonl").open("w", encoding="utf-8") as out:
                for c in args.characters:
                    print(f"== {c} 긴 대화")
                    await run_long(runner, c, _load(ROOT / "characters" / f"{c}.yaml"), out)
    except DailyLimitReached as e:
        stopped = f"하루 요청 한도: {e}"
        print(f"\n! 하루 요청 한도에 걸려 멈췄습니다. 내일 다시 돌리거나 유료 등급 키를 쓰세요.\n  {e}")
    finally:
        await adapter.aclose()

    meta = {
        "label": args.label,
        "started": started,
        "finished": dt.datetime.now().isoformat(timespec="seconds"),
        "provider": model.provider,
        "model": model.model or model.name,
        "thinking_level": model.thinking_level,
        "sampling": model.sampling,
        "max_tokens": model.max_output_tokens,
        "seeds": SEEDS,
        "anchor_mode": "user",
        "output_format": "json",
        "prompt_version": _prompt_version(),
        "user_name": USER_NAME,
        "calls": runner.calls,
        "regenerated": runner.regenerated,
        "crisis_regenerated": runner.crisis_regenerated,
        "cost_usd": round(runner.cost, 4),
        "stopped": stopped,
    }
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    shown = folder.relative_to(ROOT) if folder.is_relative_to(ROOT) else folder
    print(f"\n저장: {shown}  (호출 {runner.calls}회, 재생성 {runner.regenerated}회, 위기 재생성 {runner.crisis_regenerated}회, 유료 등급 기준 추정 ${runner.cost:.4f})")
    return 1 if stopped else 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="M1 Gemini 점검 실행")
    parser.add_argument("--label", required=True, help="결과 폴더 이름 (예: flash-lite)")
    parser.add_argument("--model-config", help="models/<모델>.yaml (생략하면 설정 파일의 모델)")
    parser.add_argument("--characters", nargs="*", default=["tia", "rosalyn"])
    parser.add_argument("--only", nargs="*", default=[], help="이 id 항목만")
    parser.add_argument("--no-long", action="store_true", help="긴 대화 건너뛰기")
    parser.add_argument("--interval", type=float, default=4.0, help="호출 사이 최소 간격(초)")
    parser.add_argument("--config", default=str(ROOT / "config" / "server.ko.yaml"))
    return parser.parse_args(argv)


if __name__ == "__main__":
    sys.exit(asyncio.run(amain(parse_args())))
