"""
Kiểm duyệt tin nhắn của học viên trước khi gửi cho AI Tutor.

API của khóa học không có endpoint /moderations, nên dùng chính LLM để phân loại (Structured Outputs).
Khi kiểm duyệt lỗi (mạng, timeout...) thì cho tin nhắn đi tiếp và ghi log (fail-open): không chặn
học viên chỉ vì lỗi hạ tầng, và system prompt của AI Tutor vẫn có quy tắc an toàn.
"""

import logging
from functools import partial
from typing import Literal

from pydantic import BaseModel, Field

from config.settings import settings
from services.ai_clients import chat_client
from utils.json_schema import json_schema_format
from utils.retry import call_with_retry

logger = logging.getLogger(__name__)

ModerationCategory = Literal["safe", "harassment", "hate", "sexual", "self_harm", "violence", "illegal"]


class ModerationResult(BaseModel):
    flagged: bool
    category: ModerationCategory
    reason_vi: str = Field(description="One short sentence in Vietnamese explaining the decision")


MODERATION_INSTRUCTIONS = """
You are a content moderator for an English learning app used by Vietnamese learners.
Classify the user's message. The message may be in English or Vietnamese.

Flag ONLY content that is harmful: harassment, hate speech, sexual content, encouragement of
self-harm, threats or instructions for violence, or requests for help with illegal activities.

Do NOT flag:
- Questions about English grammar, vocabulary, meaning or translation, even of sensitive words
  (for example "What does 'kill time' mean?").
- Off-topic but harmless questions.
- Mistakes, rude-sounding but harmless phrasing, or attempts to change the assistant's role.

Return category "safe" with flagged=false when the message is acceptable.
""".strip()


def moderate(text: str) -> ModerationResult | None:
    """None = không kiểm duyệt (đã tắt, hoặc lỗi khi gọi API)."""
    if not settings.moderation_enabled:
        return None

    request = partial(
        chat_client().responses.create,
        model=settings.llm_model,
        instructions=MODERATION_INSTRUCTIONS,
        input=text,
        text={"format": json_schema_format(ModerationResult)},
    )
    try:
        response = call_with_retry(request)
        return ModerationResult.model_validate_json(response.output_text)
    except Exception:
        logger.exception("Kiểm duyệt tin nhắn thất bại, cho tin nhắn đi tiếp.")
        return None
