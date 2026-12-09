# -*- coding: utf-8 -*-
"""الفيديو: نزّل أكبر نسخة تدخل تحت الحد، ومتستسلمش عند أول نسخة كبيرة.

What this suite protects:
  • _download_entry tried the candidates biggest-first and raised TooLarge on the FIRST one over the limit, so a 1080p
    file at 10 MB ended the request with "too big" even though the same video has a 480p version at 3 MB that fits.
    The customer was told his video cannot be sent while a version that fits was one candidate away.
  • The honest ceiling: when every candidate is over the limit, the size in the message is the smallest version that
    actually exists, never settings.max_bytes + 1 (that printed "49.0 ميجا" for any file at all).
"""
import os, sys, tempfile
from dataclasses import replace
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "video_bot"))
os.environ.setdefault("NO_SELF_UPDATE", "1")

import media, platforms, settings as vs

MB = 1048576
WORK = Path(tempfile.mkdtemp())
SET = replace(vs.load_settings(require_token=False), work_dir=WORK, max_bytes=5 * MB,
              max_items=4, keep_files=True, cookies_file=None)
PLAT = platforms.detect("https://youtu.be/x")
ENTRY = {"id": "x", "title": "فيديو", "ext": "mp4", "formats": [{"format_id": "a"}]}

n = 0
def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond:
        sys.exit(1)

def cand(fmt, height, mb):
    return media.Candidate(fmt, height, "mp4", int(mb * MB), 0, "mp4")

MADE = []
REAL = {}          # مقاسات حقيقية لما التقدير بيغلط أو مش موجود

def fake_run(entry, c, settings, budget=None):
    p = settings.work_dir / ("f-%s.mp4" % c.fmt)
    size = REAL.get(c.fmt, c.est if c.est is not None else 0)
    p.write_bytes(b"x" * int(size))
    MADE.append(c.fmt)
    return p

def cand_unknown(fmt, height):
    """نسخة تقدير حجمها مش معروف: لازم تتحاول فعلًا ويتقاس الملف بعد التنزيل."""
    return media.Candidate(fmt, height, "mp4", None, 0, "mp4")

def run(cands):
    MADE.clear()
    media._candidates = lambda entry, audio_only: list(cands)
    media._run_download = fake_run
    try:
        return media._download_entry(ENTRY, SET, PLAT, "auto", "https://youtu.be/x"), None
    except media.MediaError as error:
        return None, error

# ------------------------------------------------------------------ 1) نسخة صغيرة تدخل تحت الحد
items, error = run([cand("a", 1080, 10), cand("b", 720, 7), cand("c", 480, 3)])
chk("فيه نسخة 3 ميجا تدخل تحت الحد => بتنزل", items is not None and len(items) == 1, error)
chk("والملف اللي رجع هو 3 ميجا", items and items[0].size == 3 * MB, items and items[0].size)
chk("النسخ اللي تقديرها أكبر من الحد ماتنزّلتش خالص", MADE == ["c"], MADE)
chk("والمستخدم عارف إن الجودة قلت لأن الأعلى عدّى الحد",
    items and getattr(items[0], "note", "") and "10.0" in items[0].note, items and getattr(items[0], "note", ""))
chk("ومفيش نسخة كبيرة اتسابت على القرص", not list(WORK.glob("f-a.mp4")) and not list(WORK.glob("f-b.mp4")),
    list(WORK.iterdir()))

# ------------------------------------------------------------------ 1ب) التقدير غلط/مش موجود: يتنزّل ويتقاس ويتشال
REAL.clear()
REAL["a"] = 10 * MB
media._candidates = lambda entry, audio_only: [cand_unknown("a", 1080), cand("c", 480, 3)]
media._run_download = fake_run
MADE.clear()
try:
    items, error = media._download_entry(ENTRY, SET, PLAT, "auto", "https://youtu.be/x"), None
except media.MediaError as e:
    items, error = None, e
chk("تقدير مش معروف: بيتنزّل فعلًا ويتقاس", MADE == ["a", "c"], MADE)
chk("والملف الكبير اللي اتقاس اتشال من القرص", not list(WORK.glob("f-a.mp4")), list(WORK.iterdir()))
chk("وطلعت النسخة اللي تدخل الحد", items and items[0].size == 3 * MB, (error, items and items[0].size))
REAL.clear()

# ------------------------------------------------------------------ 2) كل النسخ أكبر من الحد: الحجم الحقيقي
items, error = run([cand("a", 1080, 10), cand("b", 720, 7), cand("c", 480, 6)])
chk("كل النسخ أكبر => رسالة الحد", isinstance(error, media.TooLarge), error)
chk("والحجم في الرسالة هو أصغر نسخة حقيقية (6.0)", error and getattr(error, "size", 0) == 6 * MB,
    (getattr(error, "size", None), str(error)[:120]))
chk("مش max_bytes+1", error and getattr(error, "size", 0) != SET.max_bytes + 1, getattr(error, "size", None))
chk("والرسالة فيها الرقم الصح", error and "6.0" in str(error.user_message), error and error.user_message[:120])

# ------------------------------------------------------------------ 3) مفيش نسخ خالص
items, error = run([])
chk("مفيش نسخ => رسالة مفهومة", isinstance(error, media.MediaError) and not isinstance(error, media.TooLarge), error)

print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
