"""
Test không nạp model thật (chậm, cần mạng lần đầu).
Chạy thêm test với model thật: đặt biến môi trường RUN_TTS_MODEL_TEST=1.
"""

import io
import os
import unittest
import wave
from unittest import mock

import numpy as np

from services import tts_service


class TestCleanText(unittest.TestCase):
    def test_removes_markdown(self):
        self.assertEqual(tts_service.clean_text("**Hello**  `world` #1"), "Hello world 1")

    def test_long_text_is_cut_at_sentence_end(self):
        text = "First sentence. Second sentence is longer."
        self.assertEqual(tts_service.clean_text(text, max_chars=25), "First sentence.")

    def test_long_text_without_sentence_end_is_cut_at_limit(self):
        self.assertEqual(tts_service.clean_text("a" * 50, max_chars=10), "a" * 10)


class TestToWav(unittest.TestCase):
    def test_wav_header_and_length(self):
        samples = np.sin(np.linspace(0, 100, 16000)).astype(np.float32) * 2  # có giá trị vượt [-1, 1]
        with wave.open(io.BytesIO(tts_service.to_wav(samples, 16000))) as wav_file:
            self.assertEqual(wav_file.getnchannels(), 1)
            self.assertEqual(wav_file.getsampwidth(), 2)
            self.assertEqual(wav_file.getframerate(), 16000)
            self.assertEqual(wav_file.getnframes(), 16000)


class TestSynthesize(unittest.TestCase):
    def test_returns_wav_from_model_output(self):
        with (
            mock.patch.object(tts_service, "is_available", return_value=True),
            mock.patch.object(tts_service, "_generate_waveform", return_value=(np.zeros(800), 16000)) as generate,
        ):
            audio = tts_service.synthesize("**Hello** there.")
        generate.assert_called_once_with("Hello there.")
        self.assertEqual(audio[:4], b"RIFF")

    def test_missing_libraries(self):
        with mock.patch.object(tts_service, "is_available", return_value=False):
            with self.assertRaises(RuntimeError):
                tts_service.synthesize("Hello")

    def test_empty_text(self):
        with mock.patch.object(tts_service, "is_available", return_value=True):
            with self.assertRaises(ValueError):
                tts_service.synthesize(" ** ")


@unittest.skipUnless(os.getenv("RUN_TTS_MODEL_TEST") == "1", "Đặt RUN_TTS_MODEL_TEST=1 để chạy với model thật.")
class TestRealModel(unittest.TestCase):
    def test_reads_english_sentence(self):
        audio = tts_service.synthesize("Where is the nearest train station?")
        with wave.open(io.BytesIO(audio)) as wav_file:
            self.assertGreater(wav_file.getnframes() / wav_file.getframerate(), 1.0)


if __name__ == "__main__":
    unittest.main()
