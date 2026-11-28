import unittest
from unittest import mock

from services import chat_history_service
from services.auth_service import register
from services.chat_history_service import delete_session, get_messages, list_sessions, make_title, save_exchange
from services.tutor_chat_service import ChatMessage
from tests.helpers import TempDatabaseTestCase


def exchange(question: str, answer: str, mode: str = "explain", tools=None) -> list[ChatMessage]:
    return [ChatMessage("user", question, mode=mode), ChatMessage("assistant", answer, tools or [], mode=mode)]


class TestChatHistoryService(TempDatabaseTestCase):
    def setUp(self):
        super().setUp()
        register("lan", "matkhau123")
        register("minh", "matkhau123")

    def test_first_exchange_creates_session_titled_by_question(self):
        history = exchange("Since hay for?", "Dùng for với khoảng thời gian.")
        session_id = save_exchange("lan", None, history)

        sessions = list_sessions("lan")
        self.assertEqual([s.session_id for s in sessions], [session_id])
        self.assertEqual(sessions[0].title, "Since hay for?")
        self.assertEqual(sessions[0].message_count, 2)

    def test_next_exchanges_are_appended_to_same_session(self):
        history = exchange("Q1", "A1")
        session_id = save_exchange("lan", None, history)
        history += exchange("Q2", "A2")
        self.assertEqual(save_exchange("lan", session_id, history), session_id)

        messages = get_messages("lan", session_id)
        self.assertEqual([m.content for m in messages], ["Q1", "A1", "Q2", "A2"])

    def test_unsaved_history_is_saved_in_full(self):
        # Khách chat 1 lượt rồi đăng nhập và hỏi tiếp: cả 2 lượt được lưu.
        history = exchange("Q1", "A1") + exchange("Q2", "A2")
        session_id = save_exchange("lan", None, history)
        self.assertEqual(len(get_messages("lan", session_id)), 4)

    def test_mode_and_tools_are_kept(self):
        history = exchange("I go to Japan.", "You can say: I went.", mode="practice", tools=["get_learner_profile"])
        session_id = save_exchange("lan", None, history)
        answer = get_messages("lan", session_id)[1]
        self.assertEqual(answer.mode, "practice")
        self.assertEqual(answer.tools_used, ["get_learner_profile"])

    def test_most_recently_updated_session_comes_first(self):
        times = iter(["2026-11-28T10:00:00", "2026-11-28T11:00:00", "2026-11-28T12:00:00"])
        with mock.patch.object(chat_history_service, "now") as fake_now:
            fake_now.side_effect = lambda: mock.Mock(isoformat=lambda: next(times))
            old = save_exchange("lan", None, exchange("Old", "A"))
            new = save_exchange("lan", None, exchange("New", "A"))
            save_exchange("lan", old, exchange("Old", "A") + exchange("Again", "A"))
        self.assertEqual([s.session_id for s in list_sessions("lan")], [old, new])

    def test_users_cannot_read_append_or_delete_others_sessions(self):
        session_id = save_exchange("lan", None, exchange("Q", "A"))

        self.assertIsNone(get_messages("minh", session_id))
        self.assertFalse(delete_session("minh", session_id))
        # Ghi vào session của người khác -> tạo session mới cho chính mình, không chèn vào session kia.
        other = save_exchange("minh", session_id, exchange("Q", "A"))
        self.assertNotEqual(other, session_id)
        self.assertEqual(len(get_messages("lan", session_id)), 2)

    def test_delete_removes_messages(self):
        session_id = save_exchange("lan", None, exchange("Q", "A"))
        self.assertTrue(delete_session("lan", session_id))
        self.assertEqual(list_sessions("lan"), [])
        self.assertEqual(self.count_rows("chat_messages"), 0)

    def test_long_title_is_shortened(self):
        title = make_title("word " * 30)
        self.assertLessEqual(len(title), chat_history_service.CHAT_TITLE_MAX_CHARS)
        self.assertTrue(title.endswith("…"))


if __name__ == "__main__":
    unittest.main()
