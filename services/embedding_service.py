"""Tạo embedding qua API của khóa học. Gửi nhiều đoạn văn bản trong một request (batch) để giảm số lần gọi."""

from functools import partial

import numpy as np

from config.settings import EMBEDDING_BATCH_SIZE, settings
from services.ai_clients import embedding_client
from utils.retry import call_with_retry

MISSING_EMBEDDING_KEY_MESSAGE = (
    "Chưa có EMBEDDING_API_KEY trong file .env nên chưa dùng được tìm kiếm theo nghĩa."
)


def is_configured() -> bool:
    return bool(settings.embedding_api_key)


def normalize(matrix: np.ndarray) -> np.ndarray:
    """Đưa mỗi vector về độ dài 1, khi đó cosine similarity = tích vô hướng."""
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


def embed_texts(texts: list[str]) -> np.ndarray:
    """Trả về ma trận float32 kích thước (len(texts), số chiều), mỗi dòng đã chuẩn hóa."""
    if not is_configured():
        raise RuntimeError(MISSING_EMBEDDING_KEY_MESSAGE)
    if not texts:
        return np.empty((0, 0), dtype=np.float32)

    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
        batch = texts[start : start + EMBEDDING_BATCH_SIZE]
        request = partial(
            embedding_client().embeddings.create, model=settings.embedding_model, input=batch
        )
        try:
            response = call_with_retry(request)
        except Exception as exc:
            raise RuntimeError(f"Không tạo được embedding: {exc}") from exc

        if len(response.data) != len(batch):
            raise RuntimeError(
                f"API trả về {len(response.data)} embedding cho {len(batch)} đoạn văn bản."
            )
        vectors.extend(item.embedding for item in sorted(response.data, key=lambda item: item.index))

    return normalize(np.asarray(vectors, dtype=np.float32))


def embed_query(text: str) -> np.ndarray:
    return embed_texts([text])[0]
