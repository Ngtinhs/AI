"""
Tìm kiếm theo nghĩa (semantic search) trong các bài học đã lưu.

- Lập chỉ mục: mỗi bài học tách thành tóm tắt, từ vựng, câu mẫu; tạo embedding rồi lưu vector vào SQLite.
- Tìm kiếm: embedding câu hỏi, so với mọi vector của người dùng bằng cosine similarity (numpy).
  Quét toàn bộ là đủ nhanh với vài nghìn vector của một người; dữ liệu lớn hơn nên dùng vector database.
"""

import json
from dataclasses import dataclass
from typing import Literal, get_args

import numpy as np

from config.settings import SEARCH_MIN_SCORE, SEARCH_TOP_K, settings
from models.schemas import TutorAnalysis
from services.database import execute, fetch_all, get_connection, insert_many
from services.embedding_service import embed_query, embed_texts
from services.lesson_service import get_lesson
from utils.clock import now

DocumentKind = Literal["vocabulary", "sentence", "summary"]
DOCUMENT_KINDS: list[str] = list(get_args(DocumentKind))
KIND_LABELS = {"vocabulary": "Từ vựng", "sentence": "Câu mẫu", "summary": "Tóm tắt"}


@dataclass(frozen=True)
class SearchDocument:
    kind: DocumentKind
    # Văn bản đem đi embedding: có cả tiếng Việt để tìm được bằng câu hỏi tiếng Việt.
    content: str
    # Dữ liệu gốc để hiển thị kết quả.
    payload: dict


@dataclass(frozen=True)
class SearchResult:
    lesson_id: int
    video_url: str
    learner_level: str
    kind: DocumentKind
    payload: dict
    score: float


def build_documents(analysis: TutorAnalysis) -> list[SearchDocument]:
    summary = analysis.summary
    documents = [
        SearchDocument("summary", f"{summary.english}\n{summary.vietnamese}", summary.model_dump())
    ]
    documents += [
        SearchDocument("vocabulary", f"{item.word}: {item.meaning_vi}. {item.example}", item.model_dump())
        for item in analysis.vocabulary
    ]
    documents += [
        SearchDocument("sentence", f"{item.english}\n{item.vietnamese}", item.model_dump())
        for item in analysis.key_sentences
    ]
    return documents


def index_lessons(user_id: str, lessons: dict[int, TutorAnalysis]) -> int:
    """
    Tạo lại embedding cho nhiều bài học. Mọi đoạn văn bản được gửi chung theo lô thay vì mỗi bài một request.
    Trả về số đoạn đã lập chỉ mục.
    """
    documents = [(lesson_id, doc) for lesson_id, analysis in lessons.items() for doc in build_documents(analysis)]
    if not documents:
        return 0

    # Gọi API trước khi mở transaction để không giữ khóa database trong lúc chờ mạng.
    vectors = embed_texts([doc.content for _, doc in documents])
    created_at = now().isoformat()
    rows = [
        {
            "lesson_id": lesson_id,
            "user_id": user_id,
            "kind": doc.kind,
            "content": doc.content,
            "payload_json": json.dumps(doc.payload, ensure_ascii=False),
            "model": settings.embedding_model,
            "vector": vector.astype(np.float32).tobytes(),
            "created_at": created_at,
        }
        for (lesson_id, doc), vector in zip(documents, vectors)
    ]

    with get_connection():
        placeholders = ", ".join("?" * len(lessons))
        execute(
            f"DELETE FROM embeddings WHERE user_id = ? AND lesson_id IN ({placeholders})",
            (user_id, *lessons),
        )
        insert_many("embeddings", rows)
    return len(rows)


def index_lesson(user_id: str, lesson_id: int, analysis: TutorAnalysis) -> int:
    return index_lessons(user_id, {lesson_id: analysis})


def unindexed_lesson_ids(user_id: str) -> list[int]:
    """Bài học chưa có embedding của model hiện tại (bài lưu trước khi có tính năng, hoặc vừa đổi model)."""
    rows = fetch_all(
        "SELECT lesson_id FROM lessons l WHERE user_id = ? AND NOT EXISTS ("
        "SELECT 1 FROM embeddings e WHERE e.lesson_id = l.lesson_id AND e.model = ?) "
        "ORDER BY lesson_id",
        (user_id, settings.embedding_model),
    )
    return [row["lesson_id"] for row in rows]


def index_missing_lessons(user_id: str) -> int:
    """Trả về số bài học đã được lập chỉ mục."""
    lessons = {
        lesson_id: analysis
        for lesson_id in unindexed_lesson_ids(user_id)
        if (analysis := get_lesson(user_id, lesson_id)) is not None
    }
    index_lessons(user_id, lessons)
    return len(lessons)


def search(
    user_id: str,
    query: str,
    top_k: int = SEARCH_TOP_K,
    kinds: list[str] | None = None,
    min_score: float = SEARCH_MIN_SCORE,
) -> list[SearchResult]:
    query = query.strip()
    if not query:
        raise ValueError("Hãy nhập nội dung cần tìm.")

    kinds = kinds or DOCUMENT_KINDS
    placeholders = ", ".join("?" * len(kinds))
    rows = fetch_all(
        "SELECT e.lesson_id, e.kind, e.content, e.payload_json, e.vector, l.video_url, l.learner_level "
        "FROM embeddings e JOIN lessons l ON l.lesson_id = e.lesson_id "
        f"WHERE e.user_id = ? AND e.model = ? AND e.kind IN ({placeholders})",
        (user_id, settings.embedding_model, *kinds),
    )
    if not rows:
        return []

    matrix = np.stack([np.frombuffer(row["vector"], dtype=np.float32) for row in rows])
    scores = matrix @ embed_query(query)

    results: list[SearchResult] = []
    seen: set[tuple[str, str]] = set()
    for i in np.argsort(-scores):
        if scores[i] < min_score or len(results) == top_k:
            break
        # Cùng một từ/câu xuất hiện ở nhiều bài học: chỉ giữ kết quả điểm cao nhất.
        key = (rows[i]["kind"], rows[i]["content"].casefold())
        if key in seen:
            continue
        seen.add(key)
        results.append(
            SearchResult(
                lesson_id=rows[i]["lesson_id"],
                video_url=rows[i]["video_url"],
                learner_level=rows[i]["learner_level"],
                kind=rows[i]["kind"],
                payload=json.loads(rows[i]["payload_json"]),
                score=round(float(scores[i]), 3),
            )
        )
    return results
