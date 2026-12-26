from ..config import LlmConfig, load_model_config
from .base import (
    LlmBusy,
    LlmAdapter,
    LlmNotConfigured,
    LlmRateLimited,
    LlmResult,
    LlmUnavailable,
    Message,
    Prompt,
    Usage,
)


def make_adapter(config: LlmConfig, model_config_path=None) -> LlmAdapter:
    """설정에 맞는 어댑터를 만든다. model_config_path 를 주면 설정의 모델 대신 그것을 쓴다."""
    path = model_config_path or config.model_config
    if not path:
        raise LlmNotConfigured("chat_llm.model_config 가 설정되지 않았습니다")
    model = load_model_config(path)
    provider = model.provider or config.provider
    if provider == "gemini":
        if not config.api_key:
            raise LlmNotConfigured(
                "Gemini API 키가 없습니다. config/server.ko.local.yaml 에 chat_llm.api_key 를 넣으세요"
            )
        from .gemini import GeminiAdapter

        return GeminiAdapter(config.api_key, model, config.timeout_seconds)
    if provider == "llama":
        from .llama import LlamaAdapter

        return LlamaAdapter(config.base_url, model, config.timeout_seconds)
    raise LlmNotConfigured(f"알 수 없는 공급자: {provider}")


__all__ = [
    "LlmBusy",
    "LlmAdapter",
    "LlmNotConfigured",
    "LlmRateLimited",
    "LlmResult",
    "LlmUnavailable",
    "Message",
    "Prompt",
    "Usage",
    "make_adapter",
]
