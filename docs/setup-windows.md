# Windows 개발 환경 설정 (M0)

> 서버 PC(Windows, RTX 3070 Ti 8GB) 기준. 저장소 위치는 `D:\Projects\FantasyConnect`로 가정한다.
> 명령은 모두 PowerShell(Windows Terminal)에서 실행한다.

## 1. uv 설치

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

설치 후 터미널을 새로 열고 `uv --version`으로 확인한다.

- Python은 따로 올리지 않아도 된다. 저장소의 `.python-version`(3.12)을 보고 uv가 맞는 Python을 내려받아 쓴다. 이미 설치된 Python 3.10은 그대로 둬도 된다.

## 2. llama.cpp (Windows CUDA 빌드)

1. [llama.cpp 릴리스 페이지](https://github.com/ggml-org/llama.cpp/releases/latest)의 Windows 항목에서 **두 개**를 내려받는다.
   - **Windows x64 (CUDA 13)** — 프로그램
   - 바로 옆의 **CUDA 13.5 DLLs** — CUDA 런타임
   - 드라이버(`nvidia-smi`의 CUDA 버전)가 13.x 이상이면 CUDA 13, 그보다 낮으면 CUDA 12 + CUDA 12.4 DLLs를 받는다.
2. 두 파일을 **같은 폴더** `D:\Projects\FantasyConnect\bin\llama\`에 압축을 푼다 (`bin/`은 git 제외).
3. 확인:
   ```powershell
   .\bin\llama\llama-server.exe --version
   ```

- CUDA Toolkit은 따로 설치하지 않아도 된다. 필요한 런타임은 위 zip에 들어 있고, NVIDIA 드라이버만 있으면 된다.

## 3. 모델 받기

M0에서는 연결 확인용이라 어떤 모델이든 괜찮다 (진짜 비교는 M1). 8GB에 맞는 7~9B급 모델의 `Q4_K_M` GGUF 하나를 Hugging Face에서 받아 저장소 밖(예: `D:\Models\`)에 둔다.

## 4. 저장소 준비

```powershell
cd D:\Projects
git clone https://github.com/albertk0305/fantasy-connect.git FantasyConnect
cd FantasyConnect
uv sync
```

## 5. 실행 (터미널 세 개)

```powershell
# 터미널 1: 대화 모델
.\scripts\start-llama.ps1 -Model D:\Models\<모델>.gguf

# 터미널 2: server
.\scripts\start-server.ps1

# 터미널 3: 프론트
.\scripts\start-frontend.ps1
```

PowerShell이 스크립트 실행을 막으면, 한 번만 실행한다:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

브라우저에서 `http://localhost:5173`을 열어 "마법 연결이 준비되었어요."가 보이면 프론트 → server → llama-server 상태 확인까지 된 것이다.

## 6. 확인 스크립트

```powershell
# sqlite-vec 확장 로딩
uv run python scripts/check_sqlite_vec.py

# 응답 속도와 VRAM (llama-server가 떠 있어야 함)
uv run python scripts/bench_llm.py

# M0 완료 기준: server → core → llama-server 왕복 (llama-server와 server가 떠 있어야 함)
uv run python scripts/check_roundtrip.py

# 캐릭터 정의서 검사 (llama-server가 떠 있으면 토큰 수도 잰다)
uv run python scripts/check_characters.py
```

### VRAM 측정 방법

컨텍스트 크기를 바꿔가며 llama-server를 띄우고 `bench_llm.py`의 VRAM 값을 기록한다.

| 순서 | 명령 |
|---|---|
| 1 | `-Ctx 8192` |
| 2 | `-Ctx 12288` |
| 3 | `-Ctx 16384` |
| 4 | 부족하면 `-Ctx 8192 -CacheType q8_0` |

- 측정 전에 GPU를 쓰는 프로그램(Wallpaper Engine, 브라우저 하드웨어 가속, 게임 등)을 끈다. 바탕화면 앱만으로 VRAM 2GB가 쓰이고 있을 수 있다.
- 결과는 `decisions.md`에 기록하고 `models/<모델>.yaml`의 `context` 값을 정한다.

## 문제가 생기면

| 증상 | 확인할 것 |
|---|---|
| `llama-server.exe` 실행 시 DLL 오류 | CUDA DLLs zip을 같은 폴더에 풀었는지 |
| 모델이 GPU에 다 안 올라감 / 메모리 부족 | `-Ctx`를 줄이거나 `-CacheType q8_0`, GPU 쓰는 프로그램 끄기 |
| `/api/health`에서 `llm: unavailable` | llama-server가 모델을 다 올렸는지 (첫 실행은 몇십 초 걸림), 포트 8080 |
| `check_sqlite_vec.py` 실패 | `uv run`으로 실행했는지 (시스템 Python 3.10이 아니라 uv의 Python을 써야 함) |
