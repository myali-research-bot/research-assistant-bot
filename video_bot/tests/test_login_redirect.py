"""اختبارات «الموقع حوّلنا على تسجيل دخول»: فيسبوك ستوري/ريلز مقفول.

السبب: لينك `facebook.com/share/...` بيروح على `login.php` بدل المحتوى، وyt-dlp بيقول
Unsupported URL على اللينك الجديد — فالبوت كان يقول «مش عارف أنزّل اللينك ده» بدل
«محتاج تسجيل دخول».
"""

from __future__ import annotations

import os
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

import media  # noqa: E402
import platforms  # noqa: E402

# نفس نص خطأ yt-dlp من الرن 49921139960 الساعة 22:49:26Z
FB_SHARE = "https://www.facebook.com/share/1KWm1vGgLd/"
FB_ERROR = (
    "ERROR: Unsupported URL: https://www.facebook.com/login.php?next=https%3A%2F%2Fwww."
    "facebook.com%2Fstories%2F122099725893055078%2FUzpfSVNDOjE2MzQ1NzU1MDc5OTEyMzA%3D"
    "%2F%3Fview_single%3D1%26source%3Dshared_permalink"
)


class NeedsLoginTest(unittest.TestCase):
    def test_facebook_login_redirect_is_login(self):
        self.assertTrue(media._needs_login(Exception(FB_ERROR)))

    def test_checkpoint_is_login(self):
        self.assertTrue(media._needs_login(
            Exception("Unsupported URL: https://www.facebook.com/checkpoint/1501092823525282")))

    def test_plain_unsupported_url_is_not_login(self):
        self.assertFalse(media._needs_login(
            Exception("ERROR: Unsupported URL: https://example.test/some-page")))


class ExplainTest(unittest.TestCase):
    def test_facebook_story_says_login(self):
        error = media._explain(Exception(FB_ERROR), platforms.detect(FB_SHARE), FB_SHARE,
                               None, page_read=False, status=None)
        self.assertEqual(error.user_message, media.MESSAGES["login"])

    def test_plain_unsupported_stays_unknown(self):
        url = "https://example.test/some-page"
        error = media._explain(Exception("ERROR: Unsupported URL: " + url),
                               platforms.detect(url), url, None, page_read=False, status=None)
        self.assertEqual(error.user_message, media.MESSAGES["unknown"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
