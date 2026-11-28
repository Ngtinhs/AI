import streamlit as st

from services.embedding_service import MISSING_EMBEDDING_KEY_MESSAGE
from services.embedding_service import is_configured as embeddings_configured
from services.lesson_service import get_lesson, list_lessons
from services.search_service import (
    DOCUMENT_KINDS,
    KIND_LABELS,
    SearchResult,
    index_missing_lessons,
    search,
    unindexed_lesson_ids,
)
from services.session_service import current_user_id, search_results, set_search_results, show_lesson
from utils.ui import DATETIME_FORMAT, Page, coming_soon, login_link, page_header


def open_lesson(user_id: str, lesson_id: int, video_url: str, level: str) -> None:
    analysis = get_lesson(user_id, lesson_id)
    if analysis:
        show_lesson(analysis, video_url, level)
        st.switch_page(Page.YOUTUBE_LEARNING)


def result_text(result: SearchResult) -> tuple[str, str]:
    """(dòng chính, dòng phụ) để hiển thị một kết quả."""
    payload = result.payload
    if result.kind == "vocabulary":
        return f"**{payload['word']}** — {payload['meaning_vi']}", payload["example"]
    if result.kind == "sentence":
        return f"**{payload['english']}**", payload["vietnamese"]
    return payload["english"], payload["vietnamese"]


def render_search(user_id: str) -> None:
    st.subheader("🔎 Tìm kiếm theo nghĩa")
    st.caption(
        "Tìm từ vựng, câu mẫu, tóm tắt trong các bài đã học theo ý nghĩa, không cần đúng từ khóa. "
        "Có thể gõ tiếng Anh hoặc tiếng Việt."
    )
    if not embeddings_configured():
        st.info(MISSING_EMBEDDING_KEY_MESSAGE)
        return

    missing = unindexed_lesson_ids(user_id)
    if missing:
        col1, col2 = st.columns([3, 1], vertical_alignment="center")
        col1.warning(f"{len(missing)} bài học chưa được lập chỉ mục nên chưa tìm kiếm được.")
        if col2.button("Lập chỉ mục ngay", use_container_width=True):
            try:
                with st.spinner("Đang tạo embedding..."):
                    count = index_missing_lessons(user_id)
                st.toast(f"Đã lập chỉ mục {count} bài học.", icon="✅")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))

    with st.form("semantic_search"):
        query = st.text_input("Nội dung cần tìm", placeholder="vd: đi du lịch, ordering food, cảm xúc vui vẻ")
        kinds = st.multiselect(
            "Tìm trong", options=DOCUMENT_KINDS, default=DOCUMENT_KINDS, format_func=KIND_LABELS.get
        )
        submitted = st.form_submit_button("Tìm kiếm", type="primary")

    if submitted:
        try:
            with st.spinner("Đang tìm..."):
                set_search_results(search(user_id, query, kinds=kinds))
        except ValueError as exc:
            st.warning(str(exc))
        except Exception as exc:
            st.error(str(exc))

    results = search_results()
    if results is None:
        return
    if not results:
        st.write("Không tìm thấy nội dung liên quan trong các bài đã học.")
    for number, result in enumerate(results, start=1):
        main, detail = result_text(result)
        with st.container(border=True):
            col1, col2 = st.columns([4, 1])
            col1.markdown(f"{KIND_LABELS[result.kind]} · {main}")
            col1.caption(f"{detail}  \nĐộ liên quan: {result.score:.0%} · {result.video_url}")
            if col2.button("Mở bài học", key=f"search_open_{number}"):
                open_lesson(user_id, result.lesson_id, result.video_url, result.learner_level)


page_header("📈 Progress", "Theo dõi tiến bộ học tập.")

user_id = current_user_id()

if not user_id:
    st.subheader("📚 Bài học của tôi")
    st.info("🔐 Đăng nhập để lưu và xem lại các bài học YouTube của bạn.")
    login_link()
else:
    lessons = list_lessons(user_id)
    if lessons:
        render_search(user_id)
        st.divider()

    st.subheader("📚 Bài học của tôi")
    if not lessons:
        st.write("Bạn chưa có bài học nào. Hãy phân tích một video để bắt đầu.")
        st.page_link(Page.YOUTUBE_LEARNING, label="Mở YouTube Learning", icon="▶️")

    for lesson in lessons:
        with st.container(border=True):
            col1, col2 = st.columns([4, 1])
            col1.markdown(f"**{lesson.video_url}**")
            col1.caption(f"Trình độ: {lesson.learner_level} · Tạo lúc: {lesson.created_at:{DATETIME_FORMAT}}")
            if col2.button("Mở lại", key=f"open_lesson_{lesson.lesson_id}"):
                open_lesson(user_id, lesson.lesson_id, lesson.video_url, lesson.learner_level)

coming_soon(
    "Thống kê tiến bộ",
    "Week 5",
    [
        "Thống kê kết quả Quiz và từ vựng.",
        "Phân loại bài học theo chủ đề (category).",
        "Phân tích kỹ năng còn yếu.",
        "Gợi ý nội dung học tiếp theo.",
        "Đánh giá lại trình độ.",
    ],
)
