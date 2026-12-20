"""M0 완료 기준: server → core → llama-server 왕복 확인.

llama-server와 server를 먼저 띄운 뒤 실행:
  uv run python scripts/check_roundtrip.py
"""

import sys

import httpx


def main() -> int:
    base = "http://127.0.0.1:8000"
    try:
        health = httpx.get(f"{base}/api/health", timeout=10).json()
    except httpx.HTTPError as e:
        print(f"server에 연결할 수 없습니다 ({e}). scripts/start-server.ps1 을 먼저 실행하세요.")
        return 1
    print(f"상태: {health}")
    if health.get("llm") != "ok":
        print("llama-server가 준비되지 않았습니다. scripts/start-llama.ps1 을 확인하세요.")
        return 1
    r = httpx.post(f"{base}/api/dev/echo", json={}, timeout=300)
    r.raise_for_status()
    print(f"응답: {r.json()['reply']}")
    print("성공: server → core → llama-server 왕복 확인")
    return 0


if __name__ == "__main__":
    sys.exit(main())
