"""
Test giao diện bằng Streamlit AppTest (chạy app thật nhưng không cần mở trình duyệt).
Cần cài streamlit; nếu chưa cài thì các test này được bỏ qua.
Không gọi YouTube/AI model.
"""

import unittest
from unittest import mock

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from config.settings import PROJECT_ROOT
from services import auth_service, embedding_service, moderation_service, search_service, tts_service
from services import chat_history_service, tutor_chat_service
from services.assessment_service import get_latest_assessment, load_question_bank
from services.lesson_service import save_lesson
from services.moderation_service import ModerationResult
from services.tutor_chat_service import ChatMessage
from services.profile_service import get_profile
from tests.helpers import TempDatabaseTestCase, fake_embed_query, fake_embed_texts, topic_analysis
from tests.test_lesson_service import VIDEO_URL, sample_analysis


class FakeReply:
    """Thay TutorReply: không gọi AI model."""

    TEXT = "'Itinerary' nghĩa là lịch trình."

    def __init__(self, history, context, provider="gpt", mode="explain", on_tool_call=None):
        self.tools_used = []
        self.on_tool_call = on_tool_call

    def __iter__(self):
        self.tools_used.append("get_learner_profile")
        self.on_tool_call("Learner Profile")
        yield self.TEXT


class FailingReply(FakeReply):
    def __iter__(self):
        raise RuntimeError("AI Tutor gặp lỗi: API down")
        yield

PAGES = [
    "views/dashboard.py",
    "views/placement_test.py",
    "views/learner_profile.py",
    "views/youtube_learning.py",
    "views/ai_tutor.py",
    "views/vocabulary.py",
    "views/progress.py",
    "views/login.py",
]


