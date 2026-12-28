# API

> 최종 수정: 2026-12-28 (M2 최소판)
> 서버 코드는 `server/src/fc_server/app.py`. 프론트의 호출 코드는 `frontend/src/lib/api.ts`.

## 1. 원칙

- 모든 경로는 `/api/` 아래. 요청과 응답은 JSON.
- 로그인(M7) 전까지는 모든 요청을 개발용 유저 하나로 처리한다.
- 오류 응답의 `detail`은 **UI 문구 키**다. 프론트가 `error.<detail>` 문구(세계관 안의 말)로 보여준다.
- 말풍선은 응답 전체를 한 번에 받는다 (D47). 프론트가 말풍선마다 "입력 중…"을 보여주며 하나씩 띄운다.

## 2. 채팅

### `GET /api/health`

`{"server": "ok", "llm": "configured" | "unavailable"}`. API를 부르지 않고 키와 모델 설정 여부만 본다.

### `GET /api/characters`

`[{"id": "tia", "name": "티아", "emotions": ["neutral", ...]}, ...]`

### `GET /api/chat/{character_id}/messages`

그 캐릭터와의 대화 전체, 오래된 것부터.

```json
[
  {"id": 1, "role": "user", "text": "안녕", "created_at": "..."},
  {"id": 2, "role": "character", "bubbles": [{"emotion": "happy", "text": "..."}], "created_at": "..."}
]
```

### `POST /api/chat/{character_id}`

요청 `{"text": "안녕"}` (공백 제외 1~1000자). 한 턴을 처리하고 저장된 두 메시지를 돌려준다.

```json
{"user_message": {...}, "reply": {"id": 2, "role": "character", "bubbles": [...], "created_at": "..."}}
```

| 상태 | `detail` | 뜻 |
|---|---|---|
| 400 | `bad_message` | 빈 메시지, 너무 긴 메시지 |
| 404 | `unknown_character` | |
| 429 | `rate_limited` | Gemini 요청 한도 |
| 503 | `llm_failed` | API 오류, 시간 초과, 재생성까지 실패. 턴은 저장되지 않는다 |

- 같은 대화의 턴은 서버에서 차례대로 처리한다.
- 응답을 기다리는 중에 화면을 닫아도 서버는 끝까지 처리해 저장한다. 다시 열면 기록 조회로 보인다.

## 3. 개발자 기능 (localhost 전용)

서버에 직접 접속할 때만 열린다. 터널을 거친 요청(`cf-connecting-ip`, `x-forwarded-for`, `cf-ray` 헤더)이나 다른 주소에서 오면 404 (architecture.md 8절). 화면은 `http://localhost:5173/#/debug`.

| 경로 | 설명 |
|---|---|
| `GET /api/dev/{character_id}/state` | 관계 단계와 단계 목록, 유저 이름, 최근 대화 턴 수, 모델, 프롬프트 버전, 오늘 사용량(턴, 호출, 비용) |
| `PUT /api/dev/{character_id}/state` | `{"stage"?, "user_name"?}` 바꾸고 새 상태를 돌려준다 |
| `POST /api/dev/{character_id}/reset` | 그 캐릭터와의 대화 기록을 지운다 (기록 로그도 함께) |
| `GET /api/dev/{character_id}/turns?limit=20` | 최근 턴 기록 ([data.md](data.md) `turn_logs`), 최신부터, 최대 100 |
| `POST /api/dev/echo` | M0의 왕복 확인 (짧은 문장 하나 생성) |
