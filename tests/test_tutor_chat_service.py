import json
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from services import search_service, tutor_chat_service
from services.auth_service import register
from services.lesson_service import save_lesson
from services.tutor_chat_service import ChatMessage, TutorContext, TutorReply, run_tool
from tests.helpers import TempDatabaseTestCase, fake_embed_query, fake_embed_texts, topic_analysis

USER = TutorContext(user_id="lan", level="B1")
GUEST = TutorContext(user_id=None, level="A2")


def text_events(*chunks):
    return iter(
        [NS(type="response.output_text.delta", delta=chunk) for chunk in chunks]
        + [NS(type="response.completed", response=NS(output=[NS(type="message")]))]
    )


def tool_call_events(*calls):
    output = [
        NS(type="function_call", call_id=f"call_{i}", name=name, arguments=arguments)
        for i, (name, arguments) in enumerate(calls)
    ]
    return iter([NS(type="response.completed", response=NS(output=output))])


def fake_responses_client(*streams):
    return NS(responses=NS(create=mock.Mock(side_effect=list(streams))))


def run_json(name, arguments, context=USER) -> dict:
    return json.loads(run_tool(name, arguments, context))


class ChatTestCase(TempDatabaseTestCase):
    def setUp(self):
        super().setUp()
        for patch in [
            mock.patch.object(search_service, "embed_texts", side_effect=fake_embed_texts),
            mock.patch.object(search_service, "embed_query", side_effect=fake_embed_query),
            mock.patch.object(tutor_chat_service, "embeddings_configured", return_value=True),
        ]:
            patch.start()
            self.addCleanup(patch.stop)
        register("lan", "matkhau123")
        register("minh", "matkhau123")
        self.lesson_id = save_lesson("lan", "vid1", "https://youtu.be/vid1", "B1", "v1", topic_analysis("travel"))
        search_service.index_lesson("lan", self.lesson_id, topic_analysis("travel"))


class TestTools(ChatTestCase):
    def test_tool_definitions_are_strict(self):
        for tool in tutor_chat_service.TOOLS.values():
            definition = tool.definition()
            parameters = definition["parameters"]
            self.assertTrue(definition["strict"])
            self.assertIs(parameters["additionalProperties"], False)
            self.assertEqual(set(parameters["required"]), set(parameters["properties"]))

    def test_profile_for_logged_in_user(self):
        result = run_json("get_learner_profile", "{}")
        self.assertTrue(result["logged_in"])
        self.assertEqual(result["saved_lesson_count"], 1)

    def test_profile_for_guest_uses_session_level(self):
        self.assertEqual(run_json("get_learner_profile", "{}", GUEST), {"logged_in": False, "current_level": "A2"})

    def test_guest_has_no_saved_lessons(self):
        for name, arguments in [
            ("list_saved_lessons", '{"limit": 5}'),
            ("get_lesson_details", '{"lesson_id": 1}'),
            ("search_learned_content", '{"query": "travel", "kind": null}'),
        ]:
            self.assertIn("error", run_json(name, arguments, GUEST))

    def test_list_saved_lessons_limit_is_clamped(self):
        result = run_json("list_saved_lessons", '{"limit": 999}')
        self.assertEqual([lesson["lesson_id"] for lesson in result["lessons"]], [self.lesson_id])

    def test_lesson_details_without_quiz(self):
        result = run_json("get_lesson_details", json.dumps({"lesson_id": self.lesson_id}))
        self.assertEqual(len(result["vocabulary"]), 5)
        self.assertNotIn("quiz", result)

    def test_cannot_read_other_users_lesson(self):
        context = TutorContext(user_id="minh", level="B1")
        result = run_json("get_lesson_details", json.dumps({"lesson_id": self.lesson_id}), context)
        self.assertIn("error", result)

    def test_search_learned_content(self):
        result = run_json("search_learned_content", '{"query": "luggage for my trip", "kind": "vocabulary"}')
        self.assertTrue(result["results"])
        self.assertTrue(all(item["kind"] == "vocabulary" for item in result["results"]))

    def test_search_without_embedding_key(self):
        with mock.patch.object(tutor_chat_service, "embeddings_configured", return_value=False):
            result = run_json("search_learned_content", '{"query": "travel", "kind": null}')
        self.assertIn("EMBEDDING_API_KEY", result["error"])

    def test_invalid_arguments_and_unknown_tool_return_errors(self):
        self.assertIn("Invalid arguments", run_json("get_lesson_details", '{"lesson_id": "abc"}')["error"])
        self.assertIn("Unknown tool", run_json("delete_everything", "{}")["error"])


