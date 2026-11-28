"""
AI Tutor dạng chat.

- GPT-6-Luna (API khóa học, Responses API) có function calling: model yêu cầu gọi tool -> app chạy tool
  (đọc Learner Profile, bài học đã lưu, tìm kiếm theo nghĩa) -> gửi kết quả lại -> model trả lời.
- Llama 3 (Hugging Face router, Chat Completions) không dùng tool: dữ liệu học viên và kết quả tìm kiếm
  liên quan tới câu hỏi được lấy trước rồi đưa vào system prompt.

Lưu ý với API khóa học: Chat Completions không chuyển kết quả tool cho model (model gọi lại tool mãi),
nên function calling dùng Responses API. Item `function_call` gửi lại chỉ được có các field chuẩn.
"""

import json
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import partial
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from config.settings import CHAT_HISTORY_MAX_MESSAGES, CHAT_LESSON_LIST_LIMIT, CHAT_MAX_TOOL_ROUNDS, settings
from prompts.chat_prompt import ChatMode, build_chat_instructions
from services.ai_clients import chat_client, llama_client, sampling_options
from services.embedding_service import MISSING_EMBEDDING_KEY_MESSAGE
from services.embedding_service import is_configured as embeddings_configured
from services.lesson_service import count_lessons, get_lesson, list_lessons
from services.profile_service import get_profile
from services.search_service import DocumentKind, search
from utils.json_schema import strict_json_schema
from utils.retry import call_with_retry

logger = logging.getLogger(__name__)

TutorProvider = Literal["gpt", "llama"]

PROVIDER_LABELS: dict[str, str] = {
    "gpt": f"{settings.llm_model} · có function calling",
    "llama": f"Llama 3 · {settings.llama_model} (Hugging Face)",
}

LOGIN_REQUIRED = {"error": "Học viên chưa đăng nhập nên chưa có bài học đã lưu."}


def available_providers() -> list[str]:
    return ["gpt", "llama"] if settings.hf_token else ["gpt"]


@dataclass
class ChatMessage:
    role: Literal["user", "assistant"]
    content: str
    tools_used: list[str] = field(default_factory=list)
    # Chế độ lúc tạo tin nhắn: chỉ câu trả lời ở chế độ "practice" (tiếng Anh) mới có nút nghe.
    mode: ChatMode = "explain"


@dataclass(frozen=True)
class TutorContext:
    user_id: str | None  # None = khách
    level: str | None


# ----- Tools -----------------------------------------------------------------------------


class NoArguments(BaseModel):
    pass


class ListLessonsArguments(BaseModel):
    limit: int = Field(description=f"How many most recent lessons to return (1-{CHAT_LESSON_LIST_LIMIT})")


class LessonDetailsArguments(BaseModel):
    lesson_id: int = Field(description="lesson_id from list_saved_lessons or search_learned_content")


class SearchArguments(BaseModel):
    query: str = Field(description="What to look for, in English or Vietnamese")
    kind: DocumentKind | None = Field(description="Search only one kind of content, or null for all kinds")


def _get_learner_profile(context: TutorContext, _: NoArguments) -> dict:
    if not context.user_id:
        return {"logged_in": False, "current_level": context.level}

    profile = get_profile(context.user_id)
    data = profile.model_dump(mode="json", exclude={"user_id", "created_at"}) if profile else {}
    return {"logged_in": True, **data, "saved_lesson_count": count_lessons(context.user_id)}


def _list_saved_lessons(context: TutorContext, args: ListLessonsArguments) -> dict:
    if not context.user_id:
        return LOGIN_REQUIRED

    limit = min(max(args.limit, 1), CHAT_LESSON_LIST_LIMIT)
    return {
        "lessons": [
            {
                "lesson_id": lesson.lesson_id,
                "video_url": lesson.video_url,
                "learner_level": lesson.learner_level,
                "created_at": lesson.created_at.isoformat(),
            }
            for lesson in list_lessons(context.user_id)[:limit]
        ]
    }


def _get_lesson_details(context: TutorContext, args: LessonDetailsArguments) -> dict:
    if not context.user_id:
        return LOGIN_REQUIRED

    analysis = get_lesson(context.user_id, args.lesson_id)
    if analysis is None:
        return {"error": f"Không tìm thấy bài học có lesson_id = {args.lesson_id}."}
    # Bỏ Quiz để tiết kiệm token: học viên hỏi về nội dung bài, không cần đáp án quiz.
    return {"lesson_id": args.lesson_id, **analysis.model_dump(exclude={"quiz"})}


def _search_learned_content(context: TutorContext, args: SearchArguments) -> dict:
    if not context.user_id:
        return LOGIN_REQUIRED
    if not embeddings_configured():
        return {"error": MISSING_EMBEDDING_KEY_MESSAGE}

    results = search(context.user_id, args.query, kinds=[args.kind] if args.kind else None)
    return {
        "results": [
            {"lesson_id": r.lesson_id, "kind": r.kind, "score": r.score, **r.payload} for r in results
        ]
    }


@dataclass(frozen=True)
class Tool:
    name: str
    label: str  # Hiển thị trên giao diện
    description: str
    arguments: type[BaseModel]
    handler: Callable[[TutorContext, BaseModel], dict]

    def definition(self) -> dict:
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "parameters": strict_json_schema(self.arguments),
            "strict": True,
        }


