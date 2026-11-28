import unittest
from unittest import mock

from services import search_service
from services.auth_service import register
from services.database import execute
from services.lesson_service import save_lesson
from tests.helpers import TempDatabaseTestCase, fake_embed_query, fake_embed_texts, topic_analysis

# 1 tóm tắt + 5 từ vựng + 5 câu mẫu
DOCS_PER_LESSON = 11


class TestSearchService(TempDatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.embed_texts = mock.Mock(side_effect=fake_embed_texts)
        for patch in [
            mock.patch.object(search_service, "embed_texts", self.embed_texts),
            mock.patch.object(search_service, "embed_query", side_effect=fake_embed_query),
        ]:
            patch.start()
            self.addCleanup(patch.stop)
        register("lan", "matkhau123")
        register("minh", "matkhau123")

    def save(self, user="lan", video="travel1", topic="travel") -> int:
        return save_lesson(user, video, f"https://youtu.be/{video}", "B1", "test-v1", topic_analysis(topic))

    def save_and_index(self, user="lan", video="travel1", topic="travel") -> int:
        lesson_id = self.save(user, video, topic)
        search_service.index_lesson(user, lesson_id, topic_analysis(topic))
        return lesson_id

    def test_build_documents_covers_summary_vocabulary_and_sentences(self):
        kinds = [doc.kind for doc in search_service.build_documents(topic_analysis("travel"))]
        self.assertEqual(kinds.count("summary"), 1)
        self.assertEqual(kinds.count("vocabulary"), 5)
        self.assertEqual(kinds.count("sentence"), 5)

    def test_index_lesson_stores_vectors(self):
        self.save_and_index()
        self.assertEqual(self.count_rows("embeddings"), DOCS_PER_LESSON)

    def test_reindex_replaces_old_vectors(self):
        lesson_id = self.save_and_index()
        search_service.index_lesson("lan", lesson_id, topic_analysis("travel"))
        self.assertEqual(self.count_rows("embeddings"), DOCS_PER_LESSON)

    def test_search_ranks_relevant_content_first(self):
        self.save_and_index(video="travel1", topic="travel")
        self.save_and_index(video="food1", topic="food")

        results = search_service.search("lan", "đồ ăn ngon và món ăn", top_k=3)
        self.assertTrue(results)
        self.assertTrue(all(r.video_url.endswith("food1") for r in results))
        self.assertEqual(results, sorted(results, key=lambda r: -r.score))

    def test_search_filters_by_kind(self):
        self.save_and_index()
        results = search_service.search("lan", "travel passport", kinds=["vocabulary"])
        self.assertTrue(results)
        self.assertTrue(all(r.kind == "vocabulary" for r in results))

    def test_unrelated_query_returns_nothing(self):
        self.save_and_index()
        self.assertEqual(search_service.search("lan", "quantum physics"), [])

    def test_duplicate_content_is_returned_once(self):
        self.save_and_index(video="travel1")
        self.save_and_index(video="travel2")
        results = search_service.search("lan", "luggage", top_k=10, kinds=["vocabulary"])
        words = [r.payload["word"] for r in results]
        self.assertEqual(len(words), len(set(words)))

    def test_users_cannot_search_each_others_lessons(self):
        self.save_and_index(user="lan")
        self.assertEqual(search_service.search("minh", "travel luggage"), [])

    def test_vectors_of_other_models_are_ignored(self):
        self.save_and_index()
        execute("UPDATE embeddings SET model = 'old-model'")
        self.assertEqual(search_service.search("lan", "travel luggage"), [])
        self.assertEqual(len(search_service.unindexed_lesson_ids("lan")), 1)

    def test_empty_query_is_rejected(self):
        with self.assertRaises(ValueError):
            search_service.search("lan", "   ")

    def test_index_missing_lessons_uses_one_batch_for_all_lessons(self):
        self.save(video="travel1", topic="travel")
        self.save(video="food1", topic="food")
        self.assertEqual(len(search_service.unindexed_lesson_ids("lan")), 2)

        self.assertEqual(search_service.index_missing_lessons("lan"), 2)
        self.embed_texts.assert_called_once()
        self.assertEqual(len(self.embed_texts.call_args.args[0]), 2 * DOCS_PER_LESSON)
        self.assertEqual(search_service.unindexed_lesson_ids("lan"), [])

    def test_embedding_error_keeps_old_index(self):
        lesson_id = self.save_and_index()
        self.embed_texts.side_effect = RuntimeError("API down")
        with self.assertRaises(RuntimeError):
            search_service.index_lesson("lan", lesson_id, topic_analysis("travel"))
        self.assertEqual(self.count_rows("embeddings"), DOCS_PER_LESSON)


if __name__ == "__main__":
    unittest.main()
