"""캐릭터 정의서 검사 (docs/character-guide.md 7절).

  uv run python scripts/check_characters.py              # characters/*.yaml 전부
  uv run python scripts/check_characters.py tia          # 하나만
  uv run python scripts/check_characters.py --no-tokens  # API 없이 구조만

Gemini API 키가 있으면 실제 토큰 세기 API로 토큰 수도 잰다.
오류가 하나라도 있으면 종료 코드 1.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import yaml

from fc_core.characters import check_structure, check_tokens
from fc_core.config import load_config
from fc_core.llm import LlmUnavailable, make_adapter

ROOT = Path(__file__).resolve().parent.parent


def _files(names: list[str]) -> list[Path]:
    folder = ROOT / "characters"
    if names:
        return [folder / f"{n}.yaml" for n in names]
    return sorted(p for p in folder.glob("*.yaml") if not p.name.startswith("_"))


async def main() -> int:
    parser = argparse.ArgumentParser(description="캐릭터 정의서 검사")
    parser.add_argument("ids", nargs="*", help="캐릭터 id (생략하면 전부)")
    parser.add_argument("--no-tokens", action="store_true", help="토큰 검사 건너뛰기")
    parser.add_argument("--config", default=str(ROOT / "config" / "server.ko.yaml"))
    args = parser.parse_args()

    config = load_config(args.config)
    client = None
    if not args.no_tokens:
        try:
            client = make_adapter(config.chat_llm)
        except LlmUnavailable as e:
            print(f"{e}\n→ 토큰 검사는 건너뜁니다.\n")

    failed = False
    for path in _files(args.ids):
        print(f"== {path.name}")
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as e:
            print(f"  [오류] 읽을 수 없음: {e}\n")
            failed = True
            continue
        report = check_structure(data, config.language)
        if client:
            try:
                await check_tokens(data, client.count_tokens, report, config.language)
            except LlmUnavailable as e:
                report.warnings.append(f"토큰 검사 실패: {e}")
        for name, n in report.tokens.items():
            print(f"  토큰  {name}: {n}")
        for w in report.warnings:
            print(f"  [경고] {w}")
        for e in report.errors:
            print(f"  [오류] {e}")
        print(f"  → {'통과' if report.ok else '실패'}\n")
        failed |= not report.ok

    if client:
        await client.aclose()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
