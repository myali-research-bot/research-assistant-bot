"""اختبارات النسخة المتوسطة: الجودة المتوسطة هي الأساس، والميجا هدف مش سقف.

طلب محمد (١٨ ديسمبر): الافتراضي جودة متوسطة، وأقل من ميجا لو ينفع من غير ما الجودة
تنزل عن متوسطة. الفيديو الطويل عادي يعدّي ميجا، ومفيش تحذير لمجرد إنه عدّاها.
وبعد ما النسخة المتوسطة تتبعت، طلب «دقة أعلى» لازم يرجّع النسخة الأعلى لما المصدر يتيحها.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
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

FFMPEG = shutil.which("ffmpeg")


def make_video(path: Path, seconds: int, size: str = "1280x720", bitrate: str = "6M") -> bool:
    """فيديو تجربة حقيقي بـffmpeg (اختبار الصورة محتاج ملف حقيقي)."""
    if not FFMPEG:
        return False
    command = ["ffmpeg", "-y", "-loglevel", "error",
               "-f", "lavfi", "-i", "testsrc2=size=%s:rate=25:duration=%d" % (size, seconds),
               "-f", "lavfi", "-i", "sine=frequency=440:duration=%d" % seconds,
               "-c:v", "libx264", "-b:v", bitrate, "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "96k", str(path)]
    result = subprocess.run(command, capture_output=True, timeout=240)
    return result.returncode == 0 and path.is_file() and path.stat().st_size > 0


class Settings:
    def __init__(self, medium_bytes=1048576):
        self.medium_bytes = medium_bytes
        self.keep_files = True
        self.max_total_bytes = 0
        self.max_bytes = 2000 * 1024 * 1024
        self.max_items = 10
        self.work_dir = Path(tempfile.mkdtemp())
        self.is_local = True
        self.cookies_file = None
        self.token = "x"
        self.owner_id = 1
        self.open_to_all = True
        self.max_mb_per_day = 0
        self.queue_wait = 0.0


def video_item(path: Path, height: int = 720) -> media.Item:
    return media.Item(path=path, kind="video", title="t", platform="facebook",
                      size=path.stat().st_size, width=1280, height=height, highest=True)


class FakeBot:
    def __init__(self):
        self.messages = []

    def send_message(self, chat_id, text, reply_markup=None):
        self.messages.append(text)
        return {"message_id": 1}

    def send_chat_action(self, chat_id, action):
        return True

    def edit_message_text(self, *args, **kwargs):
        return True

    def delete_message(self, *args, **kwargs):
        return True


@unittest.skipUnless(FFMPEG, "ffmpeg مش موجود على الجهاز ده")
class MediumCopy(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.settings = Settings()

    def test_short_video_goes_under_one_megabyte(self):
        src = self.dir / "short.mp4"
        self.assertTrue(make_video(src, 4))
        item = video_item(src)
        self.assertGreater(item.size, 1048576)
        out = media._medium_copy(item, self.settings)
        self.assertLess(out.size, 1048576)                  # الهدف اتحقق
        self.assertFalse(out.highest)                       # الدقة العالية بقت بالطلب
        self.assertEqual(out.note, "")                      # مفيش تحذير
        self.assertTrue(out.path.is_file())
        self.assertLessEqual(out.height or 0, media.MEDIUM_MAX_HEIGHT)

    def test_long_video_may_exceed_one_megabyte_without_warning(self):
        src = self.dir / "long.mp4"
        self.assertTrue(make_video(src, 20, bitrate="4M"))
        item = video_item(src)
        out = media._medium_copy(item, self.settings)
        self.assertGreater(out.size, 1048576)               # عدّى الميجا: مسموح
        self.assertEqual(out.note, "")                      # ومفيش أي تحذير
        self.assertFalse(out.highest)

    def test_medium_bitrate_never_drops_below_the_floor(self):
        # هدف مستحيل (٢٠٠ كيلو لـ٣٠ ثانية): البتريت لازم يفضل عند حد المتوسطة
        # والحجم يعدّي الهدف — من غير تحذير.
        src = self.dir / "long2.mp4"
        self.assertTrue(make_video(src, 20, bitrate="4M"))
        settings = Settings(medium_bytes=200000)
        out = media._medium_copy(video_item(src), settings)
        kbps = out.size * 8 / 20 / 1000
        self.assertGreaterEqual(kbps, media.MEDIUM_MIN_KBPS * 0.6)
        self.assertEqual(out.note, "")

    def test_hd_mode_is_untouched(self):
        src = self.dir / "hd.mp4"
        self.assertTrue(make_video(src, 4))
        item = video_item(src)
        out = media._finish([item], "hd", self.settings)
        self.assertIs(out[0], item)
        self.assertEqual(out[0].size, item.size)

    def test_photo_is_untouched(self):
        photo = self.dir / "pic.jpg"
        photo.write_bytes(b"x" * 200000)
        item = media.Item(path=photo, kind="photo", title="p", platform="instagram",
                          size=photo.stat().st_size)
        out = media._finish([item], "auto", self.settings)
        self.assertIs(out[0], item)

    def test_missing_ffmpeg_keeps_the_original(self):
        src = self.dir / "short2.mp4"
        self.assertTrue(make_video(src, 4))
        item = video_item(src)
        saved = media.shutil.which
        media.shutil.which = lambda name: None
        try:
            out = media._medium_copy(item, self.settings)
        finally:
            media.shutil.which = saved
        self.assertIs(out, item)
        self.assertTrue(item.path.is_file())


@unittest.skipUnless(FFMPEG, "ffmpeg مش موجود على الجهاز ده")
class HigherQualityOnDemand(unittest.TestCase):
    """التدفق الكامل: نسخة متوسطة الأول، وبعدها «دقة أعلى» بترجّع الأعلى فعلًا."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.settings = Settings()
        self.sent = []
        self._saved = {}
        for name, value in (
            ("_download_with_timeout", self.fake_download),
            ("_open_status", lambda *a, **k: 1),
            ("_close_status", lambda *a, **k: None),
            ("send_items", lambda bot_, chat, items, token=None: self.sent.append(items) or True),
            ("remember", lambda *a, **k: "tok"),
            ("prune_stored", lambda *a, **k: None),
        ):
            self._saved[name] = getattr(vbot, name)
            setattr(vbot, name, value)
        self._saved["record"] = vbot.record_delivery.record
        vbot.record_delivery.record = lambda payload: None
        for name in ("note_bytes", "note_ref_qualified", "note_platform"):
            self._saved[name] = getattr(vbot.users_store, name)
            setattr(vbot.users_store, name, lambda *a, **k: None)
        self.bot = FakeBot()
        self.source = self.dir / "src.mp4"
        assert make_video(self.source, 4)
        self.original = video_item(self.source)
        self.medium = media._medium_copy(self.original, self.settings)
        self.hd_item = media.Item(path=self.source, kind="video", title="t",
                                  platform="facebook", size=self.original.size,
                                  width=1280, height=720, highest=True)

    def tearDown(self):
        for name, value in self._saved.items():
            if name == "record":
                vbot.record_delivery.record = value
            elif name in ("note_bytes", "note_ref_qualified", "note_platform"):
                setattr(vbot.users_store, name, value)
            else:
                setattr(vbot, name, value)

    def fake_download(self, url, settings, mode, user_id=None, on_start=None, on_wait=None):
        # المصدر عنده نسخة أعلى: وضع hd بيرجّع الأصل، والوضع الافتراضي بيرجّع المتوسطة.
        return [self.hd_item] if mode == "hd" else [self.medium]

    def test_medium_first_then_hd_returns_the_higher_version(self):
        vbot.deliver(self.bot, self.settings, 1, "https://x/y", "hd", status_id=1, user_id=1,
                     better_than=((self.medium.height or 0), self.medium.size))
        self.assertEqual(len(self.sent), 1, "لازم ملف واحد يتبعت")
        sent_item = self.sent[0][0]
        self.assertGreater(sent_item.size, self.medium.size)      # أعلى فعلاً
        self.assertTrue(sent_item.highest)
        self.assertFalse([m for m in self.bot.messages if "أعلى دقة" in m],
                         "مينفعش يقول مفيش نسخة أعلى وهو بعت الأعلى")

    def test_hd_that_is_not_higher_says_so(self):
        same = media.Item(path=self.source, kind="video", title="t", platform="facebook",
                          size=self.medium.size, width=self.medium.width,
                          height=self.medium.height, highest=False)
        self.fake_download = lambda *a, **k: [same]
        vbot._download_with_timeout = self.fake_download
        vbot.deliver(self.bot, self.settings, 1, "https://x/y", "hd", status_id=1, user_id=1,
                     better_than=((self.medium.height or 0), self.medium.size))
        self.assertEqual(self.sent, [])
        self.assertTrue([m for m in self.bot.messages if "أعلى دقة" in m])

    def test_default_mode_sends_the_medium_copy(self):
        vbot.deliver(self.bot, self.settings, 1, "https://x/y", "auto", status_id=1, user_id=1)
        self.assertEqual(self.sent[0][0].size, self.medium.size)
        self.assertFalse(self.sent[0][0].highest)


if __name__ == "__main__":
    unittest.main(verbosity=2)
