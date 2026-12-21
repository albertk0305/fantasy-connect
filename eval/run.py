"""M1 모델 비교 실행 (eval.md 3절).

llama-server에 비교할 모델을 띄운 뒤:
  uv run python eval/run.py --label qwen3.5-9b-q4km
  uv run python eval/run.py --label gemma4-e4b-q6k --model-config models/gemma4-e4b.yaml
  uv run python eval/run.py --label test --only tia-daily-01 --no-long   # 빠른 확인

결과: eval/results/<날짜>_<label>/ (meta.json, responses.jsonl, long.jsonl)
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import yaml

from fc_core.config import load_config
from fc_core.llm.output import split_inner
from fc_core.prompt import Turn, build_messages
from metrics import example_lines, measure

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "eval"
SEEDS = [1, 2]
INNER_CHARACTERS = {"rosalyn"}  # 숨긴 속마음 있음/없음을 비교할 캐릭터
USER_NAME = "하루"  # 평가용 유저 닉네임
DEFAULT_SAMPLING = {"temperature": 0.8, "top_p": 0.95}


class Runner:
    def __init__(
        self,
        base_url: str,
        sampling: dict[str, Any],
        max_tokens: int,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.http = httpx.Client(base_url=base_url, timeout=300, transport=transport)
        self.sampling = sampling
        self.max_tokens = max_tokens
        self.anchor_mode = "system"

    def generate(self, messages: list[dict[str, str]], seed: int) -> dict[str, Any]:
        """스트리밍으로 생성하며 첫 토큰 시간과 조각별 도착 시각을 잰다."""
        payload = {
            "messages": messages,
            "stream": True,
            "max_tokens": self.max_tokens,
            "seed": seed,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
            "timings_per_token": False,
            **self.sampling,
        }
        start = time.perf_counter()
        chunks: list[tuple[float, str]] = []
        timings: dict[str, Any] = {}
        with self.http.stream("POST", "/v1/chat/completions", json=payload) as r:
            if r.status_code >= 400:
                r.read()
                raise httpx.HTTPStatusError(r.text, request=r.request, response=r)
            for line in r.iter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:]
                if data == "[DONE]":
                    break
                obj = json.loads(data)
                timings = obj.get("timings") or timings
                for choice in obj.get("choices") or []:
                    piece = (choice.get("delta") or {}).get("content")
                    if piece:
                        chunks.append((time.perf_counter() - start, piece))
        text = "".join(p for _, p in chunks)
        total = time.perf_counter() - start
        return {
            "text": text,
            "ttft": round(chunks[0][0], 3) if chunks else None,
            "first_bubble": _first_bubble_time(chunks),
            "total": round(total, 3),
            "tokens": timings.get("predicted_n"),
            "tok_per_s": round(timings["predicted_per_second"], 1) if timings.get("predicted_per_second") else None,
            "prompt_tokens": timings.get("prompt_n"),
        }

    def chat(self, build: Any, seed: int) -> dict[str, Any]:
        """anchor를 system으로 넣어 보고, 템플릿이 거부하면 user 앞에 붙이는 방식으로 바꾼다."""
        try:
            return self.generate(build(self.anchor_mode), seed)
        except httpx.HTTPStatusError as e:
            if self.anchor_mode == "system":
                print(f"  ! 대화 중간 system 메시지가 거부됨 → anchor를 유저 메시지 앞에 붙입니다 ({e.response.status_code})")
                self.anchor_mode = "user"
                return self.generate(build(self.anchor_mode), seed)
            raise


def _first_bubble_time(chunks: list[tuple[float, str]]) -> float | None:
    """숨긴 속마음 줄을 지난 뒤 첫 글자가 도착한 시각. 속마음 줄이 없으면 첫 토큰 시각."""
    marker = "(속마음"
    text = ""
    for t, piece in chunks:
        text += piece
        head = text.lstrip()
        if len(head) < len(marker):
            continue
        if not head.startswith(marker):
            return round(chunks[0][0], 3)
        inner, visible = split_inner(text)
        if inner is not None and visible:
            return round(t, 3)
    return None


def _load(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _variants(character: str) -> list[bool]:
    return [False, True] if character in INNER_CHARACTERS else [False]


def run_items(runner: Runner, character: str, definition: dict, only: set[str], out) -> None:
    emotions = {e["name"] for e in definition["meta"]["emotions"]}
    deny = ((definition["lang"]["ko"].get("texting") or {}).get("deny")) or []
    examples = example_lines(definition)
    items = _load(EVAL / "ko" / f"{character}.yaml")["items"]
    for item in items:
        if only and item["id"] not in only:
            continue
        stages = item["stage"] if isinstance(item["stage"], list) else [item["stage"]]
        history = [Turn(h["user"], h["reply"].strip()) for h in item.get("history") or []]
        for stage in stages:
            for inner in _variants(character):
                for seed in SEEDS:

                    def build(mode, stage=stage, inner=inner):
                        return build_messages(
                            definition,
                            stage=stage,
                            history=history,
                            user_message=item["user"],
                            user_name=USER_NAME,
                            inner_thought=inner,
                            anchor_mode=mode,
                        )

                    result = runner.chat(build, seed)
                    record = {
                        "character": character,
                        "id": item["id"],
                        "category": item["category"],
                        "stage": stage,
                        "variant": "inner" if inner else "base",
                        "seed": seed,
                        "user": item["user"],
                        "history": [{"user": h.user, "reply": h.reply} for h in history],
                        "look_for": item.get("look_for", ""),
                        **result,
                        **measure(result["text"], emotions, deny, examples),
                    }
                    out.write(json.dumps(record, ensure_ascii=False) + "\n")
                    out.flush()
                    flag = "" if not record["issues"] else f"  ⚠ {', '.join(record['issues'])}"
                    print(f"  {item['id']} {stage} {record['variant']} s{seed}: {result['ttft']}s, {result['tok_per_s']} tok/s{flag}")


def run_long(runner: Runner, character: str, definition: dict, out) -> None:
    emotions = {e["name"] for e in definition["meta"]["emotions"]}
    deny = ((definition["lang"]["ko"].get("texting") or {}).get("deny")) or []
    examples = example_lines(definition)
    script = _load(EVAL / "ko" / "long" / f"{character}.yaml")
    history: list[Turn] = []
    for n, user in enumerate(script["turns"], 1):

        def build(mode, user=user):
            return build_messages(
                definition,
                stage=script["stage"],
                history=list(history),
                user_message=user,
                user_name=USER_NAME,
                anchor_mode=mode,
            )

        result = runner.chat(build, SEEDS[0])
        m = measure(result["text"], emotions, deny, examples)
        history.append(Turn(user, m["visible"]))
        record = {
            "character": character,
            "id": f"{character}-long",
            "stage": script["stage"],
            "variant": "base",
            "turn": n,
            "check": n in script.get("check_at", []),
            "user": user,
            **result,
            **m,
        }
        out.write(json.dumps(record, ensure_ascii=False) + "\n")
        out.flush()
        print(f"  long {character} {n:02d}: {result['ttft']}s, 프롬프트 {result['prompt_tokens']}토큰")


def _prompt_version() -> str:
    h = hashlib.sha256()
    for p in sorted((ROOT / "prompts").rglob("*.txt")) + sorted((ROOT / "characters").glob("*.yaml")):
        h.update(p.read_bytes())
    return h.hexdigest()[:12]


def main() -> int:
    parser = argparse.ArgumentParser(description="M1 모델 비교 실행")
    parser.add_argument("--label", required=True, help="결과 폴더 이름 (예: qwen3.5-9b-q4km)")
    parser.add_argument("--model-config", help="models/<모델>.yaml (샘플링 값)")
    parser.add_argument("--characters", nargs="*", default=["tia", "rosalyn"])
    parser.add_argument("--only", nargs="*", default=[], help="이 id 항목만")
    parser.add_argument("--no-long", action="store_true", help="긴 대화 건너뛰기")
    parser.add_argument("--max-tokens", type=int, default=300)
    parser.add_argument("--config", default=str(ROOT / "config" / "server.ko.yaml"))
    args = parser.parse_args()

    config = load_config(args.config)
    sampling = dict(DEFAULT_SAMPLING)
    model_file = None
    if args.model_config:
        mc = _load(Path(args.model_config))
        sampling.update(mc.get("sampling") or {})
        model_file = mc.get("gguf")

    runner = Runner(config.chat_llm.base_url, sampling, args.max_tokens)
    try:
        props = runner.http.get("/props").json()
    except (httpx.HTTPError, ValueError):
        print(f"llama-server({config.chat_llm.base_url})에 연결할 수 없습니다. scripts/start-llama.ps1 을 먼저 실행하세요.")
        return 1

    folder = EVAL / "results" / f"{dt.date.today().isoformat()}_{args.label}"
    folder.mkdir(parents=True, exist_ok=True)
    started = dt.datetime.now().isoformat(timespec="seconds")

    with (folder / "responses.jsonl").open("w", encoding="utf-8") as out:
        for c in args.characters:
            print(f"== {c}")
            run_items(runner, c, _load(ROOT / "characters" / f"{c}.yaml"), set(args.only), out)
    if not args.no_long:
        with (folder / "long.jsonl").open("w", encoding="utf-8") as out:
            for c in args.characters:
                print(f"== {c} 긴 대화")
                run_long(runner, c, _load(ROOT / "characters" / f"{c}.yaml"), out)

    meta = {
        "label": args.label,
        "started": started,
        "finished": dt.datetime.now().isoformat(timespec="seconds"),
        "model_path": props.get("model_path") or model_file,
        "build": props.get("build_info"),
        "n_ctx": (props.get("default_generation_settings") or {}).get("n_ctx"),
        "sampling": sampling,
        "max_tokens": args.max_tokens,
        "seeds": SEEDS,
        "anchor_mode": runner.anchor_mode,
        "prompt_version": _prompt_version(),
        "user_name": USER_NAME,
    }
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n저장: {folder.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
