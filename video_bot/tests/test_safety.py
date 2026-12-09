"""اختبارات أمان: cleanup مش بيمسح تنزيل شغال، وتوكن مايشتغلش لحساب تاني."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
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


class TestHdButtonOwner(unittest.TestCase):
    def test_hd_button_delivers_with_owner(self):
        """زر «دقة أعلى» لازم يربط التوكن بصاحبه.

        كان بينادي deliver من غير user_id، فالتوكن بيتسجل بـNone وفحص الصاحب
        في _handle_callback بيتخطاه — يعني أي حساب تاني يضغط الزرار وياخد ملف الأول.
        """
        work = Path(tempfile.mkdtemp())
        st = replace(vs.load_settings(require_token=False), work_dir=work,
                     allowed_users={111, 222})
        clip = work / "clip.mp4"
        clip.write_bytes(b"x" * 10)
        seen = []
        original_deliver = vbot.deliver
        vbot.deliver = lambda *a, **k: seen.append(k.get("user_id"))
        try:
            token = vbot.remember("https://site.test/v.mp4", False, None, st, 111)
            vbot._JOBS[token]["path"] = str(clip)
            fake = _FakeBot()
            vbot._handle_callback(fake, st, {
                "id": "cb", "data": "hd:" + token,
                "from": {"id": 111}, "message": {"chat": {"id": 111}},
            })
        finally:
            vbot.deliver = original_deliver

        self.assertEqual(seen, [111], "التوكن اتبعت من غير user_id: %r" % (seen,))


class TestBusySlots(unittest.TestCase):
    def test_busy_waits_queue_then_refuses(self):
        """٤ تنزيلات شغالة → الخامس يستنى مهلة الطابور بس، وبعدها رسالة «مشغول».

        قبل كده كان بيترفض فورًا: البوت مفتوح للناس، والخامس اللي بعت في نفس الثانية
        مع أربعة تانيين مالوش ذنب. الطابور بيديه فرصة يدخل، والمهلة بتخليه مايستناش
        مهلة التنزيل كلها وياخد «مهلة» كاذبة.
        """
        st = replace(vs.load_settings(require_token=False),
                     work_dir=Path(tempfile.mkdtemp()), queue_wait=0.3)
        held = [vbot._BUSY.acquire(blocking=False)
                for _ in range(vbot.MAX_PARALLEL_DOWNLOADS)]
        try:
            started = time.time()
            with self.assertRaises(media.MediaError) as caught:
                vbot._download_with_timeout("https://site.test/v.mp4", st, "auto")
            elapsed = time.time() - started
        finally:
            for _ in held:
                vbot._BUSY.release()

        self.assertIn("مشغول", caught.exception.user_message)
        self.assertGreaterEqual(elapsed, 0.25, "الطلب ماشتريش مهلة الطابور خالص")
        self.assertLess(elapsed, 2.0, "الطلب استنى مهلة التنزيل كلها بدل مهلة الطابور")

    def test_queue_runs_when_a_slot_frees(self):
        """سلوت فضى والطلب في الطابور → التنزيل بيمشي، مش بيترفض."""
        st = replace(vs.load_settings(require_token=False),
                     work_dir=Path(tempfile.mkdtemp()), queue_wait=10.0)
        held = [vbot._BUSY.acquire(blocking=False)
                for _ in range(vbot.MAX_PARALLEL_DOWNLOADS)]
        item = media.Item(path=Path(st.work_dir) / "q.mp4", kind="video", title="t",
                          platform="generic", size=1024)
        original = vbot.download
        vbot.download = lambda *a, **k: [item]
        try:
            threading.Timer(0.3, lambda: vbot._BUSY.release()).start()
            items = vbot._download_with_timeout("https://site.test/v.mp4", st, "auto")
        finally:
            vbot.download = original
            for _ in held[vbot.MAX_PARALLEL_DOWNLOADS - 1:]:
                pass
            while vbot._BUSY._value < vbot.MAX_PARALLEL_DOWNLOADS:
                vbot._BUSY.release()

        self.assertEqual([item], items)


class TestSlotReleasedByWorker(unittest.TestCase):
    def test_slot_held_until_worker_finishes(self):
        """المهلة بترجع للمستخدم، لكن السلوت مايرجعش غير لما الخيط يخلص فعلًا.

        قبل كده الـrelease كان في finally بتاع المستدعي: أول ما تنزيل يعدّي المهلة،
        العدّاد بيرجع فاضي والخيوط لسه شغالة، فالطلب اللي بعده يستنى وياخد مهلة كاذبة.
        """
        st = replace(vs.load_settings(require_token=False),
                     work_dir=Path(tempfile.mkdtemp()))
        gate = threading.Event()
        started = threading.Event()
        original_download = vbot.download
        original_timeout, original_slack = vbot.DOWNLOAD_TIMEOUT, vbot._TIMEOUT_SLACK

        def stuck(url, s, mode="auto", **k):
            started.set()
            gate.wait(15)
            return []

        vbot.download = stuck
        vbot.DOWNLOAD_TIMEOUT, vbot._TIMEOUT_SLACK = 0.2, 0.1
        held = []
        try:
            held = [vbot._BUSY.acquire(blocking=False)
                    for _ in range(vbot.MAX_PARALLEL_DOWNLOADS - 1)]
            free_before = vbot._BUSY._value          # سلوت واحد فاضي
            with self.assertRaises(vbot.FutureTimeout):
                vbot._download_with_timeout("https://site.test/v.mp4", st, "auto")
            self.assertTrue(started.wait(5), "التنزيل مابدأش أصلًا")
            self.assertEqual(vbot._BUSY._value, free_before - 1,
                             "السلوت رجع والشغل لسه شغال")
        finally:
            gate.set()
            vbot.download = original_download
            vbot.DOWNLOAD_TIMEOUT, vbot._TIMEOUT_SLACK = original_timeout, original_slack

        deadline = time.time() + 10
        while time.time() < deadline and vbot._BUSY._value != free_before:
            time.sleep(0.05)
        self.assertEqual(vbot._BUSY._value, free_before,
                         "السلوت مارجعش بعد ما الخيط خلص")
        for _ in held:
            vbot._BUSY.release()


if __name__ == "__main__":
    unittest.main()
