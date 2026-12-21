"""모델 출력 해석: 숨긴 속마음 줄과 감정 태그 말풍선 (llm.md 4~5절)."""

from __future__ import annotations

import re
from dataclasses import dataclass

INNER_RE = re.compile(r"^\s*\(속마음\s*:\s*(.*?)\)\s*$")
BUBBLE_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(.*)$")


@dataclass(frozen=True)
class Bubble:
    emotion: str | None  # 태그가 없으면 None
    text: str


def split_inner(text: str) -> tuple[str | None, str]:
    """첫 줄이 (속마음: …)이면 떼어 낸다. (속마음, 나머지)를 돌려준다."""
    lines = text.lstrip("\n").split("\n", 1)
    m = INNER_RE.match(lines[0])
    if not m:
        return None, text.strip()
    rest = lines[1] if len(lines) > 1 else ""
    return m.group(1).strip(), rest.strip()


def parse_bubbles(text: str) -> list[Bubble]:
    """한 줄이 말풍선 하나. 줄 앞의 [감정] 태그를 떼어 낸다. 빈 줄은 무시."""
    bubbles: list[Bubble] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        m = BUBBLE_RE.match(line)
        if m:
            bubbles.append(Bubble(m.group(1).strip(), m.group(2).strip()))
        else:
            bubbles.append(Bubble(None, line.strip()))
    return bubbles
