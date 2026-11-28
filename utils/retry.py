"""
Gọi lại API khi gặp lỗi tạm thời: exponential backoff (1s, 2s, 4s...) cộng jitter ngẫu nhiên
để nhiều phiên không cùng gọi lại một lúc. Lỗi do request sai (400, 401, 403...) không thử lại.
"""

import logging
import random
import time
from collections.abc import Callable
from typing import TypeVar

import openai

from config.settings import RETRY_ATTEMPTS, RETRY_BASE_DELAY_SECONDS, RETRY_MAX_DELAY_SECONDS

logger = logging.getLogger(__name__)

T = TypeVar("T")

# APITimeoutError là lớp con của APIConnectionError; InternalServerError = HTTP 5xx.
RETRYABLE_ERRORS = (openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError)


def is_retryable(exc: BaseException) -> bool:
    return isinstance(exc, RETRYABLE_ERRORS)


def _retry_after_seconds(exc: BaseException) -> float | None:
    """Server có thể báo thời gian chờ qua header Retry-After (thường gặp với lỗi 429)."""
    response = getattr(exc, "response", None)
    value = response.headers.get("retry-after") if response is not None else None
    try:
        return float(value) if value else None
    except ValueError:
        return None


def backoff_delay(attempt: int, retry_after: float | None = None) -> float:
    """`attempt` là số lần đã thất bại (bắt đầu từ 1)."""
    if retry_after is not None:
        return min(retry_after, RETRY_MAX_DELAY_SECONDS)
    delay = RETRY_BASE_DELAY_SECONDS * 2 ** (attempt - 1)
    return min(delay + random.uniform(0, delay / 2), RETRY_MAX_DELAY_SECONDS)


def call_with_retry(
    fn: Callable[[], T],
    attempts: int = RETRY_ATTEMPTS,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:
            if attempt == attempts or not is_retryable(exc):
                raise
            delay = backoff_delay(attempt, _retry_after_seconds(exc))
            logger.warning(
                "Lỗi tạm thời khi gọi API (%s), thử lại lần %d/%d sau %.1fs.",
                type(exc).__name__, attempt + 1, attempts, delay,
            )
            sleep(delay)
    raise ValueError("attempts phải >= 1")
