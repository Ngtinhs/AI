"""Nút nghe phát âm (Text-to-Speech) dùng chung cho các trang. Tự ẩn khi chưa cài thư viện TTS."""

import streamlit as st

from config.settings import TTS_AUDIO_CACHE_ENTRIES, TTS_SPEAKING_RATE
from services import tts_service

LOADING_MESSAGE = "Đang tạo giọng đọc... (lần đầu cần nạp model, có thể mất khoảng 30 giây)"


@st.cache_data(max_entries=TTS_AUDIO_CACHE_ENTRIES, show_spinner=False)
def cached_speech(text: str, speaking_rate: float) -> bytes:
    """
    Cùng một đoạn văn bản chỉ tạo âm thanh một lần, dùng chung cho mọi người dùng.
    `speaking_rate` nằm trong khóa cache: đổi tốc độ đọc thì không phát lại âm thanh cũ.
    """
    return tts_service.synthesize(text)


def _render_audio(text: str, autoplay: bool) -> None:
    try:
        with st.spinner(LOADING_MESSAGE):
            audio = cached_speech(text, TTS_SPEAKING_RATE)
    except Exception as exc:
        st.caption(f"⚠️ Không đọc được: {exc}")
        return
    st.audio(audio, format="audio/wav", autoplay=autoplay)


def speak_button(text: str, key: str, label: str = "🔊 Nghe") -> None:
    """Bấm để tạo và phát âm thanh; trình phát vẫn hiện ở các lần trang chạy lại sau đó."""
    if not tts_service.is_available():
        return

    shown_key = f"tts_shown_{key}"
    clicked = st.button(label, key=f"tts_{key}", help="AI đọc bằng giọng tiếng Anh (model chạy trên máy).")
    if clicked:
        st.session_state[shown_key] = True
    if st.session_state.get(shown_key):
        _render_audio(text, autoplay=clicked)


def play_speech(text: str) -> None:
    """Đọc ngay (dùng cho câu trả lời mới của AI Tutor ở chế độ luyện hội thoại)."""
    if tts_service.is_available():
        _render_audio(text, autoplay=True)
