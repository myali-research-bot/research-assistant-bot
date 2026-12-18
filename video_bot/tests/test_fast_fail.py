"""اختبارات «محاولة واحدة على المنصات اللي بترفض الاستخراج» + قياس المراحل."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
VB = HERE.parent
sys.path.insert(0, str(VB))

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "1")
os.environ["NO_SELF_UPDATE"] = "1"
os.environ.setdefault("STORE_LOCAL_DIR", tempfile.mkdtemp())

import media  # noqa: E402
import platforms  # noqa: E402

IG = "https://www.instagram.com/reel/ABC123/"
FB = "https://www.facebook.com/watch/?v=123456"
YT = "https://www.youtube.com/watch?v=abcdefghijk"


class Settings:
    max_bytes = 2000 * 1024 * 1024
    max_total_bytes = 0
    max_items = 10
    work_dir = Path(tempfile.mkdtemp())
    is_local = True
    cookies_file = None
    token = "x"
    keep_files = False
    medium_bytes = 1048576


class FastFail(unittest.TestCase):
    def test_instagram_and_facebook_are_marked_fast_fail(self):
        self.assertTrue(platforms.detect(IG).fast_fail)
        self.assertTrue(platforms.detect(FB).fast_fail)
        self.assertFalse(platforms.detect(YT).fast_fail)

    def test_fast_fail_platform_gets_one_attempt_only(self):
        seen = {}

        class FakeYDL:
            def __init__(self, params):
                seen.update(params)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, *a, **k):
                raise RuntimeError("blocked")

        with mock.patch.object(media, "_resolve_redirects", lambda url: url), \
             mock.patch.object(media.yt_dlp, "YoutubeDL", FakeYDL):
            with self.assertRaises(RuntimeError):
                media._extract(IG, Settings())
        self.assertEqual(seen.get("retries"), 1)
        self.assertEqual(seen.get("extractor_retries"), 0)

    def test_normal_platform_keeps_the_default_retries(self):
        seen = {}

        class FakeYDL:
            def __init__(self, params):
                seen.update(params)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, *a, **k):
                return {"id": "x"}

        with mock.patch.object(media, "_resolve_redirects", lambda url: url), \
             mock.patch.object(media.yt_dlp, "YoutubeDL", FakeYDL):
            media._extract(YT, Settings())
        self.assertEqual(seen.get("retries"), 3)
        self.assertEqual(seen.get("extractor_retries"), 2)

    def test_stage_timing_is_logged(self):
        with self.assertLogs("video_bot.media", level="INFO") as captured:
            media._mark("استخراج", 0.0)
        self.assertTrue(any("توقيت استخراج" in line for line in captured.output))


if __name__ == "__main__":
    unittest.main(verbosity=2)
