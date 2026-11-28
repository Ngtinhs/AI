import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
COURSE_API_BASE_URL = "https://aiportalapi.stu-platform.live/jpe"


def _optional_float(name: str) -> float | None:
    value = os.getenv(name, "").strip()
    return float(value) if value else None


def _flag(name: str, default: bool) -> bool:
    value = os.getenv(name, "").strip().lower()
    return default if not value else value in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_base_url: str = os.getenv("LLM_BASE_URL", COURSE_API_BASE_URL)
    llm_model: str = os.getenv("LLM_MODEL", "GPT-6-Luna")
    llm_timeout_seconds: int = int(os.getenv("LLM_TIMEOUT_SECONDS", "180"))
    # Để trống = dùng mặc định của model (không gửi tham số lên API).
    llm_temperature: float | None = _optional_float("LLM_TEMPERATURE")
    llm_reasoning_effort: str = os.getenv("LLM_REASONING_EFFORT", "").strip()

    # Embeddings: API khóa học cấp key riêng cho model embedding.
    embedding_api_key: str = os.getenv("EMBEDDING_API_KEY", "")
    embedding_base_url: str = os.getenv("EMBEDDING_BASE_URL", COURSE_API_BASE_URL)
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")

    # Llama 3 qua Hugging Face Inference Providers (tương thích OpenAI). Để trống HF_TOKEN = tắt.
    hf_token: str = os.getenv("HF_TOKEN", "")
    llama_base_url: str = os.getenv("LLAMA_BASE_URL", "https://router.huggingface.co/v1")
    llama_model: str = os.getenv("LLAMA_MODEL", "meta-llama/Llama-3.1-8B-Instruct")

    # Text-to-Speech chạy trên máy (cần cài requirements-tts.txt).
    tts_model: str = os.getenv("TTS_MODEL", "facebook/mms-tts-eng")

    moderation_enabled: bool = _flag("MODERATION_ENABLED", default=True)


settings = Settings()

# App
APP_NAME = "AI English Learning Assistant"
APP_TAGLINE = "Your Personal English Tutor"
APP_ICON = "🎓"

# Storage
DB_PATH = PROJECT_ROOT / "data" / "app.db"
DB_TIMEOUT_SECONDS = 10
QUESTION_BANK_PATH = PROJECT_ROOT / "content" / "placement_questions.json"

# Auth
HASH_ITERATIONS = 600_000
SALT_BYTES = 16
MIN_PASSWORD_LENGTH = 8
USERNAME_MIN_LENGTH = 3
USERNAME_MAX_LENGTH = 20

# Placement Test
MIN_CORRECT_TO_PASS = 2
GUEST_ID = "guest"

# Lesson generation
DEFAULT_LEVEL = "A2"
# Tên bước gọi model trong StageTimer; không có bước này nghĩa là bài học lấy từ cache.
LLM_STAGE = "LLM API"
# Chỉ lấy phụ đề tiếng Anh: prompt yêu cầu trích câu tiếng Anh có thật trong transcript.
TRANSCRIPT_LANGUAGES = ["en", "en-US", "en-GB"]
QUIZ_COUNT = 5
KEY_SENTENCE_COUNT = 5
VOCABULARY_MIN = 5
VOCABULARY_MAX = 10
QUIZ_OPTION_COUNT = 4

# YouTube Learning page
CACHE_TTL_SECONDS = 6 * 60 * 60
ANALYSIS_CACHE_MAX_ENTRIES = 100
LONG_TRANSCRIPT_CHARS = 60_000

# Retry khi gọi API (tính cả lần gọi đầu tiên).
RETRY_ATTEMPTS = 3
RETRY_BASE_DELAY_SECONDS = 1.0
RETRY_MAX_DELAY_SECONDS = 20.0

# Embeddings & semantic search
EMBEDDING_BATCH_SIZE = 64
SEARCH_TOP_K = 5
# Cosine similarity tối thiểu để coi là liên quan (text-embedding-3-small).
SEARCH_MIN_SCORE = 0.3

# AI Tutor chat
CHAT_MAX_MESSAGE_CHARS = 1000
# Số tin nhắn gần nhất gửi lên model, giới hạn token khi hội thoại dài.
CHAT_HISTORY_MAX_MESSAGES = 20
CHAT_MAX_TOOL_ROUNDS = 4
CHAT_LESSON_LIST_LIMIT = 10
# Lịch sử trò chuyện ở thanh bên của trang AI Tutor.
CHAT_SESSION_LIST_LIMIT = 30
CHAT_TITLE_MAX_CHARS = 50

# Text-to-Speech
TTS_MAX_CHARS = 600
# Mặc định (1.0) model đọc ~4-5 từ/giây, nuốt mất từ ngắn (a, the, is); 0.75 còn ~3-3.5 từ/giây.
TTS_SPEAKING_RATE = 0.75
TTS_AUDIO_CACHE_ENTRIES = 300
