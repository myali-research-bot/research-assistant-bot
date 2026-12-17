"""اختبارات رسالة «الصفحة مفيهاش فيديو»: متتقالش لما السبب الحقيقي حاجة تانية.

السبب: لينك انستجرام فشل في رن 50028437938 الساعة 12:34:51Z بعد ثانية، والمستخدم شاف
«اللينك ده صفحة مفيهاش فيديو ولا صورة ولا ملف أقدر أنزّله» — بينما yt-dlp قال
«Unable to extract data» (انستجرام بيرجّع صفحة حجب/دخول للسيرفر). الصفحة اللي اتحمّلت
مفيهاش og:video، فالرسالة كانت بتقول للعميل إن اللينك فاضي، وده مش صح.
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

IG_URL = "https://www.instagram.com/reel/Cxxxxxxxxxx/"
# نص خطأ yt-dlp الحقيقي من نفس الرن على لينك انستجرام عام
IG_ERROR = (
    "ERROR: [instagram:user] instagram: Unable to extract data; please report this issue on  "
    "https://github.com/yt-dlp/yt-dlp/issues?q= , filling out the appropriate issue template."
)
NO_FORMATS = "ERROR: [Instagram] 1: No video formats found!; please report this issue"
LOGIN = "ERROR: [Instagram] 1: Login required. Use --cookies-from-browser or --cookies"
# نفس نص خطأ الرن 50028437938 الساعة 12:34:51Z، لينك ريل حقيقي
RESTRICTED = ("ERROR: [Instagram] DfU2VJ9o7-N: This content isn't available to everyone: "
              "It can't be seen by certain audiences.")


class Settings:
    max_bytes = 2000 * 1024 * 1024
    max_total_bytes = 0
    max_items = 10
    work_dir = Path(tempfile.mkdtemp())
    is_local = True
    cookies_file = None
    token = "test"


class PageNoMediaMessage(unittest.TestCase):
    def setUp(self):
        self.s = Settings()
        self.ig = platforms.detect(IG_URL)
        self.generic = platforms.detect("https://example.com/page")

    def explain(self, error, platform, page_read):
        return media._explain(error, platform, IG_URL, self.s, page_read=page_read)

    def test_known_platform_extract_failure_is_not_reported_as_empty_page(self):
        err = self.explain(Exception(IG_ERROR), self.ig, page_read=True)
        self.assertNotEqual(err.user_message, media.MESSAGES["no_media_page"])
        self.assertEqual(err.user_message, media.MESSAGES["unknown"])
        self.assertTrue(err.retry)
        self.assertIn("Unable to extract data", err.detail)

    def test_generic_page_without_media_keeps_the_empty_page_message(self):
        err = self.explain(Exception("nothing here"), self.generic, page_read=True)
        self.assertEqual(err.user_message, media.MESSAGES["no_media_page"])

    def test_no_video_formats_keeps_the_empty_page_message(self):
        err = self.explain(Exception(NO_FORMATS), self.ig, page_read=True)
        self.assertEqual(err.user_message, media.MESSAGES["no_media_page"])

    def test_login_still_wins(self):
        err = self.explain(Exception(LOGIN), self.ig, page_read=True)
        self.assertEqual(err.user_message, media.MESSAGES["login"])

    def test_restricted_audience_reel_asks_for_account(self):
        # الريل موجود، بس انستجرام بيقول إنه مش متاح للكل: ده «محتاج حساب»، مش صفحة فاضية.
        err = self.explain(Exception(RESTRICTED), self.ig, page_read=True)
        self.assertEqual(err.user_message, media.MESSAGES["login"])
        self.assertNotEqual(err.user_message, media.MESSAGES["no_media_page"])

    def test_no_page_read_unchanged(self):
        err = self.explain(Exception(IG_ERROR), self.ig, page_read=False)
        self.assertEqual(err.user_message, media.MESSAGES["unknown"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
