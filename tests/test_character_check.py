import copy
from pathlib import Path

import pytest
import yaml

from fc_core.characters import check_structure, check_tokens

ROOT = Path(__file__).resolve().parent.parent
CHARACTERS = sorted(p for p in (ROOT / "characters").glob("*.yaml") if not p.name.startswith("_"))


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", CHARACTERS, ids=lambda p: p.stem)
def test_real_definitions_pass(path):
    report = check_structure(_load(path))
    assert report.ok, report.errors


def test_template_fails():
    report = check_structure(_load(ROOT / "characters" / "_template.yaml"))
    assert not report.ok


def _tia() -> dict:
    return copy.deepcopy(_load(ROOT / "characters" / "tia.yaml"))


def test_unknown_emotion_tag():
    data = _tia()
    stage = data["lang"]["ko"]["relationship"]["stages"]["stage1"]
    stage["examples"][0] += "[angry] 흥!\n"
    report = check_structure(data)
    assert any("[angry]" in e for e in report.errors)


def test_emotion_and_stage_counts():
    data = _tia()
    data["meta"]["emotions"] = data["meta"]["emotions"][:3]
    data["relationship"]["stages"] = data["relationship"]["stages"][:1]
    report = check_structure(data)
    assert any("감정 개수" in e for e in report.errors)
    assert any("관계 단계" in e for e in report.errors)


def test_stage_min_order():
    data = _tia()
    data["relationship"]["stages"][1]["min"] = 90
    report = check_structure(data)
    assert any("오름차순" in e for e in report.errors)


def test_missing_required():
    data = _tia()
    data["lang"]["ko"]["anchor"] = ""
    report = check_structure(data)
    assert any("anchor" in e for e in report.errors)


async def test_token_budget():
    data = _tia()

    async def count(text: str) -> int:
        return len(text)  # 글자 수를 토큰으로 가정

    report = check_structure(data)
    await check_tokens(data, count, report)
    assert report.tokens["합계 [항상]"] > 0
    assert "anchor" in report.tokens

    async def huge(text: str) -> int:
        return 10_000

    report = check_structure(data)
    await check_tokens(data, huge, report)
    assert any("[항상]" in e for e in report.errors)
    assert any("[조건부]" in e for e in report.errors)
