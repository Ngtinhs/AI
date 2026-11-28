"""SQLite: một file data/app.db, mỗi bảng có vài cột tra cứu + một cột *_json chứa toàn bộ model."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from config.settings import DB_PATH, DB_TIMEOUT_SECONDS

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    username      TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    salt          TEXT NOT NULL,
    iterations    INTEGER NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiles (
    user_id       TEXT PRIMARY KEY REFERENCES accounts(username),
    current_level TEXT,
    profile_json  TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assessments (
    assessment_id TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL REFERENCES accounts(username),
    overall_level TEXT NOT NULL,
    completed_at  TEXT NOT NULL,
    result_json   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lessons (
    lesson_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        TEXT NOT NULL REFERENCES accounts(username),
    video_id       TEXT NOT NULL,
    video_url      TEXT NOT NULL,
    learner_level  TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    category       TEXT,
    analysis_json  TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    UNIQUE (user_id, video_id, learner_level)
);

-- Vector embedding (float32) của từ vựng, câu mẫu, tóm tắt trong bài học, dùng cho tìm kiếm theo nghĩa.
CREATE TABLE IF NOT EXISTS embeddings (
    embedding_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    lesson_id     INTEGER NOT NULL REFERENCES lessons(lesson_id) ON DELETE CASCADE,
    user_id       TEXT NOT NULL REFERENCES accounts(username),
    kind          TEXT NOT NULL,
    content       TEXT NOT NULL,
    payload_json  TEXT NOT NULL,
    model         TEXT NOT NULL,
    vector        BLOB NOT NULL,
    created_at    TEXT NOT NULL
);

-- Lịch sử trò chuyện với AI Tutor (chỉ của người đã đăng nhập).
CREATE TABLE IF NOT EXISTS chat_sessions (
    session_id    TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL REFERENCES accounts(username),
    title         TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    message_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    TEXT NOT NULL REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
    role          TEXT NOT NULL,
    content       TEXT NOT NULL,
    mode          TEXT NOT NULL,
    tools_json    TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_assessments_user ON assessments(user_id, completed_at);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_user ON chat_sessions(user_id, updated_at);
CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id, message_id);
CREATE INDEX IF NOT EXISTS idx_lessons_user ON lessons(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_embeddings_user ON embeddings(user_id, model);
CREATE INDEX IF NOT EXISTS idx_embeddings_lesson ON embeddings(lesson_id);
"""

_initialized_paths: set[str] = set()
# Connection của transaction đang mở trong luồng/phiên hiện tại (None = chưa có).
_active_connection: ContextVar[sqlite3.Connection | None] = ContextVar("_active_connection", default=None)


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=DB_TIMEOUT_SECONDS)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    if str(DB_PATH) not in _initialized_paths:
        conn.executescript(SCHEMA)
        _initialized_paths.add(str(DB_PATH))
    return conn


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """
    Mở một transaction: commit khi thoát khối `with` bình thường, rollback khi có lỗi.

    Gọi lồng nhau sẽ dùng chung connection của khối ngoài cùng, nên nhiều thao tác
    (vd. lưu assessment + cập nhật profile) cùng thành công hoặc cùng bị hủy.
    """
    active = _active_connection.get()
    if active is not None:
        yield active
        return

    conn = _connect()
    token = _active_connection.set(conn)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        _active_connection.reset(token)
        conn.close()


def fetch_one(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    with get_connection() as conn:
        return conn.execute(sql, params).fetchone()


def fetch_all(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    with get_connection() as conn:
        return conn.execute(sql, params).fetchall()


def execute(sql: str, params: tuple = ()) -> int:
    """Chạy UPDATE/DELETE, trả về số dòng bị ảnh hưởng."""
    with get_connection() as conn:
        return conn.execute(sql, params).rowcount


def insert_many(table: str, rows: list[dict]) -> None:
    """Mọi dòng phải có cùng tập cột."""
    if not rows:
        return
    columns = ", ".join(rows[0])
    placeholders = ", ".join("?" * len(rows[0]))
    sql = f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"
    with get_connection() as conn:
        conn.executemany(sql, [tuple(row.values()) for row in rows])


def insert(table: str, row: dict, ignore: bool = False) -> int:
    """Trả về số dòng được thêm (0 khi `ignore=True` và bản ghi đã tồn tại)."""
    verb = "INSERT OR IGNORE" if ignore else "INSERT"
    columns = ", ".join(row)
    placeholders = ", ".join("?" * len(row))
    sql = f"{verb} INTO {table} ({columns}) VALUES ({placeholders})"
    with get_connection() as conn:
        return conn.execute(sql, tuple(row.values())).rowcount


def upsert(table: str, row: dict, keys: tuple[str, ...]) -> None:
    """Thêm mới, hoặc cập nhật mọi cột không thuộc `keys` nếu bản ghi đã tồn tại."""
    columns = ", ".join(row)
    placeholders = ", ".join("?" * len(row))
    updates = ", ".join(f"{col} = excluded.{col}" for col in row if col not in keys)
    sql = (
        f"INSERT INTO {table} ({columns}) VALUES ({placeholders}) "
        f"ON CONFLICT({', '.join(keys)}) DO UPDATE SET {updates}"
    )
    with get_connection() as conn:
        conn.execute(sql, tuple(row.values()))
