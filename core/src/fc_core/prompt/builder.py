"""프롬프트 조립 (M1 점검용 최소판, llm.md 3절).

순서: 공통 규칙 → 캐릭터 [항상] → 관계 단계 [조건부] → 최근 대화 → anchor + 새 메시지.
잘 안 바뀌는 것을 앞에 두어 Gemini 암시적 캐시가 계속 맞게 한다.
상황(시각, 경과 시간), 기억, 관계 상태는 M2 이후에 더한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..llm.base import Message, Prompt
from ..llm.reply import bubbles_json

ROOT = Path(__file__).resolve().parents[4]
PROMPTS = ROOT / "prompts"


@dataclass(frozen=True)
class Turn:
    user: str
    reply: str  # 캐릭터의 말풍선들, "[감정] 대사" 줄 형식


def _read(lang: str, name: str) -> str:
    return (PROMPTS / lang / f"{name}.txt").read_text(encoding="utf-8").strip()


def _lines(title: str, items: list[str]) -> str:
    body = "\n".join(f"- {i}" for i in items if i)
    return f"[{title}]\n{body}" if body else ""


def _fill(text: str, user_name: str) -> str:
    return text.replace("{user_name}", user_name)


def render_character(data: dict[str, Any], lang: str = "ko") -> str:
    """정의서의 [항상] 부분을 프롬프트 텍스트로."""
    ident = data.get("identity") or {}
    pers = data.get("personality") or {}
    know = data.get("knowledge") or {}
    lk = (data.get("lang") or {}).get(lang) or {}
    texting = lk.get("texting") or {}
    defl = lk.get("deflection") or {}

    parts = [
        _lines(
            "캐릭터",
            [
                f"이름: {ident.get('name', '')}, 나이: {ident.get('age', '')}",
                f"외모: {ident.get('appearance', '')}",
                f"배경: {ident.get('background', '')}",
                f"유저와 연결된 경위: {ident.get('connection', '')}",
            ],
        ),
        _lines("성격", list(pers.get("traits") or []) + list(pers.get("patterns") or [])),
        _lines(
            "아는 것",
            [f"{n['name']}: {n['desc']}" for n in know.get("proper_nouns") or []]
            + [f"모름: {u}" for u in know.get("unknown_defaults") or []],
        ),
        _lines(
            "말투",
            [
                lk.get("speech", ""),
                f"써도 되는 것: {', '.join(texting.get('allow') or [])}" if texting.get("allow") else "",
                f"쓰지 않는 것: {', '.join(texting.get('deny') or [])}" if texting.get("deny") else "",
                f"금지: {', '.join(lk.get('forbidden') or [])}" if lk.get("forbidden") else "",
            ],
        ),
        _lines(
            "모르는 것을 피하는 법",
            [defl.get("rule", "")] + [f"예: {e}" for e in defl.get("examples") or []],
        ),
        _lines("선 긋기", [lk.get("safety", "")]),
    ]
    return "\n\n".join(p for p in parts if p)


def render_stage(data: dict[str, Any], stage: str, user_name: str, lang: str = "ko") -> str:
    """현재 관계 단계 [조건부]."""
    lk = (data.get("lang") or {}).get(lang) or {}
    st = ((lk.get("relationship") or {}).get("stages") or {}).get(stage)
    if not st:
        raise KeyError(f"정의서에 단계가 없습니다: {stage}")
    head = _lines(
        "지금 관계",
        [
            f"단계: {st.get('name', '')}",
            f"유저를 부르는 말: {_fill(st.get('call_user', ''), user_name)}",
            f"말투: {st.get('speech', '')}",
            f"태도: {st.get('attitude', '')}",
        ],
    )
    examples = [_fill(e.strip(), user_name) for e in st.get("examples") or []]
    if examples:
        head += "\n\n[대화 예시 (말투와 형식 참고용. 그대로 따라 하지 않는다)]\n" + "\n\n".join(examples)
    return head


def build_prompt(
    data: dict[str, Any],
    *,
    stage: str,
    history: list[Turn],
    user_message: str,
    user_name: str,
    lang: str = "ko",
) -> Prompt:
    """공급자와 무관한 Prompt 를 만든다.

    - 지난 캐릭터 차례는 응답과 같은 JSON 모양({"bubbles": [...]})으로 넣는다.
    - anchor는 마지막 유저 메시지 앞에 붙인다 (Gemini에는 대화 중간 system 메시지가 없다).
    """
    emotions = ", ".join(e["name"] for e in data["meta"]["emotions"])
    common = _read(lang, "common").replace("{emotions}", emotions)
    system = "\n\n".join(
        [common, render_character(data, lang), render_stage(data, stage, user_name, lang)]
    )
    messages: list[Message] = []
    for t in history:
        messages.append(Message("user", t.user))
        messages.append(Message("model", bubbles_json(t.reply)))

    anchor = (((data.get("lang") or {}).get(lang) or {}).get("anchor") or "").strip()
    text = f"(잊지 말 것: {anchor})\n\n{user_message}" if anchor else user_message
    messages.append(Message("user", text))
    return Prompt(system=system, messages=messages)


def with_crisis(prompt: Prompt, lang: str = "ko") -> Prompt:
    """위기 대응 지시를 더한 프롬프트 (safety.md 4절). 위기 표시가 켜진 턴을 다시 생성할 때 쓴다."""
    return Prompt(system=prompt.system + "\n\n" + _read(lang, "crisis"), messages=prompt.messages)
