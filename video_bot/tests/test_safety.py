"""اختبارات أمان: cleanup مش بيمسح تنزيل شغال، وتوكن مايشتغلش لحساب تاني."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
VB = HERE.parent
sys.path.insert(0, str(VB))

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "1")
os.environ["NO_SELF_UPDATE"] = "1"
os.environ.setdefault("STORE_LOCAL_DIR", tempfile.mkdtemp())

import bot as vbot  # noqa: E402
import media  # noqa: E402
import settings as vs  # noqa: E402


class TestCleanup(unittest.TestCase):
    def test_cleanup_keeps_inflight_job(self):
        """اللوب بينده cleanup بعد كل دفعة تحديثات: التنزيل الشغال لازم يفضل."""
        work = Path(tempfile.mkdtemp())
        inflight = work / "job-inflight1"
        inflight.mkdir()
        part = inflight / "video.mp4.part"
        part.write_bytes(b"x" * 100)
        old = work / "job-old"
        old.mkdir()
        (old / "video.mp4").write_bytes(b"y" * 100)
        os.utime(old, (time.time() - 7200, time.time() - 7200))
        st = replace(vs.load_settings(require_token=False), work_dir=work)

        media.cleanup(st)

        self.assertTrue(part.is_file(), "cleanup مسح مجلد تنزيل شغال")
        self.assertFalse(old.exists(), "مجلد من رن قديم مااتمسحش")

        media.cleanup(st, all_jobs=True)
        self.assertEqual(list(work.glob("job-*")), [], "بداية التشغيل مامسحتش الكل")


class _FakeBot:
    def __init__(self):
        self.sent = []

    def answer_callback_query(self, *a, **k):
        return None

    def send_message(self, chat_id, text, **k):
        self.sent.append(text)

    def send_chat_action(self, *a, **k):
        return None

    def send_video(self, *a, **k):
        self.sent.append("video")

    def send_audio(self, *a, **k):
        self.sent.append("audio")

    def send_document(self, *a, **k):
        self.sent.append("document")


class TestTokenOwner(unittest.TestCase):
    def test_foreign_token_rejected(self):
        """توكن مستخدم مايشتغلش لحساب تاني: لا إعادة تنزيل ولا ملف بيتبعت لغيره."""
        work = Path(tempfile.mkdtemp())
        st = replace(vs.load_settings(require_token=False), work_dir=work,
                     allowed_users={111, 222})
        calls = []
        original = vbot.download
        vbot.download = lambda url, s, mode="auto": (calls.append(url), [])[1]
        try:
            token = vbot.remember("https://site.test/v.mp4", False, None, st, 111)
            fake = _FakeBot()
            vbot._handle_callback(fake, st, {
                "id": "cb", "data": "hd:" + token,
                "from": {"id": 222}, "message": {"chat": {"id": 222}},
            })
        finally:
            vbot.download = original

        self.assertEqual(calls, [], "إعادة تنزيل اتعملت لحساب مش صاحب التوكن")
        self.assertTrue(any("مش بتاعتك" in text for text in fake.sent), fake.sent)


if __name__ == "__main__":
    unittest.main()
