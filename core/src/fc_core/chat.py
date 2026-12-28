"""대화 한 턴 처리 (architecture.md 6절, M2 최소판).

M2에서 하는 것: 최근 대화 조회 → 프롬프트 조립 → generate_turn → 저장.
세션, 마력 게이지, 하루 사용량 제한, 관계 반영, 기억은 M4~M7에서 더한다.
관계 단계는 M5 전까지 개발자가 디버그 화면에서 고른다.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from dataclasses import asdict
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

from .db import Database, TurnLog
from .llm.base import LlmAdapter
from .llm.turn import generate_turn
from .prompt.builder import PROMPTS, ROOT, Turn, build_prompt, with_crisis

CHARACTERS = ROOT / "characters"


class TurnFailed(RuntimeError):
    """다시 생성해도 쓸 수 있는 응답을 얻지 못함. 화면에는 세계관 안의 문구로."""


class UnknownCharacter(KeyError):
    pass


def load_characters(folder: Path = CHARACTERS) -> dict[str, dict[str, Any]]:
    """characters/*.yaml (밑줄로 시작하는 틀은 뺀다)."""
    out: dict[str, dict[str, Any]] = {}
    for path in sorted(folder.glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        data["_source"] = path.read_text(encoding="utf-8")
        out[data["meta"]["id"]] = data
    return out


def stage_ids(data: dict[str, Any]) -> list[str]:
    return [s["id"] for s in (data.get("relationship") or {}).get("stages") or []]


def stage_names(data: dict[str, Any], lang: str) -> dict[str, str]:
    stages = (((data.get("lang") or {}).get(lang) or {}).get("relationship") or {}).get(
        "stages"
    ) or {}
    return {sid: (stages.get(sid) or {}).get("name", sid) for sid in stage_ids(data)}


def _bubbles(content: str) -> list[dict[str, str]]:
    return json.loads(content)["bubbles"]


def _visible(bubbles: list[dict[str, str]]) -> str:
    return "\n".join(f"[{b['emotion']}] {b['text']}" for b in bubbles)


class ChatService:
    def __init__(
        self,
        db: Database,
        adapter: LlmAdapter | None,
        *,
        lang: str = "ko",
        history_turns: int = 30,
        user_timezone: str = "Asia/Seoul",
        characters: dict[str, dict[str, Any]] | None = None,
        default_user_name: str = "하루",
    ):
        self.db = db
        self.adapter = adapter
        self.lang = lang
        self.history_turns = history_turns
        self.tz = ZoneInfo(user_timezone)
        self.characters = characters if characters is not None else load_characters()
        self.default_user_name = default_user_name
        self._locks: dict[int, asyncio.Lock] = {}
        common = (PROMPTS / lang / "common.txt").read_text(encoding="utf-8")
        crisis = (PROMPTS / lang / "crisis.txt").read_text(encoding="utf-8")
        self._prompt_base = common + crisis

    # 조회 ---------------------------------------------------------------
    def character(self, character_id: str) -> dict[str, Any]:
        try:
            return self.characters[character_id]
        except KeyError:
            raise UnknownCharacter(character_id) from None

    def list_characters(self) -> list[dict[str, Any]]:
        return [
            {
                "id": cid,
                "name": re.sub(
                    r"\s*\(.*\)$", "", str(d["identity"]["name"])
                ),  # "(애칭 린)" 같은 덧붙임 제외
                "emotions": [e["name"] for e in d["meta"]["emotions"]],
            }
            for cid, d in self.characters.items()
        ]

    def user(self, user_id: int) -> dict[str, Any]:
        return self.db.ensure_user(user_id, self.default_user_name)

    def conversation(self, user_id: int, character_id: str) -> dict[str, Any]:
        data = self.character(character_id)
        self.user(user_id)
        conv = self.db.conversation(user_id, character_id, stage_ids(data)[0])
        if conv["stage"] not in stage_ids(data):  # 정의서에서 단계가 바뀐 경우
            conv["stage"] = stage_ids(data)[0]
            self.db.set_stage(conv["id"], conv["stage"])
        return conv

    def history(self, user_id: int, character_id: str) -> list[dict[str, Any]]:
        conv = self.conversation(user_id, character_id)
        out = []
        for m in self.db.messages(conv["id"]):
            item: dict[str, Any] = {
                "id": m["id"],
                "role": m["role"],
                "created_at": m["created_at"],
            }
            if m["role"] == "user":
                item["text"] = m["content"]
            else:
                item["bubbles"] = _bubbles(m["content"])
            out.append(item)
        return out

    def prompt_version(self, character_id: str) -> str:
        src = self._prompt_base + self.character(character_id)["_source"]
        return hashlib.sha1(src.encode("utf-8")).hexdigest()[:8]

    def _recent_turns(self, conversation_id: int) -> list[Turn]:
        msgs = self.db.messages(conversation_id, limit=self.history_turns * 2)
        turns: list[Turn] = []
        pending: str | None = None
        for m in msgs:
            if m["role"] == "user":
                pending = m["content"]
            elif pending is not None:
                turns.append(Turn(user=pending, reply=_visible(_bubbles(m["content"]))))
                pending = None
        return turns[-self.history_turns :]

    def today_usage(self, user_id: int) -> dict[str, Any]:
        start = datetime.combine(
            datetime.now(self.tz).date(), time(0), self.tz
        ).astimezone(UTC)
        return self.db.usage_since(user_id, start.isoformat(timespec="seconds"))

    # 한 턴 --------------------------------------------------------------
    async def send(self, user_id: int, character_id: str, text: str) -> dict[str, Any]:
        if self.adapter is None:
            raise TurnFailed("LLM이 설정되지 않음")
        data = self.character(character_id)
        conv = self.conversation(user_id, character_id)
        lock = self._locks.setdefault(conv["id"], asyncio.Lock())
        async with lock:  # 같은 대화의 턴은 차례대로
            user = self.user(user_id)
            prompt = build_prompt(
                data,
                stage=conv["stage"],
                history=self._recent_turns(conv["id"]),
                user_message=text,
                user_name=user["name"],
                lang=self.lang,
            )
            emotions = [e["name"] for e in data["meta"]["emotions"]]
            outcome = await generate_turn(
                self.adapter,
                prompt,
                emotions,
                crisis_prompt=with_crisis(prompt, self.lang),
            )
            if not outcome.ok:
                raise TurnFailed("; ".join(outcome.reply.problems))

            reply = outcome.reply
            bubbles = [
                {"emotion": b.emotion or "neutral", "text": b.text}
                for b in reply.bubbles
            ]
            usages = [r.usage for r in outcome.results]
            last_prompt = (
                with_crisis(prompt, self.lang)
                if "crisis" in outcome.regenerated
                else prompt
            )
            log = TurnLog(
                model=self.adapter.model_name,
                prompt_version=self.prompt_version(character_id),
                stage=conv["stage"],
                eval=reply.eval_dict(),
                flags=reply.flags_dict(),
                calls=len(outcome.results),
                input_tokens=sum(u.input_tokens for u in usages),
                cached_tokens=sum(u.cached_tokens for u in usages),
                output_tokens=sum(u.output_tokens for u in usages),
                thoughts_tokens=sum(u.thoughts_tokens for u in usages),
                cost=outcome.cost
                if any(r.cost is not None for r in outcome.results)
                else None,
                latency=round(sum(r.latency for r in outcome.results), 3),
                regenerated=outcome.regenerated,
                first_problems=outcome.first_problems,
                first_visible=outcome.first_visible,
                prompt={
                    "system": last_prompt.system,
                    "messages": [asdict(m) for m in last_prompt.messages],
                },
            )
            uid, cid, ts = self.db.save_turn(conv["id"], text, bubbles, log)
        return {
            "user_message": {"id": uid, "role": "user", "text": text, "created_at": ts},
            "reply": {
                "id": cid,
                "role": "character",
                "bubbles": bubbles,
                "created_at": ts,
            },
        }

    # 개발자 기능 --------------------------------------------------------
    def dev_state(self, user_id: int, character_id: str) -> dict[str, Any]:
        data = self.character(character_id)
        conv = self.conversation(user_id, character_id)
        return {
            "character_id": character_id,
            "stage": conv["stage"],
            "stages": [
                {"id": k, "name": v} for k, v in stage_names(data, self.lang).items()
            ],
            "user_name": self.user(user_id)["name"],
            "history_turns": self.history_turns,
            "model": self.adapter.model_name if self.adapter else None,
            "prompt_version": self.prompt_version(character_id),
            "today": self.today_usage(user_id),
        }

    def dev_update(
        self,
        user_id: int,
        character_id: str,
        *,
        stage: str | None = None,
        user_name: str | None = None,
    ) -> None:
        data = self.character(character_id)
        conv = self.conversation(user_id, character_id)
        if stage is not None:
            if stage not in stage_ids(data):
                raise ValueError(f"단계가 없습니다: {stage}")
            self.db.set_stage(conv["id"], stage)
        if user_name is not None:
            name = user_name.strip()
            if not name:
                raise ValueError("이름이 비어 있습니다")
            self.db.set_user_name(user_id, name)

    def dev_reset(self, user_id: int, character_id: str) -> None:
        conv = self.conversation(user_id, character_id)
        self.db.clear_messages(conv["id"])

    def dev_turns(
        self, user_id: int, character_id: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        conv = self.conversation(user_id, character_id)
        return self.db.turn_logs(conv["id"], limit)
