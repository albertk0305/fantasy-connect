# Windows 개발 환경 설정

> 최종 수정: 2026-12-24 (Gemini API 전환: llama.cpp와 모델 받기를 빼고 API 키 설정을 넣음)
> 서버 PC(Windows) 기준. GPU는 필요 없다. 저장소 위치는 `D:\Projects\FantasyConnect`로 가정한다.
> 명령은 모두 PowerShell(Windows Terminal)에서 실행한다.

## 1. uv 설치

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

설치 후 터미널을 새로 열고 `uv --version`으로 확인한다.

- Python은 따로 올리지 않아도 된다. 저장소의 `.python-version`(3.12)을 보고 uv가 맞는 Python을 내려받아 쓴다. 이미 설치된 Python 3.10은 그대로 둬도 된다.

## 2. Gemini API 키

1. [Google AI Studio](https://aistudio.google.com/)에 Google 계정으로 로그인하고 **API 키**를 만든다.
2. 처음에는 **무료 등급** 키로 개발한다. 무료 등급은 입력이 Google 제품 개선에 쓰일 수 있으므로, 지인의 대화는 보내지 않는다 ([llm.md](llm.md) 2절).
3. 지인 테스트(M8) 전에 결제를 연결해 유료 등급으로 바꾼다. **자동 충전은 끈다.**
4. 키는 저장소에 올리지 않는다. 5절의 로컬 설정 파일에만 적는다.

> 화면 이름과 메뉴 위치는 자주 바뀐다. 막히면 공식 문서의 "API 키 받기" 안내를 본다.

## 3. (지난 기록) llama.cpp와 GGUF 모델

로컬 LLM을 쓰던 M0~M1에서는 `bin\llama\`에 llama.cpp CUDA 빌드를 두고 GGUF 모델을 `scripts/start-llama.ps1`로 띄웠다. Gemini로 바꾼 뒤에는 필요 없다 (D31). 나중에 로컬 LLM을 다시 검토할 때는 이 문서의 git 기록(2026-12-21 판)을 본다.

## 4. 저장소 준비

```powershell
cd D:\Projects
git clone https://github.com/albertk0305/fantasy-connect.git FantasyConnect
cd FantasyConnect
uv sync
```

## 5. 로컬 설정 (API 키)

예시 파일을 복사해 `config/server.ko.local.yaml`을 만들고 키를 넣는다. 이 파일은 git에서 빠져 있다 (`config/*.local.yaml`).

```powershell
Copy-Item config\server.ko.local.yaml.example config\server.ko.local.yaml
notepad config\server.ko.local.yaml
```

```yaml
chat_llm:
  api_key: "여기에 API 키"
```

- 키를 다른 파일, 스크립트, 커밋 메시지에 붙여 넣지 않는다.
- 키가 새어 나갔다고 생각되면 AI Studio에서 바로 지우고 새로 만든다.
- 쓰는 모델은 `config/server.ko.yaml`의 `chat_llm.model_config` (기본 `models/gemini-3.5-flash-lite.yaml`).

연결 확인:

```powershell
uv run python scripts/check_gemini.py
```

티아의 답(말풍선), 응답 시간, 토큰 수, 추정 비용이 나오면 된다.

## 6. 실행 (터미널 두 개)

```powershell
# 터미널 1: server
.\scripts\start-server.ps1

# 터미널 2: 프론트
.\scripts\start-frontend.ps1
```

PowerShell이 스크립트 실행을 막으면, 한 번만 실행한다:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

브라우저에서 `http://localhost:5173`을 열면 채팅 화면이 나온다. 위쪽에서 캐릭터를 고르고 말을 걸면 된다.

- 대화 기록은 `data/fantasy-connect.db`에 저장된다 (git 제외). 지워도 새로 만들어진다.
- 오른쪽 위 "디버그" (`http://localhost:5173/#/debug`): 턴마다 프롬프트 전체, 토큰과 캐시, 비용, 평가, 재생성 이유를 본다. 관계 단계와 유저 이름을 바꾸고 대화를 초기화할 수도 있다. 이 PC에서 열 때만 보인다.
- 개발 중에는 **무료 등급 키**를 쓴다. 무료 등급은 입력이 Google 제품 개선에 쓰일 수 있으므로 개인적인 이야기는 넣지 않는다.

## 7. 확인 스크립트

```powershell
# Gemini 연결 확인 (5절)
uv run python scripts/check_gemini.py

# 캐릭터 정의서 검사 (API 키가 있으면 Gemini 토큰 세기로 토큰 수도 잰다)
uv run python scripts/check_characters.py
```

## 문제가 생기면

| 증상 | 확인할 것 |
|---|---|
| `check_gemini.py`가 "API 키가 없습니다" | `config/server.ko.local.yaml`의 `chat_llm.api_key` |
| 화면에 "마력이 흐트러졌다"는 문구만 나옴 | API 키가 로컬 설정에 있는지, 인터넷 연결, 무료 등급 요청 한도 |
| 요청 한도 초과 (429) | 무료 등급의 분당·하루 한도. 잠시 기다리거나 eval 실행 간격을 늘린다 |
| 스크립트가 `uv`를 못 찾음 | 1절 설치 후 터미널을 새로 열었는지 |
