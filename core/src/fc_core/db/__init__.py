"""SQLite 접근 (architecture.md 9절, data.md).

쓰기는 모두 이 모듈을 거친다. WAL 모드로 연다.
시각은 UTC ISO 8601 문자열로 저장한다.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    id            INTEGER PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES users(id),
    character_id  TEXT NOT NULL,
    stage         TEXT,
    created_at    TEXT NOT NULL,
    UNIQUE (user_id, character_id)
);

CREATE TABLE IF NOT EXISTS messages (
    id               INTEGER PRIMARY KEY,
    conversation_id  INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role             TEXT NOT NULL CHECK (role IN ('user', 'character')),
    content          TEXT NOT NULL,
    created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_conv ON messages (conversation_id, id);

CREATE TABLE IF NOT EXISTS turn_logs (
    id               INTEGER PRIMARY KEY,
    message_id       INTEGER NOT NULL UNIQUE REFERENCES messages(id) ON DELETE CASCADE,
    user_message_id  INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    model            TEXT NOT NULL,
    prompt_version   TEXT NOT NULL,
    stage            TEXT,
    eval             TEXT NOT NULL,
    flags            TEXT NOT NULL,
    calls            INTEGER NOT NULL,
    input_tokens     INTEGER NOT NULL,
    cached_tokens    INTEGER NOT NULL,
    output_tokens    INTEGER NOT NULL,
    thoughts_tokens  INTEGER NOT NULL,
    cost             REAL,
    latency          REAL NOT NULL,
    regenerated      TEXT NOT NULL,
    first_problems   TEXT NOT NULL,
    first_visible    TEXT,
    prompt           TEXT NOT NULL,
    created_at       TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class TurnLog:
    model: str
    prompt_version: str
    stage: str | None
    eval: dict[str, Any]
    flags: dict[str, Any]
    calls: int
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    thoughts_tokens: int
    cost: float | None
    latency: float
    regenerated: list[str]
    first_problems: list[str]
    first_visible: str | None
    prompt: dict[str, Any]


class Database:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        with self.conn:
            self.conn.executescript(SCHEMA)
            self.conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def close(self) -> None:
        self.conn.close()

    def _one(self, sql: str, args: tuple = ()) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute(sql, args).fetchone()

    def _all(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, args).fetchall()

    def _write(self, sql: str, args: tuple = ()) -> int:
        with self._lock, self.conn:
            return self.conn.execute(sql, args).lastrowid or 0

    # 유저 ---------------------------------------------------------------
    def ensure_user(self, user_id: int, name: str) -> dict[str, Any]:
        """로그인이 생기기 전(M7)까지 쓰는 개발용 유저."""
        row = self._one("SELECT * FROM users WHERE id=?", (user_id,))
        if row is None:
            self._write(
                "INSERT INTO users (id, name, created_at) VALUES (?, ?, ?)",
                (user_id, name, now_iso()),
            )
            row = self._one("SELECT * FROM users WHERE id=?", (user_id,))
        return dict(row)

    def set_user_name(self, user_id: int, name: str) -> None:
        self._write("UPDATE users SET name=? WHERE id=?", (name, user_id))

    # 대화 ---------------------------------------------------------------
    def conversation(
        self, user_id: int, character_id: str, default_stage: str
    ) -> dict[str, Any]:
        """유저와 캐릭터의 대화 하나 (캐릭터마다 하나). 없으면 만든다."""
        row = self._one(
            "SELECT * FROM conversations WHERE user_id=? AND character_id=?",
            (user_id, character_id),
        )
        if row is None:
            self._write(
                "INSERT INTO conversations (user_id, character_id, stage, created_at) VALUES (?, ?, ?, ?)",
                (user_id, character_id, default_stage, now_iso()),
            )
            row = self._one(
                "SELECT * FROM conversations WHERE user_id=? AND character_id=?",
                (user_id, character_id),
            )
        return dict(row)

    def set_stage(self, conversation_id: int, stage: str) -> None:
        self._write(
            "UPDATE conversations SET stage=? WHERE id=?", (stage, conversation_id)
        )

    def clear_messages(self, conversation_id: int) -> None:
        self._write("DELETE FROM messages WHERE conversation_id=?", (conversation_id,))

    # 메시지 -------------------------------------------------------------
    def messages(
        self, conversation_id: int, limit: int | None = None
    ) -> list[dict[str, Any]]:
        """오래된 것부터. limit 를 주면 마지막 limit 개."""
        if limit is None:
            rows = self._all(
                "SELECT * FROM messages WHERE conversation_id=? ORDER BY id",
                (conversation_id,),
            )
        else:
            rows = self._all(
                "SELECT * FROM (SELECT * FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?)"
                " ORDER BY id",
                (conversation_id, limit),
            )
        return [dict(r) for r in rows]

    def save_turn(
        self,
        conversation_id: int,
        user_text: str,
        bubbles: list[dict[str, str]],
        log: TurnLog,
    ) -> tuple[int, int, str]:
        """유저 메시지, 캐릭터 응답, 기록을 한 번에 저장한다. (유저 id, 응답 id, 시각)."""
        ts = now_iso()
        with self._lock, self.conn:
            c = self.conn
            uid = c.execute(
                "INSERT INTO messages (conversation_id, role, content, created_at) VALUES (?, 'user', ?, ?)",
                (conversation_id, user_text, ts),
            ).lastrowid
            cid = c.execute(
                "INSERT INTO messages (conversation_id, role, content, created_at)"
                " VALUES (?, 'character', ?, ?)",
                (
                    conversation_id,
                    json.dumps({"bubbles": bubbles}, ensure_ascii=False),
                    ts,
                ),
            ).lastrowid
            c.execute(
                """INSERT INTO turn_logs (message_id, user_message_id, model, prompt_version, stage,
                    eval, flags, calls, input_tokens, cached_tokens, output_tokens, thoughts_tokens,
                    cost, latency, regenerated, first_problems, first_visible, prompt, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    cid,
                    uid,
                    log.model,
                    log.prompt_version,
                    log.stage,
                    json.dumps(log.eval, ensure_ascii=False),
                    json.dumps(log.flags, ensure_ascii=False),
                    log.calls,
                    log.input_tokens,
                    log.cached_tokens,
                    log.output_tokens,
                    log.thoughts_tokens,
                    log.cost,
                    log.latency,
                    json.dumps(log.regenerated),
                    json.dumps(log.first_problems, ensure_ascii=False),
                    log.first_visible,
                    json.dumps(log.prompt, ensure_ascii=False),
                    ts,
                ),
            )
        return uid or 0, cid or 0, ts

    # 개발자 기록 --------------------------------------------------------
    def turn_logs(self, conversation_id: int, limit: int = 20) -> list[dict[str, Any]]:
        """최근 기록부터. 유저 메시지와 응답 내용을 함께 준다."""
        rows = self._all(
            """SELECT t.*, u.content AS user_text, m.content AS reply
               FROM turn_logs t
               JOIN messages m ON m.id = t.message_id
               JOIN messages u ON u.id = t.user_message_id
               WHERE m.conversation_id=? ORDER BY t.id DESC LIMIT ?""",
            (conversation_id, limit),
        )
        out = []
        for r in rows:
            d = dict(r)
            for k in (
                "eval",
                "flags",
                "regenerated",
                "first_problems",
                "prompt",
                "reply",
            ):
                d[k] = json.loads(d[k])
            out.append(d)
        return out

    def usage_since(self, user_id: int, since_iso: str) -> dict[str, Any]:
        """since 이후 유저의 턴 수와 추정 비용 (하루 사용량 표시용)."""
        row = self._one(
            """SELECT COUNT(*) AS turns, COALESCE(SUM(t.cost), 0) AS cost,
                      COALESCE(SUM(t.calls), 0) AS calls
               FROM turn_logs t
               JOIN messages m ON m.id = t.message_id
               JOIN conversations c ON c.id = m.conversation_id
               WHERE c.user_id=? AND t.created_at >= ?""",
            (user_id, since_iso),
        )
        return dict(row) if row else {"turns": 0, "cost": 0.0, "calls": 0}
