import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from services import embedding_service


def fake_client(dimensions: int = 3, drop_last: bool = False):
    """Embedding giả: vector của đoạn thứ i là [i+1, 0, 0...]; trả về theo thứ tự đảo để kiểm tra sắp xếp."""

    def create(model, input):
        data = [
            SimpleNamespace(index=i, embedding=[float(len(text))] + [0.0] * (dimensions - 1))
            for i, text in enumerate(input)
        ]
        if drop_last:
            data = data[:-1]
        return SimpleNamespace(data=list(reversed(data)))

    return SimpleNamespace(embeddings=SimpleNamespace(create=mock.Mock(side_effect=create)))


class TestEmbedTexts(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(embedding_service, "is_configured", return_value=True)
        patch.start()
        self.addCleanup(patch.stop)

    def embed(self, texts, client):
        with mock.patch.object(embedding_service, "embedding_client", return_value=client):
            return embedding_service.embed_texts(texts)

    def test_sends_texts_in_batches(self):
        client = fake_client()
        with mock.patch.object(embedding_service, "EMBEDDING_BATCH_SIZE", 2):
            vectors = self.embed(["a", "bb", "ccc", "dddd", "eeeee"], client)
        self.assertEqual(client.embeddings.create.call_count, 3)
        self.assertEqual(vectors.shape, (5, 3))

    def test_vectors_are_normalized_and_in_input_order(self):
        client = fake_client()
        vectors = self.embed(["a", "bb"], client)
        np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), [1.0, 1.0], rtol=1e-6)
        self.assertEqual(client.embeddings.create.call_args.kwargs["input"], ["a", "bb"])

    def test_empty_input_does_not_call_api(self):
        client = fake_client()
        self.assertEqual(self.embed([], client).size, 0)
        client.embeddings.create.assert_not_called()

    def test_missing_vectors_raise(self):
        with self.assertRaises(RuntimeError):
            self.embed(["a", "b"], fake_client(drop_last=True))

    def test_api_error_is_wrapped(self):
        client = fake_client()
        client.embeddings.create.side_effect = ValueError("bad key")
        with self.assertRaises(RuntimeError) as ctx:
            self.embed(["a"], client)
        self.assertIn("Không tạo được embedding", str(ctx.exception))

    def test_missing_key(self):
        with mock.patch.object(embedding_service, "is_configured", return_value=False):
            with self.assertRaises(RuntimeError) as ctx:
                embedding_service.embed_texts(["a"])
        self.assertEqual(str(ctx.exception), embedding_service.MISSING_EMBEDDING_KEY_MESSAGE)


class TestNormalize(unittest.TestCase):
    def test_zero_vector_stays_zero(self):
        result = embedding_service.normalize(np.zeros((1, 3), dtype=np.float32))
        np.testing.assert_array_equal(result, np.zeros((1, 3)))


if __name__ == "__main__":
    unittest.main()
