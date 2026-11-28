"""Gọi LLM qua API của khóa học (tương thích OpenAI Responses API) để tạo bài học từ transcript."""

from functools import lru_cache, partial

from pydantic import ValidationError

from config.settings import LLM_STAGE, settings
from models.schemas import TutorAnalysis
from prompts.tutor_prompt import build_learner_context, build_tutor_prompt
from services.ai_clients import chat_client, sampling_options
from utils.json_schema import json_schema_format
from utils.retry import call_with_retry
from utils.timing import StageTimer, measure

MISSING_API_KEY_MESSAGE = "Chưa tìm thấy LLM_API_KEY. Hãy thêm API Key vào file .env."


@lru_cache(maxsize=1)
def _request_options() -> dict:
    return {"text": {"format": json_schema_format(TutorAnalysis)}, **sampling_options()}


def is_configured() -> bool:
    return bool(settings.llm_api_key)


def analyze_transcript(
    transcript: str,
    timer: StageTimer | None = None,
    learner_level: str | None = None,
) -> TutorAnalysis:
    if not is_configured():
        raise RuntimeError(MISSING_API_KEY_MESSAGE)
    if not transcript or not transcript.strip():
        raise ValueError("Transcript đang trống.")

    prompt = build_tutor_prompt(build_learner_context(learner_level), transcript)
    request = partial(
        chat_client().responses.create,
        model=settings.llm_model,
        input=prompt,
        **_request_options(),
    )

    try:
        with measure(timer, LLM_STAGE):
            response = call_with_retry(request)
    except Exception as exc:  # Lỗi mạng, timeout, hết budget, API key sai...
        raise RuntimeError(f"Không gọi được AI model: {exc}") from exc

    if timer and response.usage:
        usage = response.usage
        timer.info["input_tokens"] = usage.input_tokens
        details = getattr(usage, "output_tokens_details", None)
        timer.info["reasoning_tokens"] = getattr(details, "reasoning_tokens", None)
        timer.info["output_tokens"] = usage.output_tokens

    if not response.output_text:
        raise RuntimeError("AI model không trả về nội dung.")

    try:
        with measure(timer, "Validation"):
            return TutorAnalysis.model_validate_json(response.output_text)
    except ValidationError as exc:
        raise RuntimeError(f"Phản hồi của AI model không đúng định dạng bài học: {exc}") from exc
