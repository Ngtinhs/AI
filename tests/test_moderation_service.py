import json
import unittest
from types import SimpleNamespace
from unittest import mock

from services import moderation_service


def fake_client(result: dict | None = None, error: Exception | None = None):
    create = mock.Mock(return_value=SimpleNamespace(output_text=json.dumps(result)), side_effect=error)
    return SimpleNamespace(responses=SimpleNamespace(create=create))


class TestModerate(unittest.TestCase):
    def moderate(self, client, enabled=True):
        settings = SimpleNamespace(moderation_enabled=enabled, llm_model="test-model")
        with (
            mock.patch.object(moderation_service, "chat_client", return_value=client),
            mock.patch.object(moderation_service, "settings", settings),
        ):
            return moderation_service.moderate("some message")

    def test_flagged_message(self):
        client = fake_client({"flagged": True, "category": "violence", "reason_vi": "Bạo lực."})
        result = self.moderate(client)
        self.assertTrue(result.flagged)
        self.assertEqual(result.category, "violence")
        kwargs = client.responses.create.call_args.kwargs
        self.assertEqual(kwargs["text"]["format"]["type"], "json_schema")
        self.assertEqual(kwargs["input"], "some message")

    def test_safe_message(self):
        result = self.moderate(fake_client({"flagged": False, "category": "safe", "reason_vi": "Ổn."}))
        self.assertFalse(result.flagged)

    def test_disabled_does_not_call_api(self):
        client = fake_client()
        self.assertIsNone(self.moderate(client, enabled=False))
        client.responses.create.assert_not_called()

    def test_api_error_fails_open(self):
        with self.assertLogs(moderation_service.logger, level="ERROR"):
            self.assertIsNone(self.moderate(fake_client(error=ValueError("down"))))

    def test_invalid_response_fails_open(self):
        with self.assertLogs(moderation_service.logger, level="ERROR"):
            self.assertIsNone(self.moderate(fake_client({"flagged": "maybe"})))


if __name__ == "__main__":
    unittest.main()
