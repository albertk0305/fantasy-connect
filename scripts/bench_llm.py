"""M0 확인: llama-server 응답 속도와 VRAM 사용량.

실행:  uv run python scripts/bench_llm.py
       uv run python scripts/bench_llm.py --url http://127.0.0.1:8080 --runs 3

목표 (roadmap M1 평가 기준 4): 첫 토큰까지 약 1초, 초당 20토큰 이상.
"""

import argparse
import asyncio
import shutil
import subprocess
import sys
import time

from fc_core.config import LlmConfig
from fc_core.llm import LlmClient

PROMPT = "너는 판타지 세계의 견습 마법사야. 오늘 있었던 실험 실패담을 세 문장으로 들려줘."


def vram() -> str:
    if not shutil.which("nvidia-smi"):
        return "nvidia-smi 없음"
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader"],
        capture_output=True, text=True,
    ).stdout.strip()
    return out or "알 수 없음"


async def run(url: str, runs: int) -> int:
    llm = LlmClient(LlmConfig(base_url=url, timeout_seconds=300))
    if not await llm.health():
        print(f"llama-server에 연결할 수 없습니다: {url}")
        return 1
    print(f"VRAM (사용/전체): {vram()}")
    for i in range(1, runs + 1):
        start = time.perf_counter()
        first = None
        pieces: list[str] = []
        async for piece in llm.stream_chat([{"role": "user", "content": PROMPT}], max_tokens=200):
            if first is None:
                first = time.perf_counter() - start
            pieces.append(piece)
        total = time.perf_counter() - start
        text = "".join(pieces)
        tokens = await llm.tokenize(text)
        gen_time = max(total - (first or 0), 1e-6)
        print(f"[{i}] 첫 토큰 {first or 0:.2f}초, {tokens}토큰 / {gen_time:.2f}초 = 초당 {tokens / gen_time:.1f}토큰")
        if i == 1:
            print(f"    응답: {text[:120]}{'…' if len(text) > 120 else ''}")
    print(f"VRAM (사용/전체): {vram()}")
    await llm.aclose()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    return asyncio.run(run(args.url, args.runs))


if __name__ == "__main__":
    sys.exit(main())
