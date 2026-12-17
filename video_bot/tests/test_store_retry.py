"""اختبارات إعادة المحاولة على كتابة الستور.

السبب: تسليم النوبة الساعة 16:01Z يوم 17 ديسمبر 2026 (الرن 50028437938) — GitHub رجّع
HTTP 500 ست مرات، الكتابة اللي بتسجّل «مين الرن الحي» مارجعتش حاولت تاني فالسجل فضل
بيقول رن قديم، ولستة المستخدمين عمرها ما كان ليها إعادة محاولة.
"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
VB = HERE.parent
sys.path.insert(0, str(VB))

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "1")
os.environ["NO_SELF_UPDATE"] = "1"
os.environ.setdefault("STORE_LOCAL_DIR", tempfile.mkdtemp())

import record_start  # noqa: E402
import store_write  # noqa: E402
import users_store  # noqa: E402


class HTTPError(Exception):
    def __init__(self, code):
        super().__init__("HTTP %s" % code)
        self.code = code


class FakeCall:
    """بيسجّل النداءات، وبيفشل بالأكواد المطلوبة بالترتيب، وبعدين بينجح."""

    def __init__(self, failures):
        self.failures = list(failures)
        self.puts = []

    def __call__(self, method, data=None):
        if method != "PUT":
            return {"sha": "old"}
        if self.failures:
            raise HTTPError(self.failures.pop(0))
        self.puts.append(dict(data or {}))
        return {"ok": True}


class PutWithRetry(unittest.TestCase):
    def test_succeeds_after_server_errors(self):
        call = FakeCall([500, 502])
        slept = []
        ok, error = store_write.put_with_retry(
            call, {"content": "x"}, sleep=slept.append, attempts=4, backoff=(1.0, 2.0, 4.0))
        self.assertTrue(ok)
        self.assertIsNone(error)
        self.assertEqual(len(call.puts), 1)
        self.assertEqual(slept, [1.0, 2.0])          # فاصل زمني متزايد بين المحاولات

    def test_gives_up_after_last_attempt(self):
        call = FakeCall([500, 500, 500, 500])
        slept = []
        ok, error = store_write.put_with_retry(
            call, {"content": "x"}, sleep=slept.append, attempts=4, backoff=(1.0, 2.0, 4.0))
        self.assertFalse(ok)
        self.assertIsInstance(error, HTTPError)
        self.assertEqual(slept, [1.0, 2.0, 4.0])
        self.assertEqual(len(call.puts), 0)

    def test_rejected_token_is_not_retried(self):
        call = FakeCall([401, 401, 401])
        slept = []
        ok, error = store_write.put_with_retry(
            call, {"content": "x"}, sleep=slept.append, attempts=4, backoff=(1.0, 2.0, 4.0))
        self.assertFalse(ok)
        self.assertEqual(slept, [])                  # مفيش فايدة من التكرار على 401

    def test_conflict_refreshes_sha_and_retries(self):
        call = FakeCall([409])
        body = {"content": "x", "sha": "old"}
        ok, _ = store_write.put_with_retry(
            call, body, refresh_sha=lambda: "new", sleep=lambda _s: None)
        self.assertTrue(ok)
        self.assertEqual(call.puts[0]["sha"], "new")
        self.assertEqual(body["sha"], "new")


class StaleMarker(unittest.TestCase):
    def test_final_failure_says_the_store_marker_is_stale(self):
        line = record_start.stale_marker_line("50095537523")
        self.assertIn("::error::", line)
        self.assertIn("50095537523", line)           # الرن الحي الحقيقي
        self.assertIn("قديم", line)                  # السجل اللي في الستور مش هو


class UsersFlushWiring(unittest.TestCase):
    def setUp(self):
        self.saved = users_store.store_write.put_with_retry
        users_store._LAST_FLUSH = 0.0
        os.environ["STORE_TOKEN"] = "t"

    def tearDown(self):
        users_store.store_write.put_with_retry = self.saved

    def test_flush_uses_retry_and_reports_final_failure(self):
        calls = []

        def fake(call, body, **kwargs):
            calls.append(body)
            return False, HTTPError(500)

        users_store.store_write.put_with_retry = fake
        buf = io.StringIO()
        with redirect_stdout(buf):
            ok = users_store.flush(None, force=True)
        self.assertFalse(ok)
        self.assertEqual(len(calls), 1)
        self.assertIn("بعد كل المحاولات", buf.getvalue())
        self.assertIn("ممكن تكون قديمة", buf.getvalue())

    def test_flush_succeeds_without_noise(self):
        users_store.store_write.put_with_retry = lambda call, body, **kw: (True, None)
        buf = io.StringIO()
        with redirect_stdout(buf):
            ok = users_store.flush(None, force=True)
        self.assertTrue(ok)
        self.assertEqual(buf.getvalue(), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
