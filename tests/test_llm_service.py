import json
import unittest
from types import SimpleNamespace
from unittest import mock

from services import llm_service
from utils.json_schema import json_schema_format
from tests.test_schemas import make_analysis


def fake_client(text: str | None):
    response = SimpleNamespace(output_text=text, usage=None)
    return SimpleNamespace(responses=SimpleNamespace(create=mock.Mock(return_value=response)))


class TestAnalyzeTranscript(unittest.TestCase):
    def setUp(self):
        patches = [mock.patch.object(llm_service, "is_configured", return_value=True)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def analyze_with_response(self, text):
        with mock.patch.object(llm_service, "chat_client", return_value=fake_client(text)):
            return llm_service.analyze_transcript("Hello world.")

    def test_valid_response(self):
        analysis = self.analyze_with_response(json.dumps(make_analysis()))
        self.assertEqual(len(analysis.quiz), 5)

    def test_empty_response_message_is_not_wrapped_twice(self):
        with self.assertRaises(RuntimeError) as ctx:
            self.analyze_with_response("")
        self.assertEqual(str(ctx.exception), "AI model không trả về nội dung.")

    def test_invalid_json_shape(self):
        with self.assertRaises(RuntimeError) as ctx:
            self.analyze_with_response(json.dumps({"summary": {}}))
        self.assertIn("không đúng định dạng", str(ctx.exception))

    def test_api_error(self):
        client = fake_client(None)
        client.responses.create.side_effect = TimeoutError("timeout")
        with mock.patch.object(llm_service, "chat_client", return_value=client):
            with self.assertRaises(RuntimeError) as ctx:
                llm_service.analyze_transcript("Hello world.")
        self.assertIn("Không gọi được AI model", str(ctx.exception))

    def test_missing_api_key(self):
        with mock.patch.object(llm_service, "is_configured", return_value=False):
            with self.assertRaises(RuntimeError) as ctx:
                llm_service.analyze_transcript("Hello world.")
        self.assertEqual(str(ctx.exception), llm_service.MISSING_API_KEY_MESSAGE)

    def test_request_sends_schema_to_model(self):
        client = fake_client(json.dumps(make_analysis()))
        with mock.patch.object(llm_service, "chat_client", return_value=client):
            llm_service.analyze_transcript("Hello world.")
        kwargs = client.responses.create.call_args.kwargs
        self.assertEqual(kwargs["model"], llm_service.settings.llm_model)
        self.assertEqual(kwargs["text"]["format"]["type"], "json_schema")


class TestStrictSchema(unittest.TestCase):
    def test_every_object_is_strict(self):
        def walk(node):
            if isinstance(node, dict):
                self.assertNotIn("default", node)
                if node.get("type") == "object" and "properties" in node:
                    self.assertEqual(set(node["required"]), set(node["properties"]))
                    self.assertIs(node["additionalProperties"], False)
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        text_format = json_schema_format(llm_service.TutorAnalysis)
        self.assertTrue(text_format["strict"])
        walk(text_format["schema"])


if __name__ == "__main__":
    unittest.main()
