"""اختبارات مسار جوجل درايف: تحديد الـid، ورسالة الملف المقفول، وتصنيف كود الرد.

السبب: لينك درايف مقفول كان بيرجع «مش عارف أنزّل اللينك ده» — رسالة مضللة. المفروض
يقول إن الملف مش متاح للعامة، واللينك العام المفروض ينزل فعلًا.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
VB = HERE.parent
sys.path.insert(0, str(VB))

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "1")
os.environ["NO_SELF_UPDATE"] = "1"
os.environ.setdefault("STORE_LOCAL_DIR", tempfile.mkdtemp())

import media  # noqa: E402
import platforms  # noqa: E402

FILE_ID = "1RDdGmQG7ZgrxAGzpBuM8eQMwmU4ZMz6a"
FILE_URL = ("https://drive.google.com/file/d/%s/view?usp=drivesdk" % FILE_ID)


class DriveIdTest(unittest.TestCase):
    def test_file_view_link(self):
        self.assertEqual(media.drive_id(FILE_URL), FILE_ID)

    def test_open_id_link(self):
        self.assertEqual(
            media.drive_id("https://drive.google.com/open?id=" + FILE_ID), FILE_ID)

    def test_docs_link(self):
        self.assertEqual(
            media.drive_id("https://docs.google.com/document/d/%s/edit" % FILE_ID), FILE_ID)

    def test_other_platform_is_none(self):
        self.assertIsNone(media.drive_id("https://www.instagram.com/reel/DgNpOgWxUqs/"))

    def test_lookalike_host_is_none(self):
        self.assertIsNone(
            media.drive_id("https://drive.google.com.evil.test/file/d/%s/view" % FILE_ID))


class PlatformTest(unittest.TestCase):
    def test_drive_detected(self):
        self.assertEqual(platforms.detect(FILE_URL).key, "gdrive")

    def test_instagram_unchanged(self):
        self.assertEqual(
            platforms.detect("https://www.instagram.com/reel/DgNpOgWxUqs/").key, "instagram")


class ExplainTest(unittest.TestCase):
    def test_google_signin_error_counts_as_login(self):
        text = ("ERROR: Unsupported URL: https://accounts.google.com/v3/signin/rejected"
                "?continue=https://drive.google.com/file/d/%s/view%%3Fusp%%3Ddrivesdk" % FILE_ID)
        self.assertTrue(media._needs_login(Exception(text)))

    def test_drive_private_message(self):
        error = media._explain(
            Exception("ERROR: Unsupported URL: https://accounts.google.com/v3/signin/rejected"),
            platforms.detect(FILE_URL), FILE_URL, None, page_read=False, status=401)
        self.assertEqual(error.user_message, media.MESSAGES["gdrive_private"])

    def test_status_404(self):
        error = media._explain(Exception("boom"), platforms.GENERIC,
                               "https://example.test/x", None, page_read=False, status=404)
        self.assertEqual(error.user_message, media.MESSAGES["not_found"])

    def test_status_403_is_blocked(self):
        error = media._explain(Exception("boom"), platforms.GENERIC,
                               "https://example.test/x", None, page_read=False, status=403)
        self.assertEqual(error.user_message, media.MESSAGES["blocked"])

    def test_unknown_stays_unknown(self):
        error = media._explain(Exception("Unsupported URL"), platforms.GENERIC,
                               "https://example.test/x", None, page_read=False, status=None)
        self.assertEqual(error.user_message, media.MESSAGES["unknown"])


class DrivePublicTest(unittest.TestCase):
    def test_signin_redirect_means_private(self):
        class FakeHeaders(dict):
            def get(self, key, default=None):
                return dict.get(self, key, default)

        def fake_open(self, request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 302, "Found",
                FakeHeaders({"Location": "https://accounts.google.com/ServiceLogin?service=wise"}),
                None)

        original = media.urllib.request.build_opener
        media.urllib.request.build_opener = lambda *a, **k: type(
            "Opener", (), {"open": fake_open})()
        try:
            with self.assertRaises(media.MediaError) as ctx:
                media._check_drive_public(
                    "https://drive.usercontent.google.com/download?id=" + FILE_ID)
            self.assertEqual(ctx.exception.user_message, media.MESSAGES["gdrive_private"])
        finally:
            media.urllib.request.build_opener = original

    def test_404_means_not_found(self):
        class FakeHeaders(dict):
            def get(self, key, default=None):
                return dict.get(self, key, default)

        def fake_open(self, request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 404, "Not Found", FakeHeaders({}), None)

        original = media.urllib.request.build_opener
        media.urllib.request.build_opener = lambda *a, **k: type(
            "Opener", (), {"open": fake_open})()
        try:
            with self.assertRaises(media.MediaError) as ctx:
                media._check_drive_public(
                    "https://drive.usercontent.google.com/download?id=" + FILE_ID)
            self.assertEqual(ctx.exception.user_message, media.MESSAGES["not_found"])
        finally:
            media.urllib.request.build_opener = original

    def test_non_drive_url_is_ignored(self):
        self.assertEqual(
            media._drive_items("https://example.test/v", None, platforms.GENERIC), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
