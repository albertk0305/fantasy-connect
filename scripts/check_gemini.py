"""Gemini 연결 확인 (M1).

  uv run python scripts/check_gemini.py                 # 설정의 모델로 한 번 호출
  uv run python scripts/check_gemini.py --model-config models/gemini-3.6-flash.yaml

API 키는 config/server.ko.local.yaml 의 chat_llm.api_key.
응답 시간, 토큰 수(입력·캐시·출력·추론), 추정 비용, JSON 형식 검증 결과를 보여준다.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import yaml

from fc_core.config import load_config
from fc_core.llm import LlmUnavailable, make_adapter
from fc_core.llm.turn import generate_turn
from fc_core.prompt import build_prompt, with_crisis

ROOT = Path(__file__).resolve().parent.parent


async def main() -> int:
    parser = argparse.ArgumentParser(description="Gemini 연결 확인")
    parser.add_argument("--model-config")
    parser.add_argument("--character", default="tia")
    parser.add_argument("--message", default="안녕! 오늘 뭐 했어?")
    parser.add_argument("--config", default=str(ROOT / "config" / "server.ko.yaml"))
    args = parser.parse_args()

    config = load_config(args.config)
    try:
        adapter = make_adapter(config.chat_llm, args.model_config)
    except LlmUnavailable as e:
        print(e)
        return 1

    data = yaml.safe_load((ROOT / "characters" / f"{args.character}.yaml").read_text(encoding="utf-8"))
    emotions = [e["name"] for e in data["meta"]["emotions"]]
    stage = next(iter(data["lang"]["ko"]["relationship"]["stages"]))
    prompt = build_prompt(data, stage=stage, history=[], user_message=args.message, user_name="하루")
    try:
        out = await generate_turn(adapter, prompt, emotions, crisis_prompt=with_crisis(prompt))
    except LlmUnavailable as e:
        print(f"호출 실패: {e}")
        return 1
    finally:
        await adapter.aclose()

    reply, result = out.reply, out.results[-1]
    u = result.usage
    print(f"모델: {adapter.model_name}")
    print(f"응답 시간: {result.latency}s, 종료 이유: {result.finish_reason}, 막힘: {result.blocked}")
    print(f"토큰: 입력 {u.input_tokens} (캐시 {u.cached_tokens}), 출력 {u.output_tokens}, 추론 {u.thoughts_tokens}")
    if result.cost is not None:
        print(f"추정 비용 (유료 등급 기준): ${out.cost:.5f}  (1,000턴이면 약 ${out.cost * 1000:.2f})")
    if out.regenerated:
        print(f"다시 생성: {out.regenerated}")
    print("\n" + (reply.visible or result.text))
    print(f"\n평가: {reply.eval_dict()}  표시: {reply.flags_dict()}")
    if reply.problems:
        print(f"⚠ {', '.join(reply.problems)}")
    return 1 if reply.retry else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
