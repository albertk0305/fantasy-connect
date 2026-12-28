"""캐릭터 정의서 검사 (docs/character-guide.md 7절).

구조 검사는 순수 함수라 API 없이 돌아간다.
토큰 수는 프롬프트 조립기가 생기기 전까지 섹션을 YAML 텍스트로 덤프해 잰다 (근사치).
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import yaml

EMOTION_RANGE = (7, 10)
STAGE_RANGE = (3, 5)
# 분량 예산은 docs/character-guide.md 3절 (D46: Gemini 전환 후 넉넉하게)
EXAMPLE_RANGE = (6, 8)
ALWAYS_BUDGET = 2500
CONDITIONAL_BUDGET = 1000
ANCHOR_RANGE = (20, 40)

# M1 최소판에서 반드시 채워야 하는 항목. 나머지(장면, 일정, 서운함, 연인, 고백)는 M4 전까지 경고만 낸다.
REQUIRED = [
    "meta.id",
    "meta.emotions",
    "identity.name",
    "identity.age",
    "identity.background",
    "identity.connection",
    "personality.traits",
    "relationship.stages",
    "lang.{lang}.speech",
    "lang.{lang}.safety",
    "lang.{lang}.anchor",
]
LATER = [
    "meta.schedule",
    "lang.{lang}.relationship.hurt",
    "lang.{lang}.relationship.lover",
    "lang.{lang}.relationship.confession",
    "lang.{lang}.scenes.first_meeting",
    "lang.{lang}.scenes.greetings",
    "lang.{lang}.scenes.gauge",
    "lang.{lang}.scenes.goodbye",
]
STAGE_FIELDS = ["name", "call_user", "speech", "attitude"]
ALWAYS_LANG_KEYS = ["speech", "texting", "forbidden", "deflection", "safety", "anchor"]

TAG_RE = re.compile(r"^\s*\[([^\]]+)\]")


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    tokens: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def _get(data: Any, dotted: str) -> Any:
    cur = data
    for key in dotted.split("."):
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def _empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return not value or all(_empty(v) for v in (value.values() if isinstance(value, dict) else value))
    return False


def _text_blocks(lang: dict[str, Any]) -> list[tuple[str, str]]:
    """감정 태그가 들어가는 텍스트 (예시 대화, 장면)를 (위치, 텍스트)로 모은다."""
    blocks: list[tuple[str, str]] = []
    stages = _get(lang, "relationship.stages") or {}
    for sid, stage in stages.items():
        for i, ex in enumerate((stage or {}).get("examples") or [], 1):
            blocks.append((f"{sid} 예시 {i}", ex or ""))

    def walk(node: Any, where: str) -> None:
        if isinstance(node, str):
            blocks.append((where, node))
        elif isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{where}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node, 1):
                walk(v, f"{where}[{i}]")

    walk(lang.get("scenes") or {}, "scenes")
    return blocks


def check_structure(data: dict[str, Any], lang_code: str = "ko") -> Report:
    report = Report()
    if not isinstance(data, dict):
        report.errors.append("정의서 최상위가 매핑이 아닙니다")
        return report

    for path in REQUIRED:
        if _empty(_get(data, path.format(lang=lang_code))):
            report.errors.append(f"필수 항목이 비어 있음: {path.format(lang=lang_code)}")
    for path in LATER:
        if _empty(_get(data, path.format(lang=lang_code))):
            report.warnings.append(f"아직 비어 있음 (M4 전 작성): {path.format(lang=lang_code)}")

    # 감정
    emotions = _get(data, "meta.emotions") or []
    names = [e.get("name") for e in emotions if isinstance(e, dict)]
    if len(names) != len(set(names)):
        report.errors.append("감정 이름이 중복됨")
    lo, hi = EMOTION_RANGE
    if not lo <= len(names) <= hi:
        report.errors.append(f"감정 개수 {len(names)}개 (허용 {lo}~{hi})")
    for n in names:
        if not isinstance(n, str) or not re.fullmatch(r"[a-z_]+", n):
            report.errors.append(f"감정 이름은 영문 소문자여야 함: {n!r}")
    emotion_set = set(names)

    # 단계 (코드 쪽)
    stages = _get(data, "relationship.stages") or []
    lo, hi = STAGE_RANGE
    if not lo <= len(stages) <= hi:
        report.errors.append(f"관계 단계 {len(stages)}개 (허용 {lo}~{hi})")
    mins = [s.get("min") for s in stages if isinstance(s, dict)]
    if mins and mins[0] != 0:
        report.errors.append("첫 단계의 min은 0이어야 함")
    if any(not isinstance(m, int) for m in mins) or mins != sorted(set(mins)):
        report.errors.append(f"단계 min 값은 겹치지 않는 오름차순 정수여야 함: {mins}")
    stage_ids = [s.get("id") for s in stages if isinstance(s, dict)]

    # 단계 (언어 쪽)
    lang = _get(data, f"lang.{lang_code}") or {}
    lang_stages = _get(lang, "relationship.stages") or {}
    for sid in lang_stages:
        if sid not in stage_ids:
            report.errors.append(f"lang.{lang_code}.relationship.stages.{sid} 가 relationship.stages에 없음")
    for sid in stage_ids:
        stage = lang_stages.get(sid)
        if not stage:
            report.warnings.append(f"{sid}: 아직 작성 안 됨 (M4 전 작성)")
            continue
        for f in STAGE_FIELDS:
            if _empty(stage.get(f)):
                report.errors.append(f"{sid}.{f} 가 비어 있음")
        n = len(stage.get("examples") or [])
        lo, hi = EXAMPLE_RANGE
        if not lo <= n <= hi:
            report.warnings.append(f"{sid}: 예시 {n}개 (권장 {lo}~{hi})")

    # 감정 태그
    for where, text in _text_blocks(lang):
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            m = TAG_RE.match(stripped)
            if m:
                if m.group(1) not in emotion_set:
                    report.errors.append(f"{where}: 목록에 없는 감정 태그 [{m.group(1)}]")
            elif where.startswith("stage") and not stripped.startswith("유저:"):
                report.warnings.append(f"{where}: 감정 태그 없는 줄: {stripped[:30]}")

    return report


def _dump(value: Any) -> str:
    return yaml.safe_dump(value, allow_unicode=True, sort_keys=False, width=1000)


def token_sections(data: dict[str, Any], lang_code: str = "ko") -> dict[str, str]:
    """토큰을 잴 섹션별 텍스트. 키 접두사 always./cond. 로 예산을 나눈다."""
    lang = _get(data, f"lang.{lang_code}") or {}
    sections: dict[str, str] = {}
    for key in ("identity", "personality", "knowledge"):
        if data.get(key):
            sections[f"always.{key}"] = _dump(data[key])
    for key in ALWAYS_LANG_KEYS:
        if lang.get(key):
            sections[f"always.lang.{key}"] = _dump(lang[key])
    for sid, stage in (_get(lang, "relationship.stages") or {}).items():
        if stage:
            sections[f"cond.stage.{sid}"] = _dump(stage)
    return sections


async def check_tokens(
    data: dict[str, Any],
    count: Callable[[str], Awaitable[int]],
    report: Report,
    lang_code: str = "ko",
) -> None:
    """실제 토크나이저로 섹션별 토큰을 재고 예산을 확인한다.

    조건부는 프롬프트에 현재 단계 하나만 들어가므로 가장 큰 단계로 잰다.
    """
    for name, text in token_sections(data, lang_code).items():
        report.tokens[name] = await count(text)

    always = sum(v for k, v in report.tokens.items() if k.startswith("always."))
    stages = [v for k, v in report.tokens.items() if k.startswith("cond.stage.")]
    cond = max(stages, default=0)
    report.tokens["합계 [항상]"] = always
    report.tokens["합계 [조건부] (가장 큰 단계)"] = cond
    if always > ALWAYS_BUDGET:
        report.errors.append(f"[항상] {always} 토큰 > 예산 {ALWAYS_BUDGET}")
    if cond > CONDITIONAL_BUDGET:
        report.errors.append(f"[조건부] {cond} 토큰 > 예산 {CONDITIONAL_BUDGET}")

    anchor = _get(data, f"lang.{lang_code}.anchor")
    if anchor:
        n = await count(anchor)
        report.tokens["anchor"] = n
        lo, hi = ANCHOR_RANGE
        if not lo <= n <= hi:
            report.warnings.append(f"anchor {n} 토큰 (권장 {lo}~{hi})")