TOOLS: dict[str, Tool] = {
    tool.name: tool
    for tool in [
        Tool(
            "get_learner_profile",
            "Learner Profile",
            "Get the learner's CEFR level, skill assessments, learning goal and number of saved lessons.",
            NoArguments,
            _get_learner_profile,
        ),
        Tool(
            "list_saved_lessons",
            "Danh sách bài học",
            "List the learner's most recent saved YouTube lessons.",
            ListLessonsArguments,
            _list_saved_lessons,
        ),
        Tool(
            "get_lesson_details",
            "Chi tiết bài học",
            "Get the summary, vocabulary and key sentences of one saved lesson.",
            LessonDetailsArguments,
            _get_lesson_details,
        ),
        Tool(
            "search_learned_content",
            "Tìm kiếm theo nghĩa",
            "Semantic search over vocabulary, key sentences and summaries of the learner's saved lessons.",
            SearchArguments,
            _search_learned_content,
        ),
    ]
}


def run_tool(name: str, arguments_json: str, context: TutorContext) -> str:
    """Luôn trả về chuỗi JSON; lỗi cũng được gửi cho model thay vì làm hỏng cuộc trò chuyện."""
    tool = TOOLS.get(name)
    if tool is None:
        result = {"error": f"Unknown tool: {name}"}
    else:
        try:
            arguments = tool.arguments.model_validate_json(arguments_json or "{}")
            result = tool.handler(context, arguments)
        except ValidationError as exc:
            result = {"error": f"Invalid arguments: {exc}"}
        except Exception as exc:
            logger.exception("Tool %s lỗi.", name)
            result = {"error": str(exc)}
    return json.dumps(result, ensure_ascii=False, default=str)


# ----- Chat ------------------------------------------------------------------------------


def _stream_error_message(event) -> str:
    if event.type == "error":
        return getattr(event, "message", "Lỗi không xác định.")
    error = getattr(event.response, "error", None)
    return getattr(error, "message", None) or "Model không tạo được câu trả lời."


class TutorReply:
    """
    Iterator các đoạn text của câu trả lời, dùng trực tiếp với st.write_stream.
    Sau khi duyệt hết, `tools_used` chứa tên các tool model đã gọi.
    """

    def __init__(
        self,
        history: list[ChatMessage],
        context: TutorContext,
        provider: TutorProvider = "gpt",
        mode: ChatMode = "explain",
        on_tool_call: Callable[[str], None] | None = None,
    ):
        self.history = history[-CHAT_HISTORY_MAX_MESSAGES:]
        self.context = context
        self.provider = provider
        self.mode = mode
        self.on_tool_call = on_tool_call
        self.tools_used: list[str] = []

    def __iter__(self) -> Iterator[str]:
        stream = self._stream_llama() if self.provider == "llama" else self._stream_gpt()
        try:
            yield from stream
        except Exception as exc:
            raise RuntimeError(f"AI Tutor gặp lỗi: {exc}") from exc

    def _messages(self) -> list[dict]:
        return [{"role": message.role, "content": message.content} for message in self.history]

    def _stream_gpt(self) -> Iterator[str]:
        items = self._messages()
        instructions = build_chat_instructions(self.context.level, self.mode, tools_enabled=True)
        tools = [tool.definition() for tool in TOOLS.values()]

        for round_number in range(1, CHAT_MAX_TOOL_ROUNDS + 1):
            # Vòng cuối không cho gọi tool nữa để model buộc phải trả lời.
            tool_choice = "none" if round_number == CHAT_MAX_TOOL_ROUNDS else "auto"
            request = partial(
                chat_client().responses.create,
                model=settings.llm_model,
                instructions=instructions,
                input=list(items),
                tools=tools,
                tool_choice=tool_choice,
                stream=True,
                **sampling_options(),
            )

            calls = []
            for event in call_with_retry(request):
                if event.type == "response.output_text.delta":
                    yield event.delta
                elif event.type == "response.completed":
                    calls = [item for item in event.response.output if item.type == "function_call"]
                elif event.type in ("response.failed", "error"):
                    raise RuntimeError(_stream_error_message(event))

            if not calls:
                return
            for call in calls:
                self._notify_tool_call(call.name)
                items.append(
                    {"type": "function_call", "call_id": call.call_id, "name": call.name, "arguments": call.arguments}
                )
                items.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": run_tool(call.name, call.arguments, self.context),
                    }
                )

    def _notify_tool_call(self, name: str) -> None:
        self.tools_used.append(name)
        if self.on_tool_call:
            tool = TOOLS.get(name)
            self.on_tool_call(tool.label if tool else name)

    def _stream_llama(self) -> Iterator[str]:
        instructions = build_chat_instructions(
            self.context.level, self.mode, tools_enabled=False, learner_context=self._prefetched_context()
        )
        request = partial(
            llama_client().chat.completions.create,
            model=settings.llama_model,
            messages=[{"role": "system", "content": instructions}, *self._messages()],
            stream=True,
        )
        for chunk in call_with_retry(request):
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    def _prefetched_context(self) -> str | None:
        """Thay cho tool: lấy sẵn profile, bài học gần đây và nội dung liên quan tới câu hỏi mới nhất."""
        if not self.context.user_id:
            return None

        data = {
            "profile": _get_learner_profile(self.context, NoArguments()),
            "recent_lessons": _list_saved_lessons(self.context, ListLessonsArguments(limit=5))["lessons"],
        }
        question = self.history[-1].content if self.history and self.history[-1].role == "user" else ""
        if question and embeddings_configured():
            try:
                found = _search_learned_content(self.context, SearchArguments(query=question, kind=None))
                data["related_saved_content"] = found.get("results", [])
            except Exception:
                logger.warning("Không tìm được nội dung liên quan cho Llama.", exc_info=True)
        return json.dumps(data, ensure_ascii=False, default=str)
