import streamlit as st

from components.audio import play_speech, speak_button
from config.settings import CHAT_MAX_MESSAGE_CHARS
from prompts.chat_prompt import CHAT_MODE_LABELS
from services.chat_history_service import delete_session, get_messages, list_sessions, save_exchange
from services.llm_service import MISSING_API_KEY_MESSAGE, is_configured
from services.moderation_service import moderate
from services.session_service import (
    chat_history,
    clear_chat,
    current_chat_session_id,
    current_level,
    current_user_id,
    open_chat,
    set_chat_session_id,
)
from services.tutor_chat_service import (
    PROVIDER_LABELS,
    TOOLS,
    ChatMessage,
    TutorContext,
    TutorReply,
    available_providers,
)
from utils.ui import DATETIME_FORMAT, level_text, login_link, page_header

BLOCKED_MESSAGE = (
    "Tin nhắn có nội dung không phù hợp nên không được gửi cho AI Tutor ({reason}). "
    "Hãy hỏi về tiếng Anh nhé!"
)


def tools_caption(tool_names: list[str]) -> str:
    labels = dict.fromkeys(TOOLS[name].label if name in TOOLS else name for name in tool_names)
    return "🔧 Đã tra cứu: " + ", ".join(labels)


def render_message(index: int, message: ChatMessage) -> None:
    with st.chat_message(message.role):
        st.markdown(message.content)
        if message.tools_used:
            st.caption(tools_caption(message.tools_used))
        # Theo chế độ lúc trả lời, không theo chế độ đang chọn: câu trả lời tiếng Việt không đọc được.
        if message.role == "assistant" and message.mode == "practice":
            speak_button(message.content, key=f"chat_{index}")


def answer(question: str, context: TutorContext, provider: str, mode: str) -> None:
    history = chat_history()
    with st.chat_message("user"):
        st.markdown(question)

    with st.spinner("Đang kiểm tra tin nhắn..."):
        moderation = moderate(question)
    if moderation and moderation.flagged:
        st.warning(BLOCKED_MESSAGE.format(reason=moderation.reason_vi))
        return

    history.append(ChatMessage("user", question))
    with st.chat_message("assistant"):
        tool_status = st.empty()
        reply = TutorReply(
            history,
            context,
            provider=provider,
            mode=mode,
            on_tool_call=lambda label: tool_status.caption(f"🔧 Đang tra cứu: {label}..."),
        )
        try:
            text = st.write_stream(reply)
        except Exception as exc:
            history.pop()  # Câu hỏi chưa được trả lời: bỏ khỏi lịch sử để có thể hỏi lại.
            tool_status.empty()
            st.error(str(exc))
            return

        tool_status.empty()
        if reply.tools_used:
            st.caption(tools_caption(reply.tools_used))
        if mode == "practice":
            play_speech(text)

    history.append(ChatMessage("assistant", text, reply.tools_used, mode=mode))
    if context.user_id:
        save_history(context.user_id, history)


def save_history(user_id: str, history: list[ChatMessage]) -> None:
    """Lỗi khi lưu không làm gián đoạn cuộc trò chuyện: tin nhắn vẫn còn trong phiên."""
    try:
        set_chat_session_id(save_exchange(user_id, current_chat_session_id(), history))
    except Exception as exc:
        st.warning(f"Không lưu được lịch sử trò chuyện: {exc}")


def render_history_sidebar(user_id: str) -> None:
    with st.sidebar:
        st.divider()
        st.markdown("**💬 Lịch sử trò chuyện**")
        sessions = list_sessions(user_id)
        if not sessions:
            st.caption("Chưa có cuộc trò chuyện nào.")
            return

        active_id = current_chat_session_id()
        for session in sessions:
            col_open, col_delete = st.columns([5, 1], vertical_alignment="center")
            clicked = col_open.button(
                session.title,
                key=f"chat_open_{session.session_id}",
                type="primary" if session.session_id == active_id else "secondary",
                help=f"{session.message_count} tin nhắn · {session.updated_at:{DATETIME_FORMAT}}",
                use_container_width=True,
            )
            if clicked:
                messages = get_messages(user_id, session.session_id)
                if messages is not None:
                    open_chat(session.session_id, messages)
                    st.rerun()

            with col_delete.popover("🗑️", help="Xóa cuộc trò chuyện"):
                st.write("Xóa cuộc trò chuyện này? Không thể khôi phục.")
                if st.button("Xóa", key=f"chat_delete_{session.session_id}", type="primary"):
                    delete_session(user_id, session.session_id)
                    if session.session_id == active_id:
                        clear_chat()
                    st.rerun()


page_header("🤖 AI Tutor", "Hỏi gia sư AI về ngữ pháp, từ vựng, bài học đã lưu, hoặc luyện hội thoại tiếng Anh.")

if not is_configured():
    st.error(MISSING_API_KEY_MESSAGE)
    st.stop()

user_id = current_user_id()
level = current_level()

col_mode, col_model, col_clear = st.columns([3, 2, 1], vertical_alignment="bottom")
mode = col_mode.radio(
    "Chế độ",
    options=list(CHAT_MODE_LABELS),
    format_func=CHAT_MODE_LABELS.get,
    key="chat_mode",
)
providers = available_providers()
provider = col_model.selectbox(
    "Model",
    options=providers,
    format_func=PROVIDER_LABELS.get,
    key="chat_provider",
    disabled=len(providers) == 1,
    help="Thêm HF_TOKEN vào file .env để dùng thêm Llama 3 qua Hugging Face.",
)
if col_clear.button("➕ Trò chuyện mới", use_container_width=True):
    clear_chat()
    st.rerun()

st.caption(f"AI Tutor trả lời theo trình độ: **{level_text(level)}**.")
if not user_id:
    st.info(
        "Đăng nhập để lưu lịch sử trò chuyện, và để AI Tutor tra cứu được bài học đã lưu. "
        "Khi chưa đăng nhập, cuộc trò chuyện mất khi tải lại trang."
    )
    login_link()

for index, message in enumerate(chat_history()):
    render_message(index, message)

question = st.chat_input("Nhập câu hỏi cho AI Tutor...", max_chars=CHAT_MAX_MESSAGE_CHARS)
if question and question.strip():
    answer(question.strip(), TutorContext(user_id=user_id, level=level), provider, mode)

# Vẽ sau cùng để danh sách đã có cuộc trò chuyện vừa được lưu ở lượt hỏi này.
if user_id:
    render_history_sidebar(user_id)
