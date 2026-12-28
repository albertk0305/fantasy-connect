# 데이터 (SQLite 테이블)

> 최종 수정: 2026-12-28 (M2 최소판)
> 큰 원칙은 [architecture.md](architecture.md) 9절. 코드는 `core/src/fc_core/db`.

## 1. 원칙

- 파일 하나 `data/fantasy-connect.db` (설정 `data_dir`, git 제외). **WAL 모드**로 연다.
- 쓰기는 `fc_core.db.Database` 한 곳에서만 한다.
- 시각은 UTC ISO 8601 문자열 (`2026-12-28T11:20:31+00:00`). 날짜 경계(하루 사용량)는 코드가 `default_user_timezone`으로 바꿔 계산한다.
- 스키마 버전은 `PRAGMA user_version`에 둔다 (현재 1). 테이블을 바꿀 때는 버전을 올리고 옮기는 코드를 넣는다. M7 전까지는 개발 DB를 지우고 새로 만들어도 된다.

## 2. 테이블 (M2)

### users

| 칸 | 설명 |
|---|---|
| `id` | 정수 |
| `name` | 닉네임. 프롬프트의 `{user_name}`에 들어간다 |
| `created_at` | |

- 로그인(M7) 전까지는 개발용 유저 `id=1` 하나만 쓴다. 이름은 디버그 화면에서 바꾼다 (기본 "하루").
- M7에서 PIN 해시, 동의 여부, 하루 사용량 한도 끄기(개발자) 칸을 더한다.

### conversations

유저와 캐릭터의 대화. **캐릭터마다 하나** (`UNIQUE(user_id, character_id)`).

| 칸 | 설명 |
|---|---|
| `id` | |
| `user_id` | |
| `character_id` | 정의서의 `meta.id` (`tia`, `rosalyn`) |
| `stage` | 관계 단계 id. M5 전까지는 디버그 화면에서 고른다. 처음 값은 정의서의 첫 단계 |
| `created_at` | |

- M4에서 세션 테이블, M5에서 친밀도·상처받음·고백 상태 칸을 더한다.

### messages

| 칸 | 설명 |
|---|---|
| `id` | 순서는 id로 정한다 |
| `conversation_id` | |
| `role` | `user` 또는 `character` |
| `content` | 유저: 보낸 글 그대로. 캐릭터: `{"bubbles": [{"emotion", "text"}, ...]}` JSON |
| `created_at` | |

- 유저 메시지와 캐릭터 응답은 **성공한 턴만, 둘을 한 번에** 저장한다. 실패한 턴(재생성까지 실패, API 오류)은 남기지 않고, 유저는 같은 말을 다시 보낸다.
- 프롬프트에는 마지막 `history_turns`(기본 30)턴을 넣는다.

### turn_logs

캐릭터 응답 하나마다 한 줄. 디버그와 비용 확인용 (architecture.md 8~9절).

| 칸 | 설명 |
|---|---|
| `message_id` | 캐릭터 응답 메시지 |
| `user_message_id` | 그 턴의 유저 메시지 |
| `model` | API 모델 이름 |
| `prompt_version` | 공통 규칙, 위기 지시, 정의서 내용의 해시 앞 8자리. 어떤 정의서로 만든 응답인지 구별한다 |
| `stage` | 그때의 관계 단계 |
| `eval` | `{"category", "repetitive", "apology"}` |
| `flags` | `{"confession", "confession_reply", "goodbye", "crisis"}` |
| `calls` | 이 턴의 API 호출 수 (재생성 포함) |
| `input_tokens`, `cached_tokens`, `output_tokens`, `thoughts_tokens` | 모든 호출의 합 |
| `cost` | 추정 비용(달러), 모든 호출의 합. 단가가 없으면 비어 있음 |
| `latency` | 호출 시간의 합 (초) |
| `regenerated` | 다시 생성한 이유 목록 (`format`, `crisis`) |
| `first_problems` | 형식 재생성 전 첫 응답의 문제 |
| `first_visible` | 위기 재생성 전 첫 응답 |
| `prompt` | 마지막 호출에 보낸 프롬프트 전체 `{"system", "messages"}` |

- `prompt`는 한 줄에 수십 KB가 될 수 있다. 지인 테스트(M7) 전에 오래된 것을 지우는 규칙을 정한다.
- 하루 사용량은 이 테이블의 오늘 줄 수로 센다 (M7에서 한도 적용).

## 3. 나중에 더할 것

| 단계 | 테이블 |
|---|---|
| M4 | 세션 (시작, 끝, 끝난 방식, 마력 게이지) |
| M5 | 관계 상태 (친밀도, 세션 수, 상처받음, 고백 대기와 쿨다운) |
| M6 | 세션 요약, 유저 정보 |
| M7 | 로그인(PIN), 동의 기록 |
