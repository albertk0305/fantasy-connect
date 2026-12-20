# Fantasy Connect

다른 세계에 사는 캐릭터와 마법으로 연결되어 메시지를 주고받는 웹 서비스.

- 프로젝트 개요: [docs/overview.md](docs/overview.md)
- 진행 순서: [docs/roadmap.md](docs/roadmap.md)
- 개발 환경 설정 (Windows): [docs/setup-windows.md](docs/setup-windows.md)

## 구성

| 폴더 | 내용 |
|---|---|
| `core/` | 코어 엔진 (Python 패키지 `fc_core`, 웹 프레임워크 의존 없음) |
| `server/` | 서버 껍데기 (FastAPI, 패키지 `fc_server`) |
| `frontend/` | Svelte + TypeScript 앱 |
| `config/` | 실행 설정 |
| `scripts/` | 실행 스크립트 (PowerShell), 확인 스크립트 |
| `docs/` | 설계 문서 |

## 테스트

```
uv run pytest
```
