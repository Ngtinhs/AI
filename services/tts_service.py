"""
Text-to-Speech chạy trên máy bằng model Hugging Face (mặc định facebook/mms-tts-eng, kiến trúc VITS).

- transformers + torch là thư viện tùy chọn (requirements-tts.txt). Thiếu thì app vẫn chạy, chỉ ẩn nút nghe.
- Model chỉ được nạp một lần cho cả server (lần đầu mất vài chục giây), dùng chung giữa các phiên.
- MMS-TTS English chỉ đọc chữ tiếng Anh; ký tự khác (tiếng Việt có dấu, số...) bị bỏ qua.
"""

import importlib.util
import io
import re
import threading
import wave
from functools import lru_cache

import numpy as np

from config.settings import TTS_MAX_CHARS, TTS_SPEAKING_RATE, settings

_load_lock = threading.Lock()


@lru_cache(maxsize=1)
def is_available() -> bool:
    return all(importlib.util.find_spec(name) is not None for name in ("torch", "transformers"))


def clean_text(text: str, max_chars: int = TTS_MAX_CHARS) -> str:
    """Bỏ ký hiệu Markdown và cắt văn bản dài tại cuối câu gần nhất trong giới hạn."""
    text = re.sub(r"[*_#`>|~\[\]]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= max_chars:
        return text

    cut = text[:max_chars]
    sentence_end = max(cut.rfind(mark) for mark in ".!?")
    return cut[: sentence_end + 1] if sentence_end > 0 else cut


@lru_cache(maxsize=1)
def _load_model():
    # Import tại đây: transformers/torch nặng, chỉ nạp khi thật sự cần đọc.
    from transformers import AutoTokenizer, VitsModel

    tokenizer = AutoTokenizer.from_pretrained(settings.tts_model)
    model = VitsModel.from_pretrained(settings.tts_model)
    model.eval()
    return tokenizer, model


def _get_model():
    # Khóa để nhiều phiên bấm nghe cùng lúc không nạp model hai lần.
    with _load_lock:
        return _load_model()


def _generate_waveform(text: str) -> tuple[np.ndarray, int]:
    import torch

    tokenizer, model = _get_model()
    inputs = tokenizer(text, return_tensors="pt")
    if inputs["input_ids"].shape[-1] == 0:
        raise ValueError("Không có chữ tiếng Anh nào để đọc.")
    with torch.inference_mode():
        waveform = model(**inputs, speaking_rate=TTS_SPEAKING_RATE).waveform[0]
    return waveform.cpu().numpy(), model.config.sampling_rate


def to_wav(samples: np.ndarray, sample_rate: int) -> bytes:
    """Mảng float trong [-1, 1] -> file WAV mono 16-bit (không cần thêm thư viện xử lý âm thanh)."""
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm.tobytes())
    return buffer.getvalue()


def synthesize(text: str) -> bytes:
    """Trả về nội dung file WAV."""
    if not is_available():
        raise RuntimeError("Chưa cài thư viện Text-to-Speech (pip install -r requirements-tts.txt).")
    text = clean_text(text)
    if not text:
        raise ValueError("Không có nội dung để đọc.")
    samples, sample_rate = _generate_waveform(text)
    return to_wav(samples, sample_rate)