class TestGptReply(ChatTestCase):
    def reply(self, client, history=None, **kwargs) -> tuple[TutorReply, str]:
        reply = TutorReply(history or [ChatMessage("user", "Tôi đã học từ nào về du lịch?")], USER, **kwargs)
        with mock.patch.object(tutor_chat_service, "chat_client", return_value=client):
            return reply, "".join(reply)

    def test_plain_answer_is_streamed(self):
        client = fake_responses_client(text_events("Hello", " there"))
        reply, text = self.reply(client)
        self.assertEqual(text, "Hello there")
        self.assertEqual(reply.tools_used, [])
        self.assertTrue(client.responses.create.call_args.kwargs["stream"])

    def test_tool_call_then_answer(self):
        client = fake_responses_client(
            tool_call_events(("search_learned_content", '{"query": "travel", "kind": null}')),
            text_events("Bạn đã học: luggage."),
        )
        labels = []
        reply, text = self.reply(client, on_tool_call=labels.append)

        self.assertEqual(text, "Bạn đã học: luggage.")
        self.assertEqual(reply.tools_used, ["search_learned_content"])
        self.assertEqual(labels, ["Tìm kiếm theo nghĩa"])

        second_input = client.responses.create.call_args_list[1].kwargs["input"]
        call_item, output_item = second_input[-2:]
        # API khóa học từ chối field ngoài chuẩn (vd. parsed_arguments).
        self.assertEqual(set(call_item), {"type", "call_id", "name", "arguments"})
        self.assertEqual(output_item["type"], "function_call_output")
        self.assertEqual(output_item["call_id"], call_item["call_id"])
        self.assertTrue(json.loads(output_item["output"])["results"])

    def test_tool_rounds_are_limited(self):
        rounds = tutor_chat_service.CHAT_MAX_TOOL_ROUNDS
        streams = [tool_call_events(("get_learner_profile", "{}")) for _ in range(rounds - 1)]
        client = fake_responses_client(*streams, text_events("Done."))
        _, text = self.reply(client)

        calls = client.responses.create.call_args_list
        self.assertEqual(len(calls), rounds)
        self.assertEqual(calls[-1].kwargs["tool_choice"], "none")
        self.assertEqual(text, "Done.")

    def test_stream_error_is_reported(self):
        failed = iter([NS(type="response.failed", response=NS(error=NS(message="quota exceeded")))])
        with self.assertRaises(RuntimeError) as ctx:
            self.reply(fake_responses_client(failed))
        self.assertIn("quota exceeded", str(ctx.exception))

    def test_history_is_trimmed(self):
        limit = tutor_chat_service.CHAT_HISTORY_MAX_MESSAGES
        history = [ChatMessage("user", f"message {i}") for i in range(limit + 5)]
        client = fake_responses_client(text_events("ok"))
        self.reply(client, history=history)
        sent = client.responses.create.call_args.kwargs["input"]
        self.assertEqual(len(sent), limit)
        self.assertEqual(sent[-1]["content"], f"message {limit + 4}")


class TestLlamaReply(ChatTestCase):
    def test_streams_chat_completions_with_prefetched_context(self):
        chunks = [NS(choices=[NS(delta=NS(content=part))]) for part in ["Hi", "!"]] + [NS(choices=[])]
        client = NS(chat=NS(completions=NS(create=mock.Mock(return_value=iter(chunks)))))
        reply = TutorReply([ChatMessage("user", "luggage for travel")], USER, provider="llama")

        with mock.patch.object(tutor_chat_service, "llama_client", return_value=client):
            self.assertEqual("".join(reply), "Hi!")

        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertNotIn("tools", kwargs)
        system_prompt = kwargs["messages"][0]["content"]
        self.assertIn("LEARNER DATA", system_prompt)
        self.assertIn("luggage", system_prompt)


class TestProviders(unittest.TestCase):
    def test_llama_requires_hf_token(self):
        with mock.patch.object(tutor_chat_service, "settings", NS(hf_token="")):
            self.assertEqual(tutor_chat_service.available_providers(), ["gpt"])
        with mock.patch.object(tutor_chat_service, "settings", NS(hf_token="hf_x")):
            self.assertEqual(tutor_chat_service.available_providers(), ["gpt", "llama"])


if __name__ == "__main__":
    unittest.main()