@unittest.skipIf(AppTest is None, "streamlit chưa được cài")
class TestAppPages(TempDatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.app = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=30)
        self.app.run()

    def open_page(self, page):
        self.app.switch_page(page)
        self.app.run()
        self.assertFalse(self.app.exception, f"{page}: {self.app.exception}")

    def answer_all_correct(self):
        for question in load_question_bank().questions:
            self.app.radio(key=f"pt_{question.id}").set_value(question.correct_index)
        self.app.button[0].click()  # nút "Nộp bài" (form_submit_button)
        self.app.run()

    def test_all_pages_open_as_guest(self):
        for page in PAGES:
            self.open_page(page)

    def test_profile_requires_login(self):
        self.open_page("views/learner_profile.py")
        self.assertIn("đăng nhập", self.app.info[0].value.lower())

    def test_guest_can_take_test_but_result_is_not_saved(self):
        self.open_page("views/placement_test.py")
        self.answer_all_correct()

        self.assertEqual(self.app.session_state["guest_result"].overall_level, "B2")
        self.assertIn("chưa được lưu", self.app.warning[0].value)
        self.assertEqual(self.count_rows("assessments"), 0)

    def test_guest_result_is_saved_after_register(self):
        self.open_page("views/placement_test.py")
        self.answer_all_correct()

        self.open_page("views/login.py")
        self.app.text_input[2].input("lan")  # tab Đăng ký: tên đăng nhập
        self.app.text_input[3].input("matkhau123")
        self.app.text_input[4].input("matkhau123")
        self.app.button[1].click()  # nút "Đăng ký"
        self.app.run()

        self.assertEqual(self.app.session_state["user_id"], "lan")
        self.assertEqual(get_profile("lan").current_level, "B2")
        self.assertEqual(get_latest_assessment("lan").user_id, "lan")

    def test_logged_in_user_result_is_saved(self):
        auth_service.register("minh", "matkhau123")
        self.app.session_state["user_id"] = "minh"
        self.open_page("views/placement_test.py")
        self.answer_all_correct()

        self.assertEqual(get_profile("minh").current_level, "B2")

    def test_progress_asks_guest_to_login(self):
        self.open_page("views/progress.py")
        self.assertIn("đăng nhập", self.app.info[0].value.lower())

    def test_progress_lists_saved_lessons(self):
        auth_service.register("minh", "matkhau123")
        save_lesson("minh", "dQw4w9WgXcQ", VIDEO_URL, "B1", "test-v1", sample_analysis())
        self.app.session_state["user_id"] = "minh"
        self.open_page("views/progress.py")

        page_text = " ".join(m.value for m in self.app.markdown)
        self.assertIn(VIDEO_URL, page_text)
        self.assertTrue(any(b.label == "Mở lại" for b in self.app.button))

    def open_quiz(self, lesson_key="lesson-1"):
        self.app.session_state["analysis"] = sample_analysis()
        self.app.session_state["video_url"] = VIDEO_URL
        self.app.session_state["lesson_level"] = "B1"
        self.app.session_state["lesson_key"] = lesson_key
        self.open_page("views/youtube_learning.py")

    def click(self, label):
        next(b for b in self.app.button if b.label == label).click()
        self.app.run()

    def test_quiz_has_no_preselected_answer(self):
        self.open_quiz()
        self.click("Check my answers")
        self.assertIn("chưa trả lời", self.app.warning[-1].value)

    def test_quiz_scores_when_all_answered(self):
        self.open_quiz()
        for question_radio in self.app.radio:
            question_radio.set_value(0)  # sample_analysis: đáp án đúng luôn là 0
        self.click("Check my answers")
        self.assertIn("5/5", self.app.success[-1].value)

    def test_lesson_has_listen_buttons(self):
        with (
            mock.patch.object(tts_service, "is_available", return_value=True),
            mock.patch.object(tts_service, "synthesize", return_value=b"RIFF-fake-audio") as synthesize,
        ):
            self.open_quiz()
            self.click_first("🔊 Nghe từ")
            synthesize.assert_called_once_with("word0")  # chỉ đọc từ, không đọc câu ví dụ
            self.click_first("🔊 Nghe ví dụ")
            synthesize.assert_called_with("Ex.")
        self.assertEqual(len(self.app.get("audio")), 2)

    def click_first(self, label):
        next(b for b in self.app.button if b.label == label).click()
        self.app.run()

    # ----- AI Tutor -----

    def send_chat(self, text):
        self.app.chat_input[0].set_value(text)
        self.app.run()
        self.assertFalse(self.app.exception, self.app.exception)

    def test_ai_tutor_answers_and_keeps_history(self):
        self.open_page("views/ai_tutor.py")
        with (
            mock.patch.object(moderation_service, "moderate", return_value=None),
            mock.patch.object(tutor_chat_service, "TutorReply", FakeReply),
        ):
            self.send_chat("What does 'itinerary' mean?")

        history = self.app.session_state["chat_history"]
        self.assertEqual([m.role for m in history], ["user", "assistant"])
        self.assertEqual(history[1].content, FakeReply.TEXT)
        self.assertEqual(history[1].tools_used, ["get_learner_profile"])
        self.assertEqual(self.count_rows("chat_sessions"), 0)  # Khách: không lưu database

    def chat_as_logged_in_user(self, *questions):
        auth_service.register("minh", "matkhau123")
        self.app.session_state["user_id"] = "minh"
        self.open_page("views/ai_tutor.py")
        with (
            mock.patch.object(moderation_service, "moderate", return_value=None),
            mock.patch.object(tutor_chat_service, "TutorReply", FakeReply),
        ):
            for question in questions:
                self.send_chat(question)

    def sidebar_button(self, label):
        return next(b for b in self.app.sidebar.button if b.label == label)

    def test_logged_in_chat_is_saved_and_listed(self):
        self.chat_as_logged_in_user("Since hay for?", "Thêm ví dụ")

        sessions = chat_history_service.list_sessions("minh")
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].message_count, 4)
        self.assertEqual(self.app.session_state["chat_session_id"], sessions[0].session_id)
        self.assertEqual(self.sidebar_button("Since hay for?").proto.type, "primary")  # Đang mở

    def test_open_old_chat_from_sidebar(self):
        self.chat_as_logged_in_user("Since hay for?")
        self.click("➕ Trò chuyện mới")
        self.assertEqual(self.app.session_state["chat_history"], [])

        self.sidebar_button("Since hay for?").click()
        self.app.run()
        history = self.app.session_state["chat_history"]
        self.assertEqual([m.content for m in history], ["Since hay for?", FakeReply.TEXT])

    def test_delete_chat_from_sidebar(self):
        self.chat_as_logged_in_user("Since hay for?")
        self.sidebar_button("Xóa").click()
        self.app.run()

        self.assertEqual(chat_history_service.list_sessions("minh"), [])
        self.assertEqual(self.app.session_state["chat_history"], [])
        self.assertIsNone(self.app.session_state["chat_session_id"])

    def test_listen_button_follows_mode_of_each_reply(self):
        self.app.session_state["chat_history"] = [
            ChatMessage("user", "Since hay for?"),
            ChatMessage("assistant", "Dùng 'for' với khoảng thời gian.", mode="explain"),
            ChatMessage("user", "I go to Japan last year."),
            ChatMessage("assistant", "You can say: I went to Japan last year.", mode="practice"),
        ]
        self.app.session_state["chat_mode"] = "practice"
        with mock.patch.object(tts_service, "is_available", return_value=True):
            self.open_page("views/ai_tutor.py")

        listen_buttons = [b for b in self.app.button if b.label == "🔊 Nghe"]
        self.assertEqual([b.key for b in listen_buttons], ["tts_chat_3"])

    def test_ai_tutor_blocks_flagged_message(self):
        flagged = ModerationResult(flagged=True, category="violence", reason_vi="Nội dung bạo lực.")
        self.open_page("views/ai_tutor.py")
        with (
            mock.patch.object(moderation_service, "moderate", return_value=flagged),
            mock.patch.object(tutor_chat_service, "TutorReply", FakeReply),
        ):
            self.send_chat("something harmful")

        self.assertIn("Nội dung bạo lực", self.app.warning[-1].value)
        self.assertEqual(self.app.session_state["chat_history"], [])

    def test_ai_tutor_error_does_not_keep_unanswered_question(self):
        self.open_page("views/ai_tutor.py")
        with (
            mock.patch.object(moderation_service, "moderate", return_value=None),
            mock.patch.object(tutor_chat_service, "TutorReply", FailingReply),
        ):
            self.send_chat("Hello")

        self.assertIn("API down", self.app.error[-1].value)
        self.assertEqual(self.app.session_state["chat_history"], [])

    # ----- Semantic search (Progress) -----

    def open_progress_with_lesson(self):
        auth_service.register("minh", "matkhau123")
        save_lesson("minh", "travel1", "https://youtu.be/travel1", "B1", "test-v1", topic_analysis("travel"))
        self.app.session_state["user_id"] = "minh"
        self.open_page("views/progress.py")

    def test_search_needs_embedding_key(self):
        with mock.patch.object(embedding_service, "is_configured", return_value=False):
            self.open_progress_with_lesson()
        self.assertIn("EMBEDDING_API_KEY", self.app.info[0].value)

    def test_index_then_search_saved_lessons(self):
        with (
            mock.patch.object(embedding_service, "is_configured", return_value=True),
            mock.patch.object(search_service, "embed_texts", side_effect=fake_embed_texts),
            mock.patch.object(search_service, "embed_query", side_effect=fake_embed_query),
        ):
            self.open_progress_with_lesson()
            self.assertIn("chưa được lập chỉ mục", self.app.warning[0].value)

            self.click_first("Lập chỉ mục ngay")
            self.assertEqual(self.count_rows("embeddings"), 11)
            self.assertFalse(any("chưa được lập chỉ mục" in w.value for w in self.app.warning))

            self.app.text_input[0].input("luggage")
            self.click_first("Tìm kiếm")

        # Embedding giả chỉ phân biệt chủ đề, nên mọi mục về du lịch có điểm như nhau.
        result_buttons = [b for b in self.app.button if b.label == "Mở bài học"]
        self.assertEqual(len(result_buttons), 5)
        self.assertTrue(any("travel" in caption.value for caption in self.app.caption))

        result_buttons[0].click()
        self.app.run()
        self.assertEqual(self.app.session_state["video_url"], "https://youtu.be/travel1")

    def test_logout_clears_session(self):
        self.app.session_state["user_id"] = "minh"
        self.open_page("views/login.py")
        self.app.button[-1].click()  # "Đăng xuất" trong trang tài khoản
        self.app.run()
        self.assertNotIn("user_id", self.app.session_state)


if __name__ == "__main__":
    unittest.main()
