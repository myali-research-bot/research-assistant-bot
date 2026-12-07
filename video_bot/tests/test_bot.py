"""اختبارات سريعة من غير شبكة: التعرف على المنصة، اختيار الجودة، ووسوم الصفحة."""

from __future__ import annotations

import unittest

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from media import _candidates, parse_og_media
from tg import _MultipartBody
from platforms import GENERIC, detect, extract_url


class TestDetect(unittest.TestCase):
    def test_known_platforms(self):
        cases = {
            "https://www.youtube.com/watch?v=abc": "youtube",
            "https://youtu.be/abc": "youtube",
            "https://www.tiktok.com/@user/video/123": "tiktok",
            "https://vm.tiktok.com/ZTR45GpSF/": "tiktok",
            "https://www.instagram.com/reel/abc/": "instagram",
            "https://www.facebook.com/watch/?v=1": "facebook",
            "https://fb.watch/abc/": "facebook",
            "https://x.com/user/status/1": "x",
            "https://twitter.com/user/status/1": "x",
            "https://www.reddit.com/r/videos/comments/abc/x/": "reddit",
            "https://www.threads.net/@user/post/abc": "threads",
            "https://www.threads.com/@user/post/abc": "threads",
            "https://www.snapchat.com/spotlight/abc": "snapchat",
            "https://www.pinterest.com/pin/123/": "pinterest",
            "https://pin.it/abc": "pinterest",
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(detect(url).key, expected)

    def test_unknown_is_generic(self):
        self.assertEqual(detect("https://example.com/video.mp4").key, GENERIC.key)

    def test_extract_url_from_text(self):
        self.assertEqual(
            extract_url("شوف ده https://youtu.be/abc شكرًا"),
            "https://youtu.be/abc",
        )
        self.assertEqual(
            extract_url("tiktok.com/@user/video/123"),
            "https://tiktok.com/@user/video/123",
        )
        self.assertIsNone(extract_url("مفيش لينك هنا"))


class TestCandidates(unittest.TestCase):
    def test_prefers_highest_height_and_pairs_audio(self):
        entry = {
            "duration": 60,
            "formats": [
                {"format_id": "a", "vcodec": "none", "acodec": "aac", "ext": "m4a",
                 "abr": 128, "tbr": 128, "filesize": 900_000},
                {"format_id": "v360", "vcodec": "avc1", "acodec": "none", "ext": "mp4",
                 "height": 360, "tbr": 400, "filesize": 3_000_000},
                {"format_id": "v1080", "vcodec": "avc1", "acodec": "none", "ext": "mp4",
                 "height": 1080, "tbr": 3000, "filesize": 22_000_000},
            ],
        }
        candidates = _candidates(entry, audio_only=False)
        self.assertEqual(candidates[0].height, 1080)
        self.assertEqual(candidates[0].fmt, "v1080+a")
        self.assertEqual(candidates[0].merge, "mp4")

    def test_audio_mode(self):
        entry = {
            "duration": 30,
            "formats": [
                {"format_id": "a", "vcodec": "none", "acodec": "aac", "ext": "m4a", "abr": 128},
                {"format_id": "v", "vcodec": "avc1", "acodec": "aac", "ext": "mp4", "height": 720},
            ],
        }
        candidates = _candidates(entry, audio_only=True)
        self.assertEqual(candidates[0].fmt, "a")


class TestOgMedia(unittest.TestCase):
    def test_parses_video_meta(self):
        page = """
        <html><head>
        <meta property="og:title" content="فيديو">
        <meta content="https://cdn.example.com/v.mp4" property="og:video:secure_url">
        <meta property="og:image" content="https://cdn.example.com/i.jpg">
        </head></html>
        """
        self.assertEqual(parse_og_media(page), [("https://cdn.example.com/v.mp4", "video")])

    def test_falls_back_to_image(self):
        page = '<meta property="og:image" content="https://cdn.example.com/i.jpg">'
        self.assertEqual(parse_og_media(page), [("https://cdn.example.com/i.jpg", "photo")])
        self.assertEqual(parse_og_media(page, allow_images=False), [])

    def test_empty_page(self):
        self.assertEqual(parse_og_media("<html></html>"), [])


class TestMultipart(unittest.TestCase):
    def test_body_length_matches_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clip.mp4"
            path.write_bytes(b"0123456789" * 1000)
            body = _MultipartBody({"chat_id": 1, "caption": "نص"}, {"video": path})
            try:
                self.assertEqual(len(body), len(b"".join(iter(lambda: body.read(4096), b""))))
                body.close()
            finally:
                body.close()

    def test_streams_file_content_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clip.mp4"
            payload = os.urandom(300_000)
            path.write_bytes(payload)
            body = _MultipartBody({"chat_id": 1}, {"video": path})
            try:
                raw = b"".join(iter(lambda: body.read(8192), b""))
                self.assertEqual(len(raw), len(body))
                self.assertIn(payload, raw)
                self.assertIn(b'name="video"; filename="clip.mp4"', raw)
            finally:
                body.close()


if __name__ == "__main__":
    unittest.main()


class TestMissingToken(unittest.TestCase):
    """التوكن الناقص لازم يخرج بكود 1، عشان رن الـCI يبان فاشل مش ناجح."""

    def test_missing_token_exits_1(self):
        root = Path(__file__).resolve().parents[1]
        env = {k: v for k, v in os.environ.items() if k != "TELEGRAM_BOT_TOKEN"}
        proc = subprocess.run(
            [sys.executable, "-c", "import settings; settings.load_settings()"],
            cwd=str(root),
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("مفيش توكن", proc.stderr)


class TestWorkflowHandover(unittest.TestCase):
    """الوركفلو ميسلّمسش النوبة لرن جديد لو البوت ما اشتغلش فعلًا.

    العطل اللي الحارس ده بيمنعه: `| tee ... || true` كان بيبلع كود الخروج،
    و`if: success() || failure()` كان بيسلّم النوبة حتى لو البوت خرج في ثانية.
    """

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[2]
        cls.wf = (root / ".github" / "workflows" / "video-bot.yml").read_text(encoding="utf-8")

    def test_bot_step_does_not_swallow_exit_code(self):
        self.assertNotIn("python video_bot/bot.py 2>&1 | tee video_bot.log || true", self.wf)
        self.assertIn("rc=${PIPESTATUS[0]}", self.wf)

    def test_handover_needs_minimum_runtime(self):
        self.assertIn('-lt 60', self.wf)

    def test_handover_only_after_success(self):
        self.assertNotIn("if: success() || failure()", self.wf)
        tail = self.wf[self.wf.index("تسليم النوبة"):]
        self.assertIn("if: success()", tail)

    def test_token_guard_runs_before_the_bot(self):
        guard = self.wf.index("التأكد إن فيه توكن")
        run = self.wf.index("python video_bot/bot.py")
        self.assertLess(guard, run)
