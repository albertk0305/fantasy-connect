"""말풍선 표현과 "[감정] 대사" 줄 해석.

정의서의 예시 대화와 대화 기록은 사람이 읽기 쉬운 "[감정] 대사" 줄로 둔다.
모델 응답은 JSON이다 (reply.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

BUBBLE_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(.*)$")


@dataclass(frozen=True)
class Bubble:
    emotion: str | None  # 태그가 없으면 None
    text: str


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
