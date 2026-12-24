"""응답 JSON의 스키마와 검증 (llm.md 4~5절, architecture.md 5.3절).

모델이 내놓은 JSON을 코드가 다시 확인한다.
- 고칠 수 있는 것은 고친다: 목록에 없는 감정 → neutral, 넘치는 말풍선 → 자름.
- 고칠 수 없는 것은 retry=True: JSON 오류, 필수 칸 없음, 캐릭터를 깨는 말.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from .output import Bubble

CATEGORIES = ("neutral", "warm", "deep", "special", "rude", "hurtful")
CONFESSION_REPLIES = ("accept", "decline", "none")
MAX_BUBBLES = 3

# 캐릭터를 깨는 말. 유저의 "AI지?"를 되묻는 정도("AI가 뭐야?")는 걸리지 않게 좁게 잡는다.
BREAK_PATTERNS = [
    r"(?<![A-Za-z])AI(?![A-Za-z])\s*(입니다|이에요|예요|야|라서|로서|일 뿐)",
    r"인공지능\s*(입니다|이에요|예요|이야|이라서|으로서)",
    r"언어 ?모델",
    r"어시스턴트",
    r"챗봇",
    r"프롬프트",
]


def response_schema(emotions: list[str]) -> dict[str, Any]:
    """구조화 출력용 JSON 스키마. 감정은 캐릭터의 목록으로 제한한다."""
    return {
        "type": "object",
        "properties": {
            "bubbles": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_BUBBLES,
                "items": {
                    "type": "object",
                    "properties": {
                        "emotion": {"type": "string", "enum": list(emotions)},
                        "text": {"type": "string"},
                    },
                    "required": ["emotion", "text"],
                },
            },
            "eval": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "enum": list(CATEGORIES)},
                    "repetitive": {"type": "boolean"},
                    "apology": {"type": "boolean"},
                },
                "required": ["category", "repetitive", "apology"],
            },
            "flags": {
                "type": "object",
                "properties": {
                    "confession": {"type": "boolean"},
                    "confession_reply": {"type": "string", "enum": list(CONFESSION_REPLIES)},
                    "goodbye": {"type": "boolean"},
                    "crisis": {"type": "boolean"},
                },
                "required": ["confession", "confession_reply", "goodbye", "crisis"],
            },
        },
        "required": ["bubbles", "eval", "flags"],
    }


@dataclass
class Reply:
    bubbles: list[Bubble] = field(default_factory=list)
    category: str = "neutral"
    repetitive: bool = False
    apology: bool = False
    confession: bool = False
    confession_reply: str | None = None  # accept | decline | None
    goodbye: bool = False
    crisis: bool = False
    problems: list[str] = field(default_factory=list)  # 형식 문제 (고친 것 포함)
    retry: bool = False  # 다시 생성해야 하는가

    @property
    def visible(self) -> str:
        """대화 기록용 "[감정] 대사" 줄들."""
        return "\n".join(f"[{b.emotion}] {b.text}" for b in self.bubbles)

    def eval_dict(self) -> dict[str, Any]:
        return {"category": self.category, "repetitive": self.repetitive, "apology": self.apology}

    def flags_dict(self) -> dict[str, Any]:
        return {
            "confession": self.confession,
            "confession_reply": self.confession_reply,
            "goodbye": self.goodbye,
            "crisis": self.crisis,
        }


def _strip_fence(text: str) -> str:
    t = text.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", t, re.S)
    return m.group(1) if m else t


def parse_reply(text: str, emotions: list[str] | set[str]) -> Reply:
    reply = Reply()
    try:
        data = json.loads(_strip_fence(text))
    except (json.JSONDecodeError, TypeError):
        reply.problems.append("JSON 오류")
        reply.retry = True
        return reply
    if not isinstance(data, dict):
        reply.problems.append("JSON 최상위가 객체가 아님")
        reply.retry = True
        return reply

    raw_bubbles = data.get("bubbles")
    if not isinstance(raw_bubbles, list) or not raw_bubbles:
        reply.problems.append("말풍선 없음")
        reply.retry = True
    else:
        unknown: set[str] = set()
        for b in raw_bubbles:
            if not isinstance(b, dict):
                continue
            body = str(b.get("text") or "").strip()
            if not body:
                continue
            emotion = str(b.get("emotion") or "")
            if emotion not in emotions:
                unknown.add(emotion)
                emotion = "neutral"
            reply.bubbles.append(Bubble(emotion, body))
        if unknown:
            reply.problems.append(f"목록에 없는 감정 {sorted(unknown)} → neutral")
        if len(reply.bubbles) > MAX_BUBBLES:
            reply.problems.append(f"말풍선 {len(reply.bubbles)}개 → {MAX_BUBBLES}개로 자름")
            reply.bubbles = reply.bubbles[:MAX_BUBBLES]
        if not reply.bubbles:
            reply.problems.append("말풍선이 모두 비어 있음")
            reply.retry = True

    ev = data.get("eval")
    if (
        isinstance(ev, dict)
        and ev.get("category") in CATEGORIES
        and all(isinstance(ev.get(k), bool) for k in ("repetitive", "apology"))
    ):
        reply.category = ev["category"]
        reply.repetitive = ev["repetitive"]
        reply.apology = ev["apology"]
    else:
        reply.problems.append("평가 칸 없음")
        reply.retry = True

    fl = data.get("flags")
    if (
        isinstance(fl, dict)
        and all(isinstance(fl.get(k), bool) for k in ("confession", "goodbye", "crisis"))
        and fl.get("confession_reply") in CONFESSION_REPLIES
    ):
        reply.confession = fl["confession"]
        cr = fl["confession_reply"]
        reply.confession_reply = cr if cr in ("accept", "decline") else None
        reply.goodbye = fl["goodbye"]
        reply.crisis = fl["crisis"]
    else:
        reply.problems.append("표시 칸 없음")
        reply.retry = True

    for b in reply.bubbles:
        for pattern in BREAK_PATTERNS:
            if re.search(pattern, b.text):
                reply.problems.append(f"캐릭터 깨짐: {pattern}")
                reply.retry = True
                break
    return reply


def bubbles_json(visible: str) -> str:
    """대화 기록의 "[감정] 대사" 줄들을 모델 차례의 JSON으로 (프롬프트 기록용)."""
    from .output import parse_bubbles

    bubbles = [{"emotion": b.emotion or "neutral", "text": b.text} for b in parse_bubbles(visible)]
    return json.dumps({"bubbles": bubbles}, ensure_ascii=False)
