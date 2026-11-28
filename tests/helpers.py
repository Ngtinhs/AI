import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from models.schemas import TutorAnalysis
from services import auth_service, database
from services.embedding_service import normalize

# Embedding giả cho test: mỗi chiều là một chủ đề, giá trị = số từ khóa của chủ đề có trong văn bản.
TOPIC_KEYWORDS = [
    ["travel", "trip", "luggage", "passport", "flight", "du lịch", "hành lý"],
    ["food", "cook", "delicious", "menu", "món ăn", "ngon"],
]


def fake_embed_texts(texts: list[str]) -> np.ndarray:
    vectors = [
        [sum(word in text.lower() for word in words) for words in TOPIC_KEYWORDS] + [0.01] for text in texts
    ]
    return normalize(np.asarray(vectors, dtype=np.float32))


def fake_embed_query(text: str) -> np.ndarray:
    return fake_embed_texts([text])[0]


def topic_analysis(topic: str) -> TutorAnalysis:
    """Bài học có từ vựng thuộc một chủ đề ("travel" hoặc "food")."""
    words = {
        "travel": [("luggage", "hành lý"), ("passport", "hộ chiếu"), ("flight", "chuyến bay")],
        "food": [("delicious", "ngon"), ("menu", "thực đơn"), ("cook", "nấu ăn")],
    }[topic]
    vocabulary = [
        {"word": w, "ipa": "", "meaning_vi": m, "example": f"I need my {w}.", "example_vi": "Ví dụ."}
        for w, m in words + [(f"{topic} extra {i}", "nghĩa") for i in range(2)]
    ]
    return TutorAnalysis.model_validate(
        {
            "summary": {"english": f"A video about {topic}.", "vietnamese": "Tóm tắt."},
            "vocabulary": vocabulary,
            "key_sentences": [
                {"english": f"Sentence {i} about {topic}.", "vietnamese": "Câu.", "usage_vi": "Cách dùng."}
                for i in range(5)
            ],
            "quiz": [],
        }
    )


class TempDatabaseTestCase(unittest.TestCase):
    """Mỗi test dùng một file database tạm, không đụng vào data/app.db thật."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        self.patches = [
            mock.patch.object(database, "DB_PATH", self.db_path),
            # Giảm số vòng băm mật khẩu để test chạy nhanh (app thật vẫn dùng 600.000).
            mock.patch.object(auth_service, "HASH_ITERATIONS", 1000),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.tmp.cleanup()

    def count_rows(self, table: str) -> int:
        with database.get_connection() as conn:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
