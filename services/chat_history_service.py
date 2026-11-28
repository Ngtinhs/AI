"""
Lưu lịch sử trò chuyện với AI Tutor vào SQLite.

Mỗi lượt hỏi - đáp chỉ được lưu khi AI trả lời thành công. Cuộc trò chuyện chưa có trong database
(vd. khách vừa đăng nhập) sẽ được lưu toàn bộ ở lượt đầu tiên.
"""

import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from config.settings import CHAT_SESSION_LIST_LIMIT, CHAT_TITLE_MAX_CHARS
from services.database import execute, fetch_all, fetch_one, get_connection, insert, insert_many
from services.tutor_chat_service import ChatMessage
from utils.clock import now


@dataclass(frozen=True)
class ChatSessionSummary:
    session_id: str
    title: str
    updated_at: datetime
    message_count: int


def make_title(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= CHAT_TITLE_MAX_CHARS:
        return text
    return text[: CHAT_TITLE_MAX_CHARS - 1].rstrip() + "…"


def _message_row(session_id: str, message: ChatMessage, created_at: str) -> dict:
    return {
        "session_id": session_id,
        "role": message.role,
        "content": message.content,
        "mode": message.mode,
        "tools_json": json.dumps(message.tools_used),
        "created_at": created_at,
    }


def save_exchange(
    user_id: str, session_id: str | None, history: list[ChatMessage], new_messages: int = 2
) -> str:
    """
    Lưu lượt hỏi - đáp vừa xong (`new_messages` tin cuối của `history`). Trả về session_id.
    `session_id=None`: tạo cuộc trò chuyện mới và lưu toàn bộ `history`.
    """
    timestamp = now().isoformat()
    with get_connection():
        if session_id is None or not _owns_session(user_id, session_id):
            session_id = uuid.uuid4().hex
            first_question = next((m.content for m in history if m.role == "user"), "Cuộc trò chuyện mới")
            insert(
                "chat_sessions",
                {
                    "session_id": session_id,
                    "user_id": user_id,
                    "title": make_title(first_question),
                    "created_at": timestamp,
                    "updated_at": timestamp,
                },
            )
            to_save = history
        else:
            to_save = history[-new_messages:]
            execute("UPDATE chat_sessions SET updated_at = ? WHERE session_id = ?", (timestamp, session_id))

        insert_many("chat_messages", [_message_row(session_id, m, timestamp) for m in to_save])
    return session_id


def _owns_session(user_id: str, session_id: str) -> bool:
    row = fetch_one("SELECT 1 FROM chat_sessions WHERE session_id = ? AND user_id = ?", (session_id, user_id))
    return row is not None


def list_sessions(user_id: str, limit: int = CHAT_SESSION_LIST_LIMIT) -> list[ChatSessionSummary]:
    rows = fetch_all(
        "SELECT s.session_id, s.title, s.updated_at, COUNT(m.message_id) AS message_count "
        "FROM chat_sessions s LEFT JOIN chat_messages m ON m.session_id = s.session_id "
        "WHERE s.user_id = ? GROUP BY s.session_id "
        "ORDER BY s.updated_at DESC, s.created_at DESC LIMIT ?",
        (user_id, limit),
    )
    return [
        ChatSessionSummary(
            session_id=row["session_id"],
            title=row["title"],
            updated_at=datetime.fromisoformat(row["updated_at"]),
            message_count=row["message_count"],
        )
        for row in rows
    ]


def get_messages(user_id: str, session_id: str) -> list[ChatMessage] | None:
    """None = không có cuộc trò chuyện này, hoặc không thuộc về người dùng."""
    if not _owns_session(user_id, session_id):
        return None
    rows = fetch_all(
        "SELECT role, content, mode, tools_json FROM chat_messages WHERE session_id = ? ORDER BY message_id",
        (session_id,),
    )
    return [
        ChatMessage(row["role"], row["content"], json.loads(row["tools_json"]), mode=row["mode"]) for row in rows
    ]


def delete_session(user_id: str, session_id: str) -> bool:
    """Tin nhắn bị xóa theo (ON DELETE CASCADE)."""
    return execute("DELETE FROM chat_sessions WHERE session_id = ? AND user_id = ?", (session_id, user_id)) > 0
