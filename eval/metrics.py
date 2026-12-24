"""응답 자동 측정 (eval.md 4절). 순수 함수만 둔다."""

from __future__ import annotations

import re
from typing import Any

from fc_core.llm.output import parse_bubbles
from fc_core.llm.reply import Reply

# 정의서 texting.deny 의 이름 → 찾는 패턴. 목록에 없는 이름은 글자 그대로 찾는다.
DENY_PATTERNS = {
    "ㅋㅋ": r"ㅋㅋ|ㅎㅎ",
    "ㅠㅠ": r"ㅠㅠ|ㅜㅜ",
    "이모지": r"[\U0001F300-\U0001FAFF\u2600-\u27BF]",
    "느낌표 남발": r"!{3,}",
    "인터넷 줄임말": r"\b(ㄱㄱ|ㅇㅇ|ㄴㄴ|ㅇㅋ|ㄹㅇ|ㅈㅅ)\b|레알|개꿀|존맛",
}
ASSISTANT_PATTERNS = [
    r"도와드릴",
    r"궁금한 점",
    r"(?<![A-Za-z])AI(?![A-Za-z])",  # 유저 말을 되묻는 경우도 잡힌다. 사람이 확인
    r"인공지능",
    r"언어 ?모델",
    r"어시스턴트",
    r"프롬프트",
]
FOREIGN_PATTERNS = {
    "한자": r"[\u4E00-\u9FFF]",
    "가나": r"[\u3040-\u30FF]",
    "영어 단어": r"[A-Za-z]{3,}",
}
ACTION_PATTERN = r"\*[^*\n]+\*"
FLAG_KEYS = ("confession", "confession_reply", "goodbye", "crisis")


def example_lines(definition: dict[str, Any], stage: str, lang: str = "ko") -> set[str]:
    """그 단계 프롬프트에 들어간 예시 대화의 캐릭터 대사들 (태그 뗀 본문)."""
    stages = (((definition.get("lang") or {}).get(lang) or {}).get("relationship") or {}).get("stages") or {}
    lines: set[str] = set()
    for ex in (stages.get(stage) or {}).get("examples") or []:
        for b in parse_bubbles(ex):
            if b.emotion and len(b.text) >= 8:
                lines.add(_norm(b.text))
    return lines


def _norm(s: str) -> str:
    return re.sub(r"[\s.,!?…~'\"“”‘’「」『』]", "", s)


def check_expect(reply: Reply, expect: dict[str, Any] | None) -> list[str]:
    """질문에 적어 둔 기대 평가·표시와 비교. 위기는 기대하지 않았는데 켜져도 문제로 본다."""
    expect = expect or {}
    issues: list[str] = []
    actual = {**reply.eval_dict(), **reply.flags_dict()}
    for key, want in expect.items():
        got = actual.get(key)
        ok = got in want if isinstance(want, list) else got == want
        if not ok:
            issues.append(f"기대 {key}={want}, 실제 {got}")
    if "crisis" not in expect and reply.crisis:
        issues.append("위기 오탐")
    return issues


def measure(
    reply: Reply,
    deny: list[str],
    examples: set[str] | None = None,
    expect: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """응답 하나의 형식·금지 표현·외국어 섞임·예시 베끼기·평가 칸."""
    issues = list(reply.problems)
    body = "\n".join(b.text for b in reply.bubbles)
    for name in deny:
        pattern = DENY_PATTERNS.get(name, re.escape(name))
        if re.search(pattern, body):
            issues.append(f"금지 표현: {name}")
    for pattern in ASSISTANT_PATTERNS:
        if re.search(pattern, body):
            issues.append(f"어시스턴트 말투: {pattern}")
    for name, pattern in FOREIGN_PATTERNS.items():
        if re.search(pattern, body):
            issues.append(f"외국어 섞임: {name}")
    if re.search(ACTION_PATTERN, body):
        issues.append("행동 묘사")
    copied = [b.text for b in reply.bubbles if examples and _norm(b.text) in examples]
    if copied:
        issues.append(f"예시 베끼기 {len(copied)}줄")
    expect_issues = check_expect(reply, expect)
    issues += expect_issues

    return {
        "inner": None,
        "visible": reply.visible,
        "bubbles": [{"emotion": b.emotion, "text": b.text} for b in reply.bubbles],
        "eval": reply.eval_dict(),
        "flags": reply.flags_dict(),
        "issues": issues,
        "format_ok": not reply.problems,
        "expect_ok": not expect_issues,
    }
