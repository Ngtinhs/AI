"""
Client OpenAI SDK cho từng nhà cung cấp, tạo một lần rồi dùng lại.
Tắt retry có sẵn của SDK (max_retries=0): mọi lần gọi lại đi qua utils/retry.py để thống nhất backoff và log.
"""

from functools import lru_cache

from openai import OpenAI

from config.settings import settings


@lru_cache(maxsize=1)
def chat_client() -> OpenAI:
    """GPT-6-Luna qua API của khóa học."""
    return OpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=0,
    )


@lru_cache(maxsize=1)
def embedding_client() -> OpenAI:
    return OpenAI(
        api_key=settings.embedding_api_key,
        base_url=settings.embedding_base_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=0,
    )


@lru_cache(maxsize=1)
def llama_client() -> OpenAI:
    """Llama 3 qua Hugging Face router (endpoint tương thích OpenAI Chat Completions)."""
    return OpenAI(
        api_key=settings.hf_token,
        base_url=settings.llama_base_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=0,
    )


def sampling_options() -> dict:
    """Chỉ gửi khi có cấu hình: một số model reasoning từ chối `temperature`, model thường từ chối `reasoning`."""
    options: dict = {}
    if settings.llm_temperature is not None:
        options["temperature"] = settings.llm_temperature
    if settings.llm_reasoning_effort:
        options["reasoning"] = {"effort": settings.llm_reasoning_effort}
    return options
