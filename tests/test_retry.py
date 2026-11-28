import unittest
from unittest import mock

import httpx2
import openai

from utils import retry

REQUEST = httpx2.Request("POST", "https://example.com/v1/responses")


def status_error(error_class, status: int, headers: dict | None = None):
    response = httpx2.Response(status, request=REQUEST, headers=headers or {})
    return error_class("error", response=response, body=None)


class TestCallWithRetry(unittest.TestCase):
    def setUp(self):
        self.sleep = mock.Mock()

    def call(self, fn, attempts=3):
        return retry.call_with_retry(fn, attempts=attempts, sleep=self.sleep)

    def test_success_first_try_does_not_sleep(self):
        self.assertEqual(self.call(lambda: "ok"), "ok")
        self.sleep.assert_not_called()

    def test_retries_transient_errors_then_succeeds(self):
        fn = mock.Mock(
            side_effect=[
                openai.APIConnectionError(request=REQUEST),
                status_error(openai.InternalServerError, 503),
                "ok",
            ]
        )
        self.assertEqual(self.call(fn), "ok")
        self.assertEqual(fn.call_count, 3)
        self.assertEqual(self.sleep.call_count, 2)

    def test_gives_up_after_max_attempts(self):
        fn = mock.Mock(side_effect=openai.APITimeoutError(request=REQUEST))
        with self.assertRaises(openai.APITimeoutError):
            self.call(fn, attempts=3)
        self.assertEqual(fn.call_count, 3)

    def test_client_errors_are_not_retried(self):
        fn = mock.Mock(side_effect=status_error(openai.BadRequestError, 400))
        with self.assertRaises(openai.BadRequestError):
            self.call(fn)
        fn.assert_called_once()
        self.sleep.assert_not_called()

    def test_rate_limit_respects_retry_after_header(self):
        fn = mock.Mock(side_effect=[status_error(openai.RateLimitError, 429, {"retry-after": "7"}), "ok"])
        self.call(fn)
        self.sleep.assert_called_once_with(7.0)


class TestBackoffDelay(unittest.TestCase):
    def test_delay_grows_exponentially_with_jitter(self):
        for attempt, base in [(1, 1.0), (2, 2.0), (3, 4.0)]:
            delay = retry.backoff_delay(attempt)
            self.assertGreaterEqual(delay, base)
            self.assertLessEqual(delay, base * 1.5)

    def test_delay_is_capped(self):
        self.assertLessEqual(retry.backoff_delay(20), retry.RETRY_MAX_DELAY_SECONDS)
        self.assertEqual(retry.backoff_delay(1, retry_after=999), retry.RETRY_MAX_DELAY_SECONDS)


if __name__ == "__main__":
    unittest.main()
