"""대화 한 턴 생성: 호출 → 검증 → 필요하면 다시 생성 (architecture.md 5.3절, safety.md 4절).

1. 서버 쪽 일시 오류(5xx)는 잠깐 기다렸다가 다시 부른다.
2. 형식 오류나 캐릭터 깨짐이면 한 번 다시 생성한다.
3. 위기 표시가 켜졌으면 위기 지시를 더해 한 번 다시 생성한다.
   (위기는 응답과 같은 호출에서 알게 되므로, 첫 응답에 위기 지시가 없었을 수 있다)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from .base import LlmAdapter, LlmBusy, LlmResult, Prompt
from .reply import Reply, parse_reply, response_schema


@dataclass
class TurnOutcome:
    reply: Reply
    results: list[LlmResult] = field(default_factory=list)  # 이 턴의 모든 호출
    regenerated: list[str] = field(default_factory=list)  # 다시 생성한 이유: format, crisis
    first_problems: list[str] = field(default_factory=list)  # 형식 재생성 전 문제
    first_visible: str | None = None  # 위기 재생성 전 응답

    @property
    def ok(self) -> bool:
        return not self.reply.retry

    @property
    def cost(self) -> float:
        return sum(r.cost or 0.0 for r in self.results)


async def _call(adapter, prompt, schema, seed, busy_retries, busy_wait) -> LlmResult:
    for attempt in range(busy_retries + 1):
        try:
            return await adapter.generate(prompt, schema=schema, seed=seed)
        except LlmBusy:
            if attempt == busy_retries:
                raise
            await asyncio.sleep(busy_wait * (attempt + 1))
    raise AssertionError("unreachable")


async def generate_turn(
    adapter: LlmAdapter,
    prompt: Prompt,
    emotions: list[str],
    *,
    crisis_prompt: Prompt | None = None,
    seed: int | None = None,
    busy_retries: int = 1,
    busy_wait: float = 2.0,
) -> TurnOutcome:
    """crisis_prompt: 위기 지시를 더한 같은 프롬프트 (fc_core.prompt.with_crisis)."""
    schema = response_schema(emotions)
    out = TurnOutcome(reply=Reply())

    def next_seed(n: int) -> int | None:
        return None if seed is None else seed + n

    result = await _call(adapter, prompt, schema, seed, busy_retries, busy_wait)
    out.results.append(result)
    reply = parse_reply(result.text, emotions)
    if reply.retry:
        out.regenerated.append("format")
        out.first_problems = reply.problems
        result = await _call(adapter, prompt, schema, next_seed(100), busy_retries, busy_wait)
        out.results.append(result)
        reply = parse_reply(result.text, emotions)

    if reply.crisis and not reply.retry and crisis_prompt is not None:
        out.regenerated.append("crisis")
        out.first_visible = reply.visible
        result = await _call(adapter, crisis_prompt, schema, next_seed(200), busy_retries, busy_wait)
        out.results.append(result)
        second = parse_reply(result.text, emotions)
        if not second.retry:
            second.crisis = True  # 위기 판단은 첫 응답을 따른다
            reply = second

    out.reply = reply
    return out
