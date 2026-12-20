# server (FastAPI) 실행: 127.0.0.1:8000
Set-Location "$PSScriptRoot\.."
uv run uvicorn fc_server.app:app --host 127.0.0.1 --port 8000 --reload
